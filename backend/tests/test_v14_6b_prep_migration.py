"""Static checks of migration 0012 (V14.6b prepare worker); behaviour is in test_v14_6b_prep_worker_pg.py."""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "migrations"
MIGRATION = MIGRATIONS / "0012_external_training_prep_worker.sql"


def text() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def code() -> str:
    """SQL without comments."""
    return "\n".join(line.split("--", 1)[0] for line in text().splitlines())


def test_0012_is_transactional_forward_only_and_registered() -> None:
    sql = text()
    assert sql.lstrip().splitlines()[0].startswith("--")
    assert "\nBEGIN;" in sql and sql.rstrip().endswith("COMMIT;")
    assert "VALUES ('0012', 'V14.6b external training prepare worker')" in sql
    for forbidden in ("DROP TABLE", "DROP TYPE", "DROP COLUMN", "TRUNCATE", "DELETE FROM", "ALTER TABLE",
                      "DROP FUNCTION"):
        assert forbidden not in code(), forbidden


def test_0012_follows_0011_and_earlier_ones_are_untouched() -> None:
    numbered = sorted(p.name for p in MIGRATIONS.iterdir() if re.match(r"^\d{4}_", p.name))
    position = numbered.index("0012_external_training_prep_worker.sql")
    assert numbered[position - 1] == "0011_external_dataset_reprofiling.sql"
    # 0.16.1 and 0.16.2 security hardening follow, then the dataset use for the infrastructure model (issue #83)
    assert numbered[position + 1:] == ["0013_security_definer_hardening.sql", "0014_security_definer_owner_hardening.sql",
                                       "0015_dataset_use_infrastructure_import.sql", "0016_import_dataset_commit_guard.sql", "0017_experimental_external_training.sql",
                                       "0018_financial_parameters.sql"]
    assert re.findall(r"VALUES \('(\d{4})'", text()) == ["0012"]


def test_0012_creates_only_prepare_objects() -> None:
    sql = code()
    assert set(re.findall(r"CREATE TABLE (\w+)", sql)) == {"ml_training_prep_job"}
    assert "CREATE TYPE ml_prep_job_status AS ENUM ('queued', 'running', 'succeeded', 'failed', 'cancelled')" in sql
    for forbidden in ("ml_model_artifact", "inference", "publication"):
        assert forbidden not in sql.lower(), forbidden


def test_0012_leaves_the_ml_training_run_guard_alone() -> None:
    sql = code()
    assert "ml_training_run" not in sql
    assert "ml_training_run_eligibility_guard" not in sql and "ml_training_run_update_guard" not in sql


def test_0012_worker_role_has_no_table_privileges() -> None:
    sql = code()
    assert "CREATE ROLE aegis_worker NOLOGIN NOINHERIT" in sql
    grants = re.findall(r"GRANT ([A-Z, ]+) ON\s+([^;]*?)\s+TO aegis_worker;", sql, flags=re.S)
    assert grants, "worker grants missing"
    for privileges, objects in grants:
        assert privileges.strip() == "EXECUTE", privileges
        assert objects.strip().startswith("FUNCTION"), objects
    executable = re.findall(r"(ml_prep_job_\w+)\(", grants[0][1])
    assert sorted(executable) == sorted(["ml_prep_job_claim", "ml_prep_job_heartbeat", "ml_prep_job_input",
                                         "ml_prep_job_complete", "ml_prep_job_fail", "ml_prep_job_reap"])
    assert "REVOKE ALL ON ALL TABLES IN SCHEMA public FROM aegis_worker;" in sql


def test_0012_job_input_is_bound_to_a_live_lease() -> None:
    sql = code()
    body = sql.split("CREATE OR REPLACE FUNCTION ml_prep_job_input", 1)[1].split("$$;", 1)[0]
    assert "status = 'running' AND lease_token = p_lease_token" in body
    assert "lease_expires_at > clock_timestamp()" in body
    for forbidden in ("audit_event", "app_user", "auth_session", "ml_training_run", "UPDATE ", "INSERT ", "DELETE "):
        assert forbidden not in body, forbidden


def test_0012_security_definer_functions_are_pinned_and_not_public() -> None:
    sql = code()
    definers = re.findall(r"CREATE OR REPLACE FUNCTION (\w+)\([^)]*\)[^$]*?SECURITY DEFINER SET search_path = pg_catalog,\s*public", sql, re.S)
    assert set(definers) >= {
        "ml_prep_job_enqueue", "ml_prep_job_cancel", "ml_prep_job_claim", "ml_prep_job_heartbeat",
        "ml_prep_job_complete", "ml_prep_job_fail", "ml_prep_job_reap", "ml_prep_job_input",
        "ml_prep_job_audit",
    }
    revoked = sql.split("REVOKE ALL ON FUNCTION", 1)[1].split("FROM PUBLIC;", 1)[0]
    for name in definers:
        assert name in revoked, name


def test_0012_one_active_job_and_lease_constraints() -> None:
    sql = code()
    assert re.search(r"CREATE UNIQUE INDEX ux_ml_training_prep_job_active\s+ON ml_training_prep_job "
                     r"\(dataset_version_id, mapping_id\) WHERE status IN \('queued', 'running'\)", sql)
    assert "FOR UPDATE SKIP LOCKED" in sql
    assert "max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 3)" in sql
    assert "'a finished prepare job is immutable'" in sql and "'prepare jobs are never deleted'" in sql


def test_0012_failure_codes_match_the_worker() -> None:
    from aegis_nexus.ml_prepare.errors import FAILURE_CODES, RETRYABLE_CODES

    listed = set(re.findall(r"'([a-z_]+(?:\.[a-z_]+)?)'", text().split("failure_code IN (", 1)[1].split("))", 1)[0]))
    assert listed == set(FAILURE_CODES)
    retry = text().split("v_retry boolean := p_code IN (", 1)[1].split(")", 1)[0]
    assert set(re.findall(r"'([^']+)'", retry)) == set(RETRYABLE_CODES)
