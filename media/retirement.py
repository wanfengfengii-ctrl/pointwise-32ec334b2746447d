from dataclasses import asdict, dataclass

from media.custody import has_active_custody
from service_support import Problem


@dataclass(frozen=True)
class RetirementResult:
    original_id: int
    status: str

    def as_dict(self):
        return asdict(self)


def retire_if_unheld(db, original_id):
    row = db.execute('SELECT payload IS NULL AS retired FROM originals WHERE original_id = ?',
                     (original_id,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_original')
    if row['retired']:
        return RetirementResult(original_id, 'retired')
    if has_active_custody(db, original_id):
        return RetirementResult(original_id, 'retained')
    db.execute('UPDATE originals SET payload = NULL WHERE original_id = ?', (original_id,))
    return RetirementResult(original_id, 'retired')
