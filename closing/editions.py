from dataclasses import asdict, dataclass

from air.effects import list_audible_segments
from air.receipts import bind_request, find_pending_playbacks, store_receipt
from air.sessions import get_session, seal_session
from closing.coverage import evaluate_coverage
from closing.lookup import find_show_record
from closing.provenance import build_record_rows
from service_support import Problem, encode, write


@dataclass(frozen=True)
class ShowRecord:
    show_id: str
    close_id: str
    frozen_id: int
    rows: list

    def as_dict(self):
        return {'status': 'fixed', **asdict(self)}


def close_show(db, show_id, request_id):
    with write(db):
        session = get_session(db, show_id)
        bind_request(db, show_id, request_id, 'close', {})
        existing = find_show_record(db, show_id, request_id)
        if existing is not None:
            return existing
        if session.sealed:
            raise Problem(409, 'show_already_closed')
        effects = list_audible_segments(db, show_id)
        coverage = evaluate_coverage(session.sentence_ids, effects, find_pending_playbacks(db, show_id))
        if not coverage.complete:
            value = {'status': 'incomplete', 'close_id': request_id, 'missing': coverage.missing,
                     'pending_requests': coverage.pending_requests, 'ordered_prefix': coverage.ordered_prefix}
            db.execute(
                '''INSERT INTO close_status VALUES (?, ?, ?)
                   ON CONFLICT(show_id, request_id) DO UPDATE SET result = excluded.result''',
                (show_id, request_id, encode(value)),
            )
            return store_receipt(db, show_id, request_id, value)
        rows = build_record_rows(effects)
        value = ShowRecord(show_id, request_id, session.frozen_id, rows).as_dict()
        db.execute('INSERT INTO show_records VALUES (?, ?, ?)', (show_id, request_id, encode(value)))
        db.execute('DELETE FROM close_status WHERE show_id = ? AND request_id = ?', (show_id, request_id))
        seal_session(db, show_id)
        return store_receipt(db, show_id, request_id, value)
