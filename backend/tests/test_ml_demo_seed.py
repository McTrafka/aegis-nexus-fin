"""scripts/ml_demo_seed.py: загрузка синтетического ML-набора и запуск проверки; до одобрений и provenance не доходит.

HTTP: фейковый сервер на http.server в потоке (без БД и сети): cookie + CSRF, загрузка (multipart), список загрузок,
задача проверки, версия набора. Фейк записывает все запросы: скрипт не должен трогать provenance, одобрения, mapping,
подготовку и обучение.
"""

from __future__ import annotations

from hashlib import sha256
import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ml_demo_seed.py"
DATASET = ROOT / "examples" / "ml" / "synthetic_incidents.csv"

pytestmark = pytest.mark.skipif(not SCRIPT.is_file() or not DATASET.is_file(),
                                reason="repository checkout only (scripts/ and examples/ are not in the API image)")

BASE = "/api/v1/ml/external-datasets"


def load():
    spec = importlib.util.spec_from_file_location("ml_demo_seed", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


seed = load()


class Fake:
    def __init__(self, *, blocking: bool = False):
        self.blocking = blocking
        self.requests: list[tuple[str, str]] = []
        self.assets: list[dict] = []
        self.uploaded: bytes | None = None
        self.job: dict | None = None

    def handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: D401
                pass

            def reply(self, status: int, body=None, headers=None):
                data = json.dumps(body).encode() if body is not None else b""
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for key, value in (headers or []):
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)

            def read(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def route(self, method: str):
                path = self.path.split("?")[0]
                fake.requests.append((method, path))
                if method == "POST" and path == "/api/v1/auth/login":
                    self.read()
                    return self.reply(204, None, [("Set-Cookie", "aegis_session=s; Path=/"),
                                                  ("Set-Cookie", "aegis_csrf=c; Path=/")])
                if method != "GET":
                    assert self.headers.get("X-CSRF-Token") == "c"
                if method == "POST" and path == f"{BASE}/uploads":
                    raw = self.read()
                    assert b'name="file"' in raw and b"filename=\"synthetic_incidents.csv\"" in raw
                    start = raw.index(b"\r\n\r\n") + 4
                    fake.uploaded = raw[start:raw.rindex(b"\r\n--")]
                    asset = {"id": "11111111-1111-4111-8111-111111111111", "original_filename": "synthetic_incidents.csv",
                             "sha256": sha256(fake.uploaded).hexdigest(), "status": "quarantined",
                             "byte_size": len(fake.uploaded)}
                    fake.assets.append(asset)
                    return self.reply(201, asset)
                if method == "GET" and path == f"{BASE}/uploads":
                    return self.reply(200, {"items": fake.assets, "total": len(fake.assets), "limit": 200, "offset": 0})
                if method == "POST" and path.endswith("/validation-jobs"):
                    body = json.loads(self.read())
                    assert body == {"dataset_name": "Synthetic incidents (demo)", "target_column": "incident_next_30d"}
                    created = fake.job is None
                    fake.job = {"id": "22222222-2222-4222-8222-222222222222", "status": "queued", "outcome": None,
                                "failure_code": None, "dataset_version_id": None}
                    return self.reply(202 if created else 200, fake.job)
                if method == "GET" and path.endswith("/validation-jobs/22222222-2222-4222-8222-222222222222"):
                    fake.job.update(status="completed", outcome="profiled",
                                    dataset_version_id="33333333-3333-4333-8333-333333333333")
                    return self.reply(200, fake.job)
                if method == "GET" and path == f"{BASE}/versions/33333333-3333-4333-8333-333333333333":
                    findings = [{"status": "open", "severity": "warning", "blocking": True}, {"status": "open", "severity": "warning", "blocking": False}] if fake.blocking else []
                    return self.reply(200, {"id": "33333333-3333-4333-8333-333333333333", "status": "profiled",
                                            "row_count": 2400, "column_count": 14, "target_column": "incident_next_30d",
                                            "findings": findings})
                return self.reply(404, {"code": "not_found"})

            def do_GET(self):
                self.route("GET")

            def do_POST(self):
                self.route("POST")

        return Handler


@pytest.fixture
def server():
    fake = Fake()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), fake.handler())
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    fake.url = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield fake
    httpd.shutdown()
    httpd.server_close()


def args(fake: Fake, *extra: str) -> list[str]:
    return ["--base-url", fake.url, "--insecure-http", "--poll-interval", "0", *extra]


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("AEGIS_USERNAME", "demo-admin")
    monkeypatch.setenv("AEGIS_PASSWORD", "not-a-real-password")


def test_uploads_validates_and_stops_before_any_approval(server, capsys):
    assert seed.main(args(server)) == 0
    assert server.uploaded == DATASET.read_bytes()
    out = capsys.readouterr().out
    assert "строк 2400" in out and "/console/risks/datasets?asset=" in out
    forbidden = ("provenance", "review", "approv", "mapping", "preparation", "training", "findings")
    assert not [r for r in server.requests if any(word in r[1] for word in forbidden)], server.requests
    assert [m for m, p in server.requests if m != "GET" and p != "/api/v1/auth/login"] == ["POST", "POST"]


def test_repeat_run_does_not_upload_again(server):
    assert seed.main(args(server)) == 0
    assert seed.main(args(server)) == 0
    assert sum(1 for m, p in server.requests if (m, p) == ("POST", f"{BASE}/uploads")) == 1


def test_dry_run_writes_nothing(server, capsys):
    assert seed.main(args(server, "--dry-run")) == 0
    assert server.uploaded is None
    assert [r for r in server.requests if r[0] != "GET" and r[1] != "/api/v1/auth/login"] == []
    assert "dry-run" in capsys.readouterr().out


def test_blocking_findings_make_the_exit_code_nonzero(server):
    server.blocking = True
    assert seed.main(args(server)) == 1


def test_refuses_http_without_the_hidden_flag(capsys):
    assert seed.main(["--base-url", "http://127.0.0.1:1"]) == 1
    assert "https://" in capsys.readouterr().err
