from dataclasses import dataclass

from edition.releases import get_release, publish_release
from edition.takes import get_current_proof
from media.custody import custody_key, release_obligation
from media.retirement import retire_if_unheld
from service_support import Problem, number, obj, write


@dataclass(frozen=True)
class ReplacementResult:
    release: dict
    old_originals: list

    def as_dict(self):
        return {'release': self.release, 'old_originals': self.old_originals}


def replace_proof(db, body):
    previous_id = number(body.get('previous_release_id'), 'previous_release_id')
    new_proof = obj(body.get('replacement'), 'replacement')
    with write(db):
        previous = get_release(db, previous_id)
        if get_current_proof(db, previous.take_id) != previous_id:
            raise Problem(409, 'stale_proof')
        release = publish_release(db, new_proof, previous_id)
        release_obligation(db, custody_key('proof', previous_id), None)
        retirement = [retire_if_unheld(db, part.original_id).as_dict() for part in previous.segments]
        return ReplacementResult(release.as_dict(), retirement).as_dict()
