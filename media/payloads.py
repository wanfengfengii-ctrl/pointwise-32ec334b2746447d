from base64 import b64decode, b64encode
from binascii import Error
from hashlib import sha256

from service_support import Problem


def decode_payload(value):
    if not isinstance(value, str):
        raise Problem(422, 'invalid_payload')
    try:
        data = b64decode(value, validate=True)
    except (Error, ValueError) as exc:
        raise Problem(422, 'invalid_payload') from exc
    if not data:
        raise Problem(422, 'empty_payload')
    return data


def payload_digest(data):
    return sha256(data).hexdigest()


def read_original(db, original_id):
    row = db.execute('SELECT payload, digest FROM originals WHERE original_id = ?', (original_id,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_original')
    data = row['payload']
    if data is None:
        raise Problem(410, 'retired_original', original_id=original_id)
    if not data or payload_digest(data) != row['digest']:
        raise Problem(422, 'original_integrity_failure', original_id=original_id)
    return {'original_id': original_id, 'digest': row['digest'], 'payload_b64': b64encode(data).decode('ascii')}
