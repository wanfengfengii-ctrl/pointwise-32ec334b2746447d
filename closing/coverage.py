from dataclasses import dataclass


@dataclass(frozen=True)
class CoverageResult:
    complete: bool
    missing: list
    pending_requests: list
    ordered_prefix: bool


def evaluate_coverage(sentence_ids, audible_segments, pending_requests):
    actual = [sentence_id for part in audible_segments for sentence_id in part.sentence_ids]
    heard = set(actual)
    return CoverageResult(
        actual == sentence_ids and not pending_requests,
        [sentence_id for sentence_id in sentence_ids if sentence_id not in heard],
        list(pending_requests),
        actual == sentence_ids[:len(actual)],
    )
