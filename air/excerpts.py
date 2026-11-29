import json

from air.receipts import bind_request, get_result, store_receipt
from closing.lookup import find_show_record
from media.payloads import decode_payload, payload_digest
from service_support import Problem, text, write


def _book(db, show_id, close_id):
    record = find_show_record(db, show_id, close_id)
    if record is None:
        raise Problem(404, 'unknown_show_record')
    return record


def _book_sentence_ids(book):
    return [sentence_id for row in book['rows'] for sentence_id in row['sentence_ids']]


def _range_indices(positions, first_sentence_id, last_sentence_id):
    first = positions.get(first_sentence_id)
    last = positions.get(last_sentence_id)
    if first is None or last is None:
        raise Problem(400, 'unknown_sentence_id')
    if first > last:
        raise Problem(400, 'sentence_range_reversed')
    return first, last


def _within_range(positions, row, first, last):
    indices = [positions[sentence_id] for sentence_id in row['sentence_ids']]
    return min(indices) >= first and max(indices) <= last


def _local_payloads(db, show_id):
    return {row['original_id']: row['payload_b64']
            for row in db.execute('SELECT original_id, payload_b64 FROM audible WHERE show_id = ?', (show_id,))}


def request_excerpt(db, editing, body):
    show_id = text(body.get('show_id'), 'show_id')
    close_id = text(body.get('close_id'), 'close_id')
    request_id = text(body.get('request_id'), 'request_id')
    first_sentence_id = text(body.get('first_sentence_id'), 'first_sentence_id')
    last_sentence_id = text(body.get('last_sentence_id'), 'last_sentence_id')
    # The book must exist and be fixed before the request number is accepted.
    book = _book(db, show_id, close_id)
    positions = {sentence_id: index for index, sentence_id in enumerate(_book_sentence_ids(book))}
    first, last = _range_indices(positions, first_sentence_id, last_sentence_id)
    args = {'close_id': close_id, 'first_sentence_id': first_sentence_id,
            'last_sentence_id': last_sentence_id}
    # Validated requests claim the shared number; a reused or changed number conflicts (409).
    with write(db):
        prior = bind_request(db, show_id, request_id, 'excerpt', args)
        if prior['status'] == 'fixed':
            return prior
    candidates = [row for row in book['rows'] if _within_range(positions, row, first, last)]
    # One HTTP exchange reads every flag at the same committed point, so the whole
    # order is judged against a single effective-time snapshot.
    snapshot = editing.share_check([row['original_id'] for row in candidates])
    allowed = {item['original_id']: item['allowed'] for item in snapshot['items']}
    with write(db):
        prior = get_result(db, show_id, request_id)
        if prior['status'] == 'fixed':
            return prior
        local = _local_payloads(db, show_id)
        rows = []
        for row in candidates:
            original_id = row['original_id']
            if not allowed.get(original_id):
                continue
            payload_b64 = local.get(original_id)
            if payload_b64 is None or payload_digest(decode_payload(payload_b64)) != row['digest']:
                raise Problem(422, 'local_original_unavailable', original_id=original_id)
            rows.append({**row, 'payload_b64': payload_b64})
        value = {
            'status': 'fixed', 'show_id': show_id, 'close_id': close_id, 'request_id': request_id,
            'frozen_id': book['frozen_id'], 'first_sentence_id': first_sentence_id,
            'last_sentence_id': last_sentence_id, 'rows': rows,
        }
        return store_receipt(db, show_id, request_id, value)


def find_excerpt(db, show_id, request_id):
    row = db.execute("SELECT result FROM requests WHERE show_id = ? AND request_id = ? AND kind = 'excerpt'",
                     (show_id, request_id)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_excerpt_request')
    result = json.loads(row['result'])
    if result.get('status') == 'pending':
        raise Problem(503, 'excerpt_pending', request_id=request_id)
    return result
