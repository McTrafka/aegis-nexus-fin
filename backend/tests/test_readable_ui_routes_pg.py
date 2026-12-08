"""0.22.0 read-only routes on a real PostgreSQL: business services of a model, protective controls,
control-set effects and a published scenario version (synthetic pilot data only).

Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection (CI: PostgreSQL 17).
"""

from __future__ import annotations

import os
from pathlib import Path
import secrets
from uuid import uuid4

import pytest

PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = [
    "0001_foundation/0001_foundation.up.sql", "0002_simulation/0002_simulation.up.sql", "0002_ml_foundation.sql",
    "0003_risk_response.sql", "0004_migration_registry_repair.sql", "0005_external_ml_dataset_foundation.sql",
    "0006_external_dataset_validation_jobs.sql", "0007_dataset_privacy_quality_provenance.sql",
    "0008_external_dataset_approval.sql", "0009_external_training_mapping.sql", "0010_external_mapping_continuous_target.sql",
    "0011_external_dataset_reprofiling.sql", "0012_external_training_prep_worker.sql", "0013_security_definer_hardening.sql",
    "0014_security_definer_owner_hardening.sql", "0015_dataset_use_infrastructure_import.sql",
    "0016_import_dataset_commit_guard.sql", "0017_experimental_external_training.sql", "0018_financial_parameters.sql",
]
PASSWORD = "it-" + secrets.token_hex(12)
APP_PASSWORD = "app-" + secrets.token_hex(8)
FIXTURE = ROOT / "examples" / "pilot" / "pilot_infrastructure.json"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    db_name = "aegis_ui_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{APP_PASSWORD}'")
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in MIGRATIONS:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))

    work = tmp_path_factory.mktemp("readable-ui")
    (work / "db_password").write_text(APP_PASSWORD, encoding="utf-8")
    (work / "fingerprint_key").write_bytes(secrets.token_bytes(32).hex().encode())
    (work / "quarantine").mkdir()
    (work / "import").mkdir()
    overrides = {
        "AEGIS_DB_HOST": params.get("host", "localhost"), "AEGIS_DB_PORT": str(params.get("port", "5432")),
        "AEGIS_DB_NAME": db_name, "AEGIS_DB_USER": "aegis_app", "AEGIS_DB_PASSWORD_FILE": str(work / "db_password"),
        "AEGIS_COOKIE_SECURE": "false", "AEGIS_ML_DATASET_QUARANTINE_ROOT": str(work / "quarantine"),
        "AEGIS_ML_FINGERPRINT_KEY_FILE": str(work / "fingerprint_key"), "AEGIS_IMPORT_ROOT": str(work / "import"),
    }
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    from aegis_nexus.database import get_engine
    from aegis_nexus.security import hash_password
    from aegis_nexus.settings import get_settings

    get_settings.cache_clear()
    get_engine.cache_clear()
    org_a, org_b = uuid4(), uuid4()
    users = {"admin": ("Admin", org_a), "analyst": ("Analyst", org_a), "modeler": ("Modeler", org_a),
             "foreign": ("Admin", org_b)}
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute("INSERT INTO organization (id, name, organization_type, timezone, status) VALUES "
                           "(%s, 'Org A', 'bank', 'UTC', 'active'), (%s, 'Org B', 'bank', 'UTC', 'inactive')", (org_a, org_b))
        for username, (role, org) in users.items():
            user_id = uuid4()
            connection.execute("INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                               "VALUES (%s, %s, %s, %s, 'active')", (user_id, org, username, hash_password(PASSWORD)))
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (user_id, role))
    yield {"db_dsn": db_dsn}
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')


def _client(username: str):
    from fastapi.testclient import TestClient

    from aegis_nexus.main import app
    from aegis_nexus.settings import get_settings

    c = TestClient(app, client=("127.0.0.1", 50000))
    response = c.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 204, response.text
    c.headers["X-CSRF-Token"] = c.cookies.get(get_settings().csrf_cookie_name)
    return c


@pytest.fixture(scope="module")
def chain(env):
    """Import the synthetic pilot package, publish it, then a scenario, a control and a control set."""
    clients = {name: _client(name) for name in ("admin", "analyst", "modeler")}
    modeler, analyst, admin = clients["modeler"], clients["analyst"], clients["admin"]
    uploaded = modeler.post("/api/v1/imports", files={"files": (FIXTURE.name, FIXTURE.read_bytes(), "application/json")})
    assert uploaded.status_code == 201, uploaded.text
    import_id = uploaded.json()["import_id"]
    assert modeler.post(f"/api/v1/imports/{import_id}/validate").status_code == 202
    committed = modeler.post(f"/api/v1/imports/{import_id}/commit")
    assert committed.status_code == 201, committed.text
    model_id = committed.json()["model_id"]
    components = modeler.get(f"/api/v1/models/{model_id}/components?limit=200").json()["items"]
    by_key = {c["external_key"]: c["id"] for c in components}

    # the draft model already exposes its business services to the modeler
    draft = modeler.get(f"/api/v1/models/{model_id}/business-services")
    assert draft.status_code == 200, draft.text

    report = modeler.post(f"/api/v1/models/{model_id}/validate", json={})
    submitted = modeler.post(f"/api/v1/models/{model_id}/submit", json={}, headers={"If-Match": report.headers["ETag"]})
    assert submitted.status_code == 200, submitted.text
    published = admin.post(f"/api/v1/models/{model_id}/publish", json={}, headers={"If-Match": submitted.headers["ETag"]})
    assert published.status_code == 200, published.text

    scenario = analyst.post("/api/v1/scenarios", json={
        "name": "UI: payment API outage", "model_id": model_id,
        "seeds": [{"component_id": by_key["pilot-api"], "initial_state": "failed", "start_step": 1,
                   "initial_failure_probability": "0.8"},
                  {"component_id": by_key["pilot-db-primary"], "initial_state": "degraded", "start_step": 0}],
        "recoveries": [{"component_id": by_key["pilot-api"], "recovery_start_delay_steps": 3, "recovery_time_steps": 2}],
        "common_cause_events": [{"external_key": "cc-power", "name": "Power loss", "start_step": 2, "shock_strength": "0.5",
                                 "conditional_probability": "0.1",
                                 "target_component_ids": [by_key["pilot-db-reserve"], by_key["pilot-db-primary"]]}],
    })
    assert scenario.status_code == 201, scenario.text
    draft_scenario = scenario.json()
    published_scenario = admin.post(
        f"/api/v1/scenarios/{draft_scenario['scenario_id']}/versions/{draft_scenario['version_id']}/publish",
        json={}, headers={"If-Match": scenario.headers["ETag"]})
    assert published_scenario.status_code == 200, published_scenario.text

    control = analyst.post("/api/v1/protective-controls", json={"name": "UI: API hardening", "control_type": "preventive"})
    assert control.status_code == 201, control.text
    draft_control = analyst.post("/api/v1/protective-controls", json={"name": "UI: draft only", "control_type": "detective"})
    assert draft_control.status_code == 201
    published_control = admin.post(f"/api/v1/protective-controls/{control.json()['id']}/publish", json={},
                                   headers={"If-Match": control.headers["ETag"]})
    assert published_control.status_code == 200, published_control.text
    control_set = analyst.post("/api/v1/control-sets", json={
        "model_id": model_id, "name": "UI: treated set",
        "effects": [{"protective_control_id": control.json()["id"], "target_type": "component",
                     "target_id": by_key["pilot-api"], "parameter_name": "failure_probability_multiplier",
                     "multiplier": "0.25"}]})
    assert control_set.status_code == 201, control_set.text
    return {"clients": clients, "model_id": model_id, "by_key": by_key, "scenario": published_scenario.json(),
            "draft_scenario": draft_scenario, "control_id": control.json()["id"],
            "draft_control_id": draft_control.json()["id"], "control_set_id": control_set.json()["id"]}


def test_business_services_carry_names_targets_and_component_links(chain) -> None:
    response = chain["clients"]["analyst"].get(f"/api/v1/models/{chain['model_id']}/business-services")
    assert response.status_code == 200, response.text
    assert response.headers.get("ETag")
    body = response.json()
    assert body["total"] == 1 and body["limit"] == 100 and body["offset"] == 0
    service = body["items"][0]
    assert (service["external_key"], service["name"], service["criticality"]) == ("pilot-payments", "Synthetic card payments", "critical")
    assert (service["rto_target_minutes"], service["rpo_target_minutes"]) == (60, 15)
    links = {link["component_id"]: link for link in service["components"]}
    by_key = chain["by_key"]
    assert set(links) == {by_key["pilot-db-primary"], by_key["pilot-api"], by_key["pilot-gateway"]}
    assert links[by_key["pilot-gateway"]]["mandatory"] is True
    assert float(links[by_key["pilot-api"]]["weight"]) == 0.9


def test_business_services_paging_and_unknown_model(chain) -> None:
    paged = chain["clients"]["analyst"].get(f"/api/v1/models/{chain['model_id']}/business-services?limit=1&offset=1")
    assert paged.status_code == 200 and paged.json()["items"] == [] and paged.json()["total"] == 1
    assert chain["clients"]["analyst"].get(f"/api/v1/models/{uuid4()}/business-services").status_code == 404
    assert chain["clients"]["analyst"].get(f"/api/v1/models/{chain['model_id']}/business-services?limit=500").status_code == 422


def test_protective_controls_list_only_published(chain) -> None:
    listed = chain["clients"]["analyst"].get("/api/v1/protective-controls")
    assert listed.status_code == 200, listed.text
    ids = [item["id"] for item in listed.json()["items"]]
    assert chain["control_id"] in ids and chain["draft_control_id"] not in ids
    assert all(item["status"] == "published" for item in listed.json()["items"])
    assert listed.json()["total"] == len(ids)


def test_control_set_effects_name_the_control_and_target(chain) -> None:
    response = chain["clients"]["analyst"].get(f"/api/v1/control-sets/{chain['control_set_id']}/effects")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    effect = body["items"][0]
    assert effect["protective_control_id"] == chain["control_id"]
    assert (effect["target_type"], effect["target_id"]) == ("component", chain["by_key"]["pilot-api"])
    assert effect["parameter_name"] == "failure_probability_multiplier" and float(effect["multiplier"]) == 0.25
    assert chain["clients"]["analyst"].get(f"/api/v1/control-sets/{uuid4()}/effects").status_code == 404


def test_scenario_version_shows_where_the_attack_starts(chain) -> None:
    scenario = chain["scenario"]
    url = f"/api/v1/scenarios/{scenario['scenario_id']}/versions/{scenario['version_id']}"
    response = chain["clients"]["analyst"].get(url)
    assert response.status_code == 200, response.text
    body = response.json()
    by_key = chain["by_key"]
    assert (body["name"], body["status"], body["model_id"]) == ("UI: payment API outage", "published", chain["model_id"])
    assert [(s["component_id"], s["initial_state"], s["start_step"]) for s in body["seeds"]] == [
        (by_key["pilot-db-primary"], "degraded", 0), (by_key["pilot-api"], "failed", 1)]
    assert float(body["seeds"][1]["initial_failure_probability"]) == 0.8 and body["seeds"][0]["initial_failure_probability"] is None
    assert body["recoveries"] == [{"component_id": by_key["pilot-api"], "recovery_start_delay_steps": 3, "recovery_time_steps": 2}]
    [event] = body["common_cause_events"]
    assert (event["external_key"], event["name"], event["start_step"]) == ("cc-power", "Power loss", 2)
    assert sorted(event["target_component_ids"]) == sorted([by_key["pilot-db-reserve"], by_key["pilot-db-primary"]])

    wrong_pair = f"/api/v1/scenarios/{uuid4()}/versions/{scenario['version_id']}"
    assert chain["clients"]["analyst"].get(wrong_pair).status_code == 404


def test_new_routes_are_read_only() -> None:
    from aegis_nexus.main import app

    paths = app.openapi()["paths"]
    for path in ("/api/v1/models/{model_id}/business-services", "/api/v1/control-sets/{control_set_id}/effects",
                 "/api/v1/scenarios/{scenario_id}/versions/{version_id}"):
        assert set(paths[path]) == {"get"}, path
