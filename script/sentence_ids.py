from service_support import Problem, array, obj, text


def validate_sentence_ids(sentences):
    array(sentences, 'sentences')
    if not sentences:
        raise Problem(422, 'empty_script')
    normalized = []
    seen = set()
    for value in sentences:
        sentence = obj(value, 'sentence')
        sentence_id = text(sentence.get('id'), 'sentence.id')
        if sentence_id in seen:
            raise Problem(422, 'duplicate_sentence_id', sentence_id=sentence_id)
        seen.add(sentence_id)
        normalized.append({'id': sentence_id, 'text': text(sentence.get('text'), 'sentence.text')})
    return normalized


def index_sentence_ids(sentence_ids):
    return {sentence_id: position for position, sentence_id in enumerate(sentence_ids)}
