import argparse
from urllib.parse import urlencode

from air.effects import list_audible_segments
from air.excerpts import find_excerpt, request_excerpt
from air.handoffs import drain_cue_release, request_handoff
from air.playback import advance_playback
from air.receipts import get_result
from air.sessions import get_session, open_session
from closing.editions import close_show
from closing.lookup import find_close_status
from service_support import JsonHandler, Problem, database, make_server, number, path_number, request_json, text


SCHEMA = '''
CREATE TABLE IF NOT EXISTS sessions (
    show_id TEXT PRIMARY KEY, frozen_id INTEGER NOT NULL, opening_take_id TEXT NOT NULL,
    active_release_id INTEGER NOT NULL, grant_id TEXT NOT NULL, sentence_ids TEXT NOT NULL,
    position INTEGER NOT NULL, sealed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
    show_id TEXT NOT NULL REFERENCES sessions(show_id), request_id TEXT NOT NULL,
    kind TEXT NOT NULL, args TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(show_id, request_id)
);
CREATE TABLE IF NOT EXISTS audible (
    show_id TEXT NOT NULL, sequence INTEGER NOT NULL, request_id TEXT NOT NULL,
    release_id INTEGER NOT NULL, take_id TEXT NOT NULL, segment_id TEXT NOT NULL,
    sentence_ids TEXT NOT NULL, original_id INTEGER NOT NULL, digest TEXT NOT NULL,
    payload_b64 TEXT NOT NULL, grant_id TEXT NOT NULL, PRIMARY KEY(show_id, sequence),
    UNIQUE(show_id, request_id), FOREIGN KEY(show_id, request_id) REFERENCES requests(show_id, request_id)
);
CREATE TABLE IF NOT EXISTS handoff_jobs (
    show_id TEXT PRIMARY KEY, request_id TEXT NOT NULL, take_id TEXT NOT NULL,
    FOREIGN KEY(show_id, request_id) REFERENCES requests(show_id, request_id)
);
CREATE TABLE IF NOT EXISTS handoff_attempts (
    attempt_id INTEGER PRIMARY KEY AUTOINCREMENT, show_id TEXT UNIQUE NOT NULL REFERENCES handoff_jobs(show_id),
    position INTEGER NOT NULL, candidate TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cue_releases (
    show_id TEXT PRIMARY KEY REFERENCES sessions(show_id), grant_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS close_status (
    show_id TEXT NOT NULL, request_id TEXT NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY(show_id, request_id), FOREIGN KEY(show_id, request_id) REFERENCES requests(show_id, request_id)
);
CREATE TABLE IF NOT EXISTS show_records (
    show_id TEXT PRIMARY KEY, request_id TEXT NOT NULL, result TEXT NOT NULL,
    FOREIGN KEY(show_id, request_id) REFERENCES requests(show_id, request_id)
);
'''


class EditingClient:
    def __init__(self, base_url):
        self.base_url = base_url.rstrip('/')

    def get_release(self, release_id):
        return request_json(self.base_url, f'/releases/{release_id}')

    def get_handoff_candidate(self, take_id, frozen_id, sentence_id):
        query = urlencode({'take_id': take_id, 'frozen_id': frozen_id, 'sentence_id': sentence_id})
        return request_json(self.base_url, '/candidate?' + query)['candidate']

    def claim_opening_release(self, show_id, frozen_id, take_id):
        return request_json(self.base_url, '/cue', {'show_id': show_id, 'frozen_id': frozen_id, 'take_id': take_id})

    def reserve_original(self, show_id, grant_id, attempt_id, candidate):
        return request_json(self.base_url, '/reserve', {
            'show_id': show_id, 'grant_id': grant_id, 'attempt_id': attempt_id, 'candidate': candidate,
        })

    def read_original(self, original_id):
        return request_json(self.base_url, f'/originals/{original_id}')

    def record_played_use(self, show_id, request_id, grant_id, original_id):
        return request_json(self.base_url, '/played-use', {
            'show_id': show_id, 'request_id': request_id, 'grant_id': grant_id, 'original_id': original_id,
        })

    def release_obligation(self, show_id, grant_id, attempt_id=None):
        return request_json(self.base_url, '/release-obligation', {
            'show_id': show_id, 'grant_id': grant_id, 'attempt_id': attempt_id,
        })

    def share_check(self, original_ids):
        return request_json(self.base_url, '/share-check', {'original_ids': list(original_ids)})


def initialize_air_store(path):
    with database(path) as db:
        db.executescript(SCHEMA)


class AirHandler(JsonHandler):
    def do_GET(self):
        self.respond(self._get)

    def _get(self, db):
        path, _ = self.route()
        if len(path) == 2:
            kind, key = path
            if kind == 'shows':
                return get_session(db, key).as_dict()
            if kind == 'audible':
                get_session(db, key)
                return {'events': [item.observation() for item in list_audible_segments(db, key)]}
            if kind == 'originals':
                return self.server.editing.read_original(path_number(key, 'original_id'))
        if len(path) == 3:
            kind, show_id, request_id = path
            if kind == 'result':
                return get_result(db, show_id, request_id)
            if kind == 'close':
                return find_close_status(db, show_id, request_id)
            if kind == 'excerpt':
                return find_excerpt(db, show_id, request_id)
        raise Problem(404, 'unknown_route')

    def do_POST(self):
        self.respond(self._post)

    def _post(self, db):
        path, _ = self.route()
        body = self.read_body()
        editing = self.server.editing
        show_id = text(body.get('show_id'), 'show_id')
        if path == ('open',):
            return open_session(db, editing, show_id, number(body.get('frozen_id'), 'frozen_id'),
                                text(body.get('take_id'), 'take_id'))
        request_id = text(body.get('request_id'), 'request_id')
        if path == ('advance',):
            preferences = {item.strip() for item in self.headers.get('Prefer', '').split(',')}
            result = advance_playback(db, editing, show_id, request_id,
                                      number(body.get('release_id'), 'release_id'),
                                      text(body.get('segment_id'), 'segment_id'), 'respond-async' in preferences)
        elif path == ('handoff',):
            result = request_handoff(db, editing, show_id, request_id, text(body.get('take_id'), 'take_id'))
        elif path == ('close',):
            result = close_show(db, show_id, request_id)
        elif path == ('excerpt',):
            return request_excerpt(db, editing, {'show_id': show_id, **body})
        else:
            raise Problem(404, 'unknown_route')
        drain_cue_release(db, editing, show_id)
        return result


def serve_air(store_path, editing_url, port=0):
    initialize_air_store(store_path)
    server = make_server(('127.0.0.1', port), AirHandler, store_path)
    server.editing = EditingClient(editing_url)
    return server


def main():
    parser = argparse.ArgumentParser(description='公益讲堂导播服务')
    parser.add_argument('database')
    parser.add_argument('editing_url')
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    with serve_air(args.database, args.editing_url, args.port) as server:
        print(server.server_port, flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
