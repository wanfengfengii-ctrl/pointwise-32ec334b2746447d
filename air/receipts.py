import json

from service_support import Problem, encode


def bind_request(db, show_id, request_id, kind, args):
    row = db.execute('SELECT kind, args, result FROM requests WHERE show_id = ? AND request_id = ?',
                     (show_id, request_id)).fetchone()
    serialized = encode(args)
    if row is not None:
        if (row['kind'], row['args']) != (kind, serialized):
            raise Problem(409, 'request_parameters_changed')
        return json.loads(row['result'])
    value = {'status': 'pending', 'request_id': request_id, 'receipt': None}
    db.execute('INSERT INTO requests VALUES (?, ?, ?, ?, ?)', (show_id, request_id, kind, serialized, encode(value)))
    return value


def store_receipt(db, show_id, request_id, value):
    updated = db.execute('UPDATE requests SET result = ? WHERE show_id = ? AND request_id = ?',
                         (encode(value), show_id, request_id))
    if updated.rowcount != 1:
        raise Problem(404, 'unknown_request')
    return value


def get_result(db, show_id, request_id):
    row = db.execute('SELECT result FROM requests WHERE show_id = ? AND request_id = ?',
                     (show_id, request_id)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_request')
    return json.loads(row['result'])


def find_pending_playbacks(db, show_id):
    rows = db.execute("SELECT request_id, result FROM requests WHERE show_id = ? AND kind = 'play' ORDER BY request_id",
                      (show_id,))
    return [row['request_id'] for row in rows if json.loads(row['result'])['status'] == 'pending']
