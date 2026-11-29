from media.payloads import decode_payload, payload_digest


def accept_original(db, payload_b64):
    payload = decode_payload(payload_b64)
    digest = payload_digest(payload)
    inserted = db.execute('INSERT INTO originals(payload, digest) VALUES (?, ?)', (payload, digest))
    return inserted.lastrowid, digest
