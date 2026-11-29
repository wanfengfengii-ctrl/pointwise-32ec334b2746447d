import json

from media.payloads import read_original
from service_support import Problem, encode


def custody_key(kind, *identity):
    return encode([kind, *identity])


def get_grant(db, grant_id):
    row = db.execute('SELECT basis, released FROM grants WHERE grant_id = ?', (grant_id,)).fetchone()
    if row is None:
        return None
    return {'basis': json.loads(row['basis']), 'released': bool(row['released'])}


def put_grant(db, grant_id, basis):
    existing = get_grant(db, grant_id)
    if existing is None:
        db.execute('INSERT INTO grants VALUES (?, ?, 0)', (grant_id, encode(basis)))
    elif existing['released']:
        raise Problem(409, 'grant_released')
    elif existing['basis'] != basis:
        raise Problem(409, 'grant_mismatch')


def retain_original(db, grant_id, original_id):
    grant = get_grant(db, grant_id)
    if grant is None or grant['released']:
        raise Problem(409, 'inactive_grant')
    read_original(db, original_id)
    db.execute('INSERT OR IGNORE INTO holds VALUES (?, ?)', (grant_id, original_id))


def has_active_custody(db, original_id):
    return db.execute('SELECT 1 FROM holds WHERE original_id = ? LIMIT 1', (original_id,)).fetchone() is not None


def record_played_use(db, show_id, request_id, grant_id, original_id):
    played_id = custody_key('played', show_id, request_id)
    basis = {'kind': 'played', 'show_id': show_id, 'source': grant_id, 'original_id': original_id}
    prior = get_grant(db, played_id)
    if prior is not None:
        put_grant(db, played_id, basis)
        return {'original_id': original_id, 'status': 'played_use'}
    source = get_grant(db, grant_id)
    owner = None if source is None else source['basis'].get('show_id')
    held = db.execute('SELECT 1 FROM holds WHERE grant_id = ? AND original_id = ?',
                      (grant_id, original_id)).fetchone()
    if owner != show_id or source['released'] or held is None:
        raise Problem(409, 'missing_playback_custody')
    put_grant(db, played_id, basis)
    retain_original(db, played_id, original_id)
    db.execute('DELETE FROM holds WHERE grant_id = ? AND original_id = ?', (grant_id, original_id))
    return {'original_id': original_id, 'status': 'played_use'}


def release_obligation(db, grant_id, show_id):
    existing = get_grant(db, grant_id)
    if existing is None:
        db.execute('INSERT INTO grants VALUES (?, ?, 1)',
                   (grant_id, encode({'kind': 'released', 'show_id': show_id})))
        return []
    basis = existing['basis']
    if basis.get('show_id') != show_id or basis['kind'] == 'played':
        raise Problem(409, 'grant_owner_mismatch')
    original_ids = [row['original_id'] for row in db.execute(
        'SELECT original_id FROM holds WHERE grant_id = ? ORDER BY original_id', (grant_id,)
    )]
    db.execute('DELETE FROM holds WHERE grant_id = ?', (grant_id,))
    db.execute('UPDATE grants SET released = 1 WHERE grant_id = ?', (grant_id,))
    return original_ids
