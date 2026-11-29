import json

from service_support import encode


def load_draft(db, script_id):
    row = db.execute(
        'SELECT base_revision, sentences FROM drafts WHERE script_id = ?', (script_id,)
    ).fetchone()
    if row is None:
        return None
    return {'base_revision': row['base_revision'], 'sentences': json.loads(row['sentences'])}


def save_draft(db, script_id, base_revision, sentences):
    db.execute(
        '''INSERT INTO drafts VALUES (?, ?, ?)
           ON CONFLICT(script_id) DO UPDATE SET
           base_revision = excluded.base_revision, sentences = excluded.sentences''',
        (script_id, base_revision, encode(sentences)),
    )
