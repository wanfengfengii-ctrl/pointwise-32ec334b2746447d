from concurrent.futures import ThreadPoolExecutor

from samples.excerpt_fixture import hold_exchange, loopback_proxy
from tests.support import LectureTest
from service_support import Problem, request_json


class ExcerptTests(LectureTest):
    def build_book(self):
        a = self.release('a')
        b = self.release('b')
        self.open()
        played = []
        played.append(self.play(a, 'a12')['receipt'])
        played.append(self.play(a, 'a3')['receipt'])
        self.assertEqual(self.handoff()['status'], 'confirmed')
        played.append(self.play(b, 'b4')['receipt'])
        book = self.close()
        self.assertEqual(book['status'], 'fixed')
        self.assertEqual(book['rows'], played)
        return a, b, book, played

    def share(self, original_id, allowed):
        return self.edit('/share', {'original_id': original_id, 'allowed': allowed})

    def excerpt(self, request_id='clip', first='s2', last='s4', close_id='book'):
        return post_excerpt(self, request_id, first, last, close_id)

    def excerpt_path(self, request_id='clip'):
        from urllib.parse import quote
        return '/excerpt/show/' + quote(request_id, safe='')


def post_excerpt(case, request_id, first, last, close_id):
    return case.on_air('/excerpt', request_id=request_id, close_id=close_id,
                       first_sentence_id=first, last_sentence_id=last)


class ShareTests(ExcerptTests):
    def test_originals_start_closed_and_independent_flags(self):
        _a, _b, book, played = self.build_book()
        first, second, third = played
        self.assertEqual(self.share(first['original_id'], True),
                         {'original_id': first['original_id'], 'allowed': True})
        # The same bytes under another original keep their own, initially closed flag.
        self.assertEqual(self.edit('/share-check',
                                   {'original_ids': [item['original_id'] for item in played]}),
                         {'items': [
                             {'original_id': first['original_id'], 'allowed': True},
                             {'original_id': second['original_id'], 'allowed': False},
                             {'original_id': third['original_id'], 'allowed': False},
                         ]})
        self.rejects(404, 'unknown_original', self.edit, '/share',
                     {'original_id': 9999, 'allowed': True})
        self.rejects(400, 'invalid_boolean', self.edit, '/share',
                     {'original_id': first['original_id'], 'allowed': 'yes'})
        # Toggling back to closed is idempotent and durable.
        self.share(first['original_id'], False)
        self.share(first['original_id'], False)
        self.assertEqual(self.edit('/share-check',
                                   {'original_ids': [first['original_id']]})['items'][0]['allowed'], False)

    def test_snapshot_survives_restart(self):
        _a, _b, book, played = self.build_book()
        self.share(played[1]['original_id'], True)
        self.edit_url = self.editing.reopen()
        self.assertEqual(
            self.edit('/share-check', {'original_ids': [row['original_id'] for row in book['rows']]})['items'],
            [{'original_id': row['original_id'], 'allowed': index == 1}
             for index, row in enumerate(book['rows'])],
        )

    def test_share_flags_cover_retired_originals(self):
        _a, b, _book, played = self.build_book()
        # Only b4 reached the air; the other proof segments retire on a replacement.
        replacement = self.replace(b, self.sample['b'])
        retired = [item['original_id'] for item in replacement['old_originals']
                   if item['status'] == 'retired']
        self.assertTrue(retired)
        target, surviving = retired[0], replacement['release']['segments'][0]['original_id']
        self.share(target, True)
        self.assertEqual(
            self.edit('/share-check', {'original_ids': [target, surviving]})['items'],
            [{'original_id': target, 'allowed': True},
             {'original_id': surviving, 'allowed': False}],
        )
        # Toggling a retired original still works; local byte inspection remains 410.
        self.share(target, False)
        self.rejects(410, 'retired_original', self.edit, f'/originals/{target}')


class ExcerptFlowTests(ExcerptTests):
    def test_full_book_range_attaches_local_audio(self):
        _a, _b, book, played = self.build_book()
        for receipt in played:
            self.share(receipt['original_id'], True)
        order = self.excerpt('all', 's1', 's4')
        self.assertEqual(order['status'], 'fixed')
        self.assertEqual(order['frozen_id'], book['frozen_id'])
        self.assertEqual(order['close_id'], 'book')
        self.assertEqual([row['sequence'] for row in order['rows']], [1, 2, 3])
        for row, receipt in zip(order['rows'], played):
            self.assertEqual({key: row[key] for key in receipt}, receipt)
            local = self.air_get(f"/originals/{receipt['original_id']}")
            self.assertEqual(row['payload_b64'], local['payload_b64'])
        self.assertEqual(self.air_get(self.excerpt_path('all')), order)
        # Reposting the same number returns the same fixed body.
        self.assertEqual(self.excerpt('all', 's1', 's4'), order)

    def test_whole_segment_rule_and_empty_order(self):
        _a, _b, book, played = self.build_book()
        first, second, third = played
        # Only the cross-boundary first segment and the new replacement are allowed:
        # neither may enter because the book segment a12 is not fully inside s2..s4.
        self.share(first['original_id'], True)
        empty = self.excerpt('empty', 's2', 's4')
        self.assertEqual(empty['rows'], [])
        self.assertEqual(empty['status'], 'fixed')
        self.assertEqual(self.air_get(self.excerpt_path('empty')), empty)
        # Allowing the two fully-contained rows produces exactly them, in play order.
        self.share(second['original_id'], True)
        self.share(third['original_id'], True)
        order = self.excerpt('clip', 's2', 's4')
        self.assertEqual([row['original_id'] for row in order['rows']],
                         [second['original_id'], third['original_id']])
        self.assertEqual([row['payload_b64'] for row in order['rows']], ['QTM=', 'QjQtdjE='])

    def test_missing_book_and_bad_ranges(self):
        self.build_book()
        self.rejects(404, 'unknown_show_record', self.on_air, '/excerpt',
                     request_id='x', close_id='missing',
                     first_sentence_id='s1', last_sentence_id='s2')
        self.rejects(404, 'unknown_show_record', post_excerpt, self, 'x', 's1', 's2', 'missing')
        self.rejects(400, 'unknown_sentence_id', post_excerpt, self, 'x', 'nope', 's2', 'book')
        self.rejects(400, 'sentence_range_reversed', post_excerpt, self, 'x', 's3', 's2', 'book')

    def test_request_numbers_are_shared_with_other_operations(self):
        self.build_book()
        # The close request number belongs to another operation: reuse conflicts.
        self.rejects(409, 'request_parameters_changed', self.on_air, '/excerpt',
                     request_id='book', close_id='book',
                     first_sentence_id='s1', last_sentence_id='s2')
        self.excerpt('clip', 's1', 's1')
        self.rejects(409, 'request_parameters_changed', post_excerpt, self, 'clip', 's1', 's2', 'book')
        self.rejects(409, 'request_parameters_changed', self.on_air, '/advance',
                     request_id='clip', release_id=1, segment_id='a12')

    def test_unknown_excerpt_number_is_404(self):
        self.build_book()
        self.rejects(404, 'unknown_excerpt_request', self.air_get, self.excerpt_path('never'))

    def test_revoke_then_open_never_share_a_moment(self):
        _a, _b, book, played = self.build_book()
        a3, b4 = played[1]['original_id'], played[2]['original_id']
        self.share(a3, True)
        first = self.excerpt('clip', 's2', 's4')
        self.assertEqual([row['original_id'] for row in first['rows']], [a3])
        # The withdrawal finishes before b4 is opened for the first time.
        self.share(a3, False)
        self.share(b4, True)
        second = self.excerpt('other', 's2', 's4')
        self.assertEqual([row['original_id'] for row in second['rows']], [b4])
        # No order has ever contained both rows.
        self.assertEqual(self.air_get(self.excerpt_path('clip')), first)

    def test_revoke_after_fix_does_not_change_signed_order(self):
        _a, _b, book, played = self.build_book()
        a3, b4 = played[1]['original_id'], played[2]['original_id']
        self.share(a3, True)
        self.share(b4, True)
        signed = self.excerpt('clip', 's2', 's4')
        self.assertEqual([row['original_id'] for row in signed['rows']], [a3, b4])
        self.share(b4, False)
        # Restart both services on their original databases: the signed order survives.
        self.edit_url = self.editing.reopen()
        self.air_url = self.air.reopen()
        self.assertEqual(self.air_get(self.excerpt_path('clip')), signed)
        self.assertEqual(self.excerpt('clip', 's2', 's4'), signed)
        # A fresh application of the same range only keeps the still-allowed row.
        fresh = self.excerpt('fresh', 's2', 's4')
        self.assertEqual([row['original_id'] for row in fresh['rows']], [a3])

    def test_pending_while_editing_unavailable_then_settle(self):
        _a, _b, book, played = self.build_book()
        a3 = played[1]['original_id']
        self.editing.stop()
        self.rejects(503, 'service_unavailable', self.excerpt, 'clip', 's2', 's4')
        # The accepted but unsettled number answers 503 without an excerpt body.
        pending = None
        try:
            pending = self.air_get(self.excerpt_path('clip'))
        except Problem as exc:
            self.assertEqual(exc.status, 503)
            self.assertEqual(exc.code, 'excerpt_pending')
        self.assertIsNone(pending)
        self.edit_url = self.editing.start()
        self.share(a3, True)
        settled = self.excerpt('clip', 's2', 's4')
        self.assertEqual([row['original_id'] for row in settled['rows']], [a3])
        self.assertEqual(self.air_get(self.excerpt_path('clip')), settled)

    def test_dropped_snapshot_response_leaves_pending_then_settles(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from air.http import serve_air
        from edition.http import serve_editing
        from samples.demo import running
        root = Path(self.enterContext(TemporaryDirectory(prefix='lecture-excerpt-relay-')))
        editing_server = serve_editing(root / 'editing.db')
        with running(editing_server) as editing:
            with loopback_proxy(editing_server.server_port) as (proxy, link):
                with running(serve_air(root / 'air.db', link)) as air:
                    sample = self.sample
                    frozen_id = request_json(editing, '/freeze', sample['script'])['frozen_id']
                    a = request_json(editing, '/release', {**sample['a'], 'frozen_id': frozen_id})
                    b = request_json(editing, '/release', {**sample['b'], 'frozen_id': frozen_id})
                    request_json(air, '/open', {'show_id': 'show', 'frozen_id': frozen_id, 'take_id': 'a'})
                    for release, segment in ((a, 'a12'), (a, 'a3')):
                        request_json(air, '/advance', {'show_id': 'show', 'request_id': segment,
                                                       'release_id': release['release_id'], 'segment_id': segment})
                    request_json(air, '/handoff', {'show_id': 'show', 'request_id': 'handoff', 'take_id': 'b'})
                    last = request_json(air, '/advance', {'show_id': 'show', 'request_id': 'b4',
                                                          'release_id': b['release_id'], 'segment_id': 'b4'})
                    request_json(air, '/close', {'show_id': 'show', 'request_id': 'book'})
                    a3 = a['segments'][1]['original_id']
                    body = {'show_id': 'show', 'close_id': 'book', 'request_id': 'clip',
                            'first_sentence_id': 's2', 'last_sentence_id': 's4'}
                    with ThreadPoolExecutor(max_workers=1) as worker, \
                            hold_exchange(proxy, 'after', 'POST', '/share-check') as gate:
                        call = worker.submit(request_json, air, '/excerpt', body)
                        self.assertEqual(gate.wait(), 200)
                        gate.resume(drop=True)
                        try:
                            call.result(timeout=6)
                        except Problem as exc:
                            self.assertEqual(exc.status, 503)
                        else:
                            self.fail('the dropped excerpt call should surface as 503')
                    # Accepted but unsettled: retrieval is 503 without a body, never a guess.
                    self.rejects(503, 'excerpt_pending', request_json, air, '/excerpt/show/clip')
                    request_json(editing, '/share', {'original_id': a3, 'allowed': True})
                    settled = request_json(air, '/excerpt', body)
                    self.assertEqual([row['original_id'] for row in settled['rows']], [a3])
                    self.assertEqual(request_json(air, '/excerpt/show/clip'), settled)
                    self.assertEqual(last['status'], 'played')

    def test_equal_byte_replacement_is_not_substituted(self):
        _a, b, book, played = self.build_book()
        old_b4 = played[2]['original_id']
        replacement = self.replace(b, self.sample['b'])
        new_b4 = replacement['release']['segments'][-1]['original_id']
        self.assertNotEqual(old_b4, new_b4)
        self.share(new_b4, True)
        # The replacement never enters the book, so the order stays empty.
        self.assertEqual(self.excerpt('clip', 's4', 's4')['rows'], [])
        self.share(old_b4, True)
        order = self.excerpt('clip2', 's4', 's4')
        self.assertEqual([row['original_id'] for row in order['rows']], [old_b4])
        self.assertEqual(order['rows'][0]['payload_b64'], 'QjQtdjE=')
