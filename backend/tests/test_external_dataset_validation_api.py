"""End-to-end tests for V14.3.2 validation jobs on a real PostgreSQL.

Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection
(CI provides one); otherwise the module is skipped. A throw-away database is
created, all migrations are applied in release order, and the API is driven
through real login, CSRF and RBAC.
"""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
from uuid import UUID, uuid4

import pytest


PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = [
    "0001_foundation/0001_foundation.up.sql",
    "0002_simulation/0002_simulation.up.sql",
    "0002_ml_foundation.sql",
    "0003_risk_response.sql",
    "0004_migration_registry_repair.sql",
    "0005_external_ml_dataset_foundation.sql",
    "0006_external_dataset_validation_jobs.sql",
    "0007_dataset_privacy_quality_provenance.sql",
    "0008_external_dataset_approval.sql",
    "0009_external_training_mapping.sql",
    "0010_external_mapping_continuous_target.sql",
    "0011_external_dataset_reprofiling.sql",
    "0012_external_training_prep_worker.sql",
    # 0.16.1/0.16.2 hardening: the API, governance and mapping suites run on the hardened schema,
    # with the SECURITY DEFINER functions owned by the non-superuser aegis_function_owner (0014).
    "0013_security_definer_hardening.sql",
    "0014_security_definer_owner_hardening.sql", "0015_dataset_use_infrastructure_import.sql",
    "0016_import_dataset_commit_guard.sql", "0017_experimental_external_training.sql", "0018_financial_parameters.sql",
]
PASSWORD = "it-" + secrets.token_hex(12)
APP_PASSWORD = "app-" + secrets.token_hex(8)
MAX_ROWS = 50
IIN = "990101300122"  # synthetic, checksum-valid
BASE = "/api/v1/ml/external-datasets"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    db_name = "aegis_it_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute(
            "DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$"
        )
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{APP_PASSWORD}'")
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in MIGRATIONS:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))

    work = tmp_path_factory.mktemp("v14-validation")
    (work / "db_password").write_text(APP_PASSWORD, encoding="utf-8")
    (work / "fingerprint_key").write_bytes(secrets.token_bytes(32).hex().encode())
    quarantine = work / "quarantine"
    quarantine.mkdir()
    overrides = {
        "AEGIS_DB_HOST": params.get("host", "localhost"),
        "AEGIS_DB_PORT": str(params.get("port", "5432")),
        "AEGIS_DB_NAME": db_name,
        "AEGIS_DB_USER": "aegis_app",
        "AEGIS_DB_PASSWORD_FILE": str(work / "db_password"),
        "AEGIS_COOKIE_SECURE": "false",
        "AEGIS_ML_DATASET_QUARANTINE_ROOT": str(quarantine),
        "AEGIS_ML_PROFILE_MAX_ROWS": str(MAX_ROWS),
        "AEGIS_ML_FINGERPRINT_KEY_FILE": str(work / "fingerprint_key"),
    }
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)

    from aegis_nexus.database import get_engine
    from aegis_nexus.security import hash_password
    from aegis_nexus.settings import get_settings

    get_settings.cache_clear()
    get_engine.cache_clear()

    org_a, org_b = uuid4(), uuid4()
    users = {
        "analyst": (uuid4(), "Analyst"),
        "viewer": (uuid4(), "Viewer"),
        "admin": (uuid4(), "Admin"),
        "admin2": (uuid4(), "Admin"),
    }
    foreign_user = uuid4()
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO organization (id, name, organization_type, timezone, status) VALUES "
            "(%s, 'Org A', 'bank', 'UTC', 'active'), (%s, 'Org B', 'bank', 'UTC', 'inactive')",
            (org_a, org_b),
        )
        for username, (user_id, role) in users.items():
            connection.execute(
                "INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                "VALUES (%s, %s, %s, %s, 'active')",
                (user_id, org_a, username, hash_password(PASSWORD)),
            )
            connection.execute(
                "INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (user_id, role)
            )
        connection.execute(
            "INSERT INTO app_user (id, organization_id, username, password_hash, status) "
            "VALUES (%s, %s, 'foreign', %s, 'active')",
            (foreign_user, org_b, hash_password(PASSWORD)),
        )

    yield {
        "users": {name: user_id for name, (user_id, _) in users.items()},
        "db_dsn": db_dsn,
        "quarantine": quarantine,
        "org_a": org_a,
        "org_b": org_b,
        "foreign_user": foreign_user,
    }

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

    client = TestClient(app, client=("127.0.0.1", 50000))
    response = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 204, response.text
    from aegis_nexus.settings import get_settings

    client.headers["X-CSRF-Token"] = client.cookies.get(get_settings().csrf_cookie_name)
    return client


@pytest.fixture(scope="module")
def analyst(env):
    return _client("analyst")


@pytest.fixture(scope="module")
def viewer(env):
    return _client("viewer")


@pytest.fixture(scope="module")
def admin(env):
    return _client("admin")


@pytest.fixture(scope="module")
def admin2(env):
    return _client("admin2")


def sql(env, query: str, params=()):
    import psycopg

    with psycopg.connect(env["db_dsn"], autocommit=True) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else None


def upload(client, name: str, content: bytes) -> dict:
    response = client.post(f"{BASE}/uploads", files={"file": (name, content)})
    assert response.status_code == 201, response.text
    return response.json()


def start(client, asset_id: str, dataset_name: str = "customers"):
    return client.post(
        f"{BASE}/uploads/{asset_id}/validation-jobs", json={"dataset_name": dataset_name}
    )


def unique_csv(header: str, rows: list[str]) -> bytes:
    # A random comment-free column keeps SHA-256 unique across tests.
    marker = secrets.token_hex(4)
    lines = [f"{header},batch"] + [f"{row},{marker}" for row in rows]
    return ("\n".join(lines) + "\n").encode()


def test_upload_quarantine_validation_profiling_persisted_report(env, analyst) -> None:
    asset = upload(
        analyst,
        "clients.csv",
        unique_csv("client_iin,load,status", [f"{IIN},10,ok", "990101300124,20,", f"{IIN},10,ok"]),
    )
    assert asset["status"] == "quarantined"

    created = start(analyst, asset["id"])
    assert created.status_code == 202, created.text
    job = created.json()
    assert job["training_eligible"] is False
    assert created.headers["Location"].endswith(job["id"])

    detail = analyst.get(f"{BASE}/validation-jobs/{job['id']}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "completed" and body["outcome"] == "review_required"
    report = body["report"]
    assert report["status"] == "review_required" and report["training_eligible"] is False
    assert report["row_count"] == 3 and report["duplicate_row_count"] == 1
    types = {c["source_name"]: c["inferred_type"] for c in report["columns"]}
    assert types["load"] == "integer"
    sensitivity = {c["source_name"]: c["sensitivity"] for c in report["columns"]}
    assert sensitivity["client_iin"] == "personal"
    kinds = {(f["finding_type"], f["column_name"]) for f in report["findings"]}
    assert {("personal_data", "client_iin"), ("duplicate", None), ("missing_value", "status")} <= kinds

    assert analyst.get(f"{BASE}/uploads/{asset['id']}").json()["status"] == "review_required"
    assert [v["id"] for v in analyst.get(f"{BASE}/uploads/{asset['id']}/profiles").json()] == [report["id"]]
    assert analyst.get(f"{BASE}/versions/{report['id']}").json()["id"] == report["id"]

    # No raw value or unkeyed fingerprint anywhere: API, findings, profile, audit.
    assert IIN not in detail.text
    plain = sha256(IIN.encode()).hexdigest()
    stored = sql(
        env,
        "SELECT coalesce(string_agg(f.value_fingerprint || f.location_document::text, ''), '') "
        "|| (SELECT summary::text FROM ml_dataset_profile WHERE dataset_version_id = %s) "
        "|| (SELECT string_agg(details::text, '') FROM audit_event) "
        "FROM ml_data_finding f WHERE f.dataset_version_id = %s",
        (UUID(report["id"]), UUID(report["id"])),
    )[0][0]
    assert IIN not in stored and plain not in stored

    actions = {row[0] for row in sql(env, "SELECT action FROM audit_event WHERE object_id = %s", (UUID(job["id"]),))}
    assert actions == {
        "ml.external_datasets.validation_job.create",
        "ml.external_datasets.validation_job.complete",
    }

    # Idempotent repeat: same job, HTTP 200, nothing new created.
    repeat = start(analyst, asset["id"])
    assert repeat.status_code == 200 and repeat.json()["id"] == job["id"]
    assert sql(env, "SELECT count(*) FROM ml_dataset_validation_job WHERE asset_id = %s", (UUID(asset["id"]),))[0][0] == 1
    conflict = start(analyst, asset["id"], "other-name")
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "ml.dataset.validation_job_exists"


def test_clean_dataset_is_profiled(analyst) -> None:
    asset = upload(analyst, "clean.json", json.dumps([{"load": i, "nonce": secrets.token_hex(4)} for i in range(5)]).encode())
    job = start(analyst, asset["id"], "clean").json()
    body = analyst.get(f"{BASE}/validation-jobs/{job['id']}").json()
    assert body["outcome"] == "profiled"
    assert analyst.get(f"{BASE}/uploads/{asset['id']}").json()["status"] == "profiled"


@pytest.mark.parametrize(
    ("name", "content", "code"),
    [
        ("broken.ndjson", b'{"a": 1}\n{"b": "SECRET-RAW-1"}\n', "schema.inconsistent_columns"),
        ("dup.json", b'[{"a": 1, "a": "SECRET-RAW-2"}]', "schema.duplicate_key"),
        ("narrow.csv", b"a,b\n1,SECRET-RAW-3\n2\n", "schema.row_too_narrow"),
        ("quote.csv", b'a\n"SECRET-RAW-4\n', "schema.csv_invalid"),
        ("big.csv", ("a\n" + "".join(f"{i}\n" for i in range(MAX_ROWS + 5))).encode(), "profile.row_limit_exceeded"),
    ],
)
def test_invalid_input_gets_safe_failed_report(analyst, name: str, content: bytes, code: str) -> None:
    asset = upload(analyst, name, content)
    job = start(analyst, asset["id"], f"bad-{name}").json()
    response = analyst.get(f"{BASE}/validation-jobs/{job['id']}")
    body = response.json()
    assert body["status"] == "completed" and body["outcome"] == "failed"
    assert body["failure_code"] == code and body["report"]["failure_code"] == code
    assert "SECRET-RAW" not in response.text
    assert analyst.get(f"{BASE}/uploads/{asset['id']}").json()["status"] == "failed"


def test_v14_6a2_multibyte_character_across_8192_bytes_is_accepted_and_profiled(analyst) -> None:
    """Incident V14.6a.2: a valid UTF-8 file must not fail on the former 8192-byte prefix."""
    import hashlib

    # 40 long rows (> 8192 bytes) stay below the module's profile row limit.
    rows = "".join(f"узел-{i % 7},{'описание зоны ' * 20},{i % 2}\n" for i in range(40)).encode("utf-8")
    # Pad the header name so that a two-byte Cyrillic character starts at offset 8191.
    content = next(
        candidate
        for pad in range(4)
        for candidate in [("компонент" + "_" * pad + ",зона,инцидент\n").encode("utf-8") + rows]
        if 0xC2 <= candidate[8191] <= 0xDF
    )
    assert 0x80 <= content[8192] <= 0xBF
    content.decode("utf-8")
    response = analyst.post(f"{BASE}/uploads", files={"file": ("boundary.csv", content, "text/csv")})
    assert response.status_code == 201, response.text
    asset = response.json()
    assert asset["sha256"] == hashlib.sha256(content).hexdigest()
    assert asset["byte_size"] == len(content)
    job = analyst.post(f"{BASE}/uploads/{asset['id']}/validation-jobs", json={"dataset_name": "boundary-utf8"})
    assert job.status_code == 202, job.text
    detail = analyst.get(f"{BASE}/validation-jobs/{job.json()['id']}").json()
    assert detail["status"] == "completed" and detail["outcome"] in {"profiled", "review_required"}
    assert detail["report"]["row_count"] == 40


def test_v14_6a2_invalid_utf8_after_8192_bytes_is_rejected_at_upload(analyst) -> None:
    content = b"a,b\n" + b"x,1\n" * 3000 + b"\xc3\x28SECRET-RAW-6\n"
    assert len(content) > 8192
    response = analyst.post(f"{BASE}/uploads", files={"file": ("late.csv", content)})
    assert response.status_code == 422
    assert response.json()["code"] == "ml.dataset.encoding_invalid"
    assert "SECRET-RAW" not in response.text


def test_invalid_utf8_is_rejected_at_upload_without_echo(analyst) -> None:
    response = analyst.post(f"{BASE}/uploads", files={"file": ("bad.csv", b"a\n\xff\xfeSECRET-RAW-5\n")})
    assert response.status_code == 422
    assert response.json()["code"] == "ml.dataset.encoding_invalid"
    assert "SECRET-RAW" not in response.text


def test_binary_formats_are_never_profiled(env, analyst) -> None:
    parquet = upload(analyst, "data.parquet", b"PAR1" + secrets.token_bytes(16) + b"PAR1")
    response = start(analyst, parquet["id"], "binary")
    assert response.status_code == 422
    assert response.json()["code"] == "ml.dataset.format_not_ready"
    assert analyst.get(f"{BASE}/uploads/{parquet['id']}").json()["status"] == "quarantined"
    assert sql(env, "SELECT count(*) FROM ml_dataset_validation_job WHERE asset_id = %s", (UUID(parquet["id"]),))[0][0] == 0


def test_tampered_quarantine_file_errors_and_restores_status(env, analyst) -> None:
    asset = upload(analyst, "tamper.csv", unique_csv("a", ["1"]))
    storage_key = sql(env, "SELECT storage_key FROM ml_dataset_asset WHERE id = %s", (UUID(asset["id"]),))[0][0]
    path = env["quarantine"] / storage_key
    path.chmod(0o600)
    path.write_bytes(b"a\n2\n")
    job = start(analyst, asset["id"], "tamper").json()
    body = analyst.get(f"{BASE}/validation-jobs/{job['id']}").json()
    assert body["status"] == "error" and body["failure_code"] == "ml.dataset.integrity_mismatch"
    assert body["report"] is None
    assert analyst.get(f"{BASE}/uploads/{asset['id']}").json()["status"] == "quarantined"


def test_rbac_and_csrf(analyst, viewer) -> None:
    asset = upload(analyst, "rbac.csv", unique_csv("a", ["1"]))
    denied = start(viewer, asset["id"], "rbac")
    assert denied.status_code == 403
    assert viewer.get(f"{BASE}/uploads/{asset['id']}/validation-jobs").status_code == 200

    token = analyst.headers.pop("X-CSRF-Token")
    try:
        assert start(analyst, asset["id"], "rbac").status_code == 403
    finally:
        analyst.headers["X-CSRF-Token"] = token


def test_foreign_organization_data_is_invisible(env, analyst) -> None:
    foreign_asset, foreign_job, foreign_version = uuid4(), uuid4(), uuid4()
    sql(
        env,
        "INSERT INTO ml_dataset_asset (id, organization_id, original_filename, storage_key, asset_format, "
        "detected_media_type, byte_size, sha256, status, uploaded_by) VALUES "
        "(%s, %s, 'f.csv', %s, 'csv', 'text/csv', 4, %s, 'quarantined', %s)",
        (foreign_asset, env["org_b"], str(foreign_asset), "b" * 64, env["foreign_user"]),
    )
    sql(
        env,
        "INSERT INTO ml_external_dataset_version (id, organization_id, asset_id, name, version_no, status, created_by) "
        "VALUES (%s, %s, %s, 'foreign', 1, 'profiled', %s)",
        (foreign_version, env["org_b"], foreign_asset, env["foreign_user"]),
    )
    sql(
        env,
        "INSERT INTO ml_dataset_validation_job (id, organization_id, asset_id, dataset_name, status, "
        "profiler_version, max_rows, asset_status_before, requested_by, dataset_version_id, outcome, completed_at) "
        "VALUES (%s, %s, %s, 'foreign', 'completed', 'p0', 1, 'quarantined', %s, %s, 'profiled', now())",
        (foreign_job, env["org_b"], foreign_asset, env["foreign_user"], foreign_version),
    )
    assert start(analyst, str(foreign_asset), "steal").status_code == 404
    assert analyst.get(f"{BASE}/uploads/{foreign_asset}/validation-jobs").status_code == 404
    assert analyst.get(f"{BASE}/uploads/{foreign_asset}/profiles").status_code == 404
    assert analyst.get(f"{BASE}/validation-jobs/{foreign_job}").status_code == 404
    assert analyst.get(f"{BASE}/versions/{foreign_version}").status_code == 404


def test_capacity_limit_and_stale_job_recovery(env, analyst) -> None:
    blocker = upload(analyst, "blocker.csv", unique_csv("a", ["1"]))
    blocker_id = UUID(blocker["id"])
    blocker_job = uuid4()
    sql(env, "UPDATE ml_dataset_asset SET status = 'validating' WHERE id = %s", (blocker_id,))
    sql(
        env,
        "INSERT INTO ml_dataset_validation_job (id, organization_id, asset_id, dataset_name, status, "
        "profiler_version, max_rows, asset_status_before, requested_by) "
        "SELECT %s, organization_id, id, 'blocker', 'running', 'external-profiler-1.0', 1, 'quarantined', uploaded_by "
        "FROM ml_dataset_asset WHERE id = %s",
        (blocker_job, blocker_id),
    )
    waiting = upload(analyst, "waiting.csv", unique_csv("a", ["1"]))
    busy = start(analyst, waiting["id"], "waiting")
    assert busy.status_code == 429
    assert busy.json()["code"] == "ml.dataset.validation_capacity"

    sql(
        env,
        "UPDATE ml_dataset_validation_job SET created_at = now() - interval '2 hours' WHERE id = %s",
        (blocker_job,),
    )
    assert start(analyst, waiting["id"], "waiting").status_code == 202
    stale = analyst.get(f"{BASE}/validation-jobs/{blocker_job}").json()
    assert stale["status"] == "error" and stale["failure_code"] == "job.stale"
    assert analyst.get(f"{BASE}/uploads/{blocker['id']}").json()["status"] == "quarantined"


def test_no_path_to_training_or_approval(env, analyst) -> None:
    import psycopg

    asset = upload(analyst, "train.csv", unique_csv("a", ["1"]))
    job = start(analyst, asset["id"], "train").json()
    version_id = analyst.get(f"{BASE}/validation-jobs/{job['id']}").json()["dataset_version_id"]
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, "UPDATE ml_external_dataset_version SET status = 'approved' WHERE id = %s", (UUID(version_id),))
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(
            env,
            "INSERT INTO ml_training_run (id, organization_id, external_dataset_version_id, algorithm, "
            "feature_schema_version, random_seed, split_strategy, hyperparameters, created_by) "
            "SELECT %s, organization_id, id, 'x', '1', 1, 'holdout', '{}', created_by "
            "FROM ml_external_dataset_version WHERE id = %s",
            (uuid4(), UUID(version_id)),
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, "UPDATE ml_dataset_asset SET status = 'approved' WHERE id = %s", (UUID(asset["id"]),))


# ============================================================ V14.4 governance


def synthetic_jwt() -> str:
    import base64

    def part(document: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(document).encode()).decode().rstrip("=")

    return ".".join([part({"alg": "HS256", "typ": "JWT"}), part({"sub": "synthetic"}), "c2lnbmF0dXJlLXZhbHVlLTEyMzQ"])


def governed_dataset(with_secret: bool) -> bytes:
    marker = secrets.token_hex(4)
    token = synthetic_jwt()
    lines = ["client_iin,note,load,incident,incident_copy,batch"]
    for i in range(30):
        note = f"session {token}" if with_secret and i == 0 else f"ok {i}"
        lines.append(f"{IIN},{note},{i * 3},{i % 2},{i % 2},{marker}")
    return ("\n".join(lines) + "\n").encode()


def profiled_version(client, name: str, content: bytes, target: str | None = "incident") -> dict:
    asset = upload(client, f"{name}.csv", content)
    body = {"dataset_name": name} if target is None else {"dataset_name": name, "target_column": target}
    created = client.post(f"{BASE}/uploads/{asset['id']}/validation-jobs", json=body)
    assert created.status_code == 202, created.text
    job = client.get(f"{BASE}/validation-jobs/{created.json()['id']}").json()
    assert job["status"] == "completed", job
    return job["report"]


PROVENANCE = {
    "source_owner": "Synthetic Risk Office",
    "source_uri": "https://data.example.internal/datasets/synthetic-incidents",
    "lawful_basis": "consent",
    "permitted_purposes": ["cyber_risk_modelling", "model_validation"],
    "license_or_terms": "Internal synthetic test data",
    "contains_personal_data": True,
    "retention_until": "2030-12-31",
}


def resolve_all(admin_client, report: dict) -> dict:
    for finding in report["findings"]:
        if finding["status"] != "open" or finding["severity"] == "info":
            continue
        decision = "accepted" if finding["acceptable"] else "false_positive"
        response = admin_client.post(
            f"{BASE}/versions/{report['id']}/findings/{finding['id']}/resolution",
            json={"decision": decision, "rationale": "Reviewed synthetic fixture value"},
        )
        assert response.status_code == 201, response.text
        report = response.json()
    return report


def test_report_codes_severity_leakage_and_no_sensitive_values(env, analyst) -> None:
    report = profiled_version(analyst, "governed-report", governed_dataset(with_secret=True))
    assert report["report_format"] == "aegis-dataset-report/2"
    assert report["profiler_version"] == "external-profiler-2.0"
    assert report["target_column"] == "incident"
    by_code = {(f["code"], f["column_name"]): f for f in report["findings"]}
    assert by_code[("pii.kz_iin", "client_iin")]["severity"] == "warning"
    assert by_code[("secret.jwt", "note")]["severity"] == "critical"
    assert by_code[("secret.jwt", "note")]["acceptable"] is False
    assert by_code[("leakage.target_copy", "incident_copy")]["severity"] == "critical"
    assert all(f["blocking"] for f in report["findings"] if f["severity"] != "info")
    policy = report["policy"]
    assert policy["approvable"] is False
    reasons = {b["reason"] for b in policy["blockers"]}
    assert {"policy.provenance_missing", "policy.finding_unresolved"} <= reasons
    columns = {c["source_name"]: c for c in report["columns"]}
    assert columns["note"]["sensitivity"] == "secret"
    assert columns["client_iin"]["sensitivity"] == "personal"

    text = json.dumps(report)
    assert IIN not in text and synthetic_jwt() not in text
    version_id = UUID(report["id"])
    stored = sql(
        env,
        "SELECT coalesce(string_agg(coalesce(value_fingerprint, '') || location_document::text, ''), '') "
        "|| (SELECT summary::text FROM ml_dataset_profile WHERE dataset_version_id = %s) "
        "FROM ml_data_finding WHERE dataset_version_id = %s",
        (version_id, version_id),
    )[0][0]
    assert IIN not in stored and "eyJ" not in stored
    assert sha256(IIN.encode()).hexdigest() not in stored
    fingerprints = sql(
        env,
        "SELECT count(*) FROM ml_data_finding WHERE dataset_version_id = %s AND value_fingerprint IS NOT NULL",
        (version_id,),
    )[0][0]
    assert fingerprints >= 2  # HMAC with the configured key


def test_unsafe_dataset_cannot_be_approved(env, analyst, admin) -> None:
    import psycopg

    report = profiled_version(analyst, "governed-unsafe", governed_dataset(with_secret=True))
    finding = next(f for f in report["findings"] if f["code"] == "secret.jwt")

    denied = analyst.post(
        f"{BASE}/versions/{report['id']}/findings/{finding['id']}/resolution",
        json={"decision": "false_positive", "rationale": "analyst cannot resolve"},
    )
    assert denied.status_code == 403
    accept_secret = admin.post(
        f"{BASE}/versions/{report['id']}/findings/{finding['id']}/resolution",
        json={"decision": "accepted", "rationale": "trying to accept a secret"},
    )
    assert accept_secret.status_code == 409
    assert accept_secret.json()["code"] == "ml.dataset.policy_violation"
    assert "eyJ" not in accept_secret.text

    report = resolve_all(admin, report)
    again = admin.post(
        f"{BASE}/versions/{report['id']}/findings/{finding['id']}/resolution",
        json={"decision": "false_positive", "rationale": "second decision attempt"},
    )
    assert again.status_code == 409

    # Provenance claims no personal data although PD findings were accepted.
    undeclared = {**PROVENANCE, "contains_personal_data": False, "lawful_basis": "no_personal_data"}
    created = analyst.post(f"{BASE}/versions/{report['id']}/provenance", json=undeclared)
    assert created.status_code == 201, created.text
    final = analyst.get(f"{BASE}/versions/{report['id']}").json()
    assert final["policy"]["approvable"] is False
    assert {b["reason"] for b in final["policy"]["blockers"]} == {"policy.personal_data_undeclared"}

    with pytest.raises(psycopg.errors.CheckViolation):
        sql(
            env,
            "INSERT INTO ml_dataset_approval (id, dataset_version_id, decision, submitted_by, decided_by, "
            "rationale, profile_checksum) VALUES (%s, %s, 'approved', %s, %s, 'attempt', %s)",
            (uuid4(), UUID(report["id"]), env["users"]["analyst"], env["users"]["admin"], report["profile_checksum"]),
        )


def test_reviewed_dataset_becomes_approvable_and_then_immutable(env, analyst, admin, admin2) -> None:
    report = profiled_version(analyst, "governed-safe", governed_dataset(with_secret=False))
    report = resolve_all(admin, report)
    # Without provenance the accepted personal-data findings are also undeclared.
    assert {b["reason"] for b in report["policy"]["blockers"]} == {
        "policy.provenance_missing",
        "policy.personal_data_undeclared",
    }
    created = analyst.post(f"{BASE}/versions/{report['id']}/provenance", json=PROVENANCE)
    assert created.status_code == 201, created.text
    assert created.json()["permitted_purposes"] == ["cyber_risk_modelling", "model_validation"]
    assert analyst.post(f"{BASE}/versions/{report['id']}/provenance", json=PROVENANCE).status_code == 409
    ready = analyst.get(f"{BASE}/versions/{report['id']}").json()
    assert ready["policy"] == {"approvable": True, "blockers": []}

    version_id = UUID(report["id"])
    assert analyst.post(f"{BASE}/versions/{report['id']}/review-submission").status_code == 201
    assert _vote(admin, report["id"]).status_code == 201
    assert _vote(admin2, report["id"]).status_code == 201
    approved = analyst.get(f"{BASE}/versions/{report['id']}").json()
    # V14.6a (B1): provenance without the model_training purpose is not eligible.
    assert approved["status"] == "approved" and approved["training_eligible"] is False
    info = next(f for f in approved["findings"] if f["status"] == "open")
    frozen = admin.post(
        f"{BASE}/versions/{report['id']}/findings/{info['id']}/resolution",
        json={"decision": "accepted", "rationale": "late change after approval"},
    )
    assert frozen.status_code == 409


@pytest.mark.parametrize(
    ("override", "status"),
    [
        ({"source_uri": "https://user:pw@data.example.internal/x"}, 422),
        ({"source_uri": "https://data.example.internal/x?access_token=abc"}, 422),
        ({"source_uri": "ftp://data.example.internal/x"}, 422),
        ({"retention_until": "2001-01-01"}, 422),
        ({"lawful_basis": "no_personal_data"}, 422),
        ({"lawful_basis": "because"}, 422),
        ({"permitted_purposes": []}, 422),
        ({"permitted_purposes": ["marketing"]}, 422),
        ({"unexpected": "x"}, 422),
    ],
)
def test_provenance_validation(analyst, override: dict, status: int) -> None:
    report = profiled_version(analyst, f"prov-{secrets.token_hex(3)}", unique_csv("a", ["1"]), target=None)
    response = analyst.post(f"{BASE}/versions/{report['id']}/provenance", json={**PROVENANCE, **override})
    assert response.status_code == status, response.text


def test_governance_negative_security_cases(env, analyst, admin, viewer) -> None:
    report = profiled_version(analyst, "governed-neg", governed_dataset(with_secret=True))
    finding = report["findings"][0]
    base = f"{BASE}/versions/{report['id']}"
    short = admin.post(f"{base}/findings/{finding['id']}/resolution", json={"decision": "accepted", "rationale": "short"})
    assert short.status_code == 422
    assert admin.post(f"{base}/findings/{uuid4()}/resolution", json={"decision": "accepted", "rationale": "unknown finding id"}).status_code == 404
    assert viewer.post(f"{base}/provenance", json=PROVENANCE).status_code == 403
    assert viewer.get(f"{base}/provenance").status_code == 404  # readable, not recorded

    token = admin.headers.pop("X-CSRF-Token")
    try:
        no_csrf = admin.post(f"{base}/findings/{finding['id']}/resolution", json={"decision": "accepted", "rationale": "missing csrf token"})
        assert no_csrf.status_code == 403
    finally:
        admin.headers["X-CSRF-Token"] = token

    # Foreign organization version: invisible for every governance endpoint.
    foreign_asset, foreign_version, foreign_finding = uuid4(), uuid4(), uuid4()
    sql(
        env,
        "INSERT INTO ml_dataset_asset (id, organization_id, original_filename, storage_key, asset_format, "
        "detected_media_type, byte_size, sha256, status, uploaded_by) VALUES "
        "(%s, %s, 'g.csv', %s, 'csv', 'text/csv', 4, %s, 'review_required', %s)",
        (foreign_asset, env["org_b"], str(foreign_asset), "c" * 64, env["foreign_user"]),
    )
    sql(
        env,
        "INSERT INTO ml_external_dataset_version (id, organization_id, asset_id, name, version_no, status, created_by) "
        "VALUES (%s, %s, %s, 'foreign-gov', 1, 'review_required', %s)",
        (foreign_version, env["org_b"], foreign_asset, env["foreign_user"]),
    )
    sql(
        env,
        "INSERT INTO ml_data_finding (id, dataset_version_id, finding_type, severity, location_document) "
        "VALUES (%s, %s, 'personal_data', 'warning', '{\"code\": \"pii.email\"}')",
        (foreign_finding, foreign_version),
    )
    foreign = f"{BASE}/versions/{foreign_version}"
    assert admin.post(f"{foreign}/findings/{foreign_finding}/resolution", json={"decision": "accepted", "rationale": "cross-org attempt"}).status_code == 404
    assert analyst.post(f"{foreign}/provenance", json=PROVENANCE).status_code == 404
    assert analyst.get(f"{foreign}/provenance").status_code == 404
    assert sql(env, "SELECT status FROM ml_data_finding WHERE id = %s", (foreign_finding,))[0][0] == "open"

    # Audit carries codes and identifiers, never rationales or values.
    details = sql(env, "SELECT coalesce(string_agg(details::text, ''), '') FROM audit_event")[0][0]
    assert "Reviewed synthetic fixture value" not in details
    assert IIN not in details and "eyJ" not in details


def test_detector_rules_catalogue(viewer) -> None:
    rules = viewer.get(f"{BASE}/detector-rules").json()
    codes = {rule["code"]: rule for rule in rules}
    assert codes["secret.private_key"]["acceptable"] is False
    assert codes["pii.kz_iin"]["severity"] == "warning"
    assert "leakage.target_copy" in codes



def _ready_for_review(analyst, admin, name: str) -> dict:
    report = profiled_version(analyst, name, governed_dataset(with_secret=False))
    report = resolve_all(admin, report)
    assert analyst.post(f"{BASE}/versions/{report['id']}/provenance", json=PROVENANCE).status_code == 201
    submitted = analyst.post(f"{BASE}/versions/{report['id']}/review-submission")
    assert submitted.status_code == 201, submitted.text
    return report


def _vote(client, version_id: str, decision: str = "approved", rationale: str = "Independent governance review"):
    return client.post(
        f"{BASE}/versions/{version_id}/review-decisions",
        json={"decision": decision, "rationale": rationale},
    )


def test_v14_5_two_person_happy_path_and_training_guard(env, analyst, admin, admin2) -> None:
    report = _ready_for_review(analyst, admin, "approval-happy")
    first = _vote(admin, report["id"])
    assert first.status_code == 201
    assert first.json()["submission"]["status"] == "pending"
    assert analyst.get(f"{BASE}/versions/{report['id']}").json()["status"] == "review_required"
    second = _vote(admin2, report["id"])
    assert second.status_code == 201
    assert second.json()["submission"]["status"] == "approved"
    approved = analyst.get(f"{BASE}/versions/{report['id']}").json()
    # V14.6a (B1): purposes are cyber_risk_modelling + model_validation only.
    assert approved["status"] == "approved" and approved["training_eligible"] is False

    import psycopg

    # V14.6a (B6): external training stays disabled even for privileged sessions.
    run_id = uuid4()
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, """
            INSERT INTO ml_training_run(
                id, organization_id, external_dataset_version_id, algorithm,
                feature_schema_version, random_seed, split_strategy, hyperparameters, created_by
            ) VALUES (%s,%s,%s,'ridge','external-v1',42,'holdout','{}',%s)
        """, (run_id, env["org_a"], UUID(report["id"]), env["users"]["analyst"]))
    assert sql(env, "SELECT count(*) FROM ml_training_run WHERE id=%s", (run_id,))[0][0] == 0

    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, "UPDATE ml_external_dataset_version SET name='mutated' WHERE id=%s", (UUID(report["id"]),))


def test_v14_5_self_duplicate_rbac_csrf_and_reject(env, analyst, admin, admin2, viewer) -> None:
    report = _ready_for_review(analyst, admin, "approval-negative")
    assert _vote(analyst, report["id"]).status_code == 403
    first = _vote(admin, report["id"])
    assert first.status_code == 201
    assert _vote(admin, report["id"]).status_code == 409
    assert viewer.post(f"{BASE}/versions/{report['id']}/review-decisions",
                       json={"decision": "approved", "rationale": "Viewer may not approve"}).status_code == 403
    token = admin2.headers.pop("X-CSRF-Token")
    try:
        assert _vote(admin2, report["id"]).status_code == 403
    finally:
        admin2.headers["X-CSRF-Token"] = token

    rejected = _ready_for_review(analyst, admin, "approval-reject")
    assert _vote(admin, rejected["id"], "rejected", "Quality is insufficient for governed use").status_code == 201
    assert analyst.get(f"{BASE}/versions/{rejected['id']}").json()["status"] == "rejected"
    assert _vote(admin2, rejected["id"]).status_code == 409


def test_v14_5_rechecks_policy_checksum_cross_org_and_unapproved_training(
    env, analyst, admin, admin2
) -> None:
    import psycopg

    blocked = _ready_for_review(analyst, admin, "approval-policy-recheck")
    sql(env, """
        INSERT INTO ml_data_finding(id,dataset_version_id,finding_type,severity,location_document)
        VALUES(%s,%s,'quality','critical','{"code":"quality.late_blocker"}')
    """, (uuid4(), UUID(blocked["id"])))
    assert _vote(admin, blocked["id"]).status_code == 409

    changed = _ready_for_review(analyst, admin, "approval-checksum-recheck")
    sql(env, "UPDATE ml_dataset_profile SET checksum=%s WHERE dataset_version_id=%s",
        ("d" * 64, UUID(changed["id"])))
    assert _vote(admin, changed["id"]).status_code == 409

    assert admin.get(f"{BASE}/versions/{uuid4()}/review-history").status_code == 404

    unapproved = profiled_version(analyst, "approval-training-denied", unique_csv("a", ["1"]), target=None)
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, """
            INSERT INTO ml_training_run(
                id,organization_id,external_dataset_version_id,algorithm,
                feature_schema_version,random_seed,split_strategy,hyperparameters,created_by
            ) VALUES(%s,%s,%s,'ridge','external-v1',1,'holdout','{}',%s)
        """, (uuid4(), env["org_a"], UUID(unapproved["id"]), env["users"]["analyst"]))


def test_v14_5_concurrent_second_decisions_are_serialized(
    env, analyst, admin, admin2
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    report = _ready_for_review(analyst, admin, "approval-race")
    assert _vote(admin, report["id"]).status_code == 201
    # Two requests by the same second reviewer race: the unique vote and row lock
    # permit exactly one decision and never two stale transitions.
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: _vote(admin2, report["id"]).status_code, range(2)))
    assert sorted(statuses) == [201, 409]
    history = analyst.get(f"{BASE}/versions/{report['id']}/review-history").json()
    assert len(history["decisions"]) == 2

