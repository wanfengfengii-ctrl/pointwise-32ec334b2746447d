import json

from service_support import Problem


def find_show_record(db, show_id, request_id):
    row = db.execute('SELECT result FROM show_records WHERE show_id = ? AND request_id = ?',
                     (show_id, request_id)).fetchone()
    return None if row is None else json.loads(row['result'])


def find_close_status(db, show_id, request_id):
    record = find_show_record(db, show_id, request_id)
    if record is not None:
        return record
    row = db.execute('SELECT result FROM close_status WHERE show_id = ? AND request_id = ?',
                     (show_id, request_id)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_close_request')
    return json.loads(row['result'])
