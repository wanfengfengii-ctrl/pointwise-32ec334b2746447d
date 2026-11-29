import json
from dataclasses import asdict, dataclass

from service_support import Problem, encode


@dataclass(frozen=True)
class ScriptRevision:
    frozen_id: int
    script_id: str
    revision: int
    sentences: list

    @property
    def sentence_ids(self):
        return [sentence['id'] for sentence in self.sentences]

    def as_dict(self):
        return {**asdict(self), 'sentence_ids': self.sentence_ids}


def _from_row(row):
    return ScriptRevision(row['frozen_id'], row['script_id'], row['revision'], json.loads(row['sentences']))


def get_frozen_revision(db, frozen_id):
    row = db.execute('SELECT * FROM revisions WHERE frozen_id = ?', (frozen_id,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_frozen_script')
    return _from_row(row)


def get_current_revision(db, script_id):
    row = db.execute(
        'SELECT * FROM revisions WHERE script_id = ? ORDER BY revision DESC LIMIT 1', (script_id,)
    ).fetchone()
    return None if row is None else _from_row(row)


def store_frozen_revision(db, script_id, revision, sentences):
    inserted = db.execute(
        'INSERT INTO revisions(script_id, revision, sentences) VALUES (?, ?, ?)',
        (script_id, revision, encode(sentences)),
    )
    return ScriptRevision(inserted.lastrowid, script_id, revision, sentences)
