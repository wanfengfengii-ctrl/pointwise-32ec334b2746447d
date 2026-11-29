from dataclasses import dataclass

from edition.proofing import check_take_coverage
from edition.segments import Segment, find_segment_starting_at, load_segments, store_segments
from edition.takes import get_current_proof, save_take, set_current_proof
from media.custody import custody_key, get_grant, put_grant, retain_original
from media.ingest import accept_original
from script.revisions import get_frozen_revision
from service_support import Problem, array, number, obj, text


@dataclass(frozen=True)
class Release:
    release_id: int
    take_id: str
    frozen_id: int
    sentence_ids: list
    segments: list
    previous_release_id: int | None

    def as_dict(self):
        return {
            'release_id': self.release_id, 'take_id': self.take_id, 'frozen_id': self.frozen_id,
            'sentence_ids': self.sentence_ids, 'segments': [part.as_dict() for part in self.segments],
            'previous_release_id': self.previous_release_id,
        }


def get_release(db, release_id):
    row = db.execute('SELECT * FROM releases WHERE release_id = ?', (release_id,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_release')
    revision = get_frozen_revision(db, row['frozen_id'])
    return Release(release_id, row['take_id'], revision.frozen_id, revision.sentence_ids,
                   load_segments(db, release_id), row['previous_release_id'])


def _submitted_parts(body):
    parts = []
    seen = set()
    for value in array(body.get('segments'), 'segments'):
        item = obj(value, 'segment')
        segment_id = text(item.get('segment_id'), 'segment_id')
        if segment_id in seen:
            raise Problem(422, 'duplicate_segment_id', segment_id=segment_id)
        seen.add(segment_id)
        ids = array(item.get('sentence_ids'), 'sentence_ids')
        parts.append({'segment_id': segment_id,
                      'sentence_ids': [text(value, 'sentence_id') for value in ids],
                      'payload_b64': item.get('payload_b64')})
    return parts


def publish_release(db, body, previous_release_id=None):
    take_id = text(body.get('take_id'), 'take_id')
    frozen_id = number(body.get('frozen_id'), 'frozen_id')
    revision = get_frozen_revision(db, frozen_id)
    submitted = _submitted_parts(body)
    if previous_release_id is None:
        if db.execute('SELECT 1 FROM takes WHERE take_id = ?', (take_id,)).fetchone():
            raise Problem(409, 'take_already_released')
        save_take(db, take_id, frozen_id)
    else:
        previous = get_release(db, previous_release_id)
        if (previous.take_id, previous.frozen_id) != (take_id, frozen_id):
            raise Problem(409, 'replacement_scope_mismatch')
    segments = []
    for ordinal, item in enumerate(submitted):
        original_id, digest = accept_original(db, item['payload_b64'])
        segments.append(Segment(item['segment_id'], ordinal, item['sentence_ids'], original_id, digest))
    proof = check_take_coverage(revision.sentence_ids, submitted)
    if not proof.valid:
        raise Problem(422, 'invalid_take_coverage', proof=proof.as_dict())
    cursor = db.execute(
        'INSERT INTO releases(take_id, frozen_id, previous_release_id) VALUES (?, ?, ?)',
        (take_id, frozen_id, previous_release_id),
    )
    release_id = cursor.lastrowid
    store_segments(db, release_id, segments)
    grant_id = custody_key('proof', release_id)
    put_grant(db, grant_id, {'kind': 'proof', 'release_id': release_id})
    for part in segments:
        retain_original(db, grant_id, part.original_id)
    set_current_proof(db, take_id, release_id)
    return Release(release_id, take_id, frozen_id, revision.sentence_ids, segments, previous_release_id)


def claim_opening_release(db, show_id, frozen_id, take_id):
    grant_id = custody_key('cue', show_id)
    prior = get_grant(db, grant_id)
    if prior is not None:
        basis = prior['basis']
        if prior['released'] or (basis.get('frozen_id'), basis.get('take_id')) != (frozen_id, take_id):
            raise Problem(409, 'opening_grant_conflict')
        return {'grant_id': grant_id, 'release': get_release(db, basis['release_id']).as_dict()}
    release = get_release(db, get_current_proof(db, take_id))
    if release.frozen_id != frozen_id:
        raise Problem(409, 'take_for_different_script')
    put_grant(db, grant_id, {'kind': 'cue', 'show_id': show_id, 'frozen_id': frozen_id,
                             'take_id': take_id, 'release_id': release.release_id})
    for part in release.segments:
        retain_original(db, grant_id, part.original_id)
    return {'grant_id': grant_id, 'release': release.as_dict()}


def get_handoff_candidate(db, take_id, frozen_id, sentence_id):
    release = get_release(db, get_current_proof(db, take_id))
    if release.frozen_id != frozen_id:
        raise Problem(409, 'take_for_different_script')
    part = find_segment_starting_at(release.segments, sentence_id)
    if part is None:
        return None
    return {'take_id': take_id, 'frozen_id': frozen_id, 'release_id': release.release_id,
            'segment': part.as_dict()}


def reserve_handoff_original(db, show_id, grant_id, candidate):
    basis = {'kind': 'handoff', 'show_id': show_id, 'candidate': candidate}
    prior = get_grant(db, grant_id)
    if prior is not None:
        put_grant(db, grant_id, basis)
        return {'grant_id': grant_id, 'candidate': candidate}
    part = obj(candidate.get('segment'), 'segment')
    ids = array(part.get('sentence_ids'), 'sentence_ids')
    if not ids:
        raise Problem(422, 'empty_segment')
    current = get_handoff_candidate(db, text(candidate.get('take_id'), 'take_id'),
                                    number(candidate.get('frozen_id'), 'frozen_id'), text(ids[0], 'sentence_id'))
    if current != candidate:
        raise Problem(409, 'stale_candidate')
    release = get_release(db, candidate['release_id'])
    put_grant(db, grant_id, basis)
    for item in release.segments[part['ordinal']:]:
        retain_original(db, grant_id, item.original_id)
    return {'grant_id': grant_id, 'candidate': candidate}
