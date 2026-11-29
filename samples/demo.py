import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from air.http import serve_air
from edition.http import serve_editing
from service_support import Problem, request_json


@contextmanager
def running(server):
    with server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


def main():
    sample = json.loads(Path(__file__).with_name('lecture.json').read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='lecture-demo-') as directory:
        store = Path(directory)
        with running(serve_editing(store / 'edit.db')) as editing:
            script = request_json(editing, '/freeze', sample['script'])
            frozen_id = script['frozen_id']
            a = request_json(editing, '/release', {**sample['a'], 'frozen_id': frozen_id})
            b = request_json(editing, '/release', {**sample['b'], 'frozen_id': frozen_id})
            with running(serve_air(store / 'air.db', editing)) as air:
                def post(path, fields):
                    return request_json(air, path, {'show_id': 'river', **fields})

                def play(request_id, release, segment):
                    return post('/advance', {'request_id': request_id, 'release_id': release['release_id'],
                                             'segment_id': segment})

                post('/open', {'frozen_id': frozen_id, 'take_id': 'a'})
                play('p12', a, 'a12')
                waiting = post('/handoff', {'request_id': 'h', 'take_id': 'b'})
                play('p3', a, 'a3')
                confirmed = request_json(air, '/result/river/h')
                request_json(editing, '/replace', {
                    'previous_release_id': b['release_id'],
                    'replacement': {**sample['b_reproof'], 'frozen_id': frozen_id},
                })
                try:
                    play('late', a, 'a4')
                except Problem as exc:
                    late = exc.code
                else:
                    late = 'played'
                last = play('p4', b, 'b4')
                events = request_json(air, '/audible/river')['events']
                booklet = post('/close', {'request_id': 'booklet'})
                actual = {'first_handoff': waiting['status'], 'later_handoff': confirmed['status'], 'late': late,
                          'sentence_ids': [sid for item in events for sid in item['sentence_ids']],
                          'audio': [item['payload_b64'] for item in events]}
                expected = {'first_handoff': 'pending', 'later_handoff': 'confirmed', 'late': 'inactive_release',
                            'sentence_ids': ['s1', 's2', 's3', 's4'], 'audio': ['QTEy', 'QTM=', 'QjQtdjE=']}
                downstream = {'status': booklet['status'], 'segments': [row['segment_id'] for row in booklet['rows']]}
                downstream_expected = {'status': 'fixed', 'segments': ['a12', 'a3', 'b4']}
                assert actual == expected, actual
                assert downstream == downstream_expected, downstream
                assert booklet['rows'][-1] == last['receipt']
                print('POINTWISE_SCENARIO ' + json.dumps({
                    'case_id': 'unequal',
                    'input': {'sentence_ids': script['sentence_ids'],
                              'a': [part['sentence_ids'] for part in a['segments']],
                              'b': [part['sentence_ids'] for part in b['segments']],
                              'replacement_b4': sample['b_reproof']['segments'][-1]['payload_b64']},
                    'expected': expected, 'actual': actual,
                    'downstream_expected': downstream_expected, 'downstream_actual': downstream,
                    'code_paths': ['edition/releases.py', 'edition/replacements.py', 'air/handoffs.py',
                                   'air/playback.py', 'closing/editions.py'],
                    'oracle': '手算甲首段后的下一句为 s3，乙只能从 s4 整段接入。换样前乙末段是 B4-v1。',
                }, ensure_ascii=False))
                print(json.dumps(booklet, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
