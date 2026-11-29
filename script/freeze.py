from script.drafts import load_draft, save_draft
from script.revisions import get_current_revision, store_frozen_revision
from script.sentence_ids import validate_sentence_ids
from service_support import Problem, number, text, write


def freeze_script(db, body):
    script_id = text(body.get('script_id'), 'script_id')
    base_revision = number(body.get('base_revision'), 'base_revision', minimum=0)
    sentences = validate_sentence_ids(body.get('sentences'))
    with write(db):
        draft = load_draft(db, script_id)
        current = get_current_revision(db, script_id)
        revision = 0 if current is None else current.revision
        if base_revision != revision:
            raise Problem(409, 'stale_revision', current_revision=revision)
        if draft is not None and draft['base_revision'] != revision:
            raise Problem(409, 'draft_revision_mismatch')
        frozen = store_frozen_revision(db, script_id, revision + 1, sentences)
        save_draft(db, script_id, frozen.revision, sentences)
        return frozen.as_dict()
