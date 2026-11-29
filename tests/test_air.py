from tests.support import LectureTest


class AirTests(LectureTest):
    def test_straight_playback(self):
        a = self.release()
        self.assertEqual(self.open()['next_sentence'], 's1')
        receipts = [self.play(a, segment) for segment in ('a12', 'a3', 'a4')]
        self.assertEqual([value['receipt']['sequence'] for value in receipts], [1, 2, 3])
        self.assertEqual([event['payload_b64'] for event in self.events()], ['QTEy', 'QTM=', 'QTQ='])
        self.air_url = self.air.reopen()
        self.assertEqual(self.play(a, 'a4'), receipts[-1])
        self.assertEqual(self.result('a4'), receipts[-1])
        self.assertEqual(len(self.events()), 3)

    def test_same_boundary(self):
        a = self.release()
        b = self.edit('/release', {'take_id': 'b', 'frozen_id': self.frozen['frozen_id'], 'segments': [
            {'segment_id': 'b12', 'sentence_ids': ['s1', 's2'], 'payload_b64': 'QjEy'},
            {'segment_id': 'b34', 'sentence_ids': ['s3', 's4'], 'payload_b64': 'QjM0'},
        ]})
        self.open()
        first = self.play(a, 'a12')
        confirmed = self.handoff()
        self.assertEqual(confirmed['status'], 'confirmed')
        self.assertEqual(confirmed['receipt']['segment']['sentence_ids'], ['s3', 's4'])
        self.assertEqual(self.play(b, 'b34')['receipt']['sentence_ids'], ['s3', 's4'])
        self.assertEqual(self.result('a12'), first)
        self.assertEqual([event['payload_b64'] for event in self.events()], ['QTEy', 'QjM0'])

    def test_invalid_open(self):
        self.rejects(404, 'unknown_take', self.open, 'missing')
        a = self.release()
        other = self.edit('/freeze', {**self.sample['script'], 'script_id': 'other'})
        self.rejects(409, 'take_for_different_script', self.on_air, '/open',
                     frozen_id=other['frozen_id'], take_id='a')
        self.rejects(404, 'unknown_show', self.play, a, 'a12')
        self.assertEqual(self.open()['position'], 0)

    def test_same_number_different_input(self):
        a = self.release()
        self.open()
        self.play(a, 'a12')
        self.play(a, 'a3')
        tail = self.play(a, 'a4')
        self.rejects(409, 'request_parameters_changed', self.play, a, 'a3', 'a4')
        self.rejects(409, 'request_parameters_changed', self.close, 'a4')
        self.assertEqual(self.result('a4'), tail)
        self.assertEqual(len(self.events()), 3)

    def test_pending_effect(self):
        a = self.release()
        self.open()
        self.play(a, 'a12')
        self.play(a, 'a3')
        pending = self.play(a, 'a4', defer=True)
        self.assertIsNone(pending['receipt'])
        self.assertEqual(self.result('a4')['status'], 'pending')
        self.assertEqual(self.air_get('/shows/show')['next_sentence'], 's4')
        self.assertEqual(len(self.events()), 2)
        self.rejects(409, 'playback_unresolved', self.play, a, 'a4', 'different')
        self.air_url = self.air.reopen()
        played = self.play(a, 'a4')
        self.assertEqual(played['receipt']['sequence'], 3)
        self.assertIsNone(self.air_get('/shows/show')['next_sentence'])
        self.assertEqual(self.play(a, 'a4'), played)
        self.assertEqual(len(self.events()), 3)

    def test_ordinary_cue_survives_reproof(self):
        a = self.release()
        self.open()
        replacement = self.replace(a, self.sample['a'])
        self.assertTrue(all(item['status'] == 'retained' for item in replacement['old_originals']))
        self.rejects(409, 'inactive_release', self.play, replacement['release'], 'a12')
        self.assertEqual(self.play(a, 'a12')['receipt']['original_id'], a['segments'][0]['original_id'])
