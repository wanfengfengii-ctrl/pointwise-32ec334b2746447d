from dataclasses import asdict, dataclass

from air.effects import AudibleSegment
from media.payloads import decode_payload, payload_digest
from service_support import Problem


@dataclass(frozen=True)
class RecordRow:
    sequence: int
    request_id: str
    release_id: int
    take_id: str
    segment_id: str
    sentence_ids: list
    original_id: int
    digest: str


def build_record_rows(effects: list[AudibleSegment]):
    rows = []
    for sequence, effect in enumerate(effects, 1):
        if (effect.sequence != sequence or not effect.take_id or not effect.segment_id or
                effect.original_id < 1 or effect.release_id < 1 or not effect.sentence_ids or
                payload_digest(decode_payload(effect.payload_b64)) != effect.digest):
            raise Problem(422, 'unverified_show_provenance', sequence=sequence)
        rows.append(asdict(RecordRow(**effect.receipt())))
    return rows
