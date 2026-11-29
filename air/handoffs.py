import json
from dataclasses import dataclass

from air.receipts import bind_request, find_pending_playbacks, get_result, store_receipt
from air.sessions import get_session, set_active_release
from media.custody import custody_key
from service_support import Problem, encode, write


@dataclass(frozen=True)
class Handoff:
    request_id: str
    position: int
    grant_id: str
    candidate: dict

    def as_result(self):
        return {'status': 'confirmed', 'request_id': self.request_id, 'position': self.position,
                'receipt': self.candidate, 'grant_id': self.grant_id}


def _job(db, show_id):
    return db.execute('SELECT * FROM handoff_jobs WHERE show_id = ?', (show_id,)).fetchone()


def get_confirmed_handoff(db, show_id):
    job = _job(db, show_id)
    if job is None:
        return None
    result = get_result(db, show_id, job['request_id'])
    return result if result['status'] == 'confirmed' else None


def request_handoff(db, editing, show_id, request_id, take_id):
    with write(db):
        session = get_session(db, show_id)
        result = bind_request(db, show_id, request_id, 'handoff', {'take_id': take_id})
        if result['status'] == 'confirmed':
            return result
        if session.sealed:
            raise Problem(409, 'show_sealed')
        job = _job(db, show_id)
        if job is None:
            if take_id == session.opening_take_id:
                raise Problem(409, 'handoff_to_same_take')
            editing.get_handoff_candidate(take_id, session.frozen_id, session.sentence_ids[0])
            db.execute('INSERT INTO handoff_jobs VALUES (?, ?, ?)', (show_id, request_id, take_id))
        elif job['request_id'] != request_id:
            raise Problem(409, 'handoff_already_requested')
    return resume_handoff(db, editing, show_id, request_id)


def _attempt(db, show_id):
    return db.execute('SELECT * FROM handoff_attempts WHERE show_id = ?', (show_id,)).fetchone()


def _cancel_attempt(db, editing, show_id, attempt):
    attempt_id = attempt['attempt_id']
    editing.release_obligation(show_id, custody_key('handoff', show_id, attempt_id), attempt_id)
    db.execute('DELETE FROM handoff_attempts WHERE attempt_id = ?', (attempt_id,))


def _pending(db, show_id, request_id, reason):
    return store_receipt(db, show_id, request_id,
                         {'status': 'pending', 'request_id': request_id, 'reason': reason, 'receipt': None})


def _prepare(db, editing, show_id, request_id):
    with write(db):
        result = get_result(db, show_id, request_id)
        if result['status'] == 'confirmed':
            return None, result
        session = get_session(db, show_id)
        existing = _attempt(db, show_id)
        unsettled = bool(find_pending_playbacks(db, show_id))
        if existing is not None:
            if existing['position'] == session.position and not unsettled and not session.sealed:
                return existing, None
            _cancel_attempt(db, editing, show_id, existing)
        if unsettled:
            return None, _pending(db, show_id, request_id, 'playback_unresolved')
        if session.sealed or session.next_sentence is None:
            return None, _pending(db, show_id, request_id, 'no_next_sentence')
        candidate = editing.get_handoff_candidate(_job(db, show_id)['take_id'], session.frozen_id,
                                                  session.next_sentence)
        if candidate is None:
            return None, _pending(db, show_id, request_id, 'no_whole_segment_at_boundary')
        db.execute('INSERT INTO handoff_attempts(show_id, position, candidate) VALUES (?, ?, ?)',
                   (show_id, session.position, encode(candidate)))
        return _attempt(db, show_id), None


def resume_handoff(db, editing, show_id, request_id):
    try:
        # A proof may change while a proposal travels to editing. Keep the original job for a later retry.
        for _ in range(3):
            attempt, result = _prepare(db, editing, show_id, request_id)
            if attempt is None:
                return result
            attempt_id = attempt['attempt_id']
            grant_id = custody_key('handoff', show_id, attempt_id)
            candidate = json.loads(attempt['candidate'])
            try:
                reserved = editing.reserve_original(show_id, grant_id, attempt_id, candidate)
            except Problem as exc:
                if exc.code not in ('stale_candidate', 'grant_released'):
                    raise
                with write(db):
                    current = get_result(db, show_id, request_id)
                    if current['status'] == 'confirmed':
                        return current
                    latest = _attempt(db, show_id)
                    if latest is not None and latest['attempt_id'] == attempt_id:
                        _cancel_attempt(db, editing, show_id, latest)
                continue
            if reserved != {'grant_id': grant_id, 'candidate': candidate}:
                raise Problem(503, 'reservation_unverified')
            with write(db):
                prior = get_result(db, show_id, request_id)
                if prior['status'] == 'confirmed':
                    return prior
                session = get_session(db, show_id)
                latest = _attempt(db, show_id)
                if latest is None or latest['attempt_id'] != attempt_id:
                    continue
                if (session.sealed or session.position != attempt['position'] or
                        find_pending_playbacks(db, show_id)):
                    _cancel_attempt(db, editing, show_id, latest)
                    continue
                segment = candidate['segment']
                position = session.position
                expected = session.sentence_ids[position:position + len(segment['sentence_ids'])]
                if not expected or expected != segment['sentence_ids']:
                    raise Problem(422, 'handoff_proof_mismatch')
                handoff = Handoff(request_id, position, grant_id, candidate)
                set_active_release(db, session, candidate['release_id'], grant_id)
                store_receipt(db, show_id, request_id, handoff.as_result())
                db.execute('INSERT INTO cue_releases VALUES (?, ?)', (show_id, session.grant_id))
                db.execute('DELETE FROM handoff_attempts WHERE attempt_id = ?', (attempt_id,))
                return handoff.as_result()
    except Problem as exc:
        if exc.status != 503:
            raise
    with write(db):
        prior = get_result(db, show_id, request_id)
        if prior['status'] == 'confirmed':
            return prior
        return _pending(db, show_id, request_id, 'reservation_unverified')


def reconsider_after_playback(db, editing, show_id):
    job = _job(db, show_id)
    if job is not None and get_confirmed_handoff(db, show_id) is None:
        resume_handoff(db, editing, show_id, job['request_id'])


def drain_cue_release(db, editing, show_id):
    row = db.execute('SELECT grant_id FROM cue_releases WHERE show_id = ?', (show_id,)).fetchone()
    if row is None:
        return
    try:
        editing.release_obligation(show_id, row['grant_id'])
    except Problem as exc:
        if exc.status == 503:
            return
        raise
    with write(db):
        db.execute('DELETE FROM cue_releases WHERE show_id = ? AND grant_id = ?', (show_id, row['grant_id']))
