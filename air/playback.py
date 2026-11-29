from air.effects import find_audible_segment, record_audible_segment
from air.handoffs import get_confirmed_handoff, reconsider_after_playback
from air.receipts import bind_request, find_pending_playbacks, get_result, store_receipt
from air.sessions import advance_position, get_session
from service_support import Problem, write


def _eligible(db, editing, session, release_id, segment_id):
    if session.sealed:
        raise Problem(409, 'show_sealed')
    if release_id != session.active_release_id:
        raise Problem(409, 'inactive_release')
    release = editing.get_release(release_id)
    part = next((item for item in release['segments'] if item['segment_id'] == segment_id), None)
    if part is None:
        raise Problem(404, 'unknown_segment')
    ids = part['sentence_ids']
    if not ids or ids != session.sentence_ids[session.position:session.position + len(ids)]:
        raise Problem(409, 'segment_out_of_sequence')
    confirmation = get_confirmed_handoff(db, session.show_id)
    if confirmation is not None and confirmation['position'] == session.position:
        if confirmation['receipt']['segment'] != part:
            raise Problem(409, 'handoff_original_required')
    return release, part


def advance_playback(db, editing, show_id, request_id, release_id, segment_id, defer=False):
    args = {'release_id': release_id, 'segment_id': segment_id}
    with write(db):
        session = get_session(db, show_id)
        prior = bind_request(db, show_id, request_id, 'play', args)
        if prior['status'] == 'played':
            return prior
        if any(item != request_id for item in find_pending_playbacks(db, show_id)):
            raise Problem(409, 'playback_unresolved')
        if find_audible_segment(db, show_id, request_id) is None:
            _eligible(db, editing, session, release_id, segment_id)
        if defer:
            return prior
    result = settle_playback(db, editing, show_id, request_id, release_id, segment_id)
    if result['status'] == 'played':
        reconsider_after_playback(db, editing, show_id)
    return result


def settle_playback(db, editing, show_id, request_id, release_id, segment_id):
    try:
        with write(db):
            prior = get_result(db, show_id, request_id)
            if prior['status'] == 'played':
                return prior
            effect = find_audible_segment(db, show_id, request_id)
            if effect is None:
                session = get_session(db, show_id)
                release, part = _eligible(db, editing, session, release_id, segment_id)
                original = editing.read_original(part['original_id'])
                record_audible_segment(db, show_id, request_id, release, part, original, session.grant_id)
        with write(db):
            prior = get_result(db, show_id, request_id)
            if prior['status'] == 'played':
                return prior
            effect = find_audible_segment(db, show_id, request_id)
            session = get_session(db, show_id)
            editing.record_played_use(show_id, request_id, effect.grant_id, effect.original_id)
            advance_position(db, session, effect.sentence_ids)
            return store_receipt(db, show_id, request_id, {
                'status': 'played', 'request_id': request_id, 'receipt': effect.receipt(),
                'next_sentence': get_session(db, show_id).next_sentence,
            })
    except Problem as exc:
        if exc.status == 503:
            return get_result(db, show_id, request_id)
        raise
