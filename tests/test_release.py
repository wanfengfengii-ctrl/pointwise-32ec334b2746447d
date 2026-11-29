from hashlib import sha256

from tests.support import LectureTest


class ReleaseTests(LectureTest):
    def test_complete_take(self):
        segments = [self.sample['a']['segments'][0],
                    {'segment_id': 'a34', 'sentence_ids': ['s3', 's4'], 'payload_b64': 'QTM0'}]
        release = self.edit('/release', {'take_id': 'a', 'frozen_id': self.frozen['frozen_id'], 'segments': segments})
        self.assertEqual(self.edit('/proofs/a'), release)
        self.assertEqual(release['frozen_id'], self.frozen['frozen_id'])
        self.assertEqual([part['sentence_ids'] for part in release['segments']], [['s1', 's2'], ['s3', 's4']])
        first = release['segments'][0]
        self.assertEqual(self.edit(f"/originals/{first['original_id']}")['digest'], sha256(b'A12').hexdigest())

    def test_repeated_text(self):
        self.assertEqual(self.frozen['sentences'][0]['text'], self.frozen['sentences'][2]['text'])
        self.assertEqual(self.frozen['sentence_ids'], ['s1', 's2', 's3', 's4'])
        release = self.release()
        self.assertEqual(release['segments'][1]['sentence_ids'], ['s3'])
        self.open()
        self.play(release, 'a12')
        self.assertEqual(self.play(release, 'a3')['receipt']['sentence_ids'], ['s3'])

    def test_identical_audio_distinct_originals(self):
        first = self.release()
        second = self.edit('/release', {**self.sample['a'], 'take_id': 'copy', 'frozen_id': self.frozen['frozen_id']})
        a = first['segments'][0]
        b = second['segments'][0]
        self.assertEqual(a['digest'], b['digest'])
        self.assertNotEqual(a['original_id'], b['original_id'])
        self.assertEqual(self.edit(f"/originals/{b['original_id']}")['payload_b64'], 'QTEy')

    def test_reopen_keeps_revision(self):
        original = self.sample['script']
        revised = [{**sentence} for sentence in original['sentences']]
        revised[1]['text'] = '桥东有一排石阶。'
        saved = self.edit('/freeze', {**original, 'base_revision': 1, 'sentences': revised})
        self.edit_url = self.editing.reopen()
        self.assertEqual(self.edit(f"/scripts/{saved['frozen_id']}"), saved)
        self.assertEqual(self.edit(f"/scripts/{self.frozen['frozen_id']}"), self.frozen)
        self.rejects(409, 'stale_revision', self.edit, '/freeze', {**original, 'base_revision': 1})
        duplicate = [revised[0], {**revised[1], 'id': 's1'}]
        self.rejects(422, 'duplicate_sentence_id', self.edit, '/freeze',
                     {**original, 'base_revision': 2, 'sentences': duplicate})
        self.assertEqual(self.edit('/freeze', {**original, 'base_revision': 2, 'sentences': revised})['revision'], 3)

    def test_reject_gap(self):
        prior = self.release()
        a = self.sample['a']
        body = {**a, 'take_id': 'gap', 'frozen_id': self.frozen['frozen_id'],
                'segments': [a['segments'][0], a['segments'][2]]}
        failure = self.rejects(422, 'invalid_take_coverage', self.edit, '/release', body)
        self.assertEqual(failure['proof']['missing'], ['s3'])
        self.assertEqual(self.edit('/proofs/a'), prior)
        self.rejects(404, 'unknown_take', self.edit, '/proofs/gap')

    def test_overlap_with_gap(self):
        prior = self.release()
        a = self.sample['a']
        segments = [a['segments'][0], {**a['segments'][1], 'sentence_ids': ['s2']}, a['segments'][2]]
        body = {**a, 'take_id': 'overlap', 'frozen_id': self.frozen['frozen_id'], 'segments': segments}
        failure = self.rejects(422, 'invalid_take_coverage', self.edit, '/release', body)
        self.assertEqual(failure['proof']['missing'], ['s3'])
        self.assertEqual(failure['proof']['repeated'], ['s2'])
        self.assertEqual(self.edit('/proofs/a'), prior)
        self.rejects(404, 'unknown_take', self.edit, '/proofs/overlap')

    def test_bad_payload(self):
        prior = self.release()
        a = self.sample['a']
        invalid = {**a, 'take_id': 'empty', 'frozen_id': self.frozen['frozen_id'],
                   'segments': [a['segments'][0], {**a['segments'][1], 'payload_b64': ''}, a['segments'][2]]}
        self.rejects(422, 'empty_payload', self.edit, '/release', invalid)
        self.rejects(404, 'unknown_take', self.edit, '/proofs/empty')
        original_id = prior['segments'][1]['original_id']
        self.assertEqual(self.edit(f'/originals/{original_id}')['payload_b64'], 'QTM=')

    def test_empty_script_and_discontinuous_segment(self):
        self.rejects(422, 'empty_script', self.edit, '/freeze',
                     {'script_id': 'empty', 'base_revision': 0, 'sentences': []})
        a = self.sample['a']
        for invalid_ids in ([], ['s2', 's1'], ['s1', 'outside']):
            with self.subTest(invalid_ids=invalid_ids):
                body = {**a, 'frozen_id': self.frozen['frozen_id'],
                        'segments': [{**a['segments'][0], 'sentence_ids': invalid_ids}, *a['segments'][1:]]}
                reply = self.rejects(422, 'invalid_take_coverage', self.edit, '/release', body)
                self.assertEqual(reply['proof']['discontinuous_segments'], ['a12'])
