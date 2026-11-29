import json
from dataclasses import dataclass

from service_support import Problem, encode, write


@dataclass(frozen=True)
class AirSession:
    show_id: str
    frozen_id: int
    opening_take_id: str
    active_release_id: int
    grant_id: str
    sentence_ids: list
    position: int
    sealed: bool

    @property
    def next_sentence(self):
        return self.sentence_ids[self.position] if self.position < len(self.sentence_ids) else None

    def as_dict(self):
        return {'show_id': self.show_id, 'frozen_id': self.frozen_id, 'opening_take_id': self.opening_take_id,
                'active_release_id': self.active_release_id, 'next_sentence': self.next_sentence,
                'position': self.position, 'sealed': self.sealed}


def get_session(db, show_id):
    row = db.execute('SELECT * FROM sessions WHERE show_id = ?', (show_id,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_show')
    values = dict(row)
    values['sentence_ids'] = json.loads(values['sentence_ids'])
    values['sealed'] = bool(values['sealed'])
    return AirSession(**values)


def open_session(db, editing, show_id, frozen_id, take_id):
    with write(db):
        if db.execute('SELECT 1 FROM sessions WHERE show_id = ?', (show_id,)).fetchone() is not None:
            current = get_session(db, show_id)
            if (current.frozen_id, current.opening_take_id) != (frozen_id, take_id):
                raise Problem(409, 'opening_parameters_changed')
            return current.as_dict()
        claim = editing.claim_opening_release(show_id, frozen_id, take_id)
        release = claim['release']
        db.execute('INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, 0, 0)',
                   (show_id, frozen_id, take_id, release['release_id'], claim['grant_id'],
                    encode(release['sentence_ids'])))
        return get_session(db, show_id).as_dict()


def set_active_release(db, session, release_id, grant_id):
    updated = db.execute(
        '''UPDATE sessions SET active_release_id = ?, grant_id = ?
           WHERE show_id = ? AND position = ? AND active_release_id = ? AND sealed = 0''',
        (release_id, grant_id, session.show_id, session.position, session.active_release_id),
    )
    if updated.rowcount != 1:
        raise Problem(409, 'playback_position_changed')


def advance_position(db, session, sentence_ids):
    end = session.position + len(sentence_ids)
    if not sentence_ids or session.sentence_ids[session.position:end] != sentence_ids:
        raise Problem(409, 'segment_out_of_sequence')
    updated = db.execute('UPDATE sessions SET position = ? WHERE show_id = ? AND position = ? AND sealed = 0',
                         (end, session.show_id, session.position))
    if updated.rowcount != 1:
        raise Problem(409, 'playback_position_changed')


def seal_session(db, show_id):
    db.execute('UPDATE sessions SET sealed = 1 WHERE show_id = ?', (show_id,))
