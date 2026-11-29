import http.client
import json
import queue
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep

from service_support import Problem, encode, request_json


ROOT = Path(__file__).resolve().parents[1]


class ServerProcess:
    def __init__(self, module, *arguments):
        self.module = module
        self.arguments = tuple(map(str, arguments))
        self.port = 0
        self.process = None

    def start(self):
        self.process = subprocess.Popen(
            [sys.executable, '-B', '-m', self.module, *self.arguments, '--port', str(self.port)],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True,
        )
        output = queue.Queue()
        Thread(target=lambda: output.put(self.process.stdout.readline()), daemon=True).start()
        try:
            line = output.get(timeout=10)
            self.port = int(line.strip())
        except (ValueError, queue.Empty) as exc:
            self.stop()
            raise AssertionError(f'{self.module} failed to announce a listening port') from exc
        return f'http://127.0.0.1:{self.port}'

    def stop(self):
        process = self.process
        if process is None:
            return
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        process.stdout.close()
        self.process = None

    def reopen(self):
        self.stop()
        return self.start()


class LectureTest(unittest.TestCase):
    def setUp(self):
        scratch = Path(self.enterContext(TemporaryDirectory(prefix='lecture-test-')))
        self.editing = ServerProcess('edition.http', scratch / 'editing.db')
        self.addCleanup(self.editing.stop)
        self.edit_url = self.editing.start()
        self.air = ServerProcess('air.http', scratch / 'air.db', self.edit_url)
        self.addCleanup(self.air.stop)
        self.air_url = self.air.start()
        self.sample = json.loads((ROOT / 'samples' / 'lecture.json').read_text(encoding='utf-8'))
        self.frozen = self.edit('/freeze', self.sample['script'])

    def edit(self, path, body=None):
        return request_json(self.edit_url, path, body)

    def air_get(self, path):
        return request_json(self.air_url, path)

    def on_air(self, path, **body):
        return request_json(self.air_url, path, {'show_id': 'show', **body})

    def release(self, take='a'):
        return self.edit('/release', {**self.sample[take], 'frozen_id': self.frozen['frozen_id']})

    def replace(self, release, specification):
        return self.edit('/replace', {'previous_release_id': release['release_id'],
                                     'replacement': {**specification, 'frozen_id': release['frozen_id']}})

    def open(self, take_id='a'):
        return self.on_air('/open', frozen_id=self.frozen['frozen_id'], take_id=take_id)

    def play_body(self, release, segment, request_id=None):
        return {'show_id': 'show', 'request_id': request_id or segment,
                'release_id': release['release_id'], 'segment_id': segment}

    def play(self, release, segment, request_id=None, defer=False):
        headers = {'Prefer': 'respond-async'} if defer else None
        return request_json(self.air_url, '/advance', self.play_body(release, segment, request_id), headers)

    def handoff(self, take_id='b', request_id='h'):
        return self.on_air('/handoff', request_id=request_id, take_id=take_id)

    def result(self, request_id):
        return self.air_get('/result/show/' + request_id)

    def events(self):
        return self.air_get('/audible/show')['events']

    def close(self, request_id='book'):
        return self.on_air('/close', request_id=request_id)

    def drop_reply(self, path, **body):
        connection = http.client.HTTPConnection('127.0.0.1', self.air.port, timeout=5)
        try:
            connection.request('POST', path, encode({'show_id': 'show', **body}).encode('utf-8'),
                               {'Content-Type': 'application/json', 'Connection': 'close'})
        finally:
            connection.close()

    def wait_result(self, request_id, status):
        deadline = monotonic() + 5
        while monotonic() < deadline:
            try:
                value = self.result(request_id)
            except Problem as exc:
                if exc.code != 'unknown_request':
                    raise
            else:
                if value['status'] == status:
                    return value
            sleep(0.02)
        self.fail(f'{request_id} did not reach {status}')

    def rejects(self, status, code, operation, *args, **kwargs):
        with self.assertRaises(Problem) as caught:
            operation(*args, **kwargs)
        self.assertEqual((caught.exception.status, caught.exception.code), (status, code))
        return caught.exception.body
