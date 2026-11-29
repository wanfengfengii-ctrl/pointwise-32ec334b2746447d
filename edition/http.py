import argparse

from edition.releases import claim_opening_release, get_handoff_candidate, get_release, publish_release, reserve_handoff_original
from edition.replacements import replace_proof
from edition.sharing import set_share, share_snapshot
from edition.takes import get_current_proof
from media.custody import custody_key, record_played_use, release_obligation
from media.payloads import read_original
from media.retirement import retire_if_unheld
from script.freeze import freeze_script
from script.revisions import get_frozen_revision
from service_support import JsonHandler, Problem, database, make_server, number, obj, path_number, text, write


SCHEMA = '''
CREATE TABLE IF NOT EXISTS drafts (
    script_id TEXT PRIMARY KEY, base_revision INTEGER NOT NULL, sentences TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS revisions (
    frozen_id INTEGER PRIMARY KEY, script_id TEXT NOT NULL, revision INTEGER NOT NULL,
    sentences TEXT NOT NULL, UNIQUE(script_id, revision)
);
CREATE TABLE IF NOT EXISTS takes (
    take_id TEXT PRIMARY KEY, frozen_id INTEGER NOT NULL REFERENCES revisions(frozen_id),
    current_release_id INTEGER REFERENCES releases(release_id)
);
CREATE TABLE IF NOT EXISTS releases (
    release_id INTEGER PRIMARY KEY, take_id TEXT NOT NULL REFERENCES takes(take_id),
    frozen_id INTEGER NOT NULL REFERENCES revisions(frozen_id),
    previous_release_id INTEGER REFERENCES releases(release_id)
);
CREATE TABLE IF NOT EXISTS originals (
    original_id INTEGER PRIMARY KEY, payload BLOB, digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS segments (
    release_id INTEGER NOT NULL REFERENCES releases(release_id), ordinal INTEGER NOT NULL,
    segment_id TEXT NOT NULL, sentence_ids TEXT NOT NULL,
    original_id INTEGER NOT NULL UNIQUE REFERENCES originals(original_id), digest TEXT NOT NULL,
    PRIMARY KEY(release_id, ordinal), UNIQUE(release_id, segment_id)
);
CREATE TABLE IF NOT EXISTS grants (
    grant_id TEXT PRIMARY KEY, basis TEXT NOT NULL, released INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS holds (
    grant_id TEXT NOT NULL REFERENCES grants(grant_id),
    original_id INTEGER NOT NULL REFERENCES originals(original_id), PRIMARY KEY(grant_id, original_id)
);
CREATE INDEX IF NOT EXISTS holds_by_original ON holds(original_id);
CREATE TABLE IF NOT EXISTS shares (
    original_id INTEGER PRIMARY KEY REFERENCES originals(original_id), allowed INTEGER NOT NULL
);
'''


def initialize_editing_store(path):
    with database(path) as db:
        db.executescript(SCHEMA)


class EditingHandler(JsonHandler):
    def do_GET(self):
        self.respond(self._get)

    def _get(self, db):
        path, query = self.route()
        if path == ('candidate',):
            return {'candidate': get_handoff_candidate(
                db, text(query.get('take_id'), 'take_id'), path_number(query.get('frozen_id', ''), 'frozen_id'),
                text(query.get('sentence_id'), 'sentence_id'),
            )}
        if len(path) == 2:
            kind, key = path
            if kind == 'scripts':
                return get_frozen_revision(db, path_number(key, 'frozen_id')).as_dict()
            if kind == 'proofs':
                return get_release(db, get_current_proof(db, key)).as_dict()
            if kind == 'releases':
                return get_release(db, path_number(key, 'release_id')).as_dict()
            if kind == 'originals':
                return read_original(db, path_number(key, 'original_id'))
        raise Problem(404, 'unknown_route')

    def do_POST(self):
        self.respond(self._post)

    def _post(self, db):
        path, _ = self.route()
        body = self.read_body()
        if path == ('freeze',):
            return freeze_script(db, body)
        if path == ('replace',):
            return replace_proof(db, body)
        if path == ('share',):
            return set_share(db, body)
        if path == ('share-check',):
            return share_snapshot(db, body)
        with write(db):
            if path == ('release',):
                return publish_release(db, body).as_dict()
            show_id = text(body.get('show_id'), 'show_id')
            if path == ('cue',):
                return claim_opening_release(db, show_id, number(body.get('frozen_id'), 'frozen_id'),
                                             text(body.get('take_id'), 'take_id'))
            grant_id = text(body.get('grant_id'), 'grant_id')
            if path == ('reserve',):
                grant = custody_key('handoff', show_id, number(body.get('attempt_id'), 'attempt_id'))
                if grant_id != grant:
                    raise Problem(409, 'invalid_handoff_grant')
                return reserve_handoff_original(db, show_id, grant_id, obj(body.get('candidate'), 'candidate'))
            if path == ('played-use',):
                return record_played_use(db, show_id, text(body.get('request_id'), 'request_id'),
                                         grant_id, number(body.get('original_id'), 'original_id'))
            if path == ('release-obligation',):
                attempt_id = body.get('attempt_id')
                expected = custody_key('cue', show_id)
                if attempt_id is not None:
                    expected = custody_key('handoff', show_id, number(attempt_id, 'attempt_id'))
                if expected != grant_id:
                    raise Problem(409, 'grant_owner_mismatch')
                released = release_obligation(db, grant_id, show_id)
                return {'originals': [retire_if_unheld(db, item).as_dict() for item in released]}
        raise Problem(404, 'unknown_route')


def serve_editing(store_path, port=0):
    initialize_editing_store(store_path)
    return make_server(('127.0.0.1', port), EditingHandler, store_path)


def main():
    parser = argparse.ArgumentParser(description='公益讲堂编辑服务')
    parser.add_argument('database')
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    with serve_editing(args.database, args.port) as server:
        print(server.server_port, flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
