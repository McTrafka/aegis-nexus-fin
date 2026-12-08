"""FIN-1.0 phase A (contract 0.23.0-working) on a real PostgreSQL: financial parameters of business services and
control sets, annual frequencies of risk assessments, and the still-empty `financial` blocks (synthetic data only).

Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection.
"""

from __future__ import annotations

import contextlib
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
AMOUNTS = ("revenue_loss_per_hour_kzt", "data_loss_cost_per_hour_kzt", "incident_fixed_cost_kzt", "rto_breach_penalty_kzt")


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    db_name = "aegis_fin_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{APP_PASSWORD}'")
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in MIGRATIONS:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))

    work = tmp_path_factory.mktemp("financials")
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
             "viewer": ("Viewer", org_a), "foreign": ("Admin", org_b)}
    ids = {}
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute("INSERT INTO organization (id, name, organization_type, timezone, status) VALUES "
                           "(%s, 'Org A', 'bank', 'UTC', 'active'), (%s, 'Org B', 'bank', 'UTC', 'inactive')", (org_a, org_b))
        for username, (role, org) in users.items():
            user_id = uuid4()
            ids[username] = str(user_id)
            connection.execute("INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                               "VALUES (%s, %s, %s, %s, 'active')", (user_id, org, username, hash_password(PASSWORD)))
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (user_id, role))
    yield {"db_dsn": db_dsn, "user_ids": ids, "org_a": org_a, "org_b": org_b}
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


@contextlib.contextmanager
def _foreign_client(env):
    """Org B admin: the installation allows one active organization, so the organizations are swapped for the call."""
    import psycopg

    def switch(active, inactive):
        with psycopg.connect(env["db_dsn"], autocommit=True) as connection:
            connection.execute("UPDATE organization SET status = 'inactive' WHERE id = %s", (inactive,))
            connection.execute("UPDATE organization SET status = 'active' WHERE id = %s", (active,))

    switch(env["org_b"], env["org_a"])
    try:
        yield _client("foreign")
    finally:
        switch(env["org_a"], env["org_b"])


def _publish_pilot_model(clients) -> dict:
    modeler, admin = clients["modeler"], clients["admin"]
    uploaded = modeler.post("/api/v1/imports", files={"files": (FIXTURE.name, FIXTURE.read_bytes(), "application/json")})
    assert uploaded.status_code == 201, uploaded.text
    import_id = uploaded.json()["import_id"]
    assert modeler.post(f"/api/v1/imports/{import_id}/validate").status_code == 202
    committed = modeler.post(f"/api/v1/imports/{import_id}/commit")
    assert committed.status_code == 201, committed.text
    model_id = committed.json()["model_id"]
    components = modeler.get(f"/api/v1/models/{model_id}/components?limit=200").json()["items"]
    by_key = {c["external_key"]: c["id"] for c in components}
    services = modeler.get(f"/api/v1/models/{model_id}/business-services").json()["items"]
    report = modeler.post(f"/api/v1/models/{model_id}/validate", json={})
    submitted = modeler.post(f"/api/v1/models/{model_id}/submit", json={}, headers={"If-Match": report.headers["ETag"]})
    assert submitted.status_code == 200, submitted.text
    published = admin.post(f"/api/v1/models/{model_id}/publish", json={}, headers={"If-Match": submitted.headers["ETag"]})
    assert published.status_code == 200, published.text
    return {"model_id": model_id, "by_key": by_key, "service_id": services[0]["id"]}


def _control_set(clients, model: dict, name: str) -> str:
    analyst, admin = clients["analyst"], clients["admin"]
    control = analyst.post("/api/v1/protective-controls", json={"name": f"FIN: {name}", "control_type": "preventive"})
    assert control.status_code == 201, control.text
    published = admin.post(f"/api/v1/protective-controls/{control.json()['id']}/publish", json={},
                           headers={"If-Match": control.headers["ETag"]})
    assert published.status_code == 200, published.text
    created = analyst.post("/api/v1/control-sets", json={
        "model_id": model["model_id"], "name": name,
        "effects": [{"protective_control_id": control.json()["id"], "target_type": "component",
                     "target_id": model["by_key"]["pilot-api"], "parameter_name": "failure_probability_multiplier",
                     "multiplier": "0.25"}]})
    assert created.status_code == 201, created.text
    model["control_set_etag"] = created.headers["ETag"]
    return created.json()["id"]


@pytest.fixture(scope="module")
def chain(env):
    clients = {name: _client(name) for name in ("admin", "analyst", "modeler", "viewer")}
    first = _publish_pilot_model(clients)
    first["control_set_id"] = _control_set(clients, first, "FIN set A")
    # a second published model that is archived at the end: the archived-model refusals
    second = _publish_pilot_model(clients)
    second["control_set_id"] = _control_set(clients, second, "FIN set B")
    return {"clients": clients, "first": first, "second": second, "env": env}


def _audit(env, object_id: str, action: str) -> list[dict]:
    import psycopg

    with psycopg.connect(env["db_dsn"]) as connection:
        rows = connection.execute(
            "SELECT action, object_type, object_id::text, result, before_hash, after_hash, details, actor_user_id::text "
            "FROM audit_event WHERE object_id = %s AND action = %s ORDER BY occurred_at, id", (object_id, action)).fetchall()
    return [dict(zip(("action", "object_type", "object_id", "result", "before_hash", "after_hash", "details", "actor"), row))
            for row in rows]


def _service_url(model: dict) -> str:
    return f"/api/v1/models/{model['model_id']}/business-services/{model['service_id']}/financials"


# ------------------------------------------------------------------------------------------ business services

def test_a_service_without_a_row_lists_null_amounts_and_no_version(chain) -> None:
    model = chain["first"]
    response = chain["clients"]["analyst"].get(f"/api/v1/models/{model['model_id']}/business-services/financials")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1 and set(body) == {"items", "total"}
    item = body["items"][0]
    assert item["service_id"] == model["service_id"] and item["external_key"] == "pilot-payments"
    assert item["name"] == "Synthetic card payments" and item["rto_target_minutes"] == 60 and item["currency"] == "KZT"
    assert all(item[name] is None for name in AMOUNTS)  # null is never turned into 0
    assert item["is_synthetic"] is False and item["row_version"] is None
    assert item["updated_by"] is None and item["updated_at"] is None


def test_create_update_and_audit_of_service_financials(chain) -> None:
    model, env = chain["first"], chain["env"]
    modeler = chain["clients"]["modeler"]
    created = modeler.put(_service_url(model), json={
        "revenue_loss_per_hour_kzt": "1500000", "incident_fixed_cost_kzt": "2000000.5",
        "rto_breach_penalty_kzt": "5000000.00", "is_synthetic": True, "expected_row_version": None})
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["row_version"] == 1 and body["is_synthetic"] is True and body["currency"] == "KZT"
    assert body["revenue_loss_per_hour_kzt"] == "1500000.00" and body["incident_fixed_cost_kzt"] == "2000000.50"
    assert body["rto_breach_penalty_kzt"] == "5000000.00"
    assert body["data_loss_cost_per_hour_kzt"] is None  # not set stays null, not "0.00"
    assert body["updated_by"] == env["user_ids"]["modeler"] and body["updated_at"]

    listed = chain["clients"]["analyst"].get(f"/api/v1/models/{model['model_id']}/business-services/financials").json()
    assert listed["items"][0] == body

    updated = modeler.put(_service_url(model), json={
        "revenue_loss_per_hour_kzt": "1600000.25", "data_loss_cost_per_hour_kzt": "100", "is_synthetic": True,
        "expected_row_version": 1})
    assert updated.status_code == 200, updated.text
    after = updated.json()
    assert after["row_version"] == 2 and after["revenue_loss_per_hour_kzt"] == "1600000.25"
    assert after["data_loss_cost_per_hour_kzt"] == "100.00"
    assert after["incident_fixed_cost_kzt"] is None and after["rto_breach_penalty_kzt"] is None  # a PUT replaces the whole row

    events = _audit(env, model["service_id"], "business_service_financials.update")
    assert len(events) == 2
    first, second = events
    assert first["object_type"] == "business_service_financials" and first["result"] == "success"
    assert first["before_hash"] is None and len(first["after_hash"]) == 64
    assert first["details"] == {"model_id": model["model_id"], "row_version": 1, "created": True}
    assert second["details"] == {"model_id": model["model_id"], "row_version": 2, "created": False}
    assert second["before_hash"] == first["after_hash"] and second["after_hash"] != first["after_hash"]
    assert first["actor"] == env["user_ids"]["modeler"]


def test_service_version_conflicts_return_409(chain) -> None:
    model = chain["first"]
    modeler = chain["clients"]["modeler"]
    stale = modeler.put(_service_url(model), json={"revenue_loss_per_hour_kzt": "1", "expected_row_version": 1})
    assert stale.status_code == 409 and stale.json()["code"] == "financials.version_conflict", stale.text
    create_again = modeler.put(_service_url(model), json={"revenue_loss_per_hour_kzt": "1"})
    assert create_again.status_code == 409 and create_again.json()["code"] == "financials.version_conflict"
    assert create_again.json()["current_row_version"] == 2
    future = modeler.put(_service_url(model), json={"revenue_loss_per_hour_kzt": "1", "expected_row_version": 9})
    assert future.status_code == 409
    current = chain["clients"]["analyst"].get(f"/api/v1/models/{model['model_id']}/business-services/financials").json()
    assert current["items"][0]["row_version"] == 2 and current["items"][0]["revenue_loss_per_hour_kzt"] == "1600000.25"


def test_service_write_validation_returns_422(chain) -> None:
    modeler = chain["clients"]["modeler"]
    url = _service_url(chain["first"])
    for bad in ({"revenue_loss_per_hour_kzt": "abc"}, {"revenue_loss_per_hour_kzt": "1.234"},
                {"revenue_loss_per_hour_kzt": "-1"}, {"revenue_loss_per_hour_kzt": "1" * 16},
                {"revenue_loss_per_hour_kzt": 5}, {"unknown_field": "1"}, {"expected_row_version": 0}):
        assert modeler.put(url, json={**bad}).status_code == 422, bad
    assert modeler.put(url, json={"expected_row_version": 2, "revenue_loss_per_hour_kzt": "999999999999999.99"}).status_code == 200


def test_service_write_requires_the_permission_csrf_and_the_organization(chain) -> None:
    model = chain["first"]
    clients = chain["clients"]
    body = {"revenue_loss_per_hour_kzt": "1", "expected_row_version": 3}
    assert clients["analyst"].put(_service_url(model), json=body).status_code == 403  # no draft_model:update
    assert clients["viewer"].put(_service_url(model), json=body).status_code == 403
    no_csrf = _client("modeler")
    del no_csrf.headers["X-CSRF-Token"]
    assert no_csrf.put(_service_url(model), json=body).status_code == 403
    with _foreign_client(chain["env"]) as foreign:
        assert foreign.put(_service_url(model), json=body).status_code == 404  # another organization: the model is not found
        assert foreign.get(f"/api/v1/models/{model['model_id']}/business-services/financials").status_code == 404
    unauthenticated = _client("modeler")
    unauthenticated.cookies.clear()
    assert unauthenticated.get(f"/api/v1/models/{model['model_id']}/business-services/financials").status_code == 401


def test_service_of_another_model_or_unknown_is_404(chain) -> None:
    modeler = chain["clients"]["modeler"]
    first, second = chain["first"], chain["second"]
    wrong_pair = f"/api/v1/models/{first['model_id']}/business-services/{second['service_id']}/financials"
    assert modeler.put(wrong_pair, json={"revenue_loss_per_hour_kzt": "1"}).status_code == 404
    unknown = f"/api/v1/models/{first['model_id']}/business-services/{uuid4()}/financials"
    response = modeler.put(unknown, json={"revenue_loss_per_hour_kzt": "1"})
    assert response.status_code == 404 and response.json()["code"] == "business_service.not_found"
    assert modeler.put(f"/api/v1/models/{uuid4()}/business-services/{first['service_id']}/financials", json={}).status_code == 404


def test_a_published_model_allows_the_write_and_a_viewer_reads(chain) -> None:
    model = chain["second"]
    viewer = chain["clients"]["viewer"]
    listed = viewer.get(f"/api/v1/models/{model['model_id']}/business-services/financials")
    assert listed.status_code == 200 and listed.json()["items"][0]["row_version"] is None
    done = chain["clients"]["admin"].put(_service_url(model), json={"incident_fixed_cost_kzt": "10", "is_synthetic": True})
    assert done.status_code == 200 and done.json()["row_version"] == 1


# ------------------------------------------------------------------------------------------ control sets

def _set_url(control_set_id: str) -> str:
    return f"/api/v1/control-sets/{control_set_id}/financials"


def test_control_set_financials_create_update_conflicts_and_audit(chain) -> None:
    first, env = chain["first"], chain["env"]
    analyst = chain["clients"]["analyst"]
    empty = analyst.get(_set_url(first["control_set_id"]))
    assert empty.status_code == 200, empty.text
    assert empty.json() == {"control_set_id": first["control_set_id"], "model_id": first["model_id"], "currency": "KZT",
                            "implementation_cost_kzt": None, "annual_maintenance_kzt": None, "is_synthetic": False,
                            "row_version": None, "updated_by": None, "updated_at": None}
    created = analyst.put(_set_url(first["control_set_id"]), json={
        "implementation_cost_kzt": "12000000", "annual_maintenance_kzt": "3000000.50", "is_synthetic": True})
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["row_version"] == 1 and body["implementation_cost_kzt"] == "12000000.00"
    assert body["annual_maintenance_kzt"] == "3000000.50" and body["updated_by"] == env["user_ids"]["analyst"]
    assert chain["clients"]["viewer"].get(_set_url(first["control_set_id"])).json() == body  # published read is open to a viewer

    again = analyst.put(_set_url(first["control_set_id"]), json={"implementation_cost_kzt": "1"})
    assert again.status_code == 409 and again.json()["code"] == "financials.version_conflict"
    stale = analyst.put(_set_url(first["control_set_id"]), json={"implementation_cost_kzt": "1", "expected_row_version": 5})
    assert stale.status_code == 409 and stale.json()["current_row_version"] == 1
    updated = analyst.put(_set_url(first["control_set_id"]), json={"annual_maintenance_kzt": "7", "expected_row_version": 1})
    assert updated.status_code == 200 and updated.json()["row_version"] == 2
    assert updated.json()["implementation_cost_kzt"] is None and updated.json()["annual_maintenance_kzt"] == "7.00"

    events = _audit(env, first["control_set_id"], "control_set_financials.update")
    assert [e["details"]["row_version"] for e in events] == [1, 2] and [e["details"]["created"] for e in events] == [True, False]
    assert events[0]["object_type"] == "control_set_financials" and events[0]["before_hash"] is None
    assert events[1]["before_hash"] == events[0]["after_hash"]
    assert events[0]["details"]["model_id"] == first["model_id"]


def test_control_set_financials_access_validation_and_organization(chain) -> None:
    first = chain["first"]
    clients = chain["clients"]
    url = _set_url(first["control_set_id"])
    assert clients["modeler"].put(url, json={"implementation_cost_kzt": "1", "expected_row_version": 2}).status_code == 403
    assert clients["viewer"].put(url, json={"implementation_cost_kzt": "1", "expected_row_version": 2}).status_code == 403
    assert clients["modeler"].get(url).status_code == 403  # no control_published:read
    with _foreign_client(chain["env"]) as foreign:
        assert foreign.get(url).status_code == 404
        assert foreign.put(url, json={"implementation_cost_kzt": "1"}).status_code == 404
    assert clients["analyst"].get(_set_url(str(uuid4()))).status_code == 404
    assert clients["analyst"].put(_set_url(str(uuid4())), json={}).status_code == 404
    for bad in ({"implementation_cost_kzt": "x"}, {"annual_maintenance_kzt": "1.001"}, {"extra": 1}):
        assert clients["analyst"].put(url, json=bad).status_code == 422, bad


def test_archived_model_refuses_every_financial_write(chain) -> None:
    second, env = chain["second"], chain["env"]
    clients = chain["clients"]
    archived = clients["admin"].post(f"/api/v1/models/{second['model_id']}/archive", json={},
                                     headers={"If-Match": clients["admin"].get(f"/api/v1/models/{second['model_id']}").headers["ETag"]})
    assert archived.status_code == 200, archived.text
    refused = clients["modeler"].put(_service_url(second), json={"revenue_loss_per_hour_kzt": "5", "expected_row_version": 1})
    assert refused.status_code == 409 and refused.json()["code"] == "financials.model_archived", refused.text
    refused_set = clients["analyst"].put(_set_url(second["control_set_id"]), json={"implementation_cost_kzt": "5"})
    assert refused_set.status_code == 409 and refused_set.json()["code"] == "financials.model_archived", refused_set.text
    # nothing was written; the archived model stays readable for the admin
    stored = clients["admin"].get(f"/api/v1/models/{second['model_id']}/business-services/financials").json()["items"][0]
    assert stored["row_version"] == 1 and stored["revenue_loss_per_hour_kzt"] is None and stored["incident_fixed_cost_kzt"] == "10.00"
    assert clients["admin"].get(_set_url(second["control_set_id"])).json()["row_version"] is None
    assert _audit(env, second["service_id"], "business_service_financials.update")[-1]["details"]["row_version"] == 1


# ------------------------------------------------------------------------------------------ risk frequencies

def _risk(chain, code: str) -> str:
    created = chain["clients"]["analyst"].post("/api/v1/risks", json={"code": code, "title": f"FIN risk {code}", "category": "availability"})
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _expected_checksum(risk_id: str, payload: dict, **frequencies: str) -> str:
    from aegis_nexus.risk_engine import RISK_METHOD_VERSION, risk_band, risk_score, validate_residual
    from aegis_nexus.simulation_service import canonical_hash

    inherent = risk_score(payload["likelihood"], payload["impact"])
    residual = validate_residual(inherent_likelihood=payload["likelihood"], inherent_impact=payload["impact"],
                                 residual_likelihood=payload.get("residual_likelihood"),
                                 residual_impact=payload.get("residual_impact"))
    document = {
        "risk_id": risk_id, "method_version": RISK_METHOD_VERSION, "likelihood": payload["likelihood"], "impact": payload["impact"],
        "residual_likelihood": payload.get("residual_likelihood"), "residual_impact": payload.get("residual_impact"),
        "rationale": payload.get("rationale"), "inherent_score": inherent, "inherent_band": risk_band(inherent),
        "residual_score": residual[2] if residual else None, "residual_band": risk_band(residual[2]) if residual else None,
        **frequencies,
    }
    return canonical_hash(document)


def test_assessment_without_frequencies_keeps_its_checksum_and_nulls(chain) -> None:
    analyst = chain["clients"]["analyst"]
    risk_id = _risk(chain, "FIN-R1")
    payload = {"likelihood": 3, "impact": 4, "residual_likelihood": 2, "residual_impact": 3, "rationale": "synthetic"}
    response = analyst.post(f"/api/v1/risks/{risk_id}/assessments", json=payload)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["annual_frequency"] is None and body["residual_annual_frequency"] is None
    assert body["checksum"] == _expected_checksum(risk_id, payload)  # the document has no frequency keys at all


def test_assessment_frequencies_are_stored_returned_and_checksummed(chain) -> None:
    analyst = chain["clients"]["analyst"]
    risk_id = _risk(chain, "FIN-R2")
    payload = {"likelihood": 3, "impact": 4, "residual_likelihood": 2, "residual_impact": 3}
    response = analyst.post(f"/api/v1/risks/{risk_id}/assessments", json={**payload, "annual_frequency": "2.50",
                                                                          "residual_annual_frequency": "0.1234"})
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["annual_frequency"], body["residual_annual_frequency"]) == ("2.5", "0.1234")
    assert body["checksum"] == _expected_checksum(risk_id, payload, annual_frequency="2.5", residual_annual_frequency="0.1234")
    assert body["checksum"] != _expected_checksum(risk_id, payload)
    listed = analyst.get(f"/api/v1/risks/{risk_id}/assessments").json()["items"][0]
    assert (listed["annual_frequency"], listed["residual_annual_frequency"]) == ("2.5", "0.1234")
    only_inherent = analyst.post(f"/api/v1/risks/{risk_id}/assessments", json={"likelihood": 1, "impact": 1, "annual_frequency": "1000"})
    assert only_inherent.status_code == 201 and only_inherent.json()["annual_frequency"] == "1000"
    assert only_inherent.json()["residual_annual_frequency"] is None
    zero = analyst.post(f"/api/v1/risks/{risk_id}/assessments", json={"likelihood": 1, "impact": 1, "annual_frequency": "0"})
    assert zero.status_code == 201 and zero.json()["annual_frequency"] == "0"


def test_assessment_frequency_validation_returns_422(chain) -> None:
    analyst = chain["clients"]["analyst"]
    risk_id = _risk(chain, "FIN-R3")
    base = {"likelihood": 2, "impact": 2}
    url = f"/api/v1/risks/{risk_id}/assessments"
    # a residual frequency needs a residual likelihood
    assert analyst.post(url, json={**base, "residual_annual_frequency": "1"}).status_code == 422
    for bad in ({"annual_frequency": "1000.0001"}, {"annual_frequency": "1001"}, {"annual_frequency": "-1"},
                {"annual_frequency": "1.23456"}, {"annual_frequency": "abc"}, {"annual_frequency": 3},
                {"likelihood": 2, "impact": 2, "residual_likelihood": 1, "residual_impact": 1, "residual_annual_frequency": "1001"}):
        assert analyst.post(url, json={**base, **bad}).status_code == 422, bad
    assert analyst.get(url).json()["total"] == 0  # nothing was stored
    risk = analyst.get(f"/api/v1/risks/{risk_id}").json()
    # phase B: a risk without an assessment and a source run carries the block with its notes, not null
    assert risk["financial"]["ale_kzt"] is None and risk["financial"]["notes"] == ["no_assessment", "no_source_run"]


# ------------------------------------------------------------------------------------------ result and comparison

def test_result_and_comparison_carry_the_financial_blocks(chain) -> None:
    first = chain["first"]
    analyst, admin = chain["clients"]["analyst"], chain["clients"]["admin"]
    by_key = first["by_key"]
    scenario = analyst.post("/api/v1/scenarios", json={
        "name": "FIN: API outage", "model_id": first["model_id"],
        "seeds": [{"component_id": by_key["pilot-api"], "initial_state": "failed", "start_step": 0,
                   "initial_failure_probability": "0.8"}],
        "recoveries": [{"component_id": by_key["pilot-api"], "recovery_start_delay_steps": 3, "recovery_time_steps": 2}]})
    assert scenario.status_code == 201, scenario.text
    published_scenario = admin.post(
        f"/api/v1/scenarios/{scenario.json()['scenario_id']}/versions/{scenario.json()['version_id']}/publish",
        json={}, headers={"If-Match": scenario.headers["ETag"]})
    assert published_scenario.status_code == 200, published_scenario.text
    pset = analyst.post("/api/v1/parameter-sets", json={
        "model_id": first["model_id"], "name": "FIN deterministic", "mode": "deterministic", "max_steps": 8,
        "step_duration_minutes": 5, "parameters": {}})
    assert pset.status_code == 201, pset.text
    published_pset = admin.post(f"/api/v1/parameter-sets/{pset.json()['id']}/publish", json={},
                                headers={"If-Match": pset.headers["ETag"]})
    assert published_pset.status_code == 200, published_pset.text

    published_set = admin.post(f"/api/v1/control-sets/{first['control_set_id']}/publish", json={},
                               headers={"If-Match": first["control_set_etag"]})
    assert published_set.status_code == 200, published_set.text

    def run(control_set_id):
        accepted = analyst.post("/api/v1/simulation-runs", json={
            "scenario_version_id": scenario.json()["version_id"], "parameter_set_version_id": pset.json()["id"],
            "control_set_id": control_set_id, "master_seed": 7, "include_trace": False},
            headers={"Idempotency-Key": "fin-" + secrets.token_hex(6)})
        assert accepted.status_code == 202, accepted.text
        run_id = accepted.json()["run_id"]
        result = analyst.get(f"/api/v1/simulation-runs/{run_id}/result")
        assert result.status_code == 200, result.text
        return run_id, result.json()

    baseline_id, baseline = run(None)
    treated_id, treated = run(first["control_set_id"])
    # phase B: new results carry the calculated block (the amounts are checked in test_financial_calc_pg.py)
    assert baseline["financial"]["method_version"] == "FIN-1.0" and treated["financial"]["mode"] == "deterministic"
    assert baseline["result_checksum"]

    comparison = analyst.post("/api/v1/simulation-comparisons", json={"baseline_run_id": baseline_id, "treated_run_id": treated_id})
    assert comparison.status_code == 200, comparison.text
    document = comparison.json()
    assert document["financial"]["annual_frequency_source"] == "assumed_one_per_year"
    assert document["method_version"] == "PAIRED-SEED-1.0" and document["paired"] is True
    assert isinstance(document["impact_score"]["baseline"], str) and isinstance(document["impact_score"]["relative_reduction_percent"], str)
    assert document["baseline_run_id"] == baseline_id and document["treated_run_id"] == treated_id
    assert document["control_set"]["id"] == first["control_set_id"]
    assert len(document["assumptions"]) == 3

    pair = {"baseline_run_id": baseline_id, "treated_run_id": treated_id}
    with_frequency = analyst.post("/api/v1/simulation-comparisons", json={**pair, "annual_frequency": "3.5"})
    assert with_frequency.status_code == 200 and with_frequency.json()["financial"]["annual_frequency"] == "3.5"
    with_risk = analyst.post("/api/v1/simulation-comparisons", json={**pair, "risk_id": str(uuid4())})
    assert with_risk.status_code == 404 and with_risk.json()["code"] == "comparison.risk_not_found"
    both = analyst.post("/api/v1/simulation-comparisons", json={**pair, "annual_frequency": "3", "risk_id": str(uuid4())})
    assert both.status_code == 422
    for bad in ("1001", "-1", "x", "1.23456"):
        assert analyst.post("/api/v1/simulation-comparisons", json={**pair, "annual_frequency": bad}).status_code == 422, bad
    export = analyst.post("/api/v1/simulation-comparisons/export?format=json", json=pair)
    assert export.status_code == 200 and export.json()["document"]["financial"] == document["financial"]
    # the typed reply is the exported comparison document (Decimals as text) including the financial block
    assert document == export.json()["document"]
