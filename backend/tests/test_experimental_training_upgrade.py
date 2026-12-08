"""Migration 0017 on top of an existing 0001-0016 database (PostgreSQL).

The database is built with 0001-0016 only. Before 0017 it holds a dataset version approved by two
administrators, a feature mapping approved by two votes (written through the 0009 guards, as the 0.20
application did) and the right infrastructure_model of one account. Then 0017 is applied. Checked afterwards:
the registry; the mapping is unchanged and is a two_person mapping; the grants are unchanged and nobody
holds experimental_ml; the database switch is off; ml_training_run is empty and no path can write it for a
two-person mapping; the SECURITY DEFINER set is the 0017 set with the hardened owner and search_path.
Runs when ``AEGIS_TEST_PG_DSN`` is set (CI: PostgreSQL 17). Synthetic data only.
"""

from __future__ import annotations

import json
import os
import secrets
from uuid import UUID, uuid4

import pytest

import test_external_training_api as base

PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

M17 = "0017_experimental_external_training.sql"
BEFORE = base.MIGRATIONS[:base.MIGRATIONS.index(M17)]  # 0001-0016 (later migrations are not applied yet)
APP_PASSWORD = "app-" + secrets.token_hex(8)


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    assert BEFORE[-1] == "0016_import_dataset_commit_guard.sql"
    db_name = "aegis_up17_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{APP_PASSWORD}'")
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in BEFORE:
            connection.execute((base.ROOT / "migrations" / migration).read_text(encoding="utf-8"))
    work = tmp_path_factory.mktemp("issue-93-upgrade")
    (work / "db_password").write_text(APP_PASSWORD, encoding="utf-8")
    (work / "fingerprint_key").write_bytes(secrets.token_bytes(32).hex().encode())
    quarantine = work / "quarantine"
    quarantine.mkdir()
    overrides = {
        "AEGIS_DB_HOST": params.get("host", "localhost"), "AEGIS_DB_PORT": str(params.get("port", "5432")),
        "AEGIS_DB_NAME": db_name, "AEGIS_DB_USER": "aegis_app", "AEGIS_DB_PASSWORD_FILE": str(work / "db_password"),
        "AEGIS_COOKIE_SECURE": "false", "AEGIS_ML_DATASET_QUARANTINE_ROOT": str(quarantine),
        "AEGIS_ML_PROFILE_MAX_ROWS": "500", "AEGIS_ML_FINGERPRINT_KEY_FILE": str(work / "fingerprint_key"),
    }
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    for key in ("AEGIS_ML_EXTERNAL_TRAINING_ENABLED",):
        previous.setdefault(key, os.environ.get(key))
        os.environ.pop(key, None)  # the default (off)
    from aegis_nexus.database import get_engine
    from aegis_nexus.security import hash_password
    from aegis_nexus.settings import get_settings

    get_settings.cache_clear()
    get_engine.cache_clear()
    org = uuid4()
    ids = {name: uuid4() for name in base.USERS}
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute("INSERT INTO organization (id, name, organization_type, timezone, status) "
                           "VALUES (%s, 'Org A', 'bank', 'UTC', 'active')", (org,))
        for name, role in base.USERS.items():
            connection.execute("INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                               "VALUES (%s, %s, %s, %s, 'active')", (ids[name], org, name, hash_password(base.PASSWORD)))
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (ids[name], role))
        connection.execute("SELECT aegis_grant_dataset_use(%s, 'infrastructure_model', 'Project Lead decision 2026-11-29')",
                           (ids["admin"],))
    yield {"users": ids, "db_dsn": db_dsn, "org": org,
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


def sql(env, query: str, params=()):
    return base.sql(env, query, params)


def two_person_mapping_before_0017(env, clients, version_id: str) -> UUID:
    """A mapping approved by two votes, written as the 0.20 application wrote it (0009 guards apply)."""
    from sqlalchemy import text

    from aegis_nexus import canonical
    from aegis_nexus import external_training as et
    from aegis_nexus.database import get_engine
    from aegis_nexus.routers.external_training import FeatureMappingCreate

    def blockers_0020(connection, version, organization, mode="two_person"):
        return list(connection.execute(
            text("SELECT DISTINCT reason FROM ml_external_training_blockers(:id, :org) ORDER BY reason"),
            {"id": version, "org": organization}).scalars())

    payload = FeatureMappingCreate(**base.mapping_payload()).model_dump(mode="python")
    mapping_id = uuid4()
    author, voters = env["users"]["analyst2"], (env["users"]["admin"], env["users"]["admin2"])
    original = et.training_blockers
    et.training_blockers = blockers_0020
    try:
        with get_engine().begin() as c:
            document, checksum = et._validated(c, UUID(version_id), payload)
            assert not blockers_0020(c, UUID(version_id), env["org"])
            c.execute(text("""
                INSERT INTO ml_feature_mapping (id, organization_id, dataset_version_id, version_no, feature_schema_version,
                    split_strategy, target_column, target_kind, positive_label, mapping_document, mapping_checksum,
                    profile_checksum, created_by)
                VALUES (:id, :org, :v, 1, :fsv, :strategy, :target, :kind, :label, CAST(:doc AS jsonb), :checksum,
                        :profile, :author)"""),
                {"id": mapping_id, "org": env["org"], "v": UUID(version_id), "fsv": document["feature_schema_version"],
                 "strategy": document["split"]["strategy"], "target": document["target"]["column"],
                 "kind": document["target"]["kind"], "label": document["target"]["positive_label"],
                 "doc": canonical.canonical_bytes(document).decode("utf-8"), "checksum": checksum,
                 "profile": document["profile_checksum"], "author": author})
            snapshot, snapshot_checksum = et.policy_snapshot(c, UUID(version_id), env["org"])
            c.execute(text("""
                UPDATE ml_feature_mapping SET status = 'submitted', submitted_by = :author, submitted_at = clock_timestamp(),
                       provenance_checksum = :prov, policy_snapshot = CAST(:snap AS jsonb), policy_snapshot_checksum = :sc,
                       row_version = row_version + 1, updated_at = clock_timestamp() WHERE id = :id"""),
                {"author": author, "prov": snapshot["provenance_checksum"], "snap": json.dumps(snapshot, sort_keys=True),
                 "sc": snapshot_checksum, "id": mapping_id})
            for voter in voters:
                c.execute(text("""
                    INSERT INTO ml_feature_mapping_decision (id, organization_id, mapping_id, voter_id, decision, rationale,
                        mapping_checksum, policy_snapshot_checksum)
                    VALUES (:id, :org, :m, :voter, 'approve', 'Independent mapping review', :checksum, :sc)"""),
                    {"id": uuid4(), "org": env["org"], "m": mapping_id, "voter": voter, "checksum": checksum,
                     "sc": snapshot_checksum})
            c.execute(text("UPDATE ml_feature_mapping SET status = 'approved', decided_at = clock_timestamp(), "
                           "updated_at = clock_timestamp() WHERE id = :id"), {"id": mapping_id})
    finally:
        et.training_blockers = original
    return mapping_id


def test_0017_over_0001_0016_keeps_mappings_grants_and_training_closed(env) -> None:
    import psycopg

    clients = {name: base._client(name) for name in base.USERS}
    report, _ = base.approved_version(clients, "pre-0017")
    version_id = report["id"]
    mapping_id = two_person_mapping_before_0017(env, clients, version_id)
    mapping_before = sql(env, "SELECT to_jsonb(m) FROM ml_feature_mapping m WHERE id = %s", (mapping_id,))[0][0]
    decisions_before = sql(env, "SELECT count(*) FROM ml_feature_mapping_decision WHERE mapping_id = %s", (mapping_id,))
    grants_before = sql(env, "SELECT id, user_id, purpose, revoked_at FROM dataset_use_grant ORDER BY id")
    assert mapping_before["status"] == "approved"

    # ---- apply 0017 on the existing schema
    base.sql(env, (base.ROOT / "migrations" / M17).read_text(encoding="utf-8"), None)
    versions = sql(env, "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")[0][0]
    assert versions.endswith(",0015,0016,0017")

    # the two-person mapping is unchanged (plus the new columns with their defaults)
    after = sql(env, "SELECT to_jsonb(m) FROM ml_feature_mapping m WHERE id = %s", (mapping_id,))[0][0]
    assert after.pop("approval_mode") == "two_person" and after.pop("holder_approved_by") is None
    assert after == mapping_before
    assert sql(env, "SELECT count(*) FROM ml_feature_mapping_decision WHERE mapping_id = %s", (mapping_id,)) == decisions_before
    read = clients["viewer"].get(f"{base.TRAINING}/mappings/{mapping_id}").json()
    assert read["approval_mode"] == "two_person" and read["approvals_count"] == 2
    eligibility = clients["viewer"].get(f"{base.TRAINING}/dataset-versions/{version_id}/training-eligibility").json()
    assert eligibility["eligible"] is True and eligibility["approved_mapping"]["id"] == str(mapping_id)
    assert eligibility["approved_mapping"]["snapshot_valid"] is True
    assert eligibility["training_enabled"] is False and eligibility["experimental_training_enabled"] is False

    # grants unchanged; the infrastructure right gives no experimental right; nobody holds experimental_ml
    assert sql(env, "SELECT id, user_id, purpose, revoked_at FROM dataset_use_grant ORDER BY id") == grants_before
    assert sql(env, "SELECT count(*) FROM dataset_use_grant WHERE purpose = 'experimental_ml'")[0][0] == 0
    state = clients["admin"].get(f"{base.TRAINING}/dataset-versions/{version_id}/experimental-readiness").json()
    assert state["granted"] is False and state["experimental_training_enabled"] is False
    refused = clients["admin"].post(f"{base.TRAINING}/dataset-versions/{version_id}/experimental-mappings",
                                    json=base.mapping_payload())
    assert refused.status_code == 403 and refused.json()["code"] == "ml.experimental_training.not_granted"

    # the switch is off, the queue is empty and a two-person mapping never reaches training
    assert sql(env, "SELECT enabled FROM ml_external_training_switch")[0][0] is False
    assert sql(env, "SELECT count(*) FROM ml_training_run")[0][0] == 0
    sql(env, "SELECT aegis_set_external_training(true, 'Upgrade test: switch on for the guard check')")
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, "SELECT aegis_grant_dataset_use(%s, 'experimental_ml', 'Upgrade test: an Analyst is no holder')",
            (env["users"]["analyst2"],))
    with pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.InsufficientPrivilege)):
        sql(env, "INSERT INTO ml_training_run (id, organization_id, external_dataset_version_id, algorithm, "
                 "feature_schema_version, random_seed, split_strategy, hyperparameters, created_by, mapping_id, "
                 "prep_job_id, mapping_checksum, profile_checksum, policy_snapshot_checksum, asset_sha256, "
                 "prep_config_checksum, prep_result_checksum, config, config_checksum) "
                 "SELECT gen_random_uuid(), m.organization_id, m.dataset_version_id, 'x', 'x', 1, 'group', '{}', "
                 "m.created_by, m.id, gen_random_uuid(), m.mapping_checksum, m.profile_checksum, "
                 "m.policy_snapshot_checksum, repeat('a', 64), repeat('a', 64), repeat('a', 64), '{}', repeat('a', 64) "
                 "FROM ml_feature_mapping m WHERE m.id = %s", (mapping_id,))
    sql(env, "SELECT aegis_set_external_training(false, 'Upgrade test: switch off again')")
    assert sql(env, "SELECT count(*) FROM ml_training_run")[0][0] == 0

    # SECURITY DEFINER set of 0017: 17 functions, hardened owner and search_path, no PUBLIC EXECUTE
    rows = sql(env, """
        SELECT count(*), bool_and(pg_get_userbyid(p.proowner) = 'aegis_function_owner'),
               bool_and(p.proconfig = ARRAY['search_path=pg_catalog, public, pg_temp']), bool_and(p.proacl IS NOT NULL)
          FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE p.prosecdef AND n.nspname = 'public'""")
    assert rows[0] == (17, True, True, True)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with psycopg.connect(env["app_dsn"], autocommit=True) as c:
            c.execute("UPDATE ml_external_training_switch SET enabled = true")
