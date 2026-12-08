"""scripts/fin_demo_parameters.py: идемпотентная загрузка демо-параметров FIN-1.0.

HTTP: фейковый сервер на http.server в потоке (только синтетические данные, без БД и без сети).
"""

from __future__ import annotations

import importlib.util
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "fin_demo_parameters.py"
DATA = ROOT / "examples" / "fin" / "demo_financials.json"
AMOUNT = re.compile(r"^[0-9]{1,15}(\.[0-9]{1,2})?$")

pytestmark = pytest.mark.skipif(not SCRIPT.is_file() or not DATA.is_file(),
                                reason="repository checkout only (scripts/ and examples/ are not in the API image)")

MODEL_ID = "m-new"


def load():
    spec = importlib.util.spec_from_file_location("fin_demo_parameters", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


demo = load()
DATA_JSON = json.loads(DATA.read_text(encoding="utf-8"))


def fmt(value):
    return None if value is None else f"{float(value):.2f}"


class State:
    def __init__(self, service_names=None):
        names = service_names if service_names is not None else [s["name"] for s in DATA_JSON["services"]]
        self.services = {f"s{i}": {"name": n, "row": None} for i, n in enumerate(names)}
        self.control_row = None
        self.puts: list[tuple[str, dict]] = []


def make_server(state: State):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, body=None, headers=()):
            raw = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def read(self):
            return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())

        def service_read(self, sid):
            s = state.services[sid]
            row = s["row"] or {}
            out = {"service_id": sid, "name": s["name"], "currency": "KZT", "is_synthetic": row.get("is_synthetic", False),
                   "row_version": row.get("row_version")}
            for f in demo.SERVICE_FIELDS:
                out[f] = fmt(row.get(f))
            return out

        def control_read(self):
            row = state.control_row or {}
            out = {"control_set_id": "c2", "model_id": MODEL_ID, "currency": "KZT",
                   "is_synthetic": row.get("is_synthetic", False), "row_version": row.get("row_version")}
            for f in demo.CONTROL_SET_FIELDS:
                out[f] = fmt(row.get(f))
            return out

        def do_POST(self):
            body = self.read()
            if self.path == "/api/v1/auth/login" and body.get("password") == "pw":
                self.send(204, headers=[("Set-Cookie", "aegis_session=abc; Path=/"),
                                        ("Set-Cookie", "aegis_csrf=tok; Path=/")])
            else:
                self.send(401, {})

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/api/v1/models":
                items = [
                    {"id": "m-old", "name": DATA_JSON["model_name"], "version_no": 1, "status": "published"},
                    {"id": MODEL_ID, "name": DATA_JSON["model_name"], "version_no": 2, "status": "draft"},
                    {"id": "m-arch", "name": DATA_JSON["model_name"], "version_no": 3, "status": "archived"},
                ]
                self.send(200, {"items": items, "total": 3, "limit": 200, "offset": 0})
            elif path == f"/api/v1/models/{MODEL_ID}/business-services/financials":
                items = [self.service_read(sid) for sid in state.services]
                self.send(200, {"items": items, "total": len(items)})
            elif path == "/api/v1/control-sets":
                items = [
                    {"id": "c1", "model_id": "m-old", "name": DATA_JSON["control_set_name"], "version_no": 1, "status": "draft"},
                    {"id": "c2", "model_id": MODEL_ID, "name": DATA_JSON["control_set_name"], "version_no": 1, "status": "draft"},
                ]
                self.send(200, {"items": items, "total": 2, "limit": 200, "offset": 0})
            elif path == "/api/v1/control-sets/c2/financials":
                self.send(200, self.control_read())
            else:
                self.send(404, {})

        def do_PUT(self):
            if self.headers.get("X-CSRF-Token") != "tok" or "aegis_session=abc" not in self.headers.get("Cookie", ""):
                return self.send(403, {})
            body = self.read()
            state.puts.append((self.path, body))
            m = re.fullmatch(rf"/api/v1/models/{MODEL_ID}/business-services/(s\d+)/financials", self.path)
            if m:
                holder, key = state.services[m.group(1)], "row"
                read = lambda: self.service_read(m.group(1))  # noqa: E731
            elif self.path == "/api/v1/control-sets/c2/financials":
                holder, key, read = state.__dict__, "control_row", self.control_read
            else:
                return self.send(404, {})
            row = holder[key]
            expected = body.get("expected_row_version")
            if (row is None) != (expected is None) or (row and row["row_version"] != expected):
                return self.send(409, {})
            version = 1 if row is None else row["row_version"] + 1
            holder[key] = {**{k: v for k, v in body.items() if k != "expected_row_version"}, "row_version": version}
            self.send(200, read())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def stand(monkeypatch):
    state = State()
    server = make_server(state)
    monkeypatch.setenv("AEGIS_PASSWORD", "pw")
    yield state, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def run(url, *extra):
    return demo.main(["--base-url", url, "--username", "admin", *extra])


def test_amounts_match_contract_pattern():
    values = [s[f] for s in DATA_JSON["services"] for f in demo.SERVICE_FIELDS] + \
             [DATA_JSON["control_set"][f] for f in demo.CONTROL_SET_FIELDS]
    assert len(DATA_JSON["services"]) == 5
    assert sum(v is None for v in values) == 1  # только штраф внутреннего офиса
    assert all(AMOUNT.match(v) for v in values if v is not None)
    assert all(s["is_synthetic"] for s in DATA_JSON["services"]) and DATA_JSON["control_set"]["is_synthetic"]
    assert "СИНТЕТИЧЕСК" in DATA_JSON["_note"]


def test_dry_run_writes_nothing(stand, capsys):
    state, url = stand
    assert run(url, "--dry-run") == 0
    assert state.puts == []
    out = capsys.readouterr().out
    assert "создано 6, обновлено 0, без изменений 0" in out
    assert "выбрана наибольшая" in out and "m-new" not in out and "c2" not in out


def test_first_run_creates_second_is_unchanged(stand, capsys):
    state, url = stand
    assert run(url) == 0
    assert len(state.puts) == 6
    assert all(b["expected_row_version"] is None and b["is_synthetic"] is True for _, b in state.puts)
    assert "создано 6, обновлено 0, без изменений 0" in capsys.readouterr().out
    state.puts.clear()
    assert run(url) == 0
    assert state.puts == []
    assert "создано 0, обновлено 0, без изменений 6" in capsys.readouterr().out
    assert run(url, "--dry-run") == 0 and state.puts == []


def test_changed_row_is_updated_with_current_version(stand, capsys):
    state, url = stand
    assert run(url) == 0
    state.services["s0"]["row"]["revenue_loss_per_hour_kzt"] = "1"
    state.puts.clear()
    capsys.readouterr()
    assert run(url) == 0
    assert len(state.puts) == 1 and state.puts[0][1]["expected_row_version"] == 1
    assert "создано 0, обновлено 1, без изменений 5" in capsys.readouterr().out


def test_missing_service_fails_without_writes(monkeypatch, capsys):
    state = State(service_names=["Онлайн-платежи клиентов", "Чужой сервис"])
    server = make_server(state)
    monkeypatch.setenv("AEGIS_PASSWORD", "pw")
    try:
        assert run(f"http://127.0.0.1:{server.server_address[1]}") == 1
    finally:
        server.shutdown()
        server.server_close()
    assert state.puts == []
    err = capsys.readouterr().err
    assert "Личный кабинет клиента" in err and "Доступные" in err and "Чужой сервис" in err


def test_password_only_from_environment(stand, monkeypatch, capsys):
    _, url = stand
    with pytest.raises(SystemExit):
        demo.main(["--base-url", url, "--password", "pw"])
    monkeypatch.delenv("AEGIS_PASSWORD")
    assert run(url) == 1
    assert "AEGIS_PASSWORD" in capsys.readouterr().err
    monkeypatch.setenv("AEGIS_PASSWORD", "wrong")
    assert run(url) == 1
