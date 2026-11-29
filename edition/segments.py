import json
from dataclasses import asdict, dataclass

from service_support import encode


@dataclass(frozen=True)
class Segment:
    segment_id: str
    ordinal: int
    sentence_ids: list
    original_id: int
    digest: str

    def as_dict(self):
        return asdict(self)


def store_segments(db, release_id, segments):
    db.executemany(
        'INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?)',
        [(release_id, part.ordinal, part.segment_id, encode(part.sentence_ids), part.original_id, part.digest)
         for part in segments],
    )


def load_segments(db, release_id):
    rows = db.execute('SELECT * FROM segments WHERE release_id = ? ORDER BY ordinal', (release_id,))
    return [Segment(row['segment_id'], row['ordinal'], json.loads(row['sentence_ids']),
                    row['original_id'], row['digest']) for row in rows]


def find_segment_starting_at(segments, sentence_id):
    return next((part for part in segments if part.sentence_ids[0] == sentence_id), None)
