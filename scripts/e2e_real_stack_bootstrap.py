"""Bootstrap a throw-away PostgreSQL database for the real-backend browser E2E.

Mirrors the CI "Database, accounts and API" step: creates the aegis_e2e database and the
aegis_app role, applies every migration in order, and registers three synthetic accounts
(one Analyst uploader, two Admin reviewers). Passwords are random and written 0600 into
$AEGIS_E2E_WORK (never printed, never committed). Synthetic data only.

Env: AEGIS_E2E_ADMIN_DSN (superuser DSN, db=postgres), AEGIS_E2E_WORK (output directory),
optional AEGIS_E2E_ACCOUNTS ("user:Role,user:Role", default: the three accounts below; used by
scripts/run_pilot_chain_real_stack.sh for its Modeler/Analyst/Admin accounts), optional
AEGIS_E2E_FOREIGN_ACCOUNTS (same format): accounts of a second, inactive organization for the
cross-organization checks (only one organization can be active; the runner switches them).
"""
import os
import secrets
import uuid
from pathlib import Path

import psycopg

from aegis_nexus.security import hash_password

MIGRATIONS = [
    "0001_foundation/0001_foundation.up.sql", "0002_simulation/0002_simulation.up.sql",
    "0002_ml_foundation.sql", "0003_risk_response.sql", "0004_migration_registry_repair.sql",
    "0005_external_ml_dataset_foundation.sql", "0006_external_dataset_validation_jobs.sql",
    "0007_dataset_privacy_quality_provenance.sql", "0008_external_dataset_approval.sql",
    "0009_external_training_mapping.sql", "0010_external_mapping_continuous_target.sql",
    "0011_external_dataset_reprofiling.sql", "0012_external_training_prep_worker.sql",
    "0013_security_definer_hardening.sql", "0014_security_definer_owner_hardening.sql", "0015_dataset_use_infrastructure_import.sql",
    "0016_import_dataset_commit_guard.sql", "0017_experimental_external_training.sql", "0018_financial_parameters.sql",
]
DBNAME = "aegis_e2e"
ACCOUNTS = (("e2e-uploader", "Analyst"), ("e2e-reviewer-1", "Admin"), ("e2e-reviewer-2", "Admin"))
ROLES = {"Admin", "Modeler", "Analyst", "Viewer"}


def accounts(variable: str = "AEGIS_E2E_ACCOUNTS", default: tuple[tuple[str, str], ...] = ACCOUNTS) -> tuple[tuple[str, str], ...]:
    spec = os.environ.get(variable, "").strip()
    if not spec:
        return default
    parsed = tuple(tuple(item.strip().split(":", 1)) for item in spec.split(","))
    for item in parsed:
        if len(item) != 2 or not item[0].replace("-", "").isalnum() or item[1] not in ROLES:
            raise SystemExit(f"{variable}: invalid entry {':'.join(item)!r}")
    return parsed  # type: ignore[return-value]


def main() -> None:
    work = Path(os.environ["AEGIS_E2E_WORK"])
    admin = os.environ["AEGIS_E2E_ADMIN_DSN"]
    (work / "quarantine").mkdir(parents=True, exist_ok=True)
    os.umask(0o077)

    def secret(name: str, value: str) -> None:
        path = work / name
        path.write_text(value, encoding="utf-8")
        path.chmod(0o600)

    app_password = secrets.token_hex(16)
    secret("db_password", app_password)
    secret("fingerprint_key", secrets.token_hex(32))
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {DBNAME}")
        c.execute("DROP ROLE IF EXISTS aegis_app")
        c.execute(f"CREATE DATABASE {DBNAME}")
        c.execute("CREATE ROLE aegis_app LOGIN")
        c.execute(f"ALTER ROLE aegis_app PASSWORD '{app_password}'")
    with psycopg.connect(admin.replace("dbname=postgres", f"dbname={DBNAME}"), autocommit=True) as c:
        for migration in MIGRATIONS:
            c.execute(Path("migrations", migration).read_text(encoding="utf-8"))
        org = uuid.uuid4()
        c.execute("INSERT INTO organization (id, name, organization_type, timezone, status) "
                  "VALUES (%s, 'E2E synthetic org', 'bank', 'UTC', 'active')", (org,))
        foreign = accounts("AEGIS_E2E_FOREIGN_ACCOUNTS", ())
        other = uuid.uuid4()
        if foreign:
            c.execute("INSERT INTO organization (id, name, organization_type, timezone, status) "
                      "VALUES (%s, 'E2E foreign synthetic org', 'bank', 'UTC', 'inactive')", (other,))
        for organization, entries in ((org, accounts()), (other, foreign)):
            for username, role in entries:
                password = secrets.token_urlsafe(18)
                secret(f"{username}.password", password)
                user = uuid.uuid4()
                c.execute("INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                          "VALUES (%s, %s, %s, %s, 'active')", (user, organization, username, hash_password(password)))
                c.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (user, role))
        versions = c.execute("SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations").fetchone()[0]
    print("registered migrations:", versions)


if __name__ == "__main__":
    main()
