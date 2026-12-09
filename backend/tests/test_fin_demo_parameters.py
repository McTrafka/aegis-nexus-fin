"""scripts/fin_demo_parameters.py: идемпотентная подготовка демо-стенда FIN-1.0.

HTTP: фейковый сервер на http.server в потоке (только синтетические данные, без БД и без сети).
Фейк повторяет то, на что опирается скрипт: cookie + CSRF, row_version/409, Idempotency-Key запусков
(тот же ключ — тот же запуск, тот же ключ с другим телом — 409), If-Match при PATCH риска.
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

MODEL_ID = "m-pub"
OLD_RUN = "run-old-1"
OLD_DESCRIPTION = "Старое описание риска со строчными аббревиатурами (цод, субд)"


def load():
    spec = importlib.util.spec_from_file_location("fin_demo_parameters", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


demo = load()
DATA_JSON = json.loads(DATA.read_text(encoding="utf-8"))
SET_NAME = DATA_JSON["control_sets"][0]["name"]


def fmt(value):
    return None if value is None else f"{float(value):.2f}"


class State:
    def __init__(self, service_names=None, risk_codes=None):
        names = service_names if service_names is not None else [s["name"] for s in DATA_JSON["services"]]
        self.services = {f"s{i}": {"name": n, "row": None} for i, n in enumerate(names)}
        self.control_row = None
        self.no_mc_set = False
        self.fail_runs = False
        self.writes: list[tuple[str, str, dict]] = []
        self.runs: dict[str, dict] = {
            OLD_RUN: {"id": OLD_RUN, "model_id": MODEL_ID, "scenario_version_id": "sv1", "parameter_set_version_id": "ps-det",
                      "control_set_id": None, "master_seed": 7, "mode": "deterministic", "iteration_count": None,
                      "status": "completed", "financial": None},
        }
        self.keys: dict[str, tuple[str, dict]] = {}
        codes = risk_codes if risk_codes is not None else DATA_JSON["risk_codes"]
        self.risks = {f"r{i}": {"id": f"r{i}", "code": c, "model_id": MODEL_ID, "source_run_id": OLD_RUN,
                                "latest_inherent_score": 12, "version_no": 1, "owner_user_id": None,
                                "description": OLD_DESCRIPTION}
                       for i, c in enumerate(codes)}
        # одно открытое действие у каждого риска и одно завершённое у первого: завершённое трогать нельзя
        self.actions = {rid: [{"id": f"a-{rid}", "risk_id": rid, "status": "planned", "owner_user_id": None,
                               "due_date": None}] for rid in self.risks}
        self.actions["r0"].append({"id": "a-done", "risk_id": "r0", "status": "completed", "owner_user_id": None,
                                   "due_date": None})
        # история оценок (новые первыми); частоты у каждого риска свои — их скрипт обязан сохранить
        self.assessments = {rid: [{"id": f"a-{rid}", "likelihood": 4, "impact": 4, "residual_likelihood": 3,
                                   "residual_impact": 3, "rationale": "исходная", "annual_frequency": f"{i + 1}.5",
                                   "residual_annual_frequency": f"{i + 1}.25", "inherent_band": "high",
                                   "residual_band": "medium"}] for i, rid in enumerate(self.risks)}

    def financial_snapshot(self):
        return {"total": {"loss_kzt": "9250000.00"}} if any(s["row"] for s in self.services.values()) else None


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

        def authorised(self):
            return self.headers.get("X-CSRF-Token") == "tok" and "aegis_session=abc" in self.headers.get("Cookie", "")

        def page(self, items):
            self.send(200, {"items": items, "total": len(items), "limit": 200, "offset": 0})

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

        def risk_read(self, rid):
            risk = state.risks[rid]
            run = state.runs.get(risk["source_run_id"])
            loss = ((run or {}).get("financial") or {}).get("total", {}).get("loss_kzt")
            return {**risk, "financial": {"ale_kzt": loss, "notes": [] if loss else ["source_run_without_financial"]}}

        def do_POST(self):
            body = self.read()
            if self.path == "/api/v1/auth/login":
                if body.get("password") == "pw" and body.get("username") == "demo-admin":
                    return self.send(204, headers=[("Set-Cookie", "aegis_session=abc; Path=/"),
                                                   ("Set-Cookie", "aegis_csrf=tok; Path=/")])
                return self.send(401, {})
            if not self.authorised():
                return self.send(403, {})
            state.writes.append(("POST", self.path, body))
            if self.path == "/api/v1/simulation-runs":
                key = self.headers.get("Idempotency-Key", "")
                if not 8 <= len(key) <= 128:
                    return self.send(422, {"code": "idempotency.key_required"})
                if key in state.keys:
                    run_id, previous = state.keys[key]
                    if previous != body:
                        return self.send(409, {"code": "idempotency.conflict"})
                else:
                    run_id = f"run-{len(state.runs)}"
                    mode = "monte_carlo" if body.get("iterations") else "deterministic"
                    state.runs[run_id] = {"id": run_id, "model_id": MODEL_ID, **body, "mode": mode,
                                          "iteration_count": body.get("iterations"),
                                          "status": "failed" if state.fail_runs else "completed",
                                          "financial": state.financial_snapshot()}
                    state.keys[key] = (run_id, body)
                return self.send(202, {"run_id": run_id, "status": "queued", "status_url": "", "result_url": "",
                                       "correlation_id": "c"})
            if m := re.fullmatch(r"/api/v1/risks/(r\d+)/assessments", self.path):
                score = body["likelihood"] * body["impact"]
                band = "critical" if score >= 17 else "high" if score >= 10 else "medium" if score >= 5 else "low"
                created = {"id": f"a-new-{len(state.assessments[m.group(1)])}", **body, "inherent_band": band,
                           "residual_band": "medium" if body.get("residual_likelihood") else None}
                state.assessments[m.group(1)].insert(0, created)
                return self.send(201, created)
            if self.path == "/api/v1/simulation-comparisons":
                return self.send(200, {"financial": {"ale_reduction_kzt": "33750000.00", "rosi_percent": "125.00",
                                                     "payback_years": "0.39", "pays_back": True}})
            return self.send(404, {})

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/api/v1/models":
                self.page([
                    {"id": MODEL_ID, "name": DATA_JSON["model_name"], "version_no": 1, "status": "published"},
                    {"id": "m-draft", "name": DATA_JSON["model_name"], "version_no": 2, "status": "draft"},
                ])
            elif path == f"/api/v1/models/{MODEL_ID}/business-services/financials":
                items = [self.service_read(sid) for sid in state.services]
                self.send(200, {"items": items, "total": len(items)})
            elif path == "/api/v1/control-sets":
                self.page([
                    {"id": "c1", "model_id": "m-draft", "name": SET_NAME, "version_no": 1, "status": "draft"},
                    {"id": "c2", "model_id": MODEL_ID, "name": SET_NAME, "version_no": 1, "status": "published"},
                ])
            elif path == "/api/v1/control-sets/c2/financials":
                self.send(200, self.control_read())
            elif path == "/api/v1/parameter-sets":
                self.page([p for p in [
                    {"id": "ps-det", "model_id": MODEL_ID, "name": "Демо: детерминированный", "version_no": 1,
                     "mode": "deterministic", "status": "published"},
                    {"id": "ps-mc", "model_id": MODEL_ID, "name": "Демо: Монте-Карло", "version_no": 1,
                     "mode": "monte_carlo", "status": "published", "monte_carlo_iterations": 500},
                    {"id": "ps-mc-draft", "model_id": MODEL_ID, "name": "Черновик", "version_no": 2,
                     "mode": "monte_carlo", "status": "draft", "monte_carlo_iterations": 5000},
                ] if not (state.no_mc_set and p["id"] == "ps-mc")])
            elif path == "/api/v1/auth/me":
                self.send(200, {"id": "u-demo", "username": "demo-admin", "roles": ["admin"]})
            elif m := re.fullmatch(r"/api/v1/risks/(r\d+)/assessments", path):
                items = state.assessments[m.group(1)]
                self.send(200, {"items": items, "total": len(items)})
            elif path == "/api/v1/risks":
                self.page([self.risk_read(rid) for rid in state.risks])
            elif m := re.fullmatch(r"/api/v1/risks/(r\d+)/actions", path):
                items = state.actions[m.group(1)]
                self.send(200, {"items": items, "total": len(items)})
            elif m := re.fullmatch(r"/api/v1/risks/(r\d+)", path):
                body = self.risk_read(m.group(1))
                self.send(200, body, headers=[("ETag", f'"v{body["version_no"]}"')])
            elif m := re.fullmatch(r"/api/v1/simulation-runs/([\w-]+)", path):
                run = state.runs.get(m.group(1))
                self.send(200, {k: v for k, v in run.items() if k != "financial"}) if run else self.send(404, {})
            elif m := re.fullmatch(r"/api/v1/simulation-runs/([\w-]+)/result", path):
                self.send(200, {"financial": state.runs[m.group(1)]["financial"]})
            else:
                self.send(404, {})

        def do_PATCH(self):
            if not self.authorised():
                return self.send(403, {})
            body = self.read()
            state.writes.append(("PATCH", self.path, body))
            if m := re.fullmatch(r"/api/v1/risk-actions/([\w-]+)", self.path):
                # у действия нет GET с ETag: API принимает If-Match: * (или точный ETag, который клиент не знает)
                action = next(a for items in state.actions.values() for a in items if a["id"] == m.group(1))
                if self.headers.get("If-Match") != "*":
                    return self.send(428, {"code": "resource.precondition_required"})
                action.update(body)
                return self.send(200, action)
            m = re.fullmatch(r"/api/v1/risks/(r\d+)", self.path)
            risk = state.risks[m.group(1)]
            if self.headers.get("If-Match") != f'"v{risk["version_no"]}"':
                return self.send(412, {})
            if "source_run_id" in body and body["source_run_id"] not in state.runs:
                return self.send(422, {"code": "risk.run_invalid"})
            risk.update(body)
            risk["version_no"] += 1
            self.send(200, self.risk_read(m.group(1)))

        def do_PUT(self):
            if not self.authorised():
                return self.send(403, {})
            body = self.read()
            state.writes.append(("PUT", self.path, body))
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
    monkeypatch.setenv("AEGIS_USERNAME", "demo-admin")
    monkeypatch.setenv("AEGIS_PASSWORD", "pw")
    yield state, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def run(url, *extra):
    return demo.main(["--base-url", url, "--insecure-http", "--poll-interval", "0", *extra])


def puts(state):
    return [w for w in state.writes if w[0] == "PUT"]


def test_amounts_match_contract_pattern():
    values = [s[f] for s in DATA_JSON["services"] for f in demo.SERVICE_FIELDS] + \
             [c[f] for c in DATA_JSON["control_sets"] for f in demo.CONTROL_SET_FIELDS]
    assert len(DATA_JSON["services"]) == 5
    assert sum(v is None for v in values) == 0  # все параметры заданы: статус расчёта не «неполный»
    assert all(AMOUNT.match(v) for v in values if v is not None)
    assert all(s["is_synthetic"] for s in DATA_JSON["services"]) and all(c["is_synthetic"] for c in DATA_JSON["control_sets"])
    assert "СИНТЕТИЧЕСК" in DATA_JSON["_note"]
    assert DATA_JSON["demo_runs"]["monte_carlo_iterations"] is None  # = предел опубликованного набора


def test_dry_run_writes_nothing(stand, capsys):
    state, url = stand
    assert run(url, "--dry-run") == 0
    assert state.writes == []
    out = capsys.readouterr().out
    assert "создано 6, обновлено 0, без изменений 0" in out
    assert "как у демо-рисков" in out and "будет запущен или переиспользован" in out
    assert MODEL_ID not in out and "c2" not in out and "run-" not in out  # без идентификаторов


def test_full_run_then_rerun_changes_nothing(stand, capsys):
    state, url = stand
    assert run(url) == 0
    out = capsys.readouterr().out
    assert len(puts(state)) == 6
    assert all(b["expected_row_version"] is None and b["is_synthetic"] is True for _, _, b in puts(state))
    launched = [b for m, p, b in state.writes if p == "/api/v1/simulation-runs"]
    # baseline, treated, пара Монте-Карло + повтор запуска рисков (один и тот же вход у всех четырёх -> один запуск)
    assert {(b["parameter_set_version_id"], b["control_set_id"], b.get("iterations")) for b in launched} == {
        ("ps-det", None, None), ("ps-det", "c2", None), ("ps-mc", None, 500), ("ps-mc", "c2", 500)}
    mc = {r["control_set_id"]: r["id"] for r in state.runs.values() if r["parameter_set_version_id"] == "ps-mc"}
    compared = [b for _, p, b in state.writes if p == "/api/v1/simulation-comparisons"]
    assert compared == [{"baseline_run_id": mc[None], "treated_run_id": mc["c2"], "risk_id": compared[0]["risk_id"]}]
    assert "(Монте-Карло — по среднему ущербу)" in out
    main = next(r for r in state.risks.values() if r["code"] == DATA_JSON["demo_runs"]["main_risk_code"])
    assert main["source_run_id"] == mc[None]  # ALE главного риска — по тому же запуску, что «без мер» в сравнении
    assert compared[0]["risk_id"] == main["id"]
    assert "Заметка: в детерминированном режиме" in out  # одинаковый снимок ущерба у обоих запусков в фикстуре
    det = [b for b in launched if b["parameter_set_version_id"] == "ps-det" and b["master_seed"] == 20261211]
    assert {b["scenario_version_id"] for b in launched} == {"sv1"} and len(det) == 2
    assert all(r["source_run_id"] != OLD_RUN for r in state.risks.values())
    assert "перепривязан, ALE 9 250 000 ₸" in out and "ROSI 125.00 %" in out and "окупаемость 0.39 лет" in out
    assert "Итог по рискам: перепривязано 4, без изменений 0" in out

    runs_before, links = len(state.runs), {r["id"]: r["source_run_id"] for r in state.risks.values()}
    state.writes.clear()
    assert run(url) == 0
    out = capsys.readouterr().out
    assert puts(state) == [] and not [w for w in state.writes if w[0] == "PATCH"]
    assert len(state.runs) == runs_before  # тот же ключ -> тот же запуск
    assert {r["id"]: r["source_run_id"] for r in state.risks.values()} == links
    assert "создано 0, обновлено 0, без изменений 6" in out and "перепривязано 0, без изменений 4" in out


def test_changed_parameters_give_new_runs(stand, capsys, tmp_path):
    state, url = stand
    assert run(url) == 0
    runs_before = len(state.runs)
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["services"][0]["revenue_loss_per_hour_kzt"] = "4100000"
    other = tmp_path / "fin_demo_changed.json"
    other.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run(url, "--data", str(other)) == 0
    assert len(state.runs) > runs_before
    assert "обновлено 1" in capsys.readouterr().out


def test_only_parameters_launches_nothing(stand):
    state, url = stand
    assert run(url, "--only-parameters") == 0
    assert len(puts(state)) == 6 and [w for w in state.writes if w[0] != "PUT"] == []


def test_missing_service_fails_without_writes(monkeypatch, capsys):
    state = State(service_names=["Онлайн-платежи клиентов", "Чужой сервис"])
    server = make_server(state)
    monkeypatch.setenv("AEGIS_USERNAME", "demo-admin")
    monkeypatch.setenv("AEGIS_PASSWORD", "pw")
    try:
        assert run(f"http://127.0.0.1:{server.server_address[1]}") == 1
    finally:
        server.shutdown()
        server.server_close()
    assert state.writes == []
    err = capsys.readouterr().err
    assert "Личный кабинет клиента" in err and "Доступные" in err and "Чужой сервис" in err


def test_missing_risk_fails_before_any_write(monkeypatch, capsys):
    state = State(risk_codes=["DEMO-R01"])
    server = make_server(state)
    monkeypatch.setenv("AEGIS_USERNAME", "demo-admin")
    monkeypatch.setenv("AEGIS_PASSWORD", "pw")
    try:
        assert run(f"http://127.0.0.1:{server.server_address[1]}") == 1
    finally:
        server.shutdown()
        server.server_close()
    assert state.writes == [] and "DEMO-R02" in capsys.readouterr().err


def test_credentials_only_from_environment_or_private_file(stand, monkeypatch, tmp_path, capsys):
    _, url = stand
    with pytest.raises(SystemExit):
        demo.main(["--base-url", url, "--password", "pw"])
    monkeypatch.delenv("AEGIS_PASSWORD")
    assert run(url) == 1
    assert "AEGIS_PASSWORD" in capsys.readouterr().err
    secret = tmp_path / "creds"
    secret.write_text("AEGIS_USERNAME=demo-admin\nAEGIS_PASSWORD='pw'\n", encoding="utf-8")
    secret.chmod(0o644)
    assert run(url, "--credentials-file", str(secret), "--only-parameters") == 1
    assert "chmod 600" in capsys.readouterr().err
    secret.chmod(0o600)
    assert run(url, "--credentials-file", str(secret), "--only-parameters") == 0
    monkeypatch.setenv("AEGIS_PASSWORD", "wrong")
    monkeypatch.delenv("AEGIS_USERNAME")
    assert run(url, "--only-parameters") == 1  # admin/wrong


def test_run_keys_depend_on_inputs_and_parameters():
    body = {"scenario_version_id": "a", "parameter_set_version_id": "b", "master_seed": 1}
    key = demo.run_key(body, "f1", "")
    assert key.startswith(demo.KEY_PREFIX) and 8 <= len(key) <= 128
    assert key == demo.run_key(dict(body), "f1", "")
    assert key != demo.run_key(body, "f2", "") != demo.run_key(body, "f1", "x")
    assert demo.fingerprint(DATA_JSON) == demo.fingerprint(json.loads(DATA.read_text(encoding="utf-8")))


def test_no_monte_carlo_parameter_set_fails_before_any_write(stand, capsys):
    state, url = stand
    state.no_mc_set = True
    assert run(url) == 1
    assert state.writes == []
    assert "monte_carlo" in capsys.readouterr().err


def test_skip_monte_carlo_needs_no_monte_carlo_set(stand, capsys):
    state, url = stand
    state.no_mc_set = True
    assert run(url, "--skip-monte-carlo") == 0
    out = capsys.readouterr().out
    assert "Монте-Карло: пропущен (--skip-monte-carlo)" in out
    assert "(детерминированные запуски)" in out
    assert not [b for _, _, b in state.writes if isinstance(b, dict) and b.get("iterations")]
    assert [w for w in state.writes if w[1] == "/api/v1/simulation-runs"]


def test_control_set_name_typo_fails_without_writes(stand, tmp_path, capsys):
    state, url = stand
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["demo_runs"]["control_set_name"] = "Опечатка"
    other = tmp_path / "typo.json"
    other.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run(url, "--data", str(other)) == 1
    assert state.writes == []
    err = capsys.readouterr().err
    assert "Опечатка" in err and SET_NAME in err


def test_invalid_demo_runs_numbers_fail_without_writes(stand, tmp_path, capsys):
    state, url = stand
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["demo_runs"]["monte_carlo_iterations"] = 0
    other = tmp_path / "bad.json"
    other.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run(url, "--data", str(other)) == 1
    assert state.writes == [] and "monte_carlo_iterations" in capsys.readouterr().err


@pytest.mark.parametrize("dry", [True, False])
def test_iterations_above_parameter_set_limit_fail_before_writes(stand, tmp_path, capsys, dry):
    state, url = stand
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["demo_runs"]["monte_carlo_iterations"] = 1000
    other = tmp_path / "over.json"
    other.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run(url, "--data", str(other), *(["--dry-run"] if dry else [])) == 1
    assert state.writes == []
    err = capsys.readouterr().err
    assert "больше предела" in err and "500" in err


def test_iterations_within_limit_are_used(stand, tmp_path, capsys):
    state, url = stand
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["demo_runs"]["monte_carlo_iterations"] = 200
    other = tmp_path / "ok.json"
    other.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run(url, "--data", str(other)) == 0
    launched = [b for _, p, b in state.writes if p == "/api/v1/simulation-runs"]
    assert [b["iterations"] for b in launched if b.get("iterations")] == [200, 200]
    assert "Монте-Карло, 200 итераций" in capsys.readouterr().out


def test_plain_http_refused_without_flag(stand, capsys):
    state, url = stand
    assert demo.main(["--base-url", url, "--poll-interval", "0"]) == 1
    assert "https" in capsys.readouterr().err
    assert state.writes == []


def test_missing_ca_file_fails(stand, tmp_path, capsys):
    state, url = stand
    assert run(url, "--ca-file", str(tmp_path / "нет.pem")) == 1
    assert "CA" in capsys.readouterr().err and state.writes == []


def test_failed_run_then_new_suffix_succeeds(stand, capsys):
    state, url = stand
    state.fail_runs = True
    assert run(url) == 1
    assert "--run-key-suffix" in capsys.readouterr().err
    state.fail_runs = False
    assert run(url, "--run-key-suffix", "2") == 0


def test_credentials_file_supports_export_and_comments(stand, monkeypatch, tmp_path):
    _, url = stand
    monkeypatch.delenv("AEGIS_PASSWORD")
    monkeypatch.delenv("AEGIS_USERNAME")
    secret = tmp_path / "creds"
    secret.write_text("# комментарий\n\nexport AEGIS_USERNAME=demo-admin\nexport AEGIS_PASSWORD='pw'\n", encoding="utf-8")
    secret.chmod(0o600)
    assert run(url, "--credentials-file", str(secret), "--only-parameters") == 0


# ----------------------------------------------------------------------------------- risk_story


def story_writes(state):
    return [w for w in state.writes if w[0] == "PATCH" and ("owner_user_id" in w[2] or "description" in w[2]
                                                            or w[1].startswith("/api/v1/risk-actions/"))
            or w[0] == "POST" and w[1].endswith("/assessments")]


def by_code(state, code):
    return next(r for r in state.risks.values() if r["code"] == code)


def test_story_matches_backend_bands():
    story = DATA_JSON["risk_story"]
    assert {k for k in story if not k.startswith("_")} == set(DATA_JSON["risk_codes"])
    assert all(e["owner"] == "self" for k, e in story.items() if not k.startswith("_"))
    a = story["DEMO-R04"]["assessment"]
    # backend/src/aegis_nexus/risk_engine.py: risk_band — >=17 critical, 10..16 high, 5..9 medium
    assert a["likelihood"] * a["impact"] >= 17 and a["residual_likelihood"] * a["residual_impact"] <= 9


def test_story_sets_owners_and_posts_assessment_once(stand, capsys):
    state, url = stand
    assert run(url) == 0
    assert all(r["owner_user_id"] == "u-demo" for r in state.risks.values())
    r04 = by_code(state, "DEMO-R04")
    posts = [w for w in state.writes if w[0] == "POST" and w[1].endswith("/assessments")]
    assert len(posts) == 1 and posts[0][1] == f"/api/v1/risks/{r04['id']}/assessments"
    body = posts[0][2]
    assert (body["likelihood"], body["impact"], body["residual_likelihood"], body["residual_impact"]) == (4, 5, 2, 4)
    # частоты берутся из последней оценки риска (R04 — четвёртый, i=3)
    assert body["annual_frequency"] == "4.5" and body["residual_annual_frequency"] == "4.25"
    assert state.assessments[r04["id"]][0]["inherent_band"] == "critical"
    assert "Шаг 4" in capsys.readouterr().out


def test_story_second_run_no_writes(stand, capsys):
    state, url = stand
    assert run(url) == 0
    state.writes.clear()
    assert run(url) == 0
    # повторные POST запусков идемпотентны (тот же ключ); владельцы, оценки и PATCH — без записей
    assert story_writes(state) == [] and [w for w in state.writes if w[0] in ("PATCH", "PUT")] == []
    assert "оценка без изменений" in capsys.readouterr().out
    assert len(state.assessments[by_code(state, "DEMO-R04")["id"]]) == 2


def test_story_dry_run_no_writes(stand, capsys):
    state, url = stand
    assert run(url, "--dry-run") == 0
    assert state.writes == []
    out = capsys.readouterr().out
    assert "будет назначен владелец" in out and "будет добавлена оценка 4×5=20 → 2×4=8" in out
    assert all(r["owner_user_id"] is None for r in state.risks.values())


def test_story_unknown_code_rejected_before_writes(stand, tmp_path, capsys):
    state, url = stand
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["risk_story"]["DEMO-R99"] = {"owner": "self"}
    other = tmp_path / "bad_story.json"
    other.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run(url, "--data", str(other)) == 1
    assert state.writes == [] and "DEMO-R99" in capsys.readouterr().err


def test_story_does_not_touch_main_risk_frequency(stand):
    state, url = stand
    main = by_code(state, DATA_JSON["demo_runs"]["main_risk_code"])
    before = list(state.assessments[main["id"]])
    assert run(url) == 0
    assert state.assessments[main["id"]] == before  # у DEMO-R01 нет оценки в истории — новая не добавлена
    assert main["owner_user_id"] == "u-demo"


def test_story_partial_residual_and_overgrowth_rejected(stand, tmp_path, capsys):
    state, url = stand
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["risk_story"]["DEMO-R04"]["assessment"]["residual_likelihood"] = 5
    data["risk_story"]["DEMO-R04"]["assessment"]["residual_impact"] = 5
    other = tmp_path / "bad_residual.json"
    other.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run(url, "--data", str(other)) == 1
    assert state.writes == [] and "выше исходного" in capsys.readouterr().err


# ------------------------------------------------------------------- risk_story: description and actions


def story_entry(code):
    return DATA_JSON["risk_story"][code]


def test_story_actions_and_descriptions_in_data_match_the_seed():
    seed = json.loads((ROOT / "examples" / "demo" / "demo_seed.json").read_text(encoding="utf-8"))
    seeded = {r["code"]: r for r in seed["risks"]}
    for code in DATA_JSON["risk_codes"]:
        entry = story_entry(code)
        assert entry["action"]["owner"] == "self" and re.fullmatch(r"2027-0[1-3]-\d\d", entry["action"]["due_date"])
        assert entry["action"]["due_date"] == seeded[code]["action"]["due_date"]
        if "description" in entry:
            assert entry["description"] == seeded[code]["description"]
    assert {c for c in DATA_JSON["risk_codes"] if "description" in story_entry(c)} == {"DEMO-R01", "DEMO-R04"}
    assert "ЦОД" in story_entry("DEMO-R01")["description"] and "СУБД" in story_entry("DEMO-R04")["description"]


def test_story_sets_descriptions_and_action_owner_and_due_date(stand, capsys):
    state, url = stand
    assert run(url) == 0
    assert by_code(state, "DEMO-R01")["description"] == story_entry("DEMO-R01")["description"]
    assert by_code(state, "DEMO-R04")["description"] == story_entry("DEMO-R04")["description"]
    assert by_code(state, "DEMO-R02")["description"] == OLD_DESCRIPTION  # у R02/R03 описания в файле нет
    for code in DATA_JSON["risk_codes"]:
        risk = by_code(state, code)
        [open_action] = [a for a in state.actions[risk["id"]] if a["status"] == "planned"]
        assert open_action["owner_user_id"] == "u-demo" and open_action["due_date"] == story_entry(code)["action"]["due_date"]
    assert state.actions["r0"][1]["owner_user_id"] is None and state.actions["r0"][1]["due_date"] is None  # завершённое
    out = capsys.readouterr().out
    assert "описание исправлено" in out and "у действия задано: владелец demo-admin, срок 2027-02-26" in out
    patches = [w for w in state.writes if w[0] == "PATCH" and w[1].startswith("/api/v1/risk-actions/")]
    assert len(patches) == 4 and all(set(b) == {"owner_user_id", "due_date"} for _, _, b in patches)


def test_story_second_run_writes_nothing_for_descriptions_and_actions(stand, capsys):
    state, url = stand
    assert run(url) == 0
    state.writes.clear()
    capsys.readouterr()
    assert run(url) == 0
    assert story_writes(state) == [] and [w for w in state.writes if w[0] in ("PATCH", "PUT")] == []
    out = capsys.readouterr().out
    assert "описание без изменений" in out and "действие, владелец и срок без изменений" in out


def test_story_partial_action_is_completed_only_where_needed(stand):
    state, url = stand
    state.actions["r1"][0].update(owner_user_id="u-demo")  # владелец уже есть — пишется только срок
    assert run(url) == 0
    patch = next(b for m, p, b in state.writes if p == "/api/v1/risk-actions/a-r1")
    assert patch == {"due_date": story_entry("DEMO-R02")["action"]["due_date"]}


def test_story_dry_run_prints_plan_for_descriptions_and_actions(stand, capsys):
    state, url = stand
    assert run(url, "--dry-run") == 0
    assert state.writes == []
    out = capsys.readouterr().out
    assert "будет исправлено описание" in out
    assert "у действия будет задано: владелец demo-admin, срок 2027-01-29 (dry-run, запись не выполнена)" in out
    assert all(a["owner_user_id"] is None for items in state.actions.values() for a in items)


@pytest.mark.parametrize("patch, needle", [
    ({"action": {"due_date": "2027-13-01"}}, "2027-13-01"),
    ({"action": {"due_date": "27.02.2027"}}, "27.02.2027"),
    ({"action": {"due_date": 20270226}}, "due_date"),
    ({"action": {"owner": "bob"}}, "action.owner"),
    ({"action": {}}, "risk_story.DEMO-R02.action"),
    ({"action": {"status": "completed"}}, "risk_story.DEMO-R02.action"),
    ({"description": ""}, "description"),
    ({"description": "x" * 5001}, "description"),
    ({"description": 5}, "description"),
])
def test_story_invalid_description_or_action_rejected_before_writes(stand, tmp_path, capsys, patch, needle):
    state, url = stand
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["risk_story"]["DEMO-R02"].update(patch)
    other = tmp_path / "bad_story_action.json"
    other.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run(url, "--data", str(other)) == 1
    assert state.writes == [] and needle in capsys.readouterr().err
