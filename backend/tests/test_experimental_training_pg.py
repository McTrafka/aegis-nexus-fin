"""Issue #93 on a real PostgreSQL: experimental training of the holder of experimental_ml.

Project Lead decision 2026-11-29: one stable account (``admin`` here, aegisadmin on the pilot) alone
formulates the mapping, starts the preparation and the experimental training. The API runs as
``aegis_app``; the worker runs in-process through ``ml_worker.run_once`` / ``run_training_once`` on an engine
connected as ``aegis_worker``, so grants, SECURITY DEFINER functions and triggers apply exactly as in
production. Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection (CI: PostgreSQL 17).
All data is synthetic and generated here.
"""

from __future__ import annotations

import os
import secrets
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

import test_external_training_api as base

PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

MIGRATIONS = base.MIGRATIONS  # 0001-0018
APP_PASSWORD = "app-" + secrets.token_hex(8)
WORKER_PASSWORD = "wrk-" + secrets.token_hex(8)
TRAINING = base.TRAINING
DATASETS = base.DATASETS
USERS = base.USERS
HOLDER = "admin"          # stands for aegisadmin: the one account holding experimental_ml
OTHER_ADMIN = "admin2"    # an ordinary administrator
LABEL = "Эксперимент · внешние данные · не проверено"
GROUPS = 20
ROWS = 80
PROVENANCE = {**base.PROVENANCE, "permitted_purposes": ["model_training"]}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    from sqlalchemy import URL, create_engine

    db_name = "aegis_it93_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{APP_PASSWORD}'")
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in MIGRATIONS:
            connection.execute((base.ROOT / "migrations" / migration).read_text(encoding="utf-8"))
        connection.execute(f"ALTER ROLE aegis_worker LOGIN PASSWORD '{WORKER_PASSWORD}'")  # test-only activation

    work = tmp_path_factory.mktemp("issue-93")
    (work / "db_password").write_text(APP_PASSWORD, encoding="utf-8")
    (work / "fingerprint_key").write_bytes(secrets.token_bytes(32).hex().encode())
    (work / "split_key").write_bytes(secrets.token_bytes(32).hex().encode())
    from aegis_nexus.ml_prepare.split import split_key_id

    key_id = split_key_id((work / "split_key").read_bytes().strip())
    quarantine = work / "quarantine"
    quarantine.mkdir()
    overrides = {
        "AEGIS_DB_HOST": params.get("host", "localhost"), "AEGIS_DB_PORT": str(params.get("port", "5432")),
        "AEGIS_DB_NAME": db_name, "AEGIS_DB_USER": "aegis_app", "AEGIS_DB_PASSWORD_FILE": str(work / "db_password"),
        "AEGIS_COOKIE_SECURE": "false", "AEGIS_ML_DATASET_QUARANTINE_ROOT": str(quarantine),
        "AEGIS_ML_PROFILE_MAX_ROWS": "500", "AEGIS_ML_FINGERPRINT_KEY_FILE": str(work / "fingerprint_key"),
        "AEGIS_ML_WORKER_ENABLED": "true", "AEGIS_ML_SPLIT_KEY_FILE": str(work / "split_key"),
        "AEGIS_ML_SPLIT_KEY_ID": key_id, "AEGIS_ML_EXTERNAL_TRAINING_ENABLED": "true",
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
        connection.execute("INSERT INTO organization (id, name, organization_type, timezone, status) VALUES "
                           "(%s, 'Org A', 'bank', 'UTC', 'active'), (%s, 'Org B', 'bank', 'UTC', 'inactive')",
                           (org_a, org_b))
        for name, role in [*USERS.items(), ("foreign_admin", "Admin")]:
            user_id = foreign_admin if name == "foreign_admin" else ids[name]
            organization = org_b if name == "foreign_admin" else org_a
            connection.execute("INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                               "VALUES (%s, %s, %s, %s, 'active')",
                               (user_id, organization, name, hash_password(base.PASSWORD)))
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (user_id, role))
        # Operator steps (never the application): the right by account id, then the database switch.
        connection.execute("SELECT aegis_grant_dataset_use(%s, 'experimental_ml', 'Project Lead decision 2026-11-29')",
                           (ids[HOLDER],))
        connection.execute("SELECT aegis_set_external_training(true, 'Issue 93 test: experimental training on')")
    worker_engine = create_engine(URL.create(
        "postgresql+psycopg", username="aegis_worker", password=WORKER_PASSWORD,
        host=params.get("host", "localhost"), port=int(params.get("port", 5432)), database=db_name,
    ))
    yield {
        "users": ids, "db_dsn": db_dsn, "org_a": org_a, "org_b": org_b, "foreign_admin": foreign_admin,
        "app_dsn": make_conninfo(PG_DSN, dbname=db_name, user="aegis_app", password=APP_PASSWORD),
        "worker_dsn": make_conninfo(PG_DSN, dbname=db_name, user="aegis_worker", password=WORKER_PASSWORD),
        "quarantine": quarantine, "split_key": (work / "split_key").read_bytes().strip(), "split_key_id": key_id,
        "worker_engine": worker_engine,
    }
    worker_engine.dispose()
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
        admin.execute("ALTER ROLE aegis_worker NOLOGIN PASSWORD NULL")


@pytest.fixture(scope="module")
def clients(env):
    return {name: base._client(name) for name in USERS}


def sql(env, query: str, params=()):
    return base.sql(env, query, params)


def as_role(env, role: str, query: str, params=(), *, setup: tuple[str, ...] = ()):
    import psycopg

    with psycopg.connect(env[f"{role}_dsn"], autocommit=True) as connection:
        for statement in setup:
            connection.execute(statement)
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else None


def worker_settings(env, **overrides) -> SimpleNamespace:
    values = {
        "ml_worker_lease_seconds": 120, "ml_worker_heartbeat_seconds": 30, "ml_worker_timeout_seconds": 600,
        "ml_worker_max_rows": 50_000, "ml_dataset_quarantine_root": env["quarantine"],
        "ml_external_training_enabled": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def prepare(env) -> str | None:
    from aegis_nexus import ml_worker

    return ml_worker.run_once(env["worker_engine"], worker_settings(env), worker_id="it-worker",
                              split_key=env["split_key"])


def train(env) -> str | None:
    from aegis_nexus import ml_worker

    return ml_worker.run_training_once(env["worker_engine"], worker_settings(env), worker_id="it-worker",
                                       split_key=env["split_key"])


def dataset_csv(marker: str) -> bytes:
    zones = ("core", "edge", "dmz")
    lines = ["component_ref,zone,load_level,contact_email,incident,incident_copy,batch"]
    for i in range(ROWS):
        zone = "" if i == 7 else zones[i % 3]
        incident = (i // 3) % 2
        lines.append(f"cmp-{i % GROUPS},{zone},{(i * 7) % 13}.5,user{i}.{marker}@example.invalid,"
                     f"{incident},{incident},{marker}")
    return ("\n".join(lines) + "\n").encode()


def checked_version(clients, name: str) -> tuple[str, str]:
    """Profiled synthetic version with resolved findings and provenance for model_training; no two-person approval."""
    marker = secrets.token_hex(5)
    report, _ = base.profiled(clients["analyst"], name, content=dataset_csv(marker))
    base.resolve(clients[OTHER_ADMIN], report)
    created = clients["analyst"].post(f"{DATASETS}/versions/{report['id']}/provenance", json=PROVENANCE)
    assert created.status_code == 201, created.text
    return report["id"], marker


def readiness(client, version_id: str) -> dict:
    response = client.get(f"{TRAINING}/dataset-versions/{version_id}/experimental-readiness")
    assert response.status_code == 200, response.text
    return response.json()


def holder_mapping(client, version_id: str):
    return client.post(f"{TRAINING}/dataset-versions/{version_id}/experimental-mappings", json=base.mapping_payload())


def enqueue_prep(client, version_id: str, mapping_id: str):
    return client.post(f"{TRAINING}/dataset-versions/{version_id}/preparations", json={"mapping_id": mapping_id})


def enqueue_run(client, version_id: str, mapping_id: str, prep_id: str, seed: int = 7):
    return client.post(f"{TRAINING}/dataset-versions/{version_id}/training-runs",
                       json={"mapping_id": mapping_id, "preparation_id": prep_id, "seed": seed, "alpha": 1})


def prepared(env, clients, name: str) -> tuple[str, str, str, str]:
    version_id, marker = checked_version(clients, name)
    mapping = holder_mapping(clients[HOLDER], version_id)
    assert mapping.status_code == 201, mapping.text
    job = enqueue_prep(clients[HOLDER], version_id, mapping.json()["id"])
    assert job.status_code == 201, job.text
    assert prepare(env) == "succeeded"
    return version_id, mapping.json()["id"], job.json()["id"], marker


def run_row(env, run_id) -> dict:
    row = sql(env, "SELECT status::text, attempt, failure_code, artifact_checksum, result_checksum, validation_status "
                   "FROM ml_training_run WHERE id = %s", (UUID(str(run_id)),))[0]
    return dict(zip(("status", "attempt", "failure_code", "artifact", "result", "validation_status"), row))


def audits(env, object_id) -> set[tuple[str, str]]:
    rows = sql(env, "SELECT action, result FROM audit_event WHERE object_id = %s", (UUID(str(object_id)),))
    return {(a, r) for a, r in rows}


def denied_codes(env, action: str) -> list[str]:
    return [r[0] for r in sql(env, "SELECT details->>'code' FROM audit_event WHERE action = %s AND result = 'denied' "
                                   "ORDER BY occurred_at", (action,))]


# ------------------------------------------------------------------- happy path


def test_holder_path_dataset_mapping_preparation_training_experimental_external(env, clients) -> None:
    version_id, marker = checked_version(clients, "exp-happy")
    holder, other = clients[HOLDER], clients[OTHER_ADMIN]
    state = readiness(holder, version_id)
    assert state["granted"] and state["eligible"] and state["experimental_training_enabled"], state
    assert state["can_create_mapping"] and not state["can_train"] and state["label"] == LABEL
    assert readiness(other, version_id)["granted"] is False
    # the two-person eligibility is unchanged: without two approvals the version is not eligible there
    two_person = holder.get(f"{TRAINING}/dataset-versions/{version_id}/training-eligibility").json()
    assert two_person["eligible"] is False and two_person["training_enabled"] is False
    assert two_person["experimental_training_enabled"] is True

    # ordinary administrator and other roles cannot use the experimental path
    for name in (OTHER_ADMIN, "admin3"):
        refused = holder_mapping(clients[name], version_id)
        assert refused.status_code == 403 and refused.json()["code"] == "ml.experimental_training.not_granted", name
    for name in ("analyst", "modeler", "viewer"):
        assert holder_mapping(clients[name], version_id).status_code == 403, name

    created = holder_mapping(holder, version_id)
    assert created.status_code == 201, created.text
    mapping = created.json()
    assert mapping["approval_mode"] == "sole_holder" and mapping["status"] == "approved"
    assert mapping["holder_approved_by"] == str(env["users"][HOLDER]) and mapping["approvals_required"] == 0
    assert mapping["decisions"] == []
    # no votes on a sole-holder mapping
    vote = base.vote(other, mapping)
    assert vote.status_code == 409 and vote.json()["code"] == "ml.external_mapping.sole_holder"

    refused = enqueue_prep(other, version_id, mapping["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "ml.experimental_training.not_granted"
    job = enqueue_prep(holder, version_id, mapping["id"])
    assert job.status_code == 201, job.text
    assert prepare(env) == "succeeded"
    prep = holder.get(f"{TRAINING}/preparations/{job.json()['id']}").json()
    assert prep["status"] == "succeeded" and prep["result"]["rows_read"] == ROWS

    state = readiness(holder, version_id)
    assert state["can_train"] and state["preparation_status"] == "succeeded"
    refused = enqueue_run(other, version_id, mapping["id"], prep["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "ml.experimental_training.not_granted"
    queued = enqueue_run(holder, version_id, mapping["id"], prep["id"])
    assert queued.status_code == 201, queued.text
    run = queued.json()
    assert run["status"] == "queued" and run["validation_status"] == "experimental_external" and run["label"] == LABEL
    assert train(env) == "succeeded"

    read = clients["viewer"].get(f"{TRAINING}/training-runs/{run['id']}")
    assert read.status_code == 200, read.text
    body = read.json()
    assert body["status"] == "succeeded" and body["validation_status"] == "experimental_external"
    assert body["algorithm"] == "ridge-closed-form-1" and body["attempt"] == 1
    metrics = body["metrics"]
    for part in ("validation", "test"):
        assert metrics[part]["rows"] > 0 and {"auc", "accuracy", "brier"} <= set(metrics[part]), metrics
    assert metrics["train_rows"] == body["rows"]["train"] > 0
    assert sum(body["rows"].values()) == ROWS
    assert len(body["artifact_checksum"]) == 64 and len(body["result_checksum"]) == 64
    for leaked in (marker, "cmp-", "example.invalid", "core", "edge", "dmz"):
        assert leaked not in read.text, leaked
    listing = clients["viewer"].get(f"{TRAINING}/dataset-versions/{version_id}/training-runs").json()
    assert [item["id"] for item in listing["items"]] == [run["id"]]

    # audit of every stage, ids and checksums only
    assert {("ml.external_mapping.create", "success"), ("ml.external_mapping.submit", "success"),
            ("ml.external_mapping.holder_approve", "success")} <= audits(env, mapping["id"])
    assert {("ml.external_training.run.enqueue", "success"), ("ml.external_training.run.claim", "success"),
            ("ml.external_training.run.complete", "success")} <= audits(env, run["id"])
    assert "grant.not_held" in denied_codes(env, "ml.external_mapping.holder_approve")
    assert "grant.not_held" in denied_codes(env, "ml.external_training.prep_job.enqueue")
    assert "grant.not_held" in denied_codes(env, "ml.external_training.run.create")
    everything = sql(env, "SELECT string_agg(details::text, '') FROM audit_event")[0][0]
    assert marker not in everything and "example.invalid" not in everything

    # the experimental result is nowhere else: no model, no prediction, no synthetic_only label
    assert sql(env, "SELECT count(*) FROM ml_model_version")[0][0] == 0
    assert sql(env, "SELECT count(*) FROM ml_prediction")[0][0] == 0
    models = clients["viewer"].get("/api/v1/ml/models").json()
    assert run["id"] not in str(models)
    capabilities = clients["viewer"].get("/api/v1/ml-capabilities").json()
    assert capabilities["synthetic_only"] is True


def test_same_seed_reproduces_the_artifact_and_another_seed_changes_the_config(env, clients) -> None:
    version_id, mapping_id, prep_id, _ = prepared(env, clients, "exp-repro")
    checksums = []
    for seed in (11, 11, 12):
        queued = enqueue_run(clients[HOLDER], version_id, mapping_id, prep_id, seed=seed)
        assert queued.status_code == 201, queued.text
        assert train(env) == "succeeded"
        body = clients[HOLDER].get(f"{TRAINING}/training-runs/{queued.json()['id']}").json()
        checksums.append((body["config_checksum"], body["artifact_checksum"], body["result_checksum"], body["metrics"]))
    assert checksums[0] == checksums[1]
    assert checksums[2][0] != checksums[0][0] and checksums[2][1] != checksums[0][1]


# ------------------------------------------------------------------ flag boundary


def test_flag_off_in_the_api_and_in_the_database(env, clients, monkeypatch) -> None:
    from aegis_nexus.settings import get_settings

    version_id, mapping_id, prep_id, _ = prepared(env, clients, "exp-flag")
    holder = clients[HOLDER]
    monkeypatch.setenv("AEGIS_ML_EXTERNAL_TRAINING_ENABLED", "false")
    get_settings.cache_clear()
    try:
        refused = enqueue_run(holder, version_id, mapping_id, prep_id)
        assert refused.status_code == 503 and refused.json()["code"] == "ml.experimental_training.disabled"
        assert readiness(holder, version_id)["experimental_training_enabled"] is False
    finally:
        monkeypatch.setenv("AEGIS_ML_EXTERNAL_TRAINING_ENABLED", "true")
        get_settings.cache_clear()
    queued = enqueue_run(holder, version_id, mapping_id, prep_id)
    assert queued.status_code == 201, queued.text
    sql(env, "SELECT aegis_set_external_training(false, 'Issue 93 test: switch off in the database')")
    try:
        refused = enqueue_run(holder, version_id, mapping_id, prep_id, seed=99)
        assert refused.status_code == 503 and refused.json()["code"] == "ml.experimental_training.disabled"
        assert train(env) is None  # the worker gets nothing while the switch is off; the run stays queued
        assert run_row(env, queued.json()["id"])["status"] == "queued"
    finally:
        sql(env, "SELECT aegis_set_external_training(true, 'Issue 93 test: switch on again')")
    assert train(env) == "succeeded"
    codes = denied_codes(env, "ml.external_training.run.create")
    assert "switch.api_disabled" in codes and "switch.database_disabled" in codes


def test_flag_cannot_be_bypassed_by_session_parameters(env, clients) -> None:
    """aegis_app cannot turn the database stage on: no session parameter is read, no switch is writable."""
    import psycopg

    version_id, mapping_id, prep_id, _ = prepared(env, clients, "exp-bypass")
    row = sql(env, "SELECT mapping_checksum, policy_snapshot_checksum FROM ml_feature_mapping WHERE id = %s",
              (UUID(mapping_id),))[0]
    sql(env, "SELECT aegis_set_external_training(false, 'Issue 93 test: bypass attempts follow')")
    sessions = ("SET aegis.external_training_enabled = 'on'", "SET ml.external_training_enabled = 'true'",
                "SET aegis.ml_external_training_enabled = '1'")
    try:
        assert as_role(env, "app", "SELECT ml_external_training_enabled()", setup=sessions)[0][0] is False
        assert as_role(env, "app", "SELECT current_setting('aegis.external_training_enabled')", setup=sessions)[0][0] == "on"
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
            as_role(env, "app", "SELECT ml_train_job_enqueue(%s, %s, %s, %s, %s, 1, '{\"alpha\": \"1\"}', "
                                "'{\"algorithm\": \"ridge-closed-form-1\"}', repeat('a', 64), 'bypass-attempt-1')",
                    (env["org_a"], UUID(version_id), UUID(mapping_id), UUID(prep_id), env["users"][HOLDER]),
                    setup=sessions)
        for statement in (
            "UPDATE ml_external_training_switch SET enabled = true, change_note = 'enabled by the application'",
            "SELECT aegis_set_external_training(true, 'enabled by the application role')",
            "SET session_replication_role = replica",
            "SET ROLE aegis_function_owner",
            "INSERT INTO ml_training_run (id, organization_id, external_dataset_version_id, algorithm, "
            "feature_schema_version, random_seed, split_strategy, hyperparameters, created_by) "
            "VALUES (gen_random_uuid(), '%s', '%s', 'x', 'x', 1, 'group', '{}', '%s')"
            % (env["org_a"], version_id, env["users"][HOLDER]),
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                as_role(env, "app", statement, setup=sessions)
        # even a superuser insert (privileges bypassed, triggers active) is refused while the switch is off
        with pytest.raises(psycopg.errors.CheckViolation, match="external training is disabled"):
            sql(env, "INSERT INTO ml_training_run (id, organization_id, external_dataset_version_id, algorithm, "
                     "feature_schema_version, random_seed, split_strategy, hyperparameters, created_by, mapping_id, "
                     "prep_job_id, mapping_checksum, profile_checksum, policy_snapshot_checksum, asset_sha256, "
                     "prep_config_checksum, prep_result_checksum, config, config_checksum) "
                     "SELECT gen_random_uuid(), j.organization_id, j.dataset_version_id, 'x', 'x', 1, 'group', '{}', "
                     "j.requested_by, j.mapping_id, j.id, j.mapping_checksum, j.profile_checksum, "
                     "j.policy_snapshot_checksum, j.asset_sha256, j.config_checksum, j.result_checksum, '{}', "
                     "repeat('a', 64) FROM ml_training_prep_job j WHERE j.id = %s", (UUID(prep_id),))
        assert as_role(env, "worker", "SELECT count(*) FROM ml_train_job_claim('bypass', 60)", setup=sessions)[0][0] == 0
    finally:
        sql(env, "SELECT aegis_set_external_training(true, 'Issue 93 test: bypass attempts done')")
    assert row is not None and sql(env, "SELECT count(*) FROM ml_training_run WHERE mapping_id = %s",
                                   (UUID(mapping_id),))[0][0] == 0


# ------------------------------------------------------------------ the right


def test_revocation_between_the_stages_and_before_the_worker(env, clients, monkeypatch) -> None:
    import psycopg

    holder_id = env["users"][HOLDER]

    def revoke(note: str) -> None:
        sql(env, "SELECT aegis_revoke_dataset_use(%s, 'experimental_ml', %s)", (holder_id, note))

    def regrant(note: str) -> None:
        sql(env, "SELECT aegis_grant_dataset_use(%s, 'experimental_ml', %s)", (holder_id, note))

    holder = clients[HOLDER]
    # (a) after the mapping approval: no preparation
    version_id, _ = checked_version(clients, "exp-revoke-a")
    mapping = holder_mapping(holder, version_id).json()
    revoke("Revoked after the mapping approval")
    try:
        refused = enqueue_prep(holder, version_id, mapping["id"])
        assert refused.status_code == 403 and refused.json()["code"] == "ml.experimental_training.not_granted"
        assert readiness(holder, version_id)["granted"] is False
    finally:
        regrant("Granted again after check a")

    # (b) a queued preparation is not handed to the worker after a revocation
    job = enqueue_prep(holder, version_id, mapping["id"]).json()
    revoke("Revoked while the preparation is queued")
    try:
        assert prepare(env) is None
        row = sql(env, "SELECT status::text, failure_code FROM ml_training_prep_job WHERE id = %s", (UUID(job["id"]),))[0]
        assert row == ("failed", "policy.blocked")
        assert ("ml.external_training.prep_job.claim", "denied") in audits(env, job["id"])
    finally:
        regrant("Granted again after check b")

    # (c) a queued training run is not handed to the worker after a revocation
    version_id, mapping_id, prep_id, _ = prepared(env, clients, "exp-revoke-c")
    run = enqueue_run(holder, version_id, mapping_id, prep_id).json()
    revoke("Revoked while the training run is queued")
    try:
        assert train(env) is None
        assert run_row(env, run["id"])["status"] == "failed" and run_row(env, run["id"])["failure_code"] == "policy.blocked"
        assert ("ml.external_training.run.claim", "denied") in audits(env, run["id"])
        refused = enqueue_run(holder, version_id, mapping_id, prep_id, seed=8)
        assert refused.status_code == 403 and refused.json()["code"] == "ml.experimental_training.not_granted"
    finally:
        regrant("Granted again after check c")

    # (d) revoked while the worker trains: the result is refused at completion
    from aegis_nexus import ml_worker

    original = ml_worker.run_training

    def revoking(*args, **kwargs):
        result = original(*args, **kwargs)
        revoke("Revoked during the training run")
        return result

    monkeypatch.setattr(ml_worker, "run_training", revoking)
    run = enqueue_run(holder, version_id, mapping_id, prep_id, seed=9).json()
    try:
        assert train(env) == "failed"
        assert run_row(env, run["id"])["failure_code"] == "policy.blocked"
        assert run_row(env, run["id"])["artifact"] is None
        assert ("ml.external_training.run.complete", "denied") in audits(env, run["id"])
    finally:
        monkeypatch.setattr(ml_worker, "run_training", original)
        regrant("Granted again after check d")
    # the right of infrastructure_model gives nothing here, and the holder of one purpose is not the other
    sql(env, "SELECT aegis_grant_dataset_use(%s, 'infrastructure_model', 'Infrastructure right of another admin')",
        (env["users"][OTHER_ADMIN],))
    refused = enqueue_run(clients[OTHER_ADMIN], version_id, mapping_id, prep_id, seed=10)
    assert refused.status_code == 403
    with pytest.raises(psycopg.errors.UniqueViolation):
        sql(env, "SELECT aegis_grant_dataset_use(%s, 'experimental_ml', 'A second holder is refused')",
            (env["users"][OTHER_ADMIN],))


# --------------------------------------------------------------------- the lease


def test_lost_lease_discards_the_result_and_requeues(env, clients) -> None:
    version_id, mapping_id, prep_id, _ = prepared(env, clients, "exp-lease")
    run = enqueue_run(clients[HOLDER], version_id, mapping_id, prep_id).json()
    run_id = UUID(run["id"])
    for attempt in (1, 2, 3):
        claimed = as_role(env, "worker", "SELECT run_id, lease_token FROM ml_train_job_claim('it-lost', 30)")
        assert claimed and claimed[0][0] == run_id
        token = claimed[0][1]
        sql(env, "UPDATE ml_training_run SET lease_expires_at = clock_timestamp() - interval '1 second' WHERE id = %s",
            (run_id,))
        assert as_role(env, "worker", "SELECT ml_train_job_heartbeat(%s, %s, 30)", (run_id, token))[0][0] is False
        assert as_role(env, "worker", "SELECT ml_train_job_input(%s, %s)", (run_id, token))[0][0] is None
        assert as_role(env, "worker", "SELECT ml_train_job_reap()")[0][0] == 1
        state = run_row(env, run_id)
        assert state["attempt"] == attempt
        assert state["status"] == ("queued" if attempt < 3 else "failed")
    assert run_row(env, run_id)["failure_code"] == "lease_expired"
    assert ("ml.external_training.run.lease_expired", "failed") in audits(env, run_id)
    # a late result with a stale token is not accepted
    assert as_role(env, "worker", "SELECT ml_train_job_complete(%s, %s, '{}', repeat('a', 64))",
                   (run_id, uuid4()))[0][0] is None


# ---------------------------------------------------------------- database guards


def test_database_guards_of_the_training_queue(env, clients) -> None:
    import psycopg

    version_id, mapping_id, prep_id, _ = prepared(env, clients, "exp-guards")
    run = enqueue_run(clients[HOLDER], version_id, mapping_id, prep_id).json()
    run_id = UUID(run["id"])
    for statement in (f"UPDATE ml_training_run SET status = 'succeeded' WHERE id = '{run_id}'",
                      f"DELETE FROM ml_training_run WHERE id = '{run_id}'",
                      f"UPDATE ml_training_run SET validation_status = 'synthetic_only' WHERE id = '{run_id}'"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            as_role(env, "app", statement)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_role(env, "worker", f"SELECT * FROM ml_training_run WHERE id = '{run_id}'")
    # pinned fields and the label cannot change even for a privileged session
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, "UPDATE ml_training_run SET validation_status = 'synthetic_only' WHERE id = %s", (run_id,))
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, "UPDATE ml_training_run SET random_seed = random_seed + 1 WHERE id = %s", (run_id,))
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, "UPDATE ml_training_run SET status = 'succeeded' WHERE id = %s", (run_id,))
    assert train(env) == "succeeded"
    with pytest.raises(psycopg.errors.CheckViolation, match="immutable"):
        sql(env, "UPDATE ml_training_run SET metrics = '{}' WHERE id = %s", (run_id,))
    # a sole-holder mapping cannot be inserted for an account without the right, not even by aegis_app SQL
    payload = sql(env, "SELECT mapping_document::text, mapping_checksum, profile_checksum FROM ml_feature_mapping "
                       "WHERE id = %s", (UUID(mapping_id),))[0]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_role(env, "app", "INSERT INTO ml_feature_mapping (id, organization_id, dataset_version_id, version_no, "
                            "feature_schema_version, split_strategy, target_column, target_kind, positive_label, "
                            "mapping_document, mapping_checksum, profile_checksum, created_by, approval_mode) "
                            "VALUES (gen_random_uuid(), %s, %s, 2, 'ext-fs-1', 'group', 'incident', 'binary', '1', "
                            "CAST(%s AS jsonb), %s, %s, %s, 'sole_holder')",
                (env["org_a"], UUID(version_id), payload[0], payload[1], payload[2], env["users"][OTHER_ADMIN]))
    # the security definer set: 17 functions, owner aegis_function_owner, no PUBLIC EXECUTE
    rows = sql(env, "SELECT count(*), bool_and(pg_get_userbyid(proowner) = 'aegis_function_owner'), "
                    "bool_and(proacl IS NOT NULL) FROM pg_proc WHERE prosecdef")
    assert rows[0] == (17, True, True)


def test_two_person_mapping_path_is_unchanged(env, clients) -> None:
    report, _ = base.approved_version(clients, "exp-two-person")
    mapping = base.submitted_mapping(clients, report["id"])
    assert mapping["approval_mode"] == "two_person" and mapping["approvals_required"] == 2
    first = base.vote(clients["admin"], mapping)
    assert first.status_code == 201 and first.json()["status"] == "submitted"
    second = base.vote(clients["admin2"], mapping)
    assert second.status_code == 201 and second.json()["status"] == "approved", second.text
    # the holder right does not let the holder approve a two-person mapping alone, and no training on it
    assert sql(env, "SELECT approval_mode, holder_approved_by FROM ml_feature_mapping WHERE id = %s",
               (UUID(mapping["id"]),))[0] == ("two_person", None)
    refused = enqueue_run(clients[HOLDER], report["id"], mapping["id"], str(uuid4()))
    assert refused.status_code == 404


def test_another_organization_sees_nothing(env, clients) -> None:
    version_id, mapping_id, prep_id, _ = prepared(env, clients, "exp-foreign")
    sql(env, "UPDATE organization SET status = 'inactive' WHERE id = %s", (env["org_a"],))
    sql(env, "UPDATE organization SET status = 'active' WHERE id = %s", (env["org_b"],))
    try:
        foreign = base._client("foreign_admin")
        assert foreign.get(f"{TRAINING}/dataset-versions/{version_id}/experimental-readiness").status_code == 404
        assert enqueue_run(foreign, version_id, mapping_id, prep_id).status_code in {403, 404}
    finally:
        sql(env, "UPDATE organization SET status = 'inactive' WHERE id = %s", (env["org_b"],))
        sql(env, "UPDATE organization SET status = 'active' WHERE id = %s", (env["org_a"],))
