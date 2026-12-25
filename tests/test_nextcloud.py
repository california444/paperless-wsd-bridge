import base64
import http.server
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import post_scan  # noqa: E402

AUTH = "Basic " + base64.b64encode(b"scanner:secret").decode()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, length=0):
        self.send_response(code)
        self.send_header("Content-Length", str(length))
        self.end_headers()

    def do_PUT(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.puts += 1
        if self.headers.get("Authorization") != AUTH:
            return self.reply(401)
        if self.server.down:
            return self.reply(503)
        if self.path in self.server.files and self.headers.get("If-None-Match") == "*":
            return self.reply(412)
        self.server.files[self.path] = body
        self.reply(201)

    def do_HEAD(self):
        self.reply(200, len(self.server.files[self.path]))


@pytest.fixture
def server(monkeypatch):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.files, srv.puts, srv.down = {}, 0, False
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    post_scan._nextcloud_auth_failed.clear()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("NEXTCLOUD_WEBDAV_URL", "http://127.0.0.1:%d/dav/Scans/" % srv.server_port)
    monkeypatch.setenv("NEXTCLOUD_USER", "scanner")
    monkeypatch.setenv("NEXTCLOUD_APP_PASSWORD", "secret")
    yield srv
    srv.shutdown()


@pytest.fixture
def profile(tmp_path):
    return {"id": "nc", "name": "Nextcloud", "spool": {"root": str(tmp_path)},
            "post_scan": {"enabled": True, "type": "nextcloud_webdav",
                          "success_action": "delete", "failure_action": "keep"}}


def publish(profile, tmp_path, data=b"%PDF-1"):
    source = tmp_path / "scan 1.pdf"
    source.write_bytes(data)
    return post_scan.publish_artifacts(profile, "scan 1", [source], {"profile_id": "nc"})[0]


def test_upload_deletes_local_file(server, profile, tmp_path):
    path = publish(profile, tmp_path)
    post_scan.process_completed_artifacts(profile, [path], {})
    assert server.files == {"/dav/Scans/scan%201.pdf": b"%PDF-1"}
    assert list(path.parent.iterdir()) == []


def test_failed_upload_is_kept_and_retried(server, profile, tmp_path):
    server.down = True
    path = publish(profile, tmp_path)
    post_scan.process_completed_artifacts(profile, [path], {})
    assert path.exists()
    server.down = False
    post_scan.start_retry_thread([profile], 0.1)
    deadline = time.time() + 5
    while path.exists() and time.time() < deadline:
        time.sleep(0.05)
    assert not path.exists()
    assert len(server.files) == 1


def test_wrong_password_keeps_file(server, profile, tmp_path, monkeypatch):
    monkeypatch.setenv("NEXTCLOUD_APP_PASSWORD", "wrong")
    path = publish(profile, tmp_path)
    post_scan.process_completed_artifacts(profile, [path], {})
    assert path.exists()
    assert "401" in post_scan.read_metadata(path)["post_scan_error"]
    post_scan.process_pending_ready([profile])
    assert server.puts == 1  # no further login attempts
    assert path.exists()


def test_same_file_after_lost_response_counts_as_uploaded(server, profile, tmp_path):
    server.files["/dav/Scans/scan%201.pdf"] = b"%PDF-1"
    path = publish(profile, tmp_path)
    post_scan.process_completed_artifacts(profile, [path], {})
    assert not path.exists()


def test_different_file_is_not_overwritten(server, profile, tmp_path):
    server.files["/dav/Scans/scan%201.pdf"] = b"other content"
    path = publish(profile, tmp_path)
    post_scan.process_completed_artifacts(profile, [path], {})
    assert path.exists()
    assert server.files["/dav/Scans/scan%201.pdf"] == b"other content"


def test_parallel_processing_uploads_once(server, profile, tmp_path):
    path = publish(profile, tmp_path)
    threads = [threading.Thread(target=post_scan.process_completed_artifacts,
                                args=(profile, [path], {})) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert server.puts == 1
