"""Issue #83 on a real PostgreSQL: a dataset version used for the infrastructure model by the granted account.

Project Lead decision 2026-11-29: one stable account (aegisadmin on the pilot; ``steward`` here) holds the
separate right ``dataset_use_grant`` for infrastructure_model; other administrators do not. Runs when
``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection (CI: PostgreSQL 17). Synthetic data only.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import secrets
from uuid import UUID, uuid4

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
BASE = "/api/v1/ml/external-datasets"
SAMPLE = (ROOT / "examples" / "pilot" / "pilot_infrastructure_records.csv").read_bytes()
MARKER = "Zq" + secrets.token_hex(6)  # a CSV value that must never be echoed
PROVENANCE = {
    "source_owner": "Synthetic Infrastructure Office",
    "source_uri": "https://data.example.internal/datasets/synthetic-infrastructure",
    "lawful_basis": "no_personal_data",
    "permitted_purposes": ["cyber_risk_modelling"],
    "license_or_terms": "Internal synthetic test data",
    "contains_personal_data": False,
    "retention_until": "2030-12-31",
}


def sql(dsn: str, query: str, params=None):
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else None


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    db_name = "aegis_it_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{APP_PASSWORD}'")
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in MIGRATIONS:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))

    work = tmp_path_factory.mktemp("issue-83")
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
    users = {"steward": ("Admin", org_a), "admin2": ("Admin", org_a), "analyst": ("Analyst", org_a),
             "modeler": ("Modeler", org_a), "viewer": ("Viewer", org_a), "foreign": ("Admin", org_b)}
    ids = {}
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute("INSERT INTO organization (id, name, organization_type, timezone, status) VALUES "
                           "(%s, 'Org A', 'bank', 'UTC', 'active'), (%s, 'Org B', 'bank', 'UTC', 'inactive')", (org_a, org_b))
        for username, (role, org) in users.items():
            ids[username] = uuid4()
            connection.execute("INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                               "VALUES (%s, %s, %s, %s, 'active')", (ids[username], org, username, hash_password(PASSWORD)))
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (ids[username], role))
        # the operator binds the right to the stable account by its id (never by a username in code)
        connection.execute("SELECT aegis_grant_dataset_use(%s, 'infrastructure_model', 'Project Lead decision 2026-11-29')",
                           (ids["steward"],))
    yield {"users": ids, "db_dsn": db_dsn, "org_a": org_a, "org_b": org_b,
           "app_dsn": make_conninfo(PG_DSN, dbname=db_name, user="aegis_app", password=APP_PASSWORD)}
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
def clients(env):
    return {name: _client(name) for name in ("steward", "admin2", "analyst", "modeler", "viewer")}


def unique_sample(name: str | None = None) -> bytes:
    marker = secrets.token_hex(4)
    return SAMPLE + f"component,ds-extra-{marker},{name or f'Synthetic node {marker}'},application,low,,,,,,,,,,,,\n".encode()


def profiled(client, name: str, content: bytes) -> dict:
    upload = client.post(f"{BASE}/uploads", files={"file": (f"{name}.csv", content, "text/csv")})
    assert upload.status_code == 201, upload.text
    job = client.post(f"{BASE}/uploads/{upload.json()['id']}/validation-jobs", json={"dataset_name": name})
    assert job.status_code == 202, job.text
    detail = client.get(f"{BASE}/validation-jobs/{job.json()['id']}").json()
    assert detail["status"] == "completed", detail
    return detail["report"]


def resolve_open(admin, report: dict) -> dict:
    for finding in report["findings"]:
        if finding["status"] == "open" and finding["severity"] != "info":
            r = admin.post(f"{BASE}/versions/{report['id']}/findings/{finding['id']}/resolution",
                           json={"decision": "accepted" if finding["acceptable"] else "false_positive",
                                 "rationale": "Reviewed synthetic fixture value"})
            assert r.status_code == 201, r.text
            report = r.json()
    return report


def ready_version(clients, name: str, provenance: dict | None = PROVENANCE, content: bytes | None = None) -> dict:
    report = resolve_open(clients["admin2"], profiled(clients["analyst"], name, content or unique_sample()))
    if provenance is not None:
        created = clients["analyst"].post(f"{BASE}/versions/{report['id']}/provenance", json=provenance)
        assert created.status_code == 201, created.text
    return report


def readiness(client, version_id: str) -> dict:
    response = client.get(f"{BASE}/versions/{version_id}/infrastructure-readiness")
    assert response.status_code == 200, response.text
    return response.json()


def failing(state: dict) -> dict:
    return {c["code"]: c["reasons"] for c in state["checks"] if not c["passed"]}


def import_from(client, version_id: str, name: str = "Model from dataset"):
    return client.post("/api/v1/imports/from-dataset-version", json={"dataset_version_id": version_id, "model_name": name})


def audit(env, object_id: str) -> list[tuple]:
    return sql(env["db_dsn"], "SELECT action, result, details::text FROM audit_event WHERE object_id = %s ORDER BY occurred_at",
               (UUID(object_id),))


def test_granted_account_imports_with_validate_preview_commit_and_provenance(env, clients) -> None:
    version = ready_version(clients, "steward-happy")
    state = readiness(clients["steward"], version["id"])
    assert state["ready"] and state["granted"] and state["can_import"], state
    assert [c["code"] for c in state["checks"]] == ["schema", "file_sha256", "provenance", "usage_rights",
                                                     "privacy_findings", "organization"]
    assert state["records"] == {"component": 4, "dependency": 2, "business_service": 1, "service_component": 2}
    sha = state["source_sha256"]

    created = import_from(clients["steward"], version["id"], "Synthetic dataset model")
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["source_dataset_version_id"] == version["id"] and body["source_sha256"] == sha
    steward = clients["steward"]
    assert steward.post(body["validate_url"]).json()["status"] == "valid"
    assert steward.get(body["preview_url"]).json()["validation_report"]["status"] == "valid"
    committed = steward.post(f"/api/v1/imports/{body['import_id']}/commit")
    assert committed.status_code == 201, committed.text
    model_id = committed.json()["model_id"]
    components = steward.get(f"/api/v1/models/{model_id}/components").json()["items"]
    db = next(c for c in components if c["external_key"] == "ds-db")
    sources = steward.get(f"/api/v1/models/{model_id}/components/{db['id']}/provenance").json()["items"]
    assert len(sources) == 1 and sources[0]["source_dataset_version_id"] == version["id"] and sources[0]["source_sha256"] == sha
    assert sql(env["db_dsn"], "SELECT source_dataset_version_id, source_sha256, committed_by FROM import_job WHERE id = %s",
               (UUID(body["import_id"]),))[0] == (UUID(version["id"]), sha, env["users"]["steward"])
    actions = {(a, r) for a, r, _ in audit(env, body["import_id"])}
    assert {("imports.from_dataset_version", "success"), ("imports.commit", "success")} <= actions
    everything = sql(env["db_dsn"], "SELECT string_agg(details::text, '') FROM audit_event")[0][0]
    assert "Synthetic node" not in everything and "ds-gateway" not in everything
    assert sql(env["db_dsn"], "SELECT count(*) FROM ml_training_run")[0][0] == 0


def test_ordinary_admin_and_other_roles_are_refused_and_audited(env, clients) -> None:
    version = ready_version(clients, "ordinary-admin")
    state = readiness(clients["admin2"], version["id"])
    assert state["ready"] and not state["granted"] and not state["can_import"]
    for name in ("admin2", "modeler"):
        refused = import_from(clients[name], version["id"])
        assert refused.status_code == 403 and refused.json()["code"] == "infrastructure_dataset.not_granted", name
    assert import_from(clients["analyst"], version["id"]).status_code == 403  # no import:upload at all
    denied = [(a, r) for a, r, _ in audit(env, version["id"]) if r == "denied"]
    assert denied.count(("imports.from_dataset_version", "denied")) == 2
    # an import of the granted account cannot be committed by another administrator
    created = import_from(clients["steward"], version["id"]).json()
    assert clients["steward"].post(created["validate_url"]).json()["status"] == "valid"
    commit = clients["admin2"].post(f"/api/v1/imports/{created['import_id']}/commit")
    assert commit.status_code == 403 and commit.json()["code"] == "infrastructure_dataset.not_granted"
    assert ("imports.commit", "denied") in {(a, r) for a, r, _ in audit(env, created["import_id"])}
    assert sql(env["db_dsn"], "SELECT status::text FROM import_job WHERE id = %s", (UUID(created["import_id"]),))[0][0] == "valid"


@pytest.mark.parametrize(("case", "check"), [
    ("open_finding", "privacy_findings"), ("no_provenance", "provenance"), ("ml_purpose_only", "usage_rights"),
    ("no_retention", "usage_rights"), ("schema", "schema"),
])
def test_data_checks_refuse_the_import(env, clients, case: str, check: str) -> None:
    if case == "open_finding":
        report = profiled(clients["analyst"], f"chk-{case}", unique_sample("Owner synthetic.person@example.com"))
        assert clients["analyst"].post(f"{BASE}/versions/{report['id']}/provenance", json=PROVENANCE).status_code == 201
    elif case == "no_provenance":
        report = ready_version(clients, f"chk-{case}", provenance=None)
    elif case == "ml_purpose_only":
        report = ready_version(clients, f"chk-{case}", {**PROVENANCE, "permitted_purposes": ["model_validation"]})
    elif case == "no_retention":
        report = ready_version(clients, f"chk-{case}", {k: v for k, v in PROVENANCE.items() if k != "retention_until"})
    else:
        report = ready_version(clients, f"chk-{case}", content=f"name,load,batch\n{MARKER},1,{secrets.token_hex(3)}\n".encode())
    state = readiness(clients["steward"], report["id"])
    assert not state["ready"] and check in failing(state), state
    refused = import_from(clients["steward"], report["id"])
    expected = (422, "infrastructure_dataset.schema_invalid") if case == "schema" else (409, "infrastructure_dataset.not_ready")
    assert (refused.status_code, refused.json()["code"]) == expected, refused.text
    assert MARKER not in refused.text and MARKER not in str(state)
    assert ("imports.from_dataset_version", "denied") in {(a, r) for a, r, _ in audit(env, report["id"])}


def test_import_and_commit_recheck_right_and_data_state(env, clients) -> None:
    import psycopg

    version = ready_version(clients, "recheck")
    first = import_from(clients["steward"], version["id"]).json()
    second = import_from(clients["steward"], version["id"]).json()
    for job in (first, second):
        assert clients["steward"].post(job["validate_url"]).json()["status"] == "valid"
    # data state changes after the import was created: the retention date passes -> commit refused
    sql(env["db_dsn"], "UPDATE ml_dataset_provenance SET retention_until = current_date - 1 WHERE dataset_version_id = %s",
        (UUID(version["id"]),))
    commit = clients["steward"].post(f"/api/v1/imports/{first['import_id']}/commit")
    assert commit.status_code == 409 and commit.json()["code"] == "infrastructure_dataset.not_ready", commit.text
    sql(env["db_dsn"], "UPDATE ml_dataset_provenance SET retention_until = '2030-12-31' WHERE dataset_version_id = %s",
        (UUID(version["id"]),))
    # the database guard alone refuses a commit by an account without the right
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        sql(env["app_dsn"], "UPDATE import_job SET status = 'committing', committed_by = %s WHERE id = %s",
            (env["users"]["admin2"], UUID(first["import_id"])))
    # the grant is revoked: new import and commit of the earlier import are refused
    sql(env["db_dsn"], "SELECT aegis_revoke_dataset_use(%s, 'infrastructure_model', 'Pilot check of a revocation')",
        (env["users"]["steward"],))
    try:
        refused = import_from(clients["steward"], version["id"])
        assert refused.status_code == 403 and refused.json()["code"] == "infrastructure_dataset.not_granted"
        commit = clients["steward"].post(f"/api/v1/imports/{second['import_id']}/commit")
        assert commit.status_code == 403 and commit.json()["code"] == "infrastructure_dataset.not_granted"
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            sql(env["app_dsn"], "UPDATE import_job SET status = 'committing', committed_by = %s WHERE id = %s",
                (env["users"]["steward"], UUID(second["import_id"])))
    finally:
        sql(env["db_dsn"], "SELECT aegis_grant_dataset_use(%s, 'infrastructure_model', 'Re-granted after the revocation check')",
            (env["users"]["steward"],))
    assert clients["steward"].post(f"/api/v1/imports/{second['import_id']}/commit").status_code == 201


def test_the_right_is_separate_single_and_not_writable_by_the_application(env, clients) -> None:
    import psycopg

    # a second active holder in the organization is refused, so is a non-Admin
    with pytest.raises(psycopg.errors.UniqueViolation):
        sql(env["db_dsn"], "SELECT aegis_grant_dataset_use(%s, 'infrastructure_model', 'Second holder attempt')",
            (env["users"]["admin2"],))
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env["db_dsn"], "SELECT aegis_grant_dataset_use(%s, 'infrastructure_model', 'Modeler is not an Admin')",
            (env["users"]["modeler"],))
    # the application role can read grants, never write them or call the operator functions
    grant_id = sql(env["db_dsn"], "SELECT id FROM dataset_use_grant WHERE revoked_at IS NULL")[0][0]
    for statement, params in (
        ("INSERT INTO dataset_use_grant(id, organization_id, user_id, purpose, grant_note) VALUES (%s, %s, %s, 'infrastructure_model', 'self-granted right')",
         (uuid4(), env["org_a"], env["users"]["admin2"])),
        ("UPDATE dataset_use_grant SET user_id = %s WHERE id = %s", (env["users"]["admin2"], grant_id)),
        ("DELETE FROM dataset_use_grant WHERE id = %s", (grant_id,)),
        ("SELECT aegis_grant_dataset_use(%s, 'infrastructure_model', 'self-granted right')", (env["users"]["admin2"],)),
        ("SELECT aegis_revoke_dataset_use(%s, 'infrastructure_model', 'revoked by the application')", (env["users"]["steward"],)),
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            sql(env["app_dsn"], statement, params)
    assert sql(env["app_dsn"], "SELECT count(*) FROM dataset_use_grant WHERE revoked_at IS NULL")[0][0] == 1
    # the right is bound to the id: renaming the account changes nothing, another "aegisadmin" gets nothing
    sql(env["db_dsn"], "UPDATE app_user SET username = 'steward-renamed' WHERE id = %s", (env["users"]["steward"],))
    sql(env["db_dsn"], "UPDATE app_user SET username = 'steward' WHERE id = %s", (env["users"]["admin2"],))
    try:
        with psycopg.connect(env["app_dsn"]) as c:
            assert c.execute("SELECT dataset_use_allowed(%s, %s, 'infrastructure_model')",
                             (env["users"]["steward"], env["org_a"])).fetchone()[0] is True
            assert c.execute("SELECT dataset_use_allowed(%s, %s, 'infrastructure_model')",
                             (env["users"]["admin2"], env["org_a"])).fetchone()[0] is False
    finally:
        sql(env["db_dsn"], "UPDATE app_user SET username = 'admin2' WHERE id = %s", (env["users"]["admin2"],))
        sql(env["db_dsn"], "UPDATE app_user SET username = 'steward' WHERE id = %s", (env["users"]["steward"],))


def test_another_organization_sees_nothing(env, clients) -> None:
    version = ready_version(clients, "foreign-check")
    sql(env["db_dsn"], "UPDATE organization SET status = 'inactive' WHERE id = %s", (env["org_a"],))
    sql(env["db_dsn"], "UPDATE organization SET status = 'active' WHERE id = %s", (env["org_b"],))
    try:
        foreign = _client("foreign")
        assert foreign.get(f"{BASE}/versions/{version['id']}/infrastructure-readiness").status_code == 404
        refused = import_from(foreign, version["id"])
        assert refused.status_code == 404 and refused.json()["code"] == "ml.dataset.version_not_found"
        # even a grant in its own organization does not reach another organization's version
        sql(env["db_dsn"], "SELECT aegis_grant_dataset_use(%s, 'infrastructure_model', 'Grant of the second organization')",
            (env["users"]["foreign"],))
        assert import_from(foreign, version["id"]).status_code == 404
    finally:
        sql(env["db_dsn"], "SELECT aegis_revoke_dataset_use(%s, 'infrastructure_model', 'End of the isolation check')",
            (env["users"]["foreign"],))
        sql(env["db_dsn"], "UPDATE organization SET status = 'inactive' WHERE id = %s", (env["org_b"],))
        sql(env["db_dsn"], "UPDATE organization SET status = 'active' WHERE id = %s", (env["org_a"],))


def test_no_csv_value_in_responses_or_the_application_log(env, clients, caplog) -> None:
    with caplog.at_level(logging.DEBUG):
        report = ready_version(clients, "log-check", content=f"record_type,name\nserver,{MARKER}\n".encode())
        refused = import_from(clients["steward"], report["id"])
        assert refused.status_code == 422 and MARKER not in refused.text
        assert MARKER not in clients["steward"].get(f"{BASE}/versions/{report['id']}/infrastructure-readiness").text
    assert MARKER not in caplog.text
    assert MARKER not in sql(env["db_dsn"], "SELECT coalesce(string_agg(details::text, ''), '') FROM audit_event")[0][0]


ORDINARY_PACKAGE = (
    '{"schema_version": "1.0", "model": {"name": "Ordinary import", "description": "Synthetic"},'
    ' "components": [{"external_key": "ord-a", "name": "Synthetic A", "component_type": "application", "criticality": "high"}],'
    ' "dependencies": [], "business_services": [], "service_components": [], "provenance": []}'
).encode()
DIRECT_COMMIT = ("UPDATE import_job SET status = 'committed', committed_by = %s, committed_model_id = %s, "
                 "committed_at = clock_timestamp() WHERE id = %s")


def import_status(env, import_id) -> tuple:
    return sql(env["db_dsn"], "SELECT status::text, committed_by FROM import_job WHERE id = %s", (UUID(str(import_id)),))[0]


def set_retention(env, version_id: str, value: str) -> None:
    sql(env["db_dsn"], f"UPDATE ml_dataset_provenance SET retention_until = {value} WHERE dataset_version_id = %s",
        (UUID(version_id),))


def test_direct_sql_cannot_commit_an_import_from_a_dataset_version(env, clients) -> None:
    """0016: as aegis_app, no direct path into committed skips the right and the data checks."""
    import psycopg

    steward, holder, other = clients["steward"], env["users"]["steward"], env["users"]["admin2"]
    version = ready_version(clients, "direct-sql")
    jobs = [import_from(steward, version["id"]).json() for _ in range(3)]
    for job in jobs:
        assert steward.post(job["validate_url"]).json()["status"] == "valid"
    # the regular path of the holder passes (API: valid -> committing -> committed)
    committed = steward.post(f"/api/v1/imports/{jobs[0]['import_id']}/commit")
    assert committed.status_code == 201, committed.text
    model_id = UUID(committed.json()["model_id"])
    done, pending, staged = (UUID(job["import_id"]) for job in jobs)
    assert import_status(env, done) == ("committed", holder)

    # direct valid -> committed is refused for an account without the right, and for the holder too
    for actor in (other, holder):
        with pytest.raises(psycopg.errors.CheckViolation, match="not allowed"):
            sql(env["app_dsn"], DIRECT_COMMIT, (actor, model_id, pending))
    # ... also after the right is revoked
    sql(env["db_dsn"], "SELECT aegis_revoke_dataset_use(%s, 'infrastructure_model', 'Direct SQL check of a revocation')", (holder,))
    try:
        with pytest.raises(psycopg.errors.CheckViolation, match="not allowed"):
            sql(env["app_dsn"], DIRECT_COMMIT, (holder, model_id, pending))
    finally:
        sql(env["db_dsn"], "SELECT aegis_grant_dataset_use(%s, 'infrastructure_model', 'Re-granted after the direct SQL check')", (holder,))
    # ... and after the retention date has passed
    set_retention(env, version["id"], "current_date - 1")
    try:
        with pytest.raises(psycopg.errors.CheckViolation, match="not allowed"):
            sql(env["app_dsn"], DIRECT_COMMIT, (holder, model_id, pending))
    finally:
        set_retention(env, version["id"], "'2030-12-31'")
    assert import_status(env, pending) == ("valid", None)

    # an import already in committing: the entry into committed re-checks the right and the data state
    sql(env["app_dsn"], "UPDATE import_job SET status = 'committing', committed_by = %s WHERE id = %s", (holder, staged))
    with pytest.raises(psycopg.errors.CheckViolation, match="only the fields"):
        sql(env["app_dsn"], DIRECT_COMMIT, (other, model_id, staged))  # committed_by cannot be swapped
    sql(env["db_dsn"], "SELECT aegis_revoke_dataset_use(%s, 'infrastructure_model', 'Revoked while the import is committing')", (holder,))
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            sql(env["app_dsn"], DIRECT_COMMIT, (holder, model_id, staged))
    finally:
        sql(env["db_dsn"], "SELECT aegis_grant_dataset_use(%s, 'infrastructure_model', 'Re-granted after the committing check')", (holder,))
    set_retention(env, version["id"], "current_date - 1")
    try:
        with pytest.raises(psycopg.errors.CheckViolation, match="not ready"):
            sql(env["app_dsn"], DIRECT_COMMIT, (holder, model_id, staged))
    finally:
        set_retention(env, version["id"], "'2030-12-31'")
    assert import_status(env, staged) == ("committing", holder)
    # metadata changed together with committing -> committed is refused, the row stays as it was
    staged_row = sql(env["db_dsn"], "SELECT to_jsonb(j) FROM import_job j WHERE id = %s", (staged,))[0][0]
    for extra in ("stored_object_ref = 'elsewhere/other.json'", "original_filename = 'renamed.json'",
                  "content_sha256 = repeat('0', 64)", "validation_report = '{}'::jsonb", "size_bytes = size_bytes + 1"):
        with pytest.raises(psycopg.errors.CheckViolation, match="only the fields"):
            sql(env["app_dsn"], f"UPDATE import_job SET status = 'committed', committed_model_id = %s, "
                                f"committed_at = clock_timestamp(), {extra} WHERE id = %s", (model_id, staged))
    assert sql(env["db_dsn"], "SELECT to_jsonb(j) FROM import_job j WHERE id = %s", (staged,))[0][0] == staged_row
    # exactly the fields of the API pass: the entry into committed by the holder with the right and ready data
    sql(env["app_dsn"], "UPDATE import_job SET status = 'committed', committed_model_id = %s, committed_at = clock_timestamp() "
                        "WHERE id = %s", (model_id, staged))
    assert import_status(env, staged) == ("committed", holder)

    # other invalid transitions and changes of a committed import are refused
    for statement, params in (
        ("UPDATE import_job SET stored_object_ref = 'elsewhere/other.json' WHERE id = %s", (done,)),
        ("UPDATE import_job SET original_filename = 'renamed.json' WHERE id = %s", (done,)),
        ("UPDATE import_job SET updated_at = updated_at WHERE id = %s", (done,)),
        ("UPDATE import_job SET stored_object_ref = 'elsewhere/other.json' WHERE id = %s", (pending,)),
        ("UPDATE import_job SET original_filename = 'renamed.json' WHERE id = %s", (pending,)),
        ("UPDATE import_job SET status = 'validating', original_filename = 'renamed.json' WHERE id = %s", (pending,)),
        ("UPDATE import_job SET status = 'valid' WHERE id = %s", (done,)),
        ("UPDATE import_job SET status = 'validating' WHERE id = %s", (done,)),
        ("UPDATE import_job SET committed_by = %s WHERE id = %s", (other, done)),
        ("UPDATE import_job SET status = 'uploaded' WHERE id = %s", (pending,)),
        ("UPDATE import_job SET status = 'failed' WHERE id = %s", (pending,)),
        ("UPDATE import_job SET committed_by = %s WHERE id = %s", (holder, pending)),
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            sql(env["app_dsn"], statement, params)
    # an import with a dataset source cannot be inserted as committed
    row = sql(env["db_dsn"], "SELECT format, original_filename, stored_object_ref, content_sha256, size_bytes, source_sha256 "
                             "FROM import_job WHERE id = %s", (pending,))[0]
    with pytest.raises(psycopg.errors.CheckViolation, match="starts as uploaded"):
        sql(env["app_dsn"],
            "INSERT INTO import_job (id, organization_id, requested_by, format, original_filename, stored_object_ref, "
            "content_sha256, size_bytes, source_sha256, status, source_dataset_version_id, committed_by, committed_model_id, "
            "committed_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'committed', %s, %s, %s, clock_timestamp())",
            (uuid4(), env["org_a"], holder, *row, UUID(version["id"]), holder, model_id))

    # the regular API path still works for the remaining import
    assert steward.post(f"/api/v1/imports/{pending}/commit").status_code == 201
    assert import_status(env, pending) == ("committed", holder)
    assert sql(env["db_dsn"], "SELECT count(*) FROM ml_training_run")[0][0] == 0


def test_imports_without_a_dataset_source_work_as_before(env, clients) -> None:
    modeler = clients["modeler"]
    created = []
    for _ in range(2):
        uploaded = modeler.post("/api/v1/imports", files={"files": ("ordinary.json", ORDINARY_PACKAGE, "application/json")})
        assert uploaded.status_code == 201, uploaded.text
        created.append(uploaded.json()["import_id"])
        assert modeler.post(f"/api/v1/imports/{created[-1]}/validate").json()["status"] == "valid"
    committed = modeler.post(f"/api/v1/imports/{created[0]}/commit")
    assert committed.status_code == 201, committed.text
    assert import_status(env, created[0]) == ("committed", env["users"]["modeler"])
    # the new guard ignores imports without a dataset source, also for direct SQL of the application role
    sql(env["app_dsn"], DIRECT_COMMIT, (env["users"]["modeler"], UUID(committed.json()["model_id"]), UUID(created[1])))
    assert import_status(env, created[1])[0] == "committed"
    sql(env["app_dsn"], "UPDATE import_job SET original_filename = 'renamed.json' WHERE id = %s", (UUID(created[0]),))
    assert sql(env["db_dsn"], "SELECT original_filename FROM import_job WHERE id = %s", (UUID(created[0]),))[0][0] == "renamed.json"
