from service_support import Problem, array, number, write


def _original_exists(db, original_id):
    return db.execute('SELECT 1 FROM originals WHERE original_id = ?', (original_id,)).fetchone() is not None


def set_share(db, body):
    original_id = number(body.get('original_id'), 'original_id')
    allowed = body.get('allowed')
    if not isinstance(allowed, bool):
        raise Problem(400, 'invalid_boolean', field='allowed')
    with write(db):
        if not _original_exists(db, original_id):
            raise Problem(404, 'unknown_original')
        db.execute(
            '''INSERT INTO shares(original_id, allowed) VALUES (?, ?)
               ON CONFLICT(original_id) DO UPDATE SET allowed = excluded.allowed''',
            (original_id, 1 if allowed else 0),
        )
    return {'original_id': original_id, 'allowed': allowed}


def share_snapshot(db, body):
    """Return the sharing flags for a batch of originals at one committed point."""
    original_ids = [number(value, 'original_id') for value in array(body.get('original_ids'), 'original_ids')]
    if not original_ids:
        return {'items': []}
    placeholders = ','.join('?' for _ in original_ids)
    rows = db.execute(
        f'SELECT original_id, allowed FROM shares WHERE original_id IN ({placeholders})',
        original_ids,
    ).fetchall()
    flags = {row['original_id']: bool(row['allowed']) for row in rows}
    known = {row['original_id'] for row in db.execute(
        f'SELECT original_id FROM originals WHERE original_id IN ({placeholders})', original_ids)}
    missing = [original_id for original_id in original_ids if original_id not in known]
    if missing:
        raise Problem(404, 'unknown_original', original_id=missing[0])
    return {'items': [{'original_id': original_id, 'allowed': flags.get(original_id, False)}
                      for original_id in original_ids]}
