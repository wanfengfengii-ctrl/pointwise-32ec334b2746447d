from tests.support import LectureTest


class ClosingTests(LectureTest):
    def test_incomplete_show(self):
        a = self.release()
        self.open()
        self.play(a, 'a12')
        self.play(a, 'a3')
        incomplete = self.close()
        self.assertEqual(incomplete['status'], 'incomplete')
        self.assertEqual(incomplete['missing'], ['s4'])
        self.assertNotIn('rows', incomplete)
        self.assertEqual(self.air_get('/close/show/book'), incomplete)
        tail = self.play(a, 'a4')
        self.assertEqual(self.close()['rows'][-1], tail['receipt'])
        self.assertTrue(self.air_get('/shows/show')['sealed'])

    def test_confirmed_tail_is_not_audible(self):
        a = self.release()
        self.release('b')
        self.open()
        self.play(a, 'a12')
        self.play(a, 'a3')
        self.assertEqual(self.handoff()['status'], 'confirmed')
        self.assertEqual(self.close()['missing'], ['s4'])
        self.assertEqual(len(self.events()), 2)

    def test_pending_effect_on_close(self):
        a = self.release()
        self.open()
        for segment in ('a12', 'a3'):
            self.play(a, segment)
        self.play(a, 'a4', defer=True)
        incomplete = self.close()
        self.assertEqual(incomplete['status'], 'incomplete')
        self.assertEqual(incomplete['missing'], ['s4'])
        self.assertEqual(incomplete['pending_requests'], ['a4'])
        self.assertNotIn('rows', incomplete)
        self.air_url = self.air.reopen()
        self.assertEqual(self.air_get('/close/show/book'), incomplete)
        self.play(a, 'a4')
        self.assertEqual(self.close()['status'], 'fixed')

    def test_frozen_provenance(self):
        a = self.release()
        self.open()
        receipts = [self.play(a, segment)['receipt'] for segment in ('a12', 'a3', 'a4')]
        signed = self.close()
        self.assertEqual(signed['rows'], receipts)
        a2 = dict(self.sample['a'])
        a2['segments'] = [*a2['segments'][:2], {**a2['segments'][-1], 'payload_b64': 'QTQtdjI='}]
        replacement = self.replace(a, a2)
        self.assertNotEqual(replacement['release']['segments'][2]['original_id'], receipts[2]['original_id'])
        self.edit_url = self.editing.reopen()
        self.air_url = self.air.reopen()
        self.assertEqual(self.close(), signed)
        self.assertEqual(self.air_get('/close/show/book'), signed)
        for receipt, audio in zip(receipts, ['QTEy', 'QTM=', 'QTQ=']):
            original = self.air_get(f"/originals/{receipt['original_id']}")
            self.assertEqual(original['payload_b64'], audio)
            self.assertEqual(original['digest'], receipt['digest'])
        self.rejects(409, 'show_already_closed', self.close, 'another-book')

    def test_bad_replacement(self):
        b = self.release('b')
        invalid = dict(self.sample['b_reproof'])
        invalid['segments'] = [*invalid['segments'][:2], {**invalid['segments'][-1], 'payload_b64': '!bad!'}]
        self.rejects(422, 'invalid_payload', self.replace, b, invalid)
        self.assertEqual(self.edit('/proofs/b'), b)
        self.assertEqual(self.edit(f"/originals/{b['segments'][-1]['original_id']}")['payload_b64'], 'QjQtdjE=')
