from dataclasses import dataclass

from service_support import Problem


@dataclass(frozen=True)
class Take:
    take_id: str
    frozen_id: int
    current_release_id: int | None


def get_take(db, take_id):
    row = db.execute('SELECT * FROM takes WHERE take_id = ?', (take_id,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_take')
    return Take(**dict(row))


def save_take(db, take_id, frozen_id):
    db.execute('INSERT INTO takes VALUES (?, ?, NULL)', (take_id, frozen_id))


def get_current_proof(db, take_id):
    take = get_take(db, take_id)
    if take.current_release_id is None:
        raise Problem(404, 'unreleased_take')
    return take.current_release_id


def set_current_proof(db, take_id, release_id):
    db.execute('UPDATE takes SET current_release_id = ? WHERE take_id = ?', (release_id, take_id))
