"""scripts/demo_seed.py: идемпотентное наполнение чистого стенда синтетическим демо.

HTTP: фейковый сервер на http.server в потоке (только синтетические данные, без БД и без сети).
Фейк повторяет то, на что опирается скрипт: cookie + CSRF, импорт (multipart) -> validate -> commit, модель
draft -> validating -> published с If-Match, версии сценариев/параметров/мер с публикацией через If-Match,
Idempotency-Key запусков, счётчики оценок и действий у рисков. Данные проверяются и настоящим кодом
импорта и движком моделирования из backend/src.
"""

from __future__ import annotations

import copy
from datetime import date
from decimal import Decimal
import importlib.util
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "demo_seed.py"
DATA = ROOT / "examples" / "demo" / "demo_seed.json"
FIN_DATA = ROOT / "examples" / "fin" / "demo_financials.json"

pytestmark = pytest.mark.skipif(not SCRIPT.is_file() or not DATA.is_file(),
                                reason="repository checkout only (scripts/ and examples/ are not in the API image)")


def load():
    spec = importlib.util.spec_from_file_location("demo_seed", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


seed = load()
SRC = ROOT / "backend" / "src"
if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.append(str(SRC))  # настоящий код импорта и движка; в установленном окружении уже доступен
DATA_JSON = json.loads(DATA.read_text(encoding="utf-8"))
INFRA = DATA_JSON["infrastructure"]
MODEL_NAME = INFRA["model"]["name"]


# ------------------------------------------------------------------------------------- data file


def test_data_file_is_a_valid_import_package_with_the_expected_shape():
    from aegis_nexus.import_validation import ImportEnvelope, validate_envelope

    report = validate_envelope(ImportEnvelope.model_validate(INFRA))
    assert report["status"] == "valid", report
    summary = report["summary"]
    assert (summary["components"], summary["dependencies"], summary["business_services"]) == (32, 51, 5)
    assert sum(c["criticality"] == "critical" for c in INFRA["components"]) == 15
    assert "AEGIS-DEMO-INFRA-1.0" in INFRA["model"]["description"]
    assert "СИНТЕТИЧЕСК" in DATA_JSON["_note"] and "синтетическая" in INFRA["model"]["description"].lower()


@pytest.mark.skipif(not FIN_DATA.is_file(), reason="needs examples/fin")
def test_names_match_what_fin_demo_parameters_looks_up():
    fin = json.loads(FIN_DATA.read_text(encoding="utf-8"))
    assert INFRA["model"]["name"] == fin["model_name"]
    assert {s["name"] for s in INFRA["business_services"]} == {s["name"] for s in fin["services"]}
    assert {c["name"] for c in DATA_JSON["control_sets"]} == {c["name"] for c in fin["control_sets"]}
    assert [r["code"] for r in DATA_JSON["risks"]] == fin["risk_codes"]
    assert DATA_JSON["risks"][0]["scenario"] in {s["name"] for s in DATA_JSON["scenarios"]}


def test_scenarios_parameters_controls_and_risks_follow_the_demo_description():
    seeds = {s["name"]: {x["component"]: (x["initial_state"], x["initial_failure_probability"]) for x in s["seeds"]}
             for s in DATA_JSON["scenarios"]}
    assert seeds["Демо: шифровальщик в СУБД ядра"] == {"db-core-1": ("failed", "0.7"), "db-core-2": ("degraded", "0.4")}
    assert seeds["Демо: атака на шлюз банка-эквайера"] == {"ext-bank-gw": ("failed", "0.5")}
    assert seeds["Демо: компрометация периметра"] == {"edge-fw-1": ("failed", "0.6")}
    assert seeds["Демо: отказ электропитания ЦОД"] == {"inf-power": ("failed", "0.3")}
    sets = {p["name"]: p for p in DATA_JSON["parameter_sets"]}
    mc = sets["Демо: Монте-Карло 500 итераций"]
    det = sets["Демо: детерминированный расчёт"]
    assert (mc["mode"], mc["max_steps"], mc["step_duration_minutes"], mc["monte_carlo_iterations"]) == \
        ("monte_carlo", 12, "15", 500)
    assert (det["mode"], det["max_steps"], det["step_duration_minutes"]) == ("deterministic", 12, "15")
    effects = DATA_JSON["control_sets"][0]["effects"]
    assert DATA_JSON["control_sets"][0]["name"] == "Демо: базовый набор мер защиты"
    assert sorted(e["multiplier"] for e in effects) == ["0.3", "0.3", "0.3", "0.4", "0.5"]
    assert {e["parameter_name"] for e in effects} == {"failure_probability_multiplier"}
    risks = DATA_JSON["risks"]
    assert [r["code"] for r in risks] == ["DEMO-R01", "DEMO-R02", "DEMO-R03", "DEMO-R04"]
    # исходные (самые ранние) оценки со стенда; поздняя критическая оценка DEMO-R04 добавляется fin_demo_parameters.py
    scores = {"DEMO-R01": (2, 5, 1, 5), "DEMO-R02": (4, 3, 2, 3), "DEMO-R03": (3, 4, 2, 4), "DEMO-R04": (4, 4, 2, 4)}
    for r in risks:
        a = r["assessment"]
        assert (a["likelihood"], a["impact"], a["residual_likelihood"], a["residual_impact"]) == scores[r["code"]]
        assert r["action"]["action_type"] == "mitigate" and r["category"] in seed_categories()


def test_demo_actions_have_owner_and_due_date():
    due = {r["code"]: r["action"]["due_date"] for r in DATA_JSON["risks"]}
    assert all(r["action"]["owner"] == "self" for r in DATA_JSON["risks"])
    assert len(set(due.values())) == 4 and all("2027-01-01" <= d <= "2027-03-31" for d in due.values())
    assert all(date.fromisoformat(d) for d in due.values())
    # регистр аббревиатур в описаниях рисков (в названии сценария — ЦОД и СУБД)
    text = " ".join(r["description"] for r in DATA_JSON["risks"])
    assert "«Демо: отказ электропитания ЦОД»" in text and "«Демо: шифровальщик в СУБД ядра»" in text
    assert "цод" not in text and "субд" not in text


def seed_categories():
    return {"cyber", "availability", "confidentiality", "integrity", "third_party", "compliance", "operational"}


def test_deterministic_cascade_reaches_the_documented_number_of_assets():
    from aegis_nexus.simulation_engine import run_deterministic

    components = [{"id": c["external_key"], "criticality": c["criticality"]} for c in INFRA["components"]]
    dependencies = [{"id": i, **d} for i, d in enumerate(INFRA["dependencies"])]
    expected = {"Демо: отказ электропитания ЦОД": 20, "Демо: компрометация периметра": 3,
                "Демо: атака на шлюз банка-эквайера": 4, "Демо: шифровальщик в СУБД ядра": 5}
    for scenario in DATA_JSON["scenarios"]:
        seeds = [{"component_id": s["component"], "initial_state": s["initial_state"], "start_step": s["start_step"]}
                 for s in scenario["seeds"]]
        result = run_deterministic(components=components, dependencies=dependencies, seeds=seeds, recoveries=[],
                                   services=[], service_components=[], max_steps=12,
                                   step_duration_minutes=Decimal("15"))
        affected = [c for c in result["component_results"] if c["first_impact_step"] is not None]
        assert len(affected) == expected[scenario["name"]], scenario["name"]


# ------------------------------------------------------------------------------------- fake stand


class State:
    def __init__(self):
        self.writes: list[tuple[str, str, dict | None]] = []
        self.models: dict[str, dict] = {}
        self.components: dict[str, list[dict]] = {}
        self.uploads: dict[str, dict] = {}
        self.scenarios: list[dict] = []
        self.param_sets: list[dict] = []
        self.controls: list[dict] = []
        self.control_sets: list[dict] = []
        self.runs: dict[str, dict] = {}
        self.keys: dict[str, str] = {}
        self.risks: dict[str, dict] = {}
        self.risk_assessments: dict[str, list[dict]] = {}
        self.risk_actions: dict[str, list[dict]] = {}
        self.assessments: list[tuple[str, dict]] = []
        self.actions: list[tuple[str, dict]] = []
        self.fail_once: str | None = None  # подстрока пути, на которой один раз ответить 500

    def count(self, method, path_re):
        return len([w for w in self.writes if w[0] == method and re.fullmatch(path_re, w[1])])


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

        def raw_body(self):
            return self.rfile.read(int(self.headers.get("Content-Length", 0)))

        def authorised(self):
            return self.headers.get("X-CSRF-Token") == "tok" and "aegis_session=abc" in self.headers.get("Cookie", "")

        def page(self, items):
            self.send(200, {"items": items, "total": len(items), "limit": 200, "offset": 0})

        def injected_failure(self):
            if state.fail_once and state.fail_once in self.path:
                state.fail_once = None
                self.send(500, {})
                return True
            return False

        def need_if_match(self):
            if not self.headers.get("If-Match"):
                self.send(428, {"code": "resource.precondition_required"})
                return False
            return True

        def do_POST(self):
            raw = self.raw_body()
            if self.path == "/api/v1/auth/login":
                body = json.loads(raw.decode())
                if body.get("password") == "pw" and body.get("username") == "demo-admin":
                    return self.send(204, headers=[("Set-Cookie", "aegis_session=abc; Path=/"),
                                                   ("Set-Cookie", "aegis_csrf=tok; Path=/")])
                return self.send(401, {})
            if not self.authorised():
                return self.send(403, {})
            if self.path == "/api/v1/imports":
                assert self.headers["Content-Type"].startswith("multipart/form-data; boundary=")
                content = raw.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n--", 1)[0]
                state.writes.append(("POST", self.path, {"upload": True}))
                state.uploads["imp1"] = json.loads(content.decode("utf-8"))
                return self.send(201, {"import_id": "imp1", "format": "json", "status": "uploaded"})
            body = json.loads(raw.decode()) if raw else None
            state.writes.append(("POST", self.path, body))
            if self.injected_failure():
                return None
            if self.path == "/api/v1/imports/imp1/validate":
                return self.send(202, {"import_id": "imp1", "status": "valid", "validation_status": "valid",
                                       "issue_count": 0})
            if self.path == "/api/v1/imports/imp1/commit":
                envelope = state.uploads["imp1"]
                model_id = f"m{len(state.models) + 1}"
                state.models[model_id] = {"id": model_id, "name": envelope["model"]["name"], "version_no": 1,
                                          "status": "draft", "description": envelope["model"]["description"]}
                state.components[model_id] = [{"id": f"c-{c['external_key']}", **c} for c in envelope["components"]]
                return self.send(201, {"import_id": "imp1", "model_id": model_id, "model_status": "draft",
                                       "model_url": f"/api/v1/models/{model_id}"})
            if m := re.fullmatch(r"/api/v1/models/(m\d+)/(validate|submit|publish)", self.path):
                model = state.models[m.group(1)]
                step = m.group(2)
                if step == "validate":
                    return self.send(200, {"status": "valid", "issues": []}, headers=[("ETag", '"e-validate"')])
                if not self.need_if_match():
                    return None
                wanted, new = ("draft", "validating") if step == "submit" else ("validating", "published")
                if model["status"] != wanted:
                    return self.send(409, {"code": "model.not_submitted"})
                model["status"] = new
                return self.send(200, model, headers=[("ETag", f'"e-{new}"')])
            if self.path == "/api/v1/scenarios":
                n = len(state.scenarios) + 1
                version = {"scenario_id": f"sc{n}", "version_id": f"sv{n}", "model_id": body["model_id"],
                           "name": body["name"], "version_no": 1, "status": "draft",
                           "description": body.get("description"), "seeds": body["seeds"],
                           "recoveries": body.get("recoveries", []),
                           "common_cause_events": body.get("common_cause_events", [])}
                state.scenarios.append(version)
                return self.send(201, version, headers=[("ETag", f'"s{n}"')])
            if m := re.fullmatch(r"/api/v1/scenarios/(sc\d+)/versions/(sv\d+)/publish", self.path):
                if not self.need_if_match():
                    return None
                next(s for s in state.scenarios if s["version_id"] == m.group(2))["status"] = "published"
                return self.send(200, {})
            if self.path == "/api/v1/parameter-sets":
                item = {"id": f"ps{len(state.param_sets) + 1}", "version_no": 1, "status": "draft",
                        "monte_carlo_iterations": None, **body}
                state.param_sets.append(item)
                return self.send(201, item, headers=[("ETag", '"p"')])
            if m := re.fullmatch(r"/api/v1/parameter-sets/(ps\d+)/publish", self.path):
                if not self.need_if_match():
                    return None
                next(p for p in state.param_sets if p["id"] == m.group(1))["status"] = "published"
                return self.send(200, {})
            if self.path == "/api/v1/protective-controls":
                item = {"id": f"pc{len(state.controls) + 1}", "version_no": 1, "status": "draft", **body}
                state.controls.append(item)
                return self.send(201, item, headers=[("ETag", '"c"')])
            if m := re.fullmatch(r"/api/v1/protective-controls/(pc\d+)/publish", self.path):
                if not self.need_if_match():
                    return None
                next(c for c in state.controls if c["id"] == m.group(1))["status"] = "published"
                return self.send(200, {})
            if self.path == "/api/v1/control-sets":
                assert state.models[body["model_id"]]["status"] == "published"
                published = {c["id"] for c in state.controls if c["status"] == "published"}
                assert all(e["protective_control_id"] in published for e in body["effects"])
                item = {"id": f"cs{len(state.control_sets) + 1}", "version_no": 1, "status": "draft", **body}
                state.control_sets.append(item)
                return self.send(201, item, headers=[("ETag", '"cs"')])
            if m := re.fullmatch(r"/api/v1/control-sets/(cs\d+)/publish", self.path):
                if not self.need_if_match():
                    return None
                next(c for c in state.control_sets if c["id"] == m.group(1))["status"] = "published"
                return self.send(200, {})
            if self.path == "/api/v1/simulation-runs":
                key = self.headers.get("Idempotency-Key", "")
                if not 8 <= len(key) <= 128:
                    return self.send(422, {"code": "idempotency.key_required"})
                if key not in state.keys:
                    run_id = f"run-{len(state.runs) + 1}"
                    state.runs[run_id] = {"id": run_id, "status": "completed", **body}
                    state.keys[key] = run_id
                return self.send(202, {"run_id": state.keys[key], "status": "queued"})
            if self.path == "/api/v1/risks":
                if body["code"] in {r["code"] for r in state.risks.values()}:
                    return self.send(409, {"code": "risk.duplicate"})
                assert body["source_run_id"] in state.runs
                rid = f"r{len(state.risks) + 1}"
                state.risks[rid] = {"id": rid, "assessment_count": 0, "action_count": 0, **body}
                return self.send(201, state.risks[rid])
            if m := re.fullmatch(r"/api/v1/risks/(r\d+)/assessments", self.path):
                state.assessments.append((m.group(1), body))
                state.risk_assessments.setdefault(m.group(1), []).insert(0, {"id": "a", **body})
                state.risks[m.group(1)]["assessment_count"] += 1
                return self.send(201, {"id": "a"})
            if m := re.fullmatch(r"/api/v1/risks/(r\d+)/actions", self.path):
                state.actions.append((m.group(1), body))
                state.risk_actions.setdefault(m.group(1), []).insert(
                    0, {"id": "x", "created_at": f"2026-12-0{len(state.actions)}T00:00:00Z", **body})
                state.risks[m.group(1)]["action_count"] += 1
                return self.send(201, {"id": "x"})
            return self.send(404, {})

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/api/v1/models":
                self.page(list(state.models.values()))
            elif m := re.fullmatch(r"/api/v1/models/(m\d+)/components", path):
                self.page(state.components[m.group(1)])
            elif path == "/api/v1/scenarios":
                self.page(state.scenarios)
            elif m := re.fullmatch(r"/api/v1/scenarios/(sc\d+)/versions/(sv\d+)", path):
                self.send(200, next(s for s in state.scenarios if s["version_id"] == m.group(2)))
            elif m := re.fullmatch(r"/api/v1/models/(m\d+)", path):
                self.send(200, state.models[m.group(1)])
            elif m := re.fullmatch(r"/api/v1/models/(m\d+)/dependencies", path):
                deps = state.uploads["imp1"]["dependencies"]
                self.page([{"id": f"d{i}", "provider_id": f"c-{d['provider_id']}", "dependent_id": f"c-{d['dependent_id']}",
                            "dependency_type": d["dependency_type"], "weight": f"{d['weight']:.4f}",
                            "propagation_probability": f"{d['propagation_probability']:.4f}",
                            "delay_steps": d["delay_steps"]} for i, d in enumerate(deps)])
            elif m := re.fullmatch(r"/api/v1/models/(m\d+)/business-services", path):
                env = state.uploads["imp1"]
                self.page([{**s, "id": f"s-{s['external_key']}", "components": [
                    {"component_id": f"c-{sc['component_id']}", "mandatory": sc["mandatory"], "weight": f"{sc['weight']:.4f}"}
                    for sc in env["service_components"] if sc["service_id"] == s["external_key"]]}
                    for s in env["business_services"]])
            elif m := re.fullmatch(r"/api/v1/models/(m\d+)/components/c-([\w-]+)/provenance", path):
                self.send(200, {"items": [p for p in state.uploads["imp1"]["provenance"] if p["entity_key"] == m.group(2)]})
            elif m := re.fullmatch(r"/api/v1/control-sets/(cs\d+)/effects", path):
                cs = next(c for c in state.control_sets if c["id"] == m.group(1))
                self.send(200, {"items": [{**e, "multiplier": f"{float(e['multiplier']):.4f}"} for e in cs["effects"]],
                                "total": len(cs["effects"])})
            elif m := re.fullmatch(r"/api/v1/risks/(r\d+)/(assessments|actions)", path):
                src = state.risk_assessments if m.group(2) == "assessments" else state.risk_actions
                items = src.get(m.group(1), [])
                self.send(200, {"items": items, "total": len(items)})
            elif path == "/api/v1/parameter-sets":
                self.page(state.param_sets)
            elif path == "/api/v1/protective-controls":
                self.page([c for c in state.controls if c["status"] == "published"])  # как в API: только опубликованные
            elif path == "/api/v1/control-sets":
                self.page(state.control_sets)
            elif path == "/api/v1/auth/me":
                self.send(200, {"id": "u-demo", "username": "demo-admin", "roles": ["admin"]})
            elif path == "/api/v1/risks":
                self.page(list(state.risks.values()))
            elif m := re.fullmatch(r"/api/v1/simulation-runs/([\w-]+)", path):
                self.send(200, state.runs[m.group(1)])
            else:
                self.send(404, {})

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
    return seed.main(["--base-url", url, "--insecure-http", "--poll-interval", "0", *extra])


# ------------------------------------------------------------------------------------- scenarios of use


def test_fresh_stand_gets_everything_in_order(stand, capsys):
    state, url = stand
    assert run(url) == 0
    out = capsys.readouterr().out
    paths = [p for _, p, _ in state.writes]

    def first(prefix):
        return next(i for i, p in enumerate(paths) if p.startswith(prefix))

    order = ["/api/v1/imports", "/api/v1/models/m1/submit", "/api/v1/models/m1/publish", "/api/v1/scenarios",
             "/api/v1/parameter-sets", "/api/v1/protective-controls", "/api/v1/control-sets",
             "/api/v1/simulation-runs", "/api/v1/risks"]
    positions = [first(p) for p in order]
    assert positions == sorted(positions)
    assert paths[:4] == ["/api/v1/imports", "/api/v1/imports/imp1/validate", "/api/v1/imports/imp1/commit",
                         "/api/v1/models/m1/validate"]

    assert state.uploads["imp1"] == INFRA and state.models["m1"]["status"] == "published"
    assert len(state.components["m1"]) == 32
    assert [(s["name"], s["status"]) for s in state.scenarios] == [(s["name"], "published") for s in DATA_JSON["scenarios"]]
    comp = {c["external_key"]: c["id"] for c in state.components["m1"]}
    ransomware = state.scenarios[0]
    assert {s["component_id"]: (s["initial_state"], s["initial_failure_probability"]) for s in ransomware["seeds"]} == \
        {comp["db-core-1"]: ("failed", "0.7"), comp["db-core-2"]: ("degraded", "0.4")}
    assert {(p["name"], p["mode"], p["status"]) for p in state.param_sets} == {
        ("Демо: Монте-Карло 500 итераций", "monte_carlo", "published"),
        ("Демо: детерминированный расчёт", "deterministic", "published")}
    mc = next(p for p in state.param_sets if p["mode"] == "monte_carlo")
    assert (mc["max_steps"], mc["step_duration_minutes"], mc["monte_carlo_iterations"]) == (12, "15", 500)
    sent = [b for m, path, b in state.writes if path == "/api/v1/parameter-sets"]
    assert all("monte_carlo_iterations" not in b for b in sent if b["mode"] == "deterministic")
    assert len(state.controls) == 4 and all(c["status"] == "published" for c in state.controls)
    [control_set] = state.control_sets
    assert control_set["status"] == "published" and len(control_set["effects"]) == 5
    assert sorted(e["multiplier"] for e in control_set["effects"]) == ["0.3", "0.3", "0.3", "0.4", "0.5"]

    assert sorted(r["code"] for r in state.risks.values()) == ["DEMO-R01", "DEMO-R02", "DEMO-R03", "DEMO-R04"]
    assert len(state.runs) == 4 and all(r["iterations"] == 500 and r["control_set_id"] is None for r in state.runs.values())
    assert all(r["assessment_count"] == 1 and r["action_count"] == 1 for r in state.risks.values())
    assert all(r["source_run_id"] in state.runs and r["model_id"] == "m1" for r in state.risks.values())
    assert len(state.assessments) == 4 and len(state.actions) == 4
    assert "Итог: создано" in out and "fin_demo_parameters.py" in out
    assert "m1" not in out and "run-" not in out  # без идентификаторов


def test_seeded_actions_get_owner_and_due_date(stand):
    state, url = stand
    assert run(url) == 0
    assert len(state.actions) == 4
    by_risk = {state.risks[rid]["code"]: body for rid, body in state.actions}
    for item in DATA_JSON["risks"]:
        body = by_risk[item["code"]]
        assert body["owner_user_id"] == "u-demo" and body["due_date"] == item["action"]["due_date"]
        assert "owner" not in body  # «self» в API не передаётся


def test_action_without_owner_and_date_is_posted_as_before(stand, tmp_path):
    state, url = stand
    data = json.loads(DATA.read_text(encoding="utf-8"))
    for r in data["risks"]:
        r["action"] = {k: v for k, v in r["action"].items() if k not in ("owner", "due_date")}
    other = tmp_path / "plain_actions.json"
    other.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run(url, "--data", str(other)) == 0
    assert all(set(b) == {"action_type", "title", "description"} for _, b in state.actions)


@pytest.mark.parametrize("patch, needle", [({"due_date": "2027-02-30"}, "2027-02-30"),
                                           ({"due_date": "26.02.2027"}, "26.02.2027"),
                                           ({"due_date": 20270226}, "due_date"),
                                           ({"owner": "someone"}, "action.owner")])
def test_invalid_action_owner_or_date_fails_without_writes(stand, tmp_path, capsys, patch, needle):
    state, url = stand
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["risks"][0]["action"].update(patch)
    other = tmp_path / "bad_action.json"
    other.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run(url, "--data", str(other)) == 1
    assert state.writes == [] and needle in capsys.readouterr().err


def test_second_run_writes_nothing(stand, capsys):
    state, url = stand
    assert run(url) == 0
    snapshot = copy.deepcopy((state.models, state.scenarios, state.param_sets, state.controls, state.control_sets,
                              state.risks, len(state.runs)))
    state.writes.clear()
    capsys.readouterr()
    assert run(url) == 0
    assert state.writes == []
    assert copy.deepcopy((state.models, state.scenarios, state.param_sets, state.controls, state.control_sets,
                          state.risks, len(state.runs))) == snapshot
    assert "Итог: создано 0, без изменений 16" in capsys.readouterr().out


def test_dry_run_writes_nothing_on_a_fresh_stand(stand, capsys):
    state, url = stand
    assert run(url, "--dry-run") == 0
    assert state.writes == [] and state.models == {}
    out = capsys.readouterr().out
    assert "План (dry-run): создано 16" in out and "dry-run, запись не выполнена" in out
    assert "fin_demo_parameters" not in out


def test_dry_run_after_full_seed_reports_no_changes(stand, capsys):
    state, url = stand
    assert run(url) == 0
    state.writes.clear()
    capsys.readouterr()
    assert run(url, "--dry-run") == 0
    assert state.writes == []
    assert "План (dry-run): создано 0, без изменений 16" in capsys.readouterr().out


def test_failed_step_resumes_without_duplicates(stand, capsys):
    state, url = stand
    state.fail_once = "/api/v1/control-sets"  # сбой при создании набора мер: меры уже опубликованы
    assert run(url) == 1
    assert "HTTP 500" in capsys.readouterr().err
    assert state.models["m1"]["status"] == "published" and len(state.scenarios) == 4 and len(state.controls) == 4
    assert state.control_sets == [] and state.risks == {}

    assert run(url) == 0
    assert len(state.models) == 1 and len(state.scenarios) == 4 and len(state.param_sets) == 2
    assert len(state.controls) == 4 and len(state.control_sets) == 1 and len(state.risks) == 4
    assert state.count("POST", "/api/v1/imports") == 1  # модель второй раз не импортировалась
    state.writes.clear()
    assert run(url) == 0 and state.writes == []


def test_unpublished_leftovers_are_published_not_recreated(stand):
    state, url = stand
    state.fail_once = "/api/v1/scenarios/sc2/versions/sv2/publish"
    assert run(url) == 1
    assert [s["status"] for s in state.scenarios] == ["published", "draft"]
    assert run(url) == 0
    assert len(state.scenarios) == 4 and all(s["status"] == "published" for s in state.scenarios)
    assert state.count("POST", "/api/v1/scenarios") == 4  # черновик 2 дополнен публикацией, не создан заново


def test_submitted_model_is_only_published(stand):
    state, url = stand
    state.fail_once = "/publish"  # модель уже в статусе validating, но не опубликована
    assert run(url) == 1
    assert state.models["m1"]["status"] == "validating"
    state.writes.clear()
    assert run(url) == 0
    assert state.count("POST", "/api/v1/imports") == 0 and state.count("POST", "/api/v1/models/m1/publish") == 1
    assert state.count("POST", "/api/v1/models/m1/submit") == 0


def test_risk_without_assessment_or_action_is_topped_up(stand):
    state, url = stand
    assert run(url) == 0
    victim = next(r for r in state.risks.values() if r["code"] == "DEMO-R03")
    victim["assessment_count"] = 0
    victim["action_count"] = 0
    state.writes.clear()
    assert run(url) == 0
    assert [w[1] for w in state.writes] == [f"/api/v1/risks/{victim['id']}/assessments",
                                            f"/api/v1/risks/{victim['id']}/actions"]


def test_data_file_with_unknown_reference_fails_without_writes(stand, tmp_path, capsys):
    state, url = stand
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["control_sets"][0]["effects"][0]["component"] = "no-such-component"
    other = tmp_path / "bad.json"
    other.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert run(url, "--data", str(other)) == 1
    assert state.writes == []
    assert "no-such-component" in capsys.readouterr().err


def test_requires_password_and_https(monkeypatch, capsys):
    monkeypatch.delenv("AEGIS_PASSWORD", raising=False)
    assert seed.main(["--base-url", "https://stand.example"]) == 1
    assert "AEGIS_PASSWORD" in capsys.readouterr().err
    monkeypatch.setenv("AEGIS_PASSWORD", "pw")
    assert seed.main(["--base-url", "http://stand.example"]) == 1
    assert "https://" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform == "win32", reason="chmod 0600 не проверяется на Windows")
def test_credentials_file_must_be_private(stand, tmp_path, monkeypatch, capsys):
    state, url = stand
    monkeypatch.delenv("AEGIS_PASSWORD")
    secret = tmp_path / "creds"
    secret.write_text("export AEGIS_USERNAME=demo-admin\nAEGIS_PASSWORD='pw'\n", encoding="utf-8")
    secret.chmod(0o644)
    assert run(url, "--credentials-file", str(secret), "--dry-run") == 1
    assert "chmod 600" in capsys.readouterr().err
    secret.chmod(0o600)
    assert run(url, "--credentials-file", str(secret), "--dry-run") == 0
    assert state.writes == []


# ------------------------------------------------------------------------------------- export


def canon(data):
    """Данные без служебных ключей, списки отсортированы: порядок выдачи API не важен."""
    data = copy.deepcopy(data)
    data.pop("_exported", None)
    for s in data["scenarios"]:
        s.setdefault("recoveries", [])
        s.setdefault("common_cause_events", [])

    def srt(x):
        if isinstance(x, dict):
            return {k: srt(v) for k, v in x.items()}
        if isinstance(x, list):
            return sorted((srt(i) for i in x), key=lambda i: json.dumps(i, sort_keys=True, ensure_ascii=False))
        return x
    risks = data.pop("risks")
    return srt(data), risks  # риски сохраняют порядок кодов


def export_to(url, path, *extra):
    return run(url, "--export", "--output", str(path), *extra)


def test_export_is_read_only_and_reproduces_the_data_file(stand, tmp_path, capsys):
    state, url = stand
    assert run(url) == 0
    state.writes.clear()
    capsys.readouterr()
    out = tmp_path / "exported.json"
    assert export_to(url, out) == 0
    assert state.writes == []  # ни одного не-GET запроса (вход в систему POST-ом не считается записью)
    text = capsys.readouterr().out
    assert "компонентов: 32 -> 32" in text and "связей: 51 -> 51" in text and "сервисов: 5 -> 5" in text
    assert "убрано 0, добавлено 0" in text
    exported = json.loads(out.read_text(encoding="utf-8"))
    assert canon(exported) == canon(DATA_JSON)
    assert "СИНТЕТИЧЕСК" in exported["_note"]
    dump = out.read_text(encoding="utf-8")
    for forbidden in ("organization_id", "created_by", "owner_user_id", "created_at", "updated_at", "version_id"):
        assert forbidden not in dump


def test_export_refuses_to_overwrite_without_force(stand, tmp_path):
    state, url = stand
    assert run(url) == 0
    out = tmp_path / "exported.json"
    out.write_text("{}", encoding="utf-8")
    assert export_to(url, out) == 1 and out.read_text(encoding="utf-8") == "{}"
    assert export_to(url, out, "--force") == 0 and json.loads(out.read_text(encoding="utf-8"))["infrastructure"]


def test_export_requires_output_and_published_objects(stand, tmp_path, capsys):
    state, url = stand
    assert run(url, "--export") == 1 and "--output" in capsys.readouterr().err
    assert export_to(url, tmp_path / "x.json") == 1  # на пустом стенде нечего выгружать
    assert not (tmp_path / "x.json").exists() and state.writes == []


def test_export_then_seed_round_trip_gives_the_same_objects(stand, tmp_path, monkeypatch):
    state, url = stand
    assert run(url) == 0
    out = tmp_path / "exported.json"
    assert export_to(url, out) == 0

    second = State()
    server = make_server(second)
    try:
        url2 = f"http://127.0.0.1:{server.server_address[1]}"
        assert run(url2, "--data", str(out)) == 0
    finally:
        server.shutdown()
        server.server_close()
    wrap = lambda up: {"infrastructure": up, "scenarios": [], "risks": []}  # noqa: E731
    assert canon(wrap(second.uploads["imp1"]))[0] == canon(wrap(state.uploads["imp1"]))[0]
    strip = lambda items: [{k: v for k, v in i.items() if k not in ("id", "scenario_id", "version_id", "model_id")}  # noqa: E731
                           for i in items]
    assert strip(second.scenarios) == strip(state.scenarios)
    assert strip(second.param_sets) == strip(state.param_sets)
    assert sorted((c["name"], c["control_type"], c["description"]) for c in second.controls) == \
        sorted((c["name"], c["control_type"], c["description"]) for c in state.controls)
    assert sorted((e["multiplier"], e["target_id"]) for e in second.control_sets[0]["effects"]) == \
        sorted((e["multiplier"], e["target_id"]) for e in state.control_sets[0]["effects"])
    assert [(r["code"], r["title"], r["category"], r["description"]) for r in second.risks.values()] == \
        [(r["code"], r["title"], r["category"], r["description"]) for r in state.risks.values()]
    assert [b for _, b in second.assessments] == [b for _, b in state.assessments]
    assert [b for _, b in second.actions] == [b for _, b in state.actions]
    assert all(b["owner_user_id"] == "u-demo" and b["due_date"] for _, b in second.actions)
    assert all(r["action"]["owner"] == "self" and r["action"]["due_date"] for r in json.loads(out.read_text(encoding="utf-8"))["risks"])


def test_export_omits_foreign_action_owner(stand, tmp_path):
    state, url = stand
    assert run(url) == 0
    for actions in state.risk_actions.values():
        actions[0]["owner_user_id"] = "u-other"
    out = tmp_path / "exported.json"
    assert export_to(url, out) == 0
    risks = json.loads(out.read_text(encoding="utf-8"))["risks"]
    assert all("owner" not in r["action"] and r["action"]["due_date"] for r in risks)
