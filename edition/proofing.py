from collections import Counter
from dataclasses import asdict, dataclass

from script.sentence_ids import index_sentence_ids


@dataclass(frozen=True)
class ProofResult:
    valid: bool
    missing: list
    repeated: list
    unknown: list
    discontinuous_segments: list
    order_matches: bool

    def as_dict(self):
        return asdict(self)


def check_take_coverage(sentence_ids, segments):
    positions = index_sentence_ids(sentence_ids)
    submitted = []
    discontinuous = []
    for part in segments:
        ids = part['sentence_ids']
        indices = [positions.get(sentence_id, -1) for sentence_id in ids]
        if not indices or indices[0] < 0 or indices != list(range(indices[0], indices[0] + len(ids))):
            discontinuous.append(part['segment_id'])
        submitted.extend(ids)
    counts = Counter(submitted)
    matches = submitted == sentence_ids
    return ProofResult(
        matches and not discontinuous,
        [sentence_id for sentence_id in sentence_ids if not counts[sentence_id]],
        [sentence_id for sentence_id in counts if counts[sentence_id] > 1],
        [sentence_id for sentence_id in counts if sentence_id not in positions],
        discontinuous,
        matches,
    )
