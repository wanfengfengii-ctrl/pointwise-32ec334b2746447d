import json
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import Request, urlopen


class Problem(Exception):
    def __init__(self, status, code, **details):
        super().__init__(code)
        self.status = status
        self.code = code
        self.body = {'error': code, **details}


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise Problem(400, 'invalid_text', field=field)
    return value


def number(value, field, minimum=1):
    if type(value) is not int or value < minimum:
        raise Problem(400, 'invalid_number', field=field)
    return value


def array(value, field):
    if not isinstance(value, list):
        raise Problem(400, 'invalid_array', field=field)
    return value


def obj(value, field):
    if not isinstance(value, dict):
        raise Problem(400, 'invalid_object', field=field)
    return value


def path_number(value, field):
    try:
        return number(int(value), field)
    except ValueError as exc:
        raise Problem(400, 'invalid_number', field=field) from exc


@contextmanager
def database(path):
    connection = sqlite3.connect(path, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys = ON')
    try:
        yield connection
    finally:
        connection.close()


@contextmanager
def write(db):
    db.execute('BEGIN IMMEDIATE')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


class JsonHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def route(self):
        url = urlsplit(self.path)
        return tuple(unquote(part) for part in url.path.strip('/').split('/')), {
            name: values[-1] for name, values in parse_qs(url.query, keep_blank_values=True).items()
        }

    def read_body(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 4 * 1024 * 1024:
                raise Problem(400, 'invalid_body_size')
            return obj(json.loads(self.rfile.read(length)), 'body')
        except (ValueError, UnicodeError) as exc:
            raise Problem(400, 'invalid_json') from exc

    def respond(self, action):
        try:
            with database(self.server.store_path) as db:
                value = action(db)
            status = 200
        except Problem as exc:
            status, value = exc.status, exc.body
        data = encode(value).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            # The caller can retrieve the committed result by its original number.
            return


def make_server(address, handler, store_path):
    server = ThreadingHTTPServer(address, handler)
    server.store_path = store_path
    return server


def request_json(base, path, body=None, headers=None):
    request = Request(base + path, headers=headers or {})
    if body is not None:
        request.data = encode(body).encode('utf-8')
        request.add_header('Content-Type', 'application/json')
    try:
        with urlopen(request, timeout=5) as response:
            return json.load(response)
    except HTTPError as exc:
        with exc:
            try:
                body = json.load(exc)
                code = body.pop('error')
            except (ValueError, KeyError, AttributeError):
                raise Problem(503, 'service_unavailable') from exc
        raise Problem(exc.code, code, **body) from exc
    except (URLError, TimeoutError, ConnectionError) as exc:
        raise Problem(503, 'service_unavailable') from exc
