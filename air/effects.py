import json
from dataclasses import dataclass

from media.payloads import decode_payload, payload_digest
from service_support import Problem, encode


@dataclass(frozen=True)
class AudibleSegment:
    sequence: int
    request_id: str
    release_id: int
    take_id: str
    segment_id: str
    sentence_ids: list
    original_id: int
    digest: str
    payload_b64: str
    grant_id: str

    def receipt(self):
        return {
            'sequence': self.sequence, 'request_id': self.request_id, 'release_id': self.release_id,
            'take_id': self.take_id, 'segment_id': self.segment_id, 'sentence_ids': self.sentence_ids,
            'original_id': self.original_id, 'digest': self.digest,
        }

    def observation(self):
        return {**self.receipt(), 'payload_b64': self.payload_b64}


def _effect(row):
    if row is None:
        return None
    values = dict(row)
    del values['show_id']
    values['sentence_ids'] = json.loads(values['sentence_ids'])
    return AudibleSegment(**values)


def record_audible_segment(db, show_id, request_id, release, segment, original, grant_id):
    prior = find_audible_segment(db, show_id, request_id)
    if prior is not None:
        if (prior.release_id, prior.segment_id, prior.original_id) != (
            release['release_id'], segment['segment_id'], segment['original_id'],
        ):
            raise Problem(409, 'audible_identity_conflict')
        return prior
    payload = original['payload_b64']
    if original['original_id'] != segment['original_id'] or original['digest'] != segment['digest']:
        raise Problem(422, 'original_provenance_mismatch')
    if payload_digest(decode_payload(payload)) != segment['digest']:
        raise Problem(422, 'original_integrity_failure')
    sequence = db.execute('SELECT COALESCE(MAX(sequence), 0) + 1 FROM audible WHERE show_id = ?',
                          (show_id,)).fetchone()[0]
    db.execute('INSERT INTO audible VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
               (show_id, sequence, request_id, release['release_id'], release['take_id'], segment['segment_id'],
                encode(segment['sentence_ids']), segment['original_id'], segment['digest'], payload, grant_id))
    return find_audible_segment(db, show_id, request_id)


def find_audible_segment(db, show_id, request_id):
    return _effect(db.execute('SELECT * FROM audible WHERE show_id = ? AND request_id = ?',
                              (show_id, request_id)).fetchone())


def list_audible_segments(db, show_id):
    return [_effect(row) for row in db.execute('SELECT * FROM audible WHERE show_id = ? ORDER BY sequence', (show_id,))]
