"""V14.6a external training eligibility and feature mapping on a real PostgreSQL.

Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection (CI
provides one). All data is synthetic and generated here: no banking or real
identity data. The API is driven through real login, CSRF and RBAC; database
guards are additionally exercised as the ``aegis_app`` role.
"""

from __future__ import annotations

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
DATASETS = "/api/v1/ml/external-datasets"
TRAINING = "/api/v1/ml/external-training"
RATIONALE = "Synthetic mapping reviewed " + secrets.token_hex(6)
USERS = {
    "analyst": "Analyst",
    "analyst2": "Analyst",
    "viewer": "Viewer",
    "modeler": "Modeler",
    "admin": "Admin",
    "admin2": "Admin",
    "admin3": "Admin",
}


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
    app_dsn = make_conninfo(PG_DSN, dbname=db_name, user="aegis_app", password=APP_PASSWORD)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in MIGRATIONS:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))

    work = tmp_path_factory.mktemp("v14-6a")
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
        "AEGIS_ML_PROFILE_MAX_ROWS": "500",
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
    ids = {name: uuid4() for name in USERS}
    foreign_admin = uuid4()
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO organization (id, name, organization_type, timezone, status) VALUES "
            "(%s, 'Org A', 'bank', 'UTC', 'active'), (%s, 'Org B', 'bank', 'UTC', 'inactive')",
            (org_a, org_b),
        )
        for name, role in [*USERS.items(), ("foreign_admin", "Admin")]:
            user_id = foreign_admin if name == "foreign_admin" else ids[name]
            organization = org_b if name == "foreign_admin" else org_a
            connection.execute(
                "INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                "VALUES (%s, %s, %s, %s, 'active')",
                (user_id, organization, name, hash_password(PASSWORD)),
            )
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (user_id, role))

    yield {
        "users": ids,
        "db_dsn": db_dsn,
        "app_dsn": app_dsn,
        "quarantine": quarantine,
        "org_a": org_a,
        "org_b": org_b,
        "foreign_admin": foreign_admin,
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
    from aegis_nexus.settings import get_settings

    client = TestClient(app, client=("127.0.0.1", 50000))
    response = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 204, response.text
    client.headers["X-CSRF-Token"] = client.cookies.get(get_settings().csrf_cookie_name)
    return client


@pytest.fixture(scope="module")
def clients(env):
    return {name: _client(name) for name in USERS}


def sql(env, query: str, params=(), *, bypass_triggers: bool = False):
    """Superuser SQL; ``bypass_triggers`` simulates out-of-band tampering."""
    import psycopg

    with psycopg.connect(env["db_dsn"], autocommit=True) as connection:
        if bypass_triggers:
            connection.execute("SET session_replication_role = replica")
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else None


def app_sql(env, query: str, params=()):
    """SQL as the application role aegis_app (grants and guards apply)."""
    import psycopg

    with psycopg.connect(env["app_dsn"], autocommit=True) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else None


# ----------------------------------------------------------------- dataset flow

PROVENANCE = {
    "source_owner": "Synthetic Risk Office",
    "source_uri": "https://data.example.internal/datasets/synthetic-incidents",
    "lawful_basis": "consent",
    "permitted_purposes": ["model_training", "model_validation"],
    "license_or_terms": "Internal synthetic test data",
    "contains_personal_data": True,
    "retention_until": "2030-12-31",
}


def dataset_csv(marker: str, rows: int = 40) -> bytes:
    zones = ("core", "edge", "dmz")
    lines = ["component_ref,zone,load_level,contact_email,incident,incident_copy,batch"]
    for i in range(rows):
        zone = "" if i == 7 else zones[i % 3]
        lines.append(
            f"cmp-{i % 5},{zone},{(i * 7) % 13}.5,user{i}.{marker}@example.invalid,{i % 2},{i % 2},{marker}"
        )
    return ("\n".join(lines) + "\n").encode()


def profiled(client, name: str, *, target: str | None = "incident", content: bytes | None = None) -> tuple[dict, str]:
    marker = secrets.token_hex(4)
    body_bytes = dataset_csv(marker) if content is None else content
    response = client.post(f"{DATASETS}/uploads", files={"file": (f"{name}.csv", body_bytes)})
    assert response.status_code == 201, response.text
    body = {"dataset_name": name} if target is None else {"dataset_name": name, "target_column": target}
    created = client.post(f"{DATASETS}/uploads/{response.json()['id']}/validation-jobs", json=body)
    assert created.status_code == 202, created.text
    job = client.get(f"{DATASETS}/validation-jobs/{created.json()['id']}").json()
    assert job["status"] == "completed", job
    return job["report"], marker


def resolve(admin_client, report: dict, *, false_positive_columns: set[str] = frozenset()) -> dict:
    for finding in report["findings"]:
        if finding["status"] != "open":
            continue
        forced = finding["column_name"] in false_positive_columns
        if finding["severity"] == "info" and not forced:
            continue
        decision = "false_positive" if forced or not finding["acceptable"] else "accepted"
        response = admin_client.post(
            f"{DATASETS}/versions/{report['id']}/findings/{finding['id']}/resolution",
            json={"decision": decision, "rationale": "Reviewed synthetic fixture value"},
        )
        assert response.status_code == 201, response.text
        report = response.json()
    return report


def approved_version(clients, name: str, *, uploader: str = "analyst", purposes=None,
                     target: str | None = "incident", false_positive_columns: set[str] = frozenset(),
                     approve: bool = True, content: bytes | None = None) -> tuple[dict, str]:
    report, marker = profiled(clients[uploader], name, target=target, content=content)
    return govern(clients, report, uploader=uploader, purposes=purposes,
                  false_positive_columns=false_positive_columns, approve=approve), marker


def govern(clients, report: dict, *, uploader: str = "analyst", purposes=None,
           false_positive_columns: set[str] = frozenset(), approve: bool = True) -> dict:
    """Findings, provenance, submission and two independent approvals of a profiled version."""
    resolver = "admin" if uploader != "admin" else "admin2"
    report = resolve(clients[resolver], report, false_positive_columns=false_positive_columns)
    provenance = {**PROVENANCE, "permitted_purposes": purposes or PROVENANCE["permitted_purposes"]}
    created = clients[uploader].post(f"{DATASETS}/versions/{report['id']}/provenance", json=provenance)
    assert created.status_code == 201, created.text
    if approve:
        assert clients[uploader].post(f"{DATASETS}/versions/{report['id']}/review-submission").status_code == 201
        voters = [name for name in ("admin", "admin2", "admin3") if name != uploader][:2]
        for voter in voters:
            vote = clients[voter].post(
                f"{DATASETS}/versions/{report['id']}/review-decisions",
                json={"decision": "approved", "rationale": "Independent governance review"},
            )
            assert vote.status_code == 201, vote.text
        assert clients[uploader].get(f"{DATASETS}/versions/{report['id']}").json()["status"] == "approved"
    return report


def mapping_payload(**overrides) -> dict:
    payload = {
        "feature_schema_version": "ext-fs-1",
        "target": {"column": "incident", "kind": "binary", "positive_label": "1"},
        "split": {
            "strategy": "group",
            "fractions_percent": {"train": 70, "validation": 15, "test": 15},
            "embargo_seconds": 0,
            "min_rows": {"train": 10, "validation": 3, "test": 3},
            "min_positive": {"train": 3, "validation": 1, "test": 1},
            "dedup": "none",
        },
        "columns": [
            {"column": "component_ref", "role": "group"},
            {"column": "zone", "role": "feature", "feature_type": "categorical",
             "transform": {"kind": "categorical", "missing": "category", "max_categories": 10, "min_frequency": 1}},
            {"column": "load_level", "role": "feature", "feature_type": "numeric",
             "transform": {"kind": "numeric", "missing": "median", "scale": "zscore", "outliers": "none"}},
            {"column": "contact_email", "role": "identifier"},
            {"column": "incident", "role": "target"},
            {"column": "incident_copy", "role": "ignore"},
            {"column": "batch", "role": "ignore"},
        ],
    }
    payload.update(overrides)
    return payload


def with_column(payload: dict, name: str, **entry) -> dict:
    columns = [dict(column) for column in payload["columns"] if column["column"] != name]
    columns.append({"column": name, **entry})
    return {**payload, "columns": columns}


def create(client, version_id: str, payload: dict | None = None):
    return client.post(f"{TRAINING}/dataset-versions/{version_id}/mappings", json=payload or mapping_payload())


def submit(client, mapping: dict, etag: str):
    return client.post(f"{TRAINING}/mappings/{mapping['id']}/submission", headers={"If-Match": etag})


def vote(client, mapping: dict, decision: str = "approve", rationale: str = RATIONALE):
    return client.post(
        f"{TRAINING}/mappings/{mapping['id']}/decisions",
        json={"decision": decision, "rationale": rationale,
              "mapping_checksum": mapping["mapping_checksum"],
              "policy_snapshot_checksum": mapping["policy_snapshot_checksum"]},
    )


def submitted_mapping(clients, version_id: str, author: str = "analyst2", payload: dict | None = None) -> dict:
    created = create(clients[author], version_id, payload)
    assert created.status_code == 201, created.text
    response = submit(clients[author], created.json(), created.headers["ETag"])
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "submitted"
    return response.json()


def codes(response) -> set[str]:
    return {item["code"] for item in response.json().get("violations", [])}


def eligibility(client, version_id: str) -> dict:
    response = client.get(f"{TRAINING}/dataset-versions/{version_id}/training-eligibility")
    assert response.status_code == 200, response.text
    return response.json()


# ------------------------------------------------------------------- eligibility


def test_model_validation_only_is_not_training_eligible(clients) -> None:
    report, _ = approved_version(clients, "elig-validation-only", purposes=["model_validation"])
    result = eligibility(clients["viewer"], report["id"])
    assert result["eligible"] is False and result["training_enabled"] is False
    assert {"policy.purpose_not_permitted"} == {item["code"] for item in result["blockers"]}
    assert clients["analyst"].get(f"{DATASETS}/versions/{report['id']}").json()["training_eligible"] is False
    refused = create(clients["analyst2"], report["id"])
    assert refused.status_code == 409
    assert refused.json()["code"] == "ml.external_training.not_eligible"


def test_missing_model_training_purpose_and_missing_provenance(clients) -> None:
    research, _ = approved_version(clients, "elig-research", purposes=["research", "reporting"])
    blockers = {item["code"] for item in eligibility(clients["analyst"], research["id"])["blockers"]}
    assert "policy.purpose_not_permitted" in blockers

    report, _ = profiled(clients["analyst"], "elig-no-provenance")
    blockers = {item["code"] for item in eligibility(clients["analyst"], report["id"])["blockers"]}
    assert {"policy.provenance_missing", "policy.version_not_approved"} <= blockers


def test_valid_approved_version_is_eligible_and_capabilities(clients) -> None:
    report, _ = approved_version(clients, "elig-valid")
    result = eligibility(clients["viewer"], report["id"])
    assert result == {**result, "eligible": True, "blockers": [], "approved_mapping": None,
                      "training_enabled": False, "rule_version": "v14.6a-1"}
    assert clients["analyst"].get(f"{DATASETS}/versions/{report['id']}").json()["training_eligible"] is True
    capabilities = clients["viewer"].get("/api/v1/ml-capabilities").json()
    assert capabilities["synthetic_only"] is True
    assert capabilities["approved_external"] == {
        "eligibility": True, "mapping": True, "worker": False,
        "training": False, "inference": False, "publication": False,
    }


@pytest.mark.parametrize(
    ("tamper", "expected"),
    [
        ("UPDATE ml_dataset_provenance SET retention_until = current_date - 1 WHERE dataset_version_id = %s",
         "policy.retention_expired"),
        ("UPDATE ml_dataset_profile SET checksum = repeat('d', 64) WHERE dataset_version_id = %s",
         "policy.review_checksum_mismatch"),
        ("UPDATE ml_dataset_asset SET sha256 = repeat('e', 64) WHERE id = "
         "(SELECT asset_id FROM ml_external_dataset_version WHERE id = %s)",
         "policy.asset_checksum_mismatch"),
        ("INSERT INTO ml_data_finding (id, dataset_version_id, finding_type, severity, location_document) "
         "VALUES (gen_random_uuid(), %s, 'quality', 'critical', '{\"code\": \"quality.late_blocker\"}')",
         "policy.finding_unresolved"),
    ],
)
def test_tampering_makes_version_ineligible(env, clients, tamper: str, expected: str) -> None:
    report, _ = approved_version(clients, f"elig-tamper-{secrets.token_hex(3)}")
    assert eligibility(clients["analyst"], report["id"])["eligible"] is True
    sql(env, tamper, (UUID(report["id"]),), bypass_triggers=True)
    result = eligibility(clients["analyst"], report["id"])
    assert result["eligible"] is False
    assert expected in {item["code"] for item in result["blockers"]}
    assert clients["analyst"].get(f"{DATASETS}/versions/{report['id']}").json()["training_eligible"] is False


def test_target_not_profiled_blocks_eligibility_and_mapping(clients) -> None:
    report, _ = approved_version(clients, "elig-no-target", target=None)
    blockers = {item["code"] for item in eligibility(clients["analyst"], report["id"])["blockers"]}
    assert "policy.target_not_profiled" in blockers
    refused = create(clients["analyst2"], report["id"])
    assert refused.status_code == 409
    assert "policy.target_not_profiled" in {item["code"] for item in refused.json()["blockers"]}


# ----------------------------------------------------------------- mapping rules


@pytest.fixture(scope="module")
def eligible(clients) -> tuple[dict, str]:
    return approved_version(clients, "mapping-rules")


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda p: {**p, "columns": [*p["columns"], {"column": "unknown_col", "role": "ignore"}]},
         "mapping.column_unknown"),
        (lambda p: {**p, "columns": [*p["columns"], {"column": "batch", "role": "ignore"}]},
         "mapping.column_duplicate"),
        (lambda p: {**p, "columns": [c for c in p["columns"] if c["column"] != "batch"]},
         "mapping.column_missing"),
        (lambda p: with_column(p, "batch", role="target"), "mapping.target_count"),
        (lambda p: {**p, "target": {**p["target"], "column": "zone"}}, "mapping.target_mismatch"),
        (lambda p: with_column(p, "contact_email", role="feature", feature_type="categorical",
                               transform={"kind": "categorical", "missing": "category",
                                          "max_categories": 10, "min_frequency": 1}),
         "mapping.sensitive_column_role"),
        (lambda p: with_column(p, "incident_copy", role="feature", feature_type="numeric",
                               transform={"kind": "numeric", "missing": "median", "scale": "none",
                                          "outliers": "none"}),
         "mapping.sensitive_column_role"),
        (lambda p: with_column(p, "contact_email", role="time", feature_type="datetime"),
         "mapping.sensitive_column_role"),
        (lambda p: with_column(p, "batch", role="feature", feature_type="categorical",
                               transform={"kind": "categorical", "missing": "category",
                                          "max_categories": 10, "min_frequency": 1}),
         "mapping.quality_column_unusable"),
        (lambda p: with_column(p, "zone", role="feature", feature_type="numeric",
                               transform={"kind": "numeric", "missing": "median", "scale": "none",
                                          "outliers": "none"}),
         "mapping.type_incompatible"),
        (lambda p: with_column(p, "zone", role="feature", feature_type="categorical"),
         "mapping.transform_required"),
        (lambda p: {**p, "columns": [c if c["role"] != "feature" else {"column": c["column"], "role": "ignore"}
                                     for c in p["columns"]]},
         "mapping.feature_count"),
        (lambda p: {**p, "split": {**p["split"], "fractions_percent": {"train": 90, "validation": 9, "test": 2}}},
         "mapping.split_fractions"),
        (lambda p: {**p, "split": {**p["split"], "strategy": "group_time"}}, "mapping.split_columns_missing"),
        (lambda p: {**p, "split": {**p["split"], "strategy": "random_stratified",
                                   "justification": "No grouping information is available here"}},
         "mapping.split_strategy_not_allowed"),
    ],
)
def test_mapping_policy_violations(clients, eligible, mutate, expected: str) -> None:
    report, marker = eligible
    response = create(clients["analyst2"], report["id"], mutate(mapping_payload()))
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "ml.external_mapping.invalid"
    assert expected in codes(response)
    assert marker not in response.text and "example.invalid" not in response.text


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: {**p, "unexpected": True},
        lambda p: {**p, "target": {**p["target"], "positive_label": "yes"}},
        lambda p: {**p, "columns": [{**p["columns"][0], "extra": 1}, *p["columns"][1:]]},
        lambda p: {**p, "split": {**p["split"], "strategy": "holdout"}},
    ],
)
def test_unknown_fields_and_values_are_rejected(clients, eligible, mutate) -> None:
    response = create(clients["analyst2"], eligible[0]["id"], mutate(mapping_payload()))
    assert response.status_code == 422


def test_accepted_risk_does_not_unlock_but_verified_false_positive_does(env, clients) -> None:
    payload = with_column(mapping_payload(), "contact_email", role="feature", feature_type="categorical",
                          transform={"kind": "categorical", "missing": "category",
                                     "max_categories": 10, "min_frequency": 1})
    accepted, _ = approved_version(clients, "fp-accepted")
    assert "mapping.sensitive_column_role" in codes(create(clients["analyst2"], accepted["id"], payload))

    verified, _ = approved_version(clients, "fp-verified", false_positive_columns={"contact_email"})
    created = create(clients["analyst2"], verified["id"], payload)
    assert created.status_code == 201, created.text

    # A false-positive resolution without its audit event is not verifiable.
    report, _ = profiled(clients["analyst"], "fp-unaudited")
    for finding in report["findings"]:
        if finding["column_name"] == "contact_email":
            sql(env, "INSERT INTO ml_data_finding_resolution (id, organization_id, finding_id, decision, "
                     "rationale, decided_by) VALUES (%s, %s, %s, 'false_positive', 'Unaudited bypass attempt', %s)",
                (uuid4(), env["org_a"], UUID(finding["id"]), env["users"]["admin"]))
    report = resolve(clients["admin"], clients["analyst"].get(f"{DATASETS}/versions/{report['id']}").json())
    assert clients["analyst"].post(f"{DATASETS}/versions/{report['id']}/provenance", json=PROVENANCE).status_code == 201
    assert clients["analyst"].post(f"{DATASETS}/versions/{report['id']}/review-submission").status_code == 201
    for voter in ("admin", "admin2"):
        assert clients[voter].post(f"{DATASETS}/versions/{report['id']}/review-decisions",
                                   json={"decision": "approved", "rationale": "Independent review"}).status_code == 201
    unaudited = create(clients["analyst2"], report["id"], payload)
    assert unaudited.status_code == 422
    assert "mapping.sensitive_column_role" in codes(unaudited)


def test_mapping_validation_never_reads_the_quarantine_file(env, clients) -> None:
    report, _ = approved_version(clients, "no-quarantine-read")
    storage_key = sql(env, "SELECT a.storage_key FROM ml_dataset_asset a JOIN ml_external_dataset_version v "
                           "ON v.asset_id = a.id WHERE v.id = %s", (UUID(report["id"]),))[0][0]
    path = env["quarantine"] / storage_key
    hidden = path.with_name(path.name + ".hidden")
    path.rename(hidden)
    try:
        assert eligibility(clients["analyst"], report["id"])["eligible"] is True
        mapping = submitted_mapping(clients, report["id"])
        assert vote(clients["admin"], mapping).status_code == 201
        assert vote(clients["admin2"], mapping).json()["status"] == "approved"
    finally:
        hidden.rename(path)


# ------------------------------------------------------------------- lifecycle


def test_mapping_lifecycle_etag_two_person_approval_and_supersede(env, clients) -> None:
    report, marker = approved_version(clients, "lifecycle")
    author = clients["analyst2"]
    created = create(author, report["id"])
    assert created.status_code == 201, created.text
    first = created.json()
    etag = created.headers["ETag"]
    assert first["status"] == "draft" and first["version_no"] == 1 and first["row_version"] == 1
    assert created.headers["Location"].endswith(first["id"])
    assert [c["column"] for c in first["mapping_document"]["columns"]] == [
        "component_ref", "zone", "load_level", "contact_email", "incident", "incident_copy", "batch",
    ]
    read = clients["viewer"].get(f"{TRAINING}/mappings/{first['id']}")
    assert read.status_code == 200 and read.headers["ETag"] == etag

    url = f"{TRAINING}/mappings/{first['id']}"
    edit = mapping_payload(split={**mapping_payload()["split"], "dedup": "exact"})
    assert author.put(url, json=edit).status_code == 428
    stale = author.put(url, json=edit, headers={"If-Match": '"' + "0" * 64 + '"'})
    assert stale.status_code == 412 and stale.json()["code"] == "resource.precondition_failed"
    assert clients["analyst"].put(url, json=edit, headers={"If-Match": etag}).json()["code"] == \
        "ml.external_mapping.not_author"
    updated = author.put(url, json=edit, headers={"If-Match": etag})
    assert updated.status_code == 200 and updated.json()["row_version"] == 2
    assert updated.json()["mapping_checksum"] != first["mapping_checksum"]
    assert submit(author, first, etag).status_code == 412
    submitted = submit(author, first, updated.headers["ETag"])
    assert submitted.status_code == 200
    mapping = submitted.json()
    assert mapping["status"] == "submitted" and mapping["policy_snapshot_checksum"]

    frozen = author.put(url, json=mapping_payload(), headers={"If-Match": submitted.headers["ETag"]})
    assert frozen.status_code == 409 and frozen.json()["code"] == "ml.external_mapping.invalid_state"

    once = vote(clients["admin"], mapping)
    assert once.status_code == 201
    assert once.json()["status"] == "submitted" and once.json()["approvals_count"] == 1
    duplicate = vote(clients["admin"], mapping)
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "ml.external_mapping.duplicate_decision"
    approved = vote(clients["admin2"], mapping)
    assert approved.status_code == 201 and approved.json()["status"] == "approved"
    assert approved.json()["approvals_count"] == 2
    summary = eligibility(clients["viewer"], report["id"])["approved_mapping"]
    assert summary["id"] == mapping["id"] and summary["snapshot_valid"] is True

    # A new mapping version supersedes the approved one once it is approved itself.
    second = submitted_mapping(clients, report["id"], payload={**mapping_payload(), "based_on_mapping_id": mapping["id"]})
    assert second["version_no"] == 2 and second["based_on_mapping_id"] == mapping["id"]
    assert vote(clients["admin"], second).status_code == 201
    assert clients["viewer"].get(url).json()["status"] == "approved"
    assert vote(clients["admin3"], second).json()["status"] == "approved"
    old = clients["viewer"].get(url).json()
    assert old["status"] == "superseded" and old["superseded_by"] == second["id"]
    listed = clients["viewer"].get(f"{TRAINING}/dataset-versions/{report['id']}/mappings").json()
    assert [(item["version_no"], item["status"]) for item in listed["items"]] == [(2, "approved"), (1, "superseded")]

    actions = [row[0] for row in sql(env, "SELECT action FROM audit_event WHERE object_type = 'ml_feature_mapping' "
                                          "AND object_id IN (%s, %s) ORDER BY occurred_at, action",
                                     (UUID(mapping["id"]), UUID(second["id"])))]
    for action in ("create", "update", "submit", "approve", "supersede"):
        assert f"ml.external_mapping.{action}" in actions

    # Audit redaction: identifiers, statuses, versions, checksums and codes only.
    details = sql(env, "SELECT coalesce(string_agg(details::text || coalesce(before_hash, '') || "
                       "coalesce(after_hash, ''), ''), '') FROM audit_event WHERE action LIKE 'ml.external_mapping.%%'")[0][0]
    for forbidden in (RATIONALE, marker, "example.invalid", "positive_label", "contact_email", "zone",
                      "Synthetic Risk Office", "rationale"):
        assert forbidden not in details


def test_reject_is_final_and_blocks_further_votes(clients) -> None:
    report, _ = approved_version(clients, "reject-flow")
    mapping = submitted_mapping(clients, report["id"])
    rejected = vote(clients["admin"], mapping, "reject")
    assert rejected.status_code == 201 and rejected.json()["status"] == "rejected"
    late = vote(clients["admin2"], mapping)
    assert late.status_code == 409 and late.json()["code"] == "ml.external_mapping.invalid_state"
    # A new edit is a new mapping version.
    again = submitted_mapping(clients, report["id"])
    assert again["version_no"] == 2


def test_first_approve_then_reject_rejects(clients) -> None:
    report, _ = approved_version(clients, "approve-then-reject")
    mapping = submitted_mapping(clients, report["id"])
    assert vote(clients["admin"], mapping).json()["status"] == "submitted"
    assert vote(clients["admin2"], mapping, "reject").json()["status"] == "rejected"


def test_author_and_dataset_creator_cannot_vote(env, clients) -> None:
    report, _ = approved_version(clients, "self-review")
    own = submitted_mapping(clients, report["id"], author="admin")
    response = vote(clients["admin"], own)
    assert response.status_code == 403 and response.json()["code"] == "ml.external_mapping.self_review"

    created_by_admin, _ = approved_version(clients, "creator-review", uploader="admin3")
    mapping = submitted_mapping(clients, created_by_admin["id"])
    response = vote(clients["admin3"], mapping)
    assert response.status_code == 403 and response.json()["code"] == "ml.external_mapping.creator_review"

    import psycopg

    # The database refuses the same votes even without the API.
    with pytest.raises(psycopg.errors.CheckViolation):
        app_sql(env, "INSERT INTO ml_feature_mapping_decision (id, organization_id, mapping_id, voter_id, decision, "
                     "rationale, mapping_checksum, policy_snapshot_checksum) VALUES (%s, %s, %s, %s, 'approve', "
                     "'Direct database vote', %s, %s)",
                (uuid4(), env["org_a"], UUID(mapping["id"]), env["users"]["admin3"],
                 mapping["mapping_checksum"], mapping["policy_snapshot_checksum"]))


def test_database_guards_for_aegis_app(env, clients) -> None:
    import psycopg

    report, _ = approved_version(clients, "db-guards")
    mapping = submitted_mapping(clients, report["id"])
    mapping_id = UUID(mapping["id"])
    with pytest.raises(psycopg.errors.CheckViolation):
        app_sql(env, "UPDATE ml_feature_mapping SET status = 'approved', decided_at = now() WHERE id = %s", (mapping_id,))
    with pytest.raises(psycopg.errors.CheckViolation):
        app_sql(env, "UPDATE ml_feature_mapping SET mapping_document = '{\"columns\": []}' WHERE id = %s", (mapping_id,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_sql(env, "UPDATE ml_feature_mapping SET revoked_at = now() WHERE id = %s", (mapping_id,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_sql(env, "DELETE FROM ml_feature_mapping WHERE id = %s", (mapping_id,))

    assert vote(clients["admin"], mapping).status_code == 201
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_sql(env, "UPDATE ml_feature_mapping_decision SET decision = 'reject' WHERE mapping_id = %s", (mapping_id,))
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, "UPDATE ml_feature_mapping_decision SET decision = 'reject' WHERE mapping_id = %s", (mapping_id,))

    # Administrative revocation: Admin actor only, audited, never through the API.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_sql(env, "SELECT ml_feature_mapping_revoke(%s, %s, 'Revoked in an integration test', 'it')",
                (mapping_id, env["users"]["analyst"]))
    app_sql(env, "SELECT ml_feature_mapping_revoke(%s, %s, 'Revoked in an integration test', 'it')",
            (mapping_id, env["users"]["admin3"]))
    revoked = clients["viewer"].get(f"{TRAINING}/mappings/{mapping['id']}").json()
    assert revoked["status"] == "revoked" and revoked["revoked_by"] == str(env["users"]["admin3"])
    assert sql(env, "SELECT count(*) FROM audit_event WHERE action = 'ml.external_mapping.revoke' AND object_id = %s",
               (mapping_id,))[0][0] == 1
    assert vote(clients["admin2"], mapping).status_code == 409


def test_external_training_stays_disabled(env, clients) -> None:
    import psycopg

    report, _ = approved_version(clients, "training-disabled")
    mapping = submitted_mapping(clients, report["id"])
    vote(clients["admin"], mapping)
    assert vote(clients["admin2"], mapping).json()["status"] == "approved"
    insert = ("INSERT INTO ml_training_run (id, organization_id, external_dataset_version_id, algorithm, "
              "feature_schema_version, random_seed, split_strategy, hyperparameters, created_by) "
              "VALUES (%s, %s, %s, 'logistic', 'ext-fs-1', 1, 'group', '{}', %s)")
    args = (uuid4(), env["org_a"], UUID(report["id"]), env["users"]["analyst"])
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_sql(env, insert, args)
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, insert, args)
    assert sql(env, "SELECT count(*) FROM ml_training_run")[0][0] == 0

    from aegis_nexus.main import app

    paths = [path for path in app.openapi()["paths"] if path.startswith("/api/v1/ml/external-training")]
    assert sorted(paths) == sorted([
        "/api/v1/ml/external-training/dataset-versions/{version_id}/training-eligibility",
        "/api/v1/ml/external-training/dataset-versions/{version_id}/mappings",
        "/api/v1/ml/external-training/mappings/{mapping_id}",
        "/api/v1/ml/external-training/mappings/{mapping_id}/submission",
        "/api/v1/ml/external-training/mappings/{mapping_id}/decisions",
        # V14.6b: data preparation only (no training, inference or publication route).
        "/api/v1/ml/external-training/dataset-versions/{version_id}/preparations",
        "/api/v1/ml/external-training/preparations/{job_id}",
        "/api/v1/ml/external-training/preparations/{job_id}/cancel",
        # Issue #93: the experimental path of the holder of experimental_ml only (two-person path: no training).
        "/api/v1/ml/external-training/dataset-versions/{version_id}/experimental-readiness",
        "/api/v1/ml/external-training/dataset-versions/{version_id}/experimental-mappings",
        "/api/v1/ml/external-training/dataset-versions/{version_id}/training-runs",
        "/api/v1/ml/external-training/training-runs/{run_id}",
    ])
    assert eligibility(clients["viewer"], report["id"])["training_enabled"] is False
    # an approved two-person mapping never reaches training: the guard needs a sole-holder mapping
    assert sql(env, "SELECT ml_external_training_enabled()")[0][0] is False


# ------------------------------------------------------- isolation, RBAC, CSRF


def test_cross_organization_access_is_not_found(env, clients) -> None:
    """Objects of another organization are invisible (404), never 403."""
    asset, version, mapping_id = uuid4(), uuid4(), uuid4()
    foreign = env["foreign_admin"]
    sql(env, "INSERT INTO ml_dataset_asset (id, organization_id, original_filename, storage_key, asset_format, "
             "detected_media_type, byte_size, sha256, status, uploaded_by) VALUES "
             "(%s, %s, 'f.csv', %s, 'csv', 'text/csv', 4, repeat('b', 64), 'approved', %s)",
        (asset, env["org_b"], str(asset), foreign), bypass_triggers=True)
    sql(env, "INSERT INTO ml_external_dataset_version (id, organization_id, asset_id, name, version_no, status, "
             "target_column, created_by) VALUES (%s, %s, %s, 'foreign', 1, 'approved', 'incident', %s)",
        (version, env["org_b"], asset, foreign), bypass_triggers=True)
    sql(env, "INSERT INTO ml_feature_mapping (id, organization_id, dataset_version_id, version_no, status, "
             "feature_schema_version, split_strategy, target_column, target_kind, positive_label, "
             "mapping_document, mapping_checksum, profile_checksum, provenance_checksum, policy_snapshot, "
             "policy_snapshot_checksum, created_by, submitted_by, submitted_at) VALUES "
             "(%s, %s, %s, 1, 'submitted', 'ext-fs-1', 'group', 'incident', 'binary', '1', '{\"columns\": []}', "
             "repeat('c', 64), repeat('c', 64), repeat('c', 64), '{}', repeat('c', 64), %s, %s, now())",
        (mapping_id, env["org_b"], version, foreign, foreign), bypass_triggers=True)
    foreign_mapping = {"id": str(mapping_id), "mapping_checksum": "c" * 64, "policy_snapshot_checksum": "c" * 64}
    admin = clients["admin"]
    assert admin.get(f"{TRAINING}/dataset-versions/{version}/training-eligibility").status_code == 404
    assert admin.get(f"{TRAINING}/dataset-versions/{version}/mappings").status_code == 404
    assert create(admin, str(version)).status_code == 404
    assert admin.get(f"{TRAINING}/mappings/{mapping_id}").status_code == 404
    assert vote(admin, foreign_mapping).status_code == 404
    assert submit(admin, foreign_mapping, '"x"').status_code == 404
    response = clients["analyst"].get(f"{TRAINING}/mappings/{uuid4()}")
    assert response.status_code == 404 and response.json()["code"] == "ml.external_mapping.not_found"
    # The database also refuses a decision that crosses organizations.
    import psycopg

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        app_sql(env, "INSERT INTO ml_feature_mapping_decision (id, organization_id, mapping_id, voter_id, decision, "
                     "rationale, mapping_checksum, policy_snapshot_checksum) VALUES (%s, %s, %s, %s, 'approve', "
                     "'Cross organization vote', repeat('c', 64), repeat('c', 64))",
                (uuid4(), env["org_a"], mapping_id, env["users"]["admin"]))


def test_rbac_matrix_and_csrf(clients) -> None:
    report, _ = approved_version(clients, "rbac")
    version = report["id"]
    eligibility_url = f"{TRAINING}/dataset-versions/{version}/training-eligibility"
    assert clients["viewer"].get(eligibility_url).status_code == 200
    assert clients["analyst"].get(eligibility_url).status_code == 200
    assert clients["modeler"].get(eligibility_url).status_code == 403
    assert clients["modeler"].get(f"{TRAINING}/dataset-versions/{version}/mappings").status_code == 403
    assert create(clients["viewer"], version).status_code == 403
    assert create(clients["modeler"], version).status_code == 403

    mapping = submitted_mapping(clients, version)
    for name in ("viewer", "modeler", "analyst"):
        response = vote(clients[name], mapping)
        assert response.status_code == 403 and response.json()["code"] == "auth.forbidden"
    assert clients["modeler"].get(f"{TRAINING}/mappings/{mapping['id']}").status_code == 403

    admin = clients["admin"]
    token = admin.headers.pop("X-CSRF-Token")
    try:
        response = vote(admin, mapping)
        assert response.status_code == 403 and response.json()["code"] == "auth.csrf_invalid"
    finally:
        admin.headers["X-CSRF-Token"] = token
    assert vote(admin, mapping).status_code == 201


def test_secret_columns_are_ignore_only_in_database_policy(env, clients) -> None:
    report, _ = profiled(clients["analyst"], "secret-class")
    sql(env, "INSERT INTO ml_data_finding (id, dataset_version_id, finding_type, severity, column_name, "
             "location_document) VALUES (%s, %s, 'secret', 'critical', 'zone', '{\"code\": \"secret.jwt\"}')",
        (uuid4(), UUID(report["id"])))
    assert sql(env, "SELECT ml_column_training_class(%s, 'zone')", (UUID(report["id"]),))[0][0] == "secret"
    assert sql(env, "SELECT ml_column_training_class(%s, 'contact_email')", (UUID(report["id"]),))[0][0] == "personal"
    assert sql(env, "SELECT ml_column_training_class(%s, 'incident_copy')", (UUID(report["id"]),))[0][0] == "leakage"
    assert sql(env, "SELECT ml_column_training_class(%s, 'load_level')", (UUID(report["id"]),))[0][0] == "none"
    document = '{"columns": [{"column": "zone", "role": "group"}]}'
    violations = {row[0] for row in sql(env, "SELECT code FROM ml_feature_mapping_violations(%s, %s, 'incident')",
                                        (UUID(report["id"]), document))}
    assert {"mapping.sensitive_column_role", "mapping.column_missing", "mapping.target_count"} <= violations


def test_revoke_cli_requires_revoke_permission(env, clients, monkeypatch) -> None:
    import io

    from aegis_nexus.cli.revoke_feature_mapping import main

    report, _ = approved_version(clients, "revoke-cli")
    mapping = submitted_mapping(clients, report["id"])
    assert vote(clients["admin"], mapping).status_code == 201
    assert vote(clients["admin2"], mapping).json()["status"] == "approved"
    arguments = ["--mapping-id", mapping["id"], "--actor"]
    monkeypatch.setattr("sys.stdin", io.StringIO("Revoked by the governance board"))
    assert main([*arguments, "analyst"]) == 1
    monkeypatch.setattr("sys.stdin", io.StringIO("short"))
    assert main([*arguments, "admin3"]) == 2
    monkeypatch.setattr("sys.stdin", io.StringIO("Revoked by the governance board"))
    assert main([*arguments, "admin3"]) == 0
    assert clients["viewer"].get(f"{TRAINING}/mappings/{mapping['id']}").json()["status"] == "revoked"
    assert eligibility(clients["viewer"], report["id"])["approved_mapping"] is None
    audit = sql(env, "SELECT details::text FROM audit_event WHERE action = 'ml.external_mapping.revoke' "
                     "AND object_id = %s", (UUID(mapping["id"]),))
    assert len(audit) == 1 and "governance board" not in audit[0][0]


def test_continuous_score_target_mapping_full_cycle(env, clients) -> None:
    """Migration 0010: a numeric score target (regression) goes through the same governance."""
    import psycopg

    report, _ = approved_version(clients, "continuous-target", target="load_level")
    payload = mapping_payload(
        target={"column": "load_level", "kind": "continuous"},
        split={**mapping_payload()["split"], "min_positive": None},
        columns=[
            {"column": "component_ref", "role": "group"},
            {"column": "zone", "role": "feature", "feature_type": "categorical",
             "transform": {"kind": "categorical", "missing": "category", "max_categories": 10, "min_frequency": 1}},
            {"column": "load_level", "role": "target"},
            {"column": "contact_email", "role": "identifier"},
            {"column": "incident", "role": "ignore"},
            {"column": "incident_copy", "role": "ignore"},
            {"column": "batch", "role": "ignore"},
        ],
    )
    with_label = {**payload, "target": {**payload["target"], "positive_label": "1"}}
    assert create(clients["analyst2"], report["id"], with_label).status_code == 422
    binary = {**payload, "target": {"column": "load_level", "kind": "binary", "positive_label": "1"},
              "split": mapping_payload()["split"]}
    refused = create(clients["analyst2"], report["id"], binary)
    assert refused.status_code == 422 and "mapping.target_type_incompatible" in codes(refused)

    mapping = submitted_mapping(clients, report["id"], payload=payload)
    assert mapping["target_kind"] == "continuous" and mapping["positive_label"] is None
    assert vote(clients["admin"], mapping).json()["status"] == "submitted"
    assert vote(clients["admin2"], mapping).json()["status"] == "approved"
    assert eligibility(clients["viewer"], report["id"])["approved_mapping"]["id"] == mapping["id"]

    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, "UPDATE ml_feature_mapping SET positive_label = '1' WHERE id = %s", (UUID(mapping["id"]),),
            bypass_triggers=True)


# ------------------------------------------------------- V14.6a.1 target + re-profiling


def scenario_csv(rows: int = 60) -> bytes:
    """Synthetic scenario dataset shaped like dataset №2 (no real data): numeric score target."""
    rng = secrets.SystemRandom()
    lines = ["run_id,split_group_id,scenario_type,scenario_type_ru,likelihood,impact_score,created_at"]
    kinds = (("ddos", "атака DDoS"), ("outage", "отказ"), ("phishing", "фишинг"))
    for i in range(rows):
        kind, kind_ru = kinds[i % 3]
        lines.append(
            f"run-{secrets.token_hex(6)},grp-{i % 12},{kind},{kind_ru},"
            f"{rng.uniform(0, 1):.4f},{rng.uniform(0, 100):.2f},2026-11-{1 + i % 28:02d}T10:00:00Z"
        )
    return ("\n".join(lines) + "\n").encode("utf-8")


def wait_job(client, job_id: str) -> dict:
    job = client.get(f"{DATASETS}/validation-jobs/{job_id}").json()
    assert job["status"] == "completed", job
    return job


def test_validation_target_impact_score_survives_profile_and_approval(env, clients) -> None:
    """Regression (V14.6a.1): CSV -> validation with target -> profile -> approval -> eligible."""
    report, _ = profiled(clients["analyst"], "regression-impact-score", target="impact_score",
                         content=scenario_csv())
    job = sql(env, "SELECT target_column, based_on_version_id FROM ml_dataset_validation_job "
                   "WHERE dataset_version_id = %s", (UUID(report["id"]),))
    assert job == [("impact_score", None)]
    created = sql(env, "SELECT details->>'target_column_set' FROM audit_event WHERE action = "
                       "'ml.external_datasets.validation_job.create' AND details->>'asset_id' = %s",
                  (report["asset_id"],))
    assert created == [("true",)]
    assert report["target_column"] == "impact_score"
    target = next(c for c in report["columns"] if c["source_name"] == "impact_score")
    assert target["inferred_type"] in ("number", "integer")
    report = govern(clients, report)
    stored = clients["viewer"].get(f"{DATASETS}/versions/{report['id']}").json()
    assert stored["status"] == "approved" and stored["target_column"] == "impact_score"
    result = eligibility(clients["viewer"], report["id"])
    assert "policy.target_not_profiled" not in {b["code"] for b in result["blockers"]}
    assert result["eligible"] is True and result["training_enabled"] is False
    assert clients["viewer"].get(f"{TRAINING}/dataset-versions/{report['id']}/mappings").json()["total"] == 0


def test_reprofile_approved_version_without_target_into_v2(env, clients) -> None:
    """V14.6a.1: v1 approved without target stays immutable; v2 of the same file gets the target."""
    content = scenario_csv()
    v1, _ = approved_version(clients, "reprofile-scenario", target=None, content=content)
    v1_blockers = {b["code"] for b in eligibility(clients["viewer"], v1["id"])["blockers"]}
    assert v1_blockers == {"policy.target_not_profiled"}
    snapshot = sql(env, "SELECT status::text, normalized_checksum, target_column, approved_at FROM "
                        "ml_external_dataset_version WHERE id = %s", (UUID(v1["id"]),))
    approvals_before = sql(env, "SELECT count(*) FROM ml_dataset_approval WHERE dataset_version_id = %s",
                           (UUID(v1["id"]),))
    uploads_before = sql(env, "SELECT count(*) FROM ml_dataset_asset")

    url = f"{DATASETS}/versions/{v1['id']}/reprofiling-jobs"
    body = {"dataset_name": "reprofile-scenario", "target_column": "impact_score"}
    # RBAC and CSRF: Viewer/Modeler cannot, missing CSRF is refused.
    assert clients["viewer"].post(url, json=body).status_code == 403
    assert clients["modeler"].post(url, json=body).status_code == 403
    no_csrf = _client("analyst2")
    no_csrf.headers.pop("X-CSRF-Token")
    assert no_csrf.post(url, json=body).status_code == 403
    # Validation of the request.
    assert clients["analyst2"].post(url, json={"dataset_name": "x"}).status_code == 422
    assert clients["analyst2"].post(url, json={**body, "based_on": "x"}).status_code == 422
    unknown = clients["analyst2"].post(url, json={**body, "target_column": "no_such_column"})
    assert unknown.status_code == 422 and unknown.json()["code"] == "ml.dataset.reprofile_target_unknown"
    missing = clients["analyst2"].post(f"{DATASETS}/versions/{uuid4()}/reprofiling-jobs", json=body)
    assert missing.status_code == 404

    created = clients["analyst2"].post(url, json=body)
    assert created.status_code == 202, created.text
    job = created.json()
    assert job["based_on_version_id"] == v1["id"] and job["target_column"] == "impact_score"
    assert created.headers["Location"].endswith(job["id"])
    repeat = clients["analyst2"].post(url, json=body)
    assert repeat.status_code == 200 and repeat.json()["id"] == job["id"]
    renamed = clients["analyst2"].post(url, json={**body, "dataset_name": "other-name"})
    assert renamed.status_code == 409 and renamed.json()["code"] == "ml.dataset.validation_job_exists"

    job = wait_job(clients["analyst2"], job["id"])
    v2 = job["report"]
    assert v2["id"] != v1["id"] and v2["asset_id"] == v1["asset_id"]
    assert v2["version_no"] == v1["version_no"] + 1 and v2["name"] == v1["name"]
    assert v2["target_column"] == "impact_score" and v2["status"] in ("profiled", "review_required")
    assert v2["profile_checksum"] != v1["profile_checksum"]
    target = next(c for c in v2["columns"] if c["source_name"] == "impact_score")
    assert target["inferred_type"] in ("number", "integer")
    # No new upload, v1 untouched, nothing copied to v2.
    assert sql(env, "SELECT count(*) FROM ml_dataset_asset") == uploads_before
    assert sql(env, "SELECT status::text, normalized_checksum, target_column, approved_at FROM "
                    "ml_external_dataset_version WHERE id = %s", (UUID(v1["id"]),)) == snapshot
    assert sql(env, "SELECT count(*) FROM ml_dataset_approval WHERE dataset_version_id = %s",
               (UUID(v1["id"]),)) == approvals_before
    assert clients["viewer"].get(f"{DATASETS}/versions/{v2['id']}/provenance").status_code == 404
    history = clients["viewer"].get(f"{DATASETS}/versions/{v2['id']}/review-history").json()
    assert history["submission"] is None and history["decisions"] == []
    assert all(f["resolution"] is None for f in v2["findings"])
    audit = sql(env, "SELECT details->>'based_on_version_id', details->>'target_column_set' FROM audit_event "
                     "WHERE action = 'ml.external_datasets.validation_job.reprofile' AND object_id = %s",
                (UUID(job["id"]),))
    assert audit == [(v1["id"], "true")]
    # Same target again on v2 is refused; v1 with a target stays a valid base for another target.
    unchanged = clients["analyst2"].post(f"{DATASETS}/versions/{v2['id']}/reprofiling-jobs", json=body)
    assert unchanged.status_code == 409 and unchanged.json()["code"] == "ml.dataset.reprofile_target_unchanged"

    # v2 goes through the full governance again: the requester is its creator.
    v2 = govern(clients, v2, uploader="analyst2")
    assert clients["viewer"].get(f"{DATASETS}/versions/{v1['id']}").json()["status"] == "approved"
    result = eligibility(clients["viewer"], v2["id"])
    assert result["eligible"] is True and result["blockers"] == [] and result["training_enabled"] is False
    assert result["approved_mapping"] is None
    assert clients["viewer"].get(f"{TRAINING}/dataset-versions/{v2['id']}/mappings").json()["total"] == 0
    assert sql(env, "SELECT count(*) FROM ml_training_run") == [(0,)]
    caps = clients["viewer"].get("/api/v1/ml-capabilities").json()["approved_external"]
    assert caps["training"] is False and caps["inference"] is False and caps["publication"] is False


def test_reprofile_guards_in_the_database(env, clients) -> None:
    """0011: base must be a profiled version of the same asset; one active job per file."""
    import psycopg

    v1, _ = approved_version(clients, "reprofile-guards", target=None, content=scenario_csv(40))
    other, _ = approved_version(clients, "reprofile-other", target=None, content=scenario_csv(40))
    row = sql(env, "SELECT organization_id, asset_id, requested_by FROM ml_dataset_validation_job "
                   "WHERE dataset_version_id = %s", (UUID(v1["id"]),))[0]
    insert = ("INSERT INTO ml_dataset_validation_job (id, organization_id, asset_id, dataset_name, target_column, "
              "status, profiler_version, max_rows, asset_status_before, requested_by, based_on_version_id) "
              "VALUES (%s, %s, %s, 'guard', %s, 'queued', 'p', 10, 'profiled', %s, %s)")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):  # base of another asset
        sql(env, insert, (uuid4(), row[0], row[1], "impact_score", row[2], UUID(other["id"])))
    with pytest.raises(psycopg.errors.CheckViolation):  # target not profiled in the base
        sql(env, insert, (uuid4(), row[0], row[1], "nope", row[2], UUID(v1["id"])))
    with pytest.raises(psycopg.errors.CheckViolation):  # re-profiling always names a target
        sql(env, insert, (uuid4(), row[0], row[1], None, row[2], UUID(v1["id"])))
    sql(env, insert, (uuid4(), row[0], row[1], "impact_score", row[2], UUID(v1["id"])))
    with pytest.raises(psycopg.errors.UniqueViolation):  # a second active job on the same file
        sql(env, insert, (uuid4(), row[0], row[1], "likelihood", row[2], UUID(v1["id"])))
    busy = clients["analyst2"].post(f"{DATASETS}/versions/{v1['id']}/reprofiling-jobs",
                                    json={"dataset_name": "reprofile-guards", "target_column": "likelihood"})
    assert busy.status_code == 409
    sql(env, "UPDATE ml_dataset_validation_job SET status = 'error', failure_code = 'job.stale', "
             "completed_at = clock_timestamp() WHERE dataset_name = 'guard'")
