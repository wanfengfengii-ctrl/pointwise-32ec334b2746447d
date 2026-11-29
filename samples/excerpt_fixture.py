import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from urllib.parse import urlsplit

from air.http import serve_air
from edition.http import serve_editing
from samples.demo import running
from service_support import Problem, request_json


class PausedExchange:
    def __init__(self, phase, method, path):
        self.phase = phase
        self.method = method
        self.path = path
        self.upstream_status = None
        self.arrived = Event()
        self.resumed = Event()
        self.drop = False

    def pause(self, status):
        self.upstream_status = status
        self.arrived.set()
        return self.resumed.wait(8) and not self.drop

    def wait(self):
        if not self.arrived.wait(4):
            raise AssertionError("The expected HTTP exchange did not reach the pause")
        return self.upstream_status

    def resume(self, *, drop=False):
        if not self.resumed.is_set():
            self.drop = drop
            self.resumed.set()


class RelayHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.forward()

    def do_POST(self):
        self.forward()

    def forward(self):
        self.close_connection = True
        server = self.server
        with server.relay_lock:
            gate = server.next_gate
            if gate is not None and gate.method == self.command and (
                gate.path is None or gate.path == urlsplit(self.path).path
            ):
                server.next_gate = None
            else:
                gate = None

        size = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(size) if size else None
        headers = {name: self.headers[name] for name in ("Content-Type", "Prefer") if name in self.headers}
        if gate is not None and gate.phase == "before" and not gate.pause(None):
            return
        connection = HTTPConnection("127.0.0.1", server.upstream_port, timeout=5)
        try:
            connection.request(self.command, self.path, body, headers)
            response = connection.getresponse()
            status = response.status
            content_type = response.getheader("Content-Type")
            payload = response.read()
        except (OSError, HTTPException):
            self.send_error(503)
            return
        finally:
            connection.close()
        if gate is not None and gate.phase == "after" and not gate.pause(status):
            return
        try:
            self.send_response(status)
            if content_type:
                self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            return


@contextmanager
def loopback_proxy(upstream_port):
    server = ThreadingHTTPServer(("127.0.0.1", 0), RelayHandler)
    server.upstream_port = upstream_port
    server.relay_lock = Lock()
    server.next_gate = None
    with running(server) as url:
        yield server, url


@contextmanager
def hold_exchange(proxy, phase, method, path=None):
    if phase not in {"before", "after"}:
        raise ValueError("phase must be before or after")
    gate = PausedExchange(phase, method, path)
    with proxy.relay_lock:
        if proxy.next_gate is not None:
            raise RuntimeError("An HTTP exchange is already armed")
        proxy.next_gate = gate
    try:
        yield gate
    finally:
        with proxy.relay_lock:
            if proxy.next_gate is gate:
                proxy.next_gate = None
        gate.resume()


def lecture_sample():
    return json.loads(Path(__file__).with_name("lecture.json").read_text(encoding="utf-8"))


def build_book(editing, air):
    sample = lecture_sample()
    frozen = request_json(editing, "/freeze", sample["script"])
    frozen_id = frozen["frozen_id"]
    a, b = [request_json(editing, "/release", {**sample[key], "frozen_id": frozen_id}) for key in ("a", "b")]

    def post(path, **fields):
        return request_json(air, path, {"show_id": "show", **fields})

    post("/open", frozen_id=frozen_id, take_id="a")
    played = []
    for release, segment in ((a, "a12"), (a, "a3"), (b, "b4")):
        if release is b:
            assert post("/handoff", request_id="handoff", take_id="b")["status"] == "confirmed"
        result = post("/advance", request_id=segment, release_id=release["release_id"], segment_id=segment)
        assert result["status"] == "played", result
        played.append(result["receipt"])
    book = post("/close", request_id="book")
    assert book["status"] == "fixed" and book["rows"] == played, book
    assert [row["sentence_ids"] for row in played] == [["s1", "s2"], ["s3"], ["s4"]]
    replacement = request_json(editing, "/replace", {
        "previous_release_id": b["release_id"],
        "replacement": {**sample["b"], "frozen_id": frozen_id},
    })["release"]
    old_id = played[-1]["original_id"]
    new_id = replacement["segments"][-1]["original_id"]
    assert old_id != new_id
    old, new = (request_json(air, f"/originals/{item}") for item in (old_id, new_id))
    assert old["digest"] == new["digest"] and old["payload_b64"] == new["payload_b64"]
    assert request_json(air, "/close/show/book") == book
    return {"book": book, "same_bytes_replacement": new}


def expect_lost_response(future):
    try:
        future.result(timeout=6)
    except Problem as error:
        if error.status == 503:
            return
        raise
    raise AssertionError("The caller received a response that should have been dropped")


def _excerpt(air, request_id, first, last):
    return request_json(air, '/excerpt', {
        'show_id': 'show', 'close_id': 'book', 'request_id': request_id,
        'first_sentence_id': first, 'last_sentence_id': last,
    })


def exercise_excerpts(editing, air, sample):
    rows = sample['book']['rows']
    a12, a3, old_b4 = (row['original_id'] for row in rows)
    new_b4 = sample['same_bytes_replacement']['original_id']

    def share(original_id, allowed):
        return request_json(editing, '/share', {'original_id': original_id, 'allowed': allowed})

    # Originals start closed: the same range signs an empty order.
    empty = _excerpt(air, 'empty', 's2', 's4')
    assert empty['status'] == 'fixed' and empty['rows'] == []
    # The cross-boundary segment and the equal-byte replacement never substitute for book rows.
    share(a12, True)
    share(new_b4, True)
    assert _excerpt(air, 'blocked', 's2', 's4')['rows'] == []
    share(a12, False)
    share(new_b4, False)
    # Withdrawal completed before the other original is opened: the two never share a moment.
    share(a3, True)
    one = _excerpt(air, 'only-a3', 's2', 's4')
    assert [row['original_id'] for row in one['rows']] == [a3]
    share(a3, False)
    share(old_b4, True)
    other = _excerpt(air, 'only-b4', 's2', 's4')
    assert [row['original_id'] for row in other['rows']] == [old_b4]
    share(a3, True)
    # Both allowed at the same effective time: both rows in play order with local audio.
    signed = _excerpt(air, 'clip', 's2', 's4')
    assert [row['original_id'] for row in signed['rows']] == [a3, old_b4]
    assert [row['payload_b64'] for row in signed['rows']] == ['QTM=', 'QjQtdjE=']
    assert all(set(book_row) <= set(row) for book_row, row in zip(rows[1:], signed['rows']))
    share(old_b4, False)
    return {'signed': signed, 'still_allowed': a3}


def verify_after_restart(root, summary):
    with running(serve_editing(root / 'editing.db')) as editing:
        with running(serve_air(root / 'air.db', editing)) as air:
            signed = summary['signed']
            # The signed order is retrieved by its original number after both ends reopen.
            fetched = request_json(air, '/excerpt/show/clip')
            assert fetched == signed
            assert _excerpt(air, 'clip', 's2', 's4') == signed
            # A fresh application of the same range only keeps the still-allowed row.
            fresh = _excerpt(air, 'fresh', 's2', 's4')
            assert [row['original_id'] for row in fresh['rows']] == [summary['still_allowed']]
    return {'retrieved_rows': len(signed['rows']), 'fresh_rows': len(fresh['rows'])}


def check_transport(editing, proxy, proxy_url):
    draft = {**lecture_sample()["script"], "script_id": "transport-check"}
    with ThreadPoolExecutor(max_workers=1) as worker:
        with hold_exchange(proxy, "before", "POST", "/freeze") as gate:
            call = worker.submit(request_json, proxy_url, "/freeze", draft)
            assert gate.wait() is None
            first = request_json(editing, "/freeze", draft)
            assert first["revision"] == 1
            gate.resume(drop=True)
            expect_lost_response(call)
        with hold_exchange(proxy, "after", "POST", "/freeze") as gate:
            later = {**draft, "base_revision": first["revision"]}
            call = worker.submit(request_json, proxy_url, "/freeze", later)
            assert gate.wait() == 200
            next_id = first["frozen_id"] + 1
            next_revision = request_json(editing, f"/scripts/{next_id}")
            assert next_revision["revision"] == 2, next_revision
            gate.resume(drop=True)
            expect_lost_response(call)
    return [first["frozen_id"], next_id]


def main():
    with TemporaryDirectory(prefix="lecture-excerpt-sample-") as directory:
        root = Path(directory)
        editing_server = serve_editing(root / "editing.db")
        with running(editing_server) as editing, loopback_proxy(editing_server.server_port) as (proxy, link):
            with running(serve_air(root / "air.db", link)) as air:
                sample = build_book(editing, air)
                summary = exercise_excerpts(editing, air, sample)
            sample["transport_check_frozen_ids"] = check_transport(editing, proxy, link)
        sample["excerpt_summary"] = summary
        sample["restart_check"] = verify_after_restart(root, summary)
    print(json.dumps(sample, ensure_ascii=False))


if __name__ == "__main__":
    main()
