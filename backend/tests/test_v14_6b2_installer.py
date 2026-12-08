"""V14.6b.2 security hardening: install_v14_6b2.sh (0.16.1/0013 -> 0.16.2/0014).

Static checks plus real --preflight/--dry-run runs against a throw-away Git repository
with the docker/curl/id/df test doubles (tests/fixtures/v14_6b_stubs), as for C1 and 0.16.1.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

import test_v14_6b_installer as c1

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "install_v14_6b2.sh"
README = ROOT / "README_RELEASE_V14_6B2.md"
RELEASE_FILES = [
    "install_v14_6b2.sh", "README_RELEASE_V14_6B2.md", "compose.yaml", "compose.backend.yaml", "compose.worker.yaml",
    "migrations/0014_security_definer_owner_hardening.sql", "scripts/v14_6a_release_checks.sql",
    "scripts/v14_6b_release_checks.sql", "scripts/v14_6b1_security_checks.sql", "scripts/v14_6b2_security_checks.sql",
    "scripts/v14_6b2_cluster_roles.sql", "scripts/v14_6b2_restore_verify.sh", "scripts/v14_6a_release_smoke.py",
    "scripts/run_v14_6a_release_smoke.sh", "scripts/v14_6b_worker_activate.sh",
]
REGISTERED = [*c1.REGISTERED, "0012", "0013"]


def installer() -> str:
    return INSTALLER.read_text(encoding="utf-8")


def code() -> str:
    return "\n".join(line for line in installer().splitlines() if not line.lstrip().startswith("#"))


# --------------------------------------------------------------------- static


def test_installer_parses_and_targets_0_16_2_from_0_16_1() -> None:
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True, check=False).returncode == 0
    text = installer()
    assert 'BASELINE_API_VERSION="0.16.1-working"' in text
    assert 'EXPECTED_API_VERSION="0.16.2-working"' in text
    assert 'EXPECTED_API_IMAGE="aegis-nexus-api:0.16.2-working"' in text
    assert 'EXPECTED_FRONTEND_IMAGE="aegis-nexus-frontend:0.5.0-working"' in text
    assert re.search(r'V14_6B_MIGRATIONS=\(\n\s+"0014:0014_security_definer_owner_hardening.sql"\n\)', text)
    assert ("REQUIRED_EARLIER_MIGRATIONS=(0001 0002 0002-ml-foundation 0003-risk-response 0004 0005 0006 0007 0008 "
            "0009 0010 0011 0012 0013)") in text
    assert 'git show "${RELEASE}:install_v14_6b2.sh" | cmp -s - "$SELF_PATH"' in text
    assert 'git merge-base --is-ancestor "$BASELINE" "$RELEASE"' in text
    assert 'git merge-base --is-ancestor "$RELEASE" origin/main' in text
    assert "git diff --quiet --ignore-cr-at-eol HEAD --" in text  # clean worktree


def test_compose_versions_match_the_installer() -> None:
    backend = (ROOT / "compose.backend.yaml").read_text(encoding="utf-8")
    worker = (ROOT / "compose.worker.yaml").read_text(encoding="utf-8")
    assert "image: aegis-nexus-api:0.16.2-working" in backend and "AEGIS_APP_VERSION: 0.16.2-working" in backend
    # frontend 0.12.0-working since install_frontend_0_12_0.sh; this installer keeps the running frontend
    assert "image: aegis-nexus-frontend:0.12.0-working" in backend
    assert "image: aegis-nexus-api:0.16.2-working" in worker


def test_only_the_api_is_built_and_recreated_the_worker_stays_off_and_no_role_is_altered() -> None:
    body = code()
    assert "compose build --pull api\n" in body and "build --pull api frontend" not in body
    assert "--no-deps frontend" not in body and "rollback-pre-v14-6b2-" in body
    assert "compose up -d --no-build --force-recreate --no-deps api" in body
    assert '"the frontend container was recreated"' in body
    for forbidden in ("-f compose.worker.yaml", "--profile worker", "ALTER ROLE", "CREATE ROLE", "NOSUPERUSER",
                      "worker_db_password", "AEGIS_ML_WORKER_ENABLED=true", "CREATE TEMP", "GRANT ", "REVOKE ",
                      "INSERT INTO", "ml_prep_job_enqueue", "ml_prep_job_claim", "--no-owner --no-acl"):
        assert forbidden not in body, forbidden
    assert "env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID" in body
    assert "aegis_worker must exist, be NOLOGIN and have no session" in body
    assert "0.16.2 is installed before C4 only (0 prepare jobs)" in body


def test_prechecks_read_owners_and_roles_without_changing_them() -> None:
    text = installer()
    pre = c1.section(text, 'section "PRECHECKS"', 'if [[ "$PREFLIGHT" == "1" ]]')
    for tag in ("q:migration_account", "q:superusers", "q:definer_owners", "q:function_owner_role"):
        assert tag in pre, tag
    assert "is not a superuser; 0014 cannot be applied" in pre
    assert "expected 10 SECURITY DEFINER functions" in pre
    assert "stays superuser (not changed by 0.16.2" in pre


def test_owner_acl_backups_checks_probe_and_restore_verification() -> None:
    text = installer()
    backups = c1.section(text, 'section "BACKUPS"', 'section "CHECKOUT RELEASE"')
    assert "aegis_backup.sh" in backups and 'pg_dump_owner_acl "$ACL_BACKUP_PRE"' in backups
    assert "pg_dump --format=custom --username=\"$POSTGRES_USER\" --dbname=\"$POSTGRES_DB\"" in backups
    data = c1.section(text, 'section "DATA CHECKS"', 'section "0.16.1 ON THE 0014 SCHEMA"')
    for script in ("v14_6a_release_checks.sql", "v14_6b_release_checks.sql", "v14_6b1_security_checks.sql",
                   "v14_6b2_security_checks.sql"):
        assert f"scripts/{script}" in data, script
    probe = c1.section(text, 'section "0.16.1 ON THE 0014 SCHEMA"', 'section "DEPLOY API"')
    assert "BEGIN;" in probe and probe.rstrip().count("ROLLBACK;") == 1 and "COMMIT" not in probe
    assert "SET LOCAL ROLE aegis_app;" in probe and "SET LOCAL ROLE aegis_worker;" in probe
    assert "IF SQLERRM NOT LIKE 'cancelling requires an active administrator%' THEN RAISE; END IF;" in probe
    assert "/api/v1/health/ready" in probe
    restore = c1.section(text, 'section "RESTORE VERIFICATION"', 'section "INSTALLATION COMPLETE"')
    assert 'scripts/aegis_restore_verify.sh" "$DB_BACKUP"' in restore
    assert 'pg_dump_owner_acl "$ACL_BACKUP_POST"' in restore
    assert 'scripts/v14_6b2_restore_verify.sh" "$ACL_BACKUP_POST" "$PREP_JOBS_BEFORE"' in restore
    runtime = c1.section(text, 'section "RUNTIME CHECKS"', 'section "RESTORE VERIFICATION"')
    assert 'assert version == "0.16.2-working", version' in runtime
    assert 'refused.code == "ml.worker.disabled"' in runtime
    assert 'OPENAPI_BEFORE="$(curl' in text and '[[ "$OPENAPI_AFTER" == "$OPENAPI_BEFORE" ]]' in text


def test_order_and_rollback_never_revert_0014() -> None:
    text = installer()
    position = 0
    for marker in ('section "PRECHECKS"', "q:definer_owners", 'if [[ "$PREFLIGHT" == "1" ]]',
                   'if [[ "$DRY_RUN" == "1" ]]', 'section "BACKUPS"', "aegis_backup.sh", 'pg_dump_owner_acl "$ACL_BACKUP_PRE"',
                   'section "CHECKOUT RELEASE"', 'section "BUILD"', 'section "SERVER TESTS"', 'section "MIGRATIONS 0014"',
                   'section "DATA CHECKS"', 'section "0.16.1 ON THE 0014 SCHEMA"', 'section "DEPLOY API"',
                   'section "RUNTIME CHECKS"', 'section "RESTORE VERIFICATION"'):
        position = text.index(marker, position) + len(marker)
    rollback = c1.section(text, "rollback_runtime() {", "\nfail() {")
    for forbidden in ("pg_restore", "aegis_restore", "DROP ", "psql", "frontend", "ALTER "):
        assert forbidden not in rollback, forbidden
    assert "were NOT reverted" in rollback and "0.16.1" in rollback and "0014" in rollback


def test_release_documentation() -> None:
    readme = README.read_text(encoding="utf-8")
    for required in ("install_v14_6b2.sh --preflight", "install_v14_6b2.sh --dry-run", "nohup setsid",
                     "v14_6b2_security_checks.sql", "v14_6b2_cluster_roles.sql", "v14_6b2_restore_verify.sh",
                     "## Rollback", "0.16.1 on the 0014 schema", "52f61b76fa8ebbe358cd7bde00dd75289cf15596",
                     "aegis_function_owner", "NOLOGIN", "byte-identical", "--no-owner --no-acl",
                     "Residual risk", "V14_6B2_PRIVILEGE_AUDIT.md"):
        assert required in readme, required


# --------------------------------------------------------- preflight / dry run


@pytest.fixture
def server(tmp_path):
    if shutil.which("git") is None or shutil.which("bash") is None or shutil.which("flock") is None:
        pytest.skip("git, bash and flock are required")
    git = c1.git
    repo = tmp_path / "aegis-nexus"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "ci@example.invalid")
    git(repo, "config", "user.name", "CI")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / ".gitignore").write_text(".env\nsecrets/\n", encoding="utf-8")
    (repo / "BASELINE").write_text("0.16.1-working (V14.6b.1)\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "baseline 0.16.1")
    baseline = git(repo, "rev-parse", "HEAD")
    for name in RELEASE_FILES:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "hardening 0.16.2")
    release = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", release)
    git(repo, "checkout", "-q", "--detach", baseline)
    (repo / ".env").write_text("POSTGRES_DB=aegis_nexus\nPOSTGRES_USER=aegis_db_owner\nAEGIS_ML_WORKER_ENABLED=false\n",
                               encoding="utf-8")
    (repo / "secrets").mkdir()
    for secret in ("postgres_admin_password", "app_db_password", "ml_fingerprint_key"):
        (repo / "secrets" / secret).write_text("x" * 48, encoding="utf-8")
    script = tmp_path / "install_v14_6b2.sh"
    script.write_bytes(INSTALLER.read_bytes())
    state = {
        "registered": REGISTERED, "api_version": "0.16.1-working", "training_runs": 0, "jobs": [],
        "worker_login": False, "worker_sessions": 0,
        "images": {"aegis-api": "aegis-nexus-api:0.16.1-working", "aegis-frontend": "aegis-nexus-frontend:0.5.0-working"},
        "approved_versions": ["11111111-1111-4111-8111-111111111111|2|approved|aa|bb|impact_score|2|approved:bb"],
        "approved_mappings": ["22222222-2222-4222-8222-222222222222|11111111-1111-4111-8111-111111111111|approved|cc|dd|bb"],
    }
    paths = {"repo": repo, "script": script, "state": tmp_path / "state.json", "log": tmp_path / "calls.jsonl",
             "backups": tmp_path / "backups", "baseline": baseline, "release": release}
    paths["state"].write_text(json.dumps(state), encoding="utf-8")
    paths["log"].write_text("", encoding="utf-8")
    return paths


def test_preflight_passes_and_changes_nothing(server) -> None:
    done = c1.run_installer(server, "--preflight")
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "PREFLIGHT PASSED (no changes made)" in out
    assert "pending V14.6b migrations: 0014:0014_security_definer_owner_hardening.sql" in out
    assert "aegis_worker: NOLOGIN, no sessions" in out
    assert "migration account: aegis_db_owner (superuser, bootstrap=true); superusers in the cluster: aegis_db_owner" in out
    assert "SECURITY DEFINER functions: 10, owner aegis_db_owner" in out
    assert "role aegis_function_owner: absent" in out
    assert "published OpenAPI (canonical sha256): " in out
    c1.assert_nothing_changed(server)


def test_dry_run_prints_the_exact_plan_and_changes_nothing(server) -> None:
    done = c1.run_installer(server, "--dry-run")
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    digest = hashlib.sha256((ROOT / "migrations" / "0014_security_definer_owner_hardening.sql").read_bytes()).hexdigest()
    assert f"migration: 0014_security_definer_owner_hardening.sql sha256={digest}" in out
    assert "build --pull api -> aegis-nexus-api:0.16.2-working (frontend aegis-nexus-frontend:0.5.0-working kept)" in out
    assert "--no-deps api (frontend container not recreated)" in out
    assert "pg_dump with owners and privileges -> " in out
    assert "v14_6b2_security_checks.sql (owner aegis_function_owner: not superuser, NOLOGIN" in out
    assert "0.16.1 on the 0014 schema: running 0.16.1-working API healthy and ready" in out
    assert "scripts/v14_6b2_restore_verify.sh (roles first, owners/ACLs identical" in out
    assert "rollback on failure: baseline checkout, API image tag, API container; 0014 is NOT reverted" in out
    assert "aegis-nexus-frontend:rollback" not in out
    assert "DRY RUN COMPLETE (no changes made)" in out
    c1.assert_nothing_changed(server)


@pytest.mark.parametrize("changes,message", [
    ({"worker_login": True}, "aegis_worker must exist, be NOLOGIN and have no session (found 'true|0')"),
    ({"worker_sessions": 1}, "found 'false|1'"),
    ({"worker_container": "exited"}, "container aegis-ml-worker exists"),
    ({"api_version": "0.16.0-working"}, "this upgrade starts from 0.16.1-working"),
    ({"registered": [*c1.REGISTERED, "0012"]}, "required earlier migration 0013 is not registered"),
    ({"images": {"aegis-api": "aegis-nexus-api:0.16.1-working", "aegis-frontend": "aegis-nexus-frontend:0.4.1-working"}},
     "running frontend is aegis-nexus-frontend:0.4.1-working"),
    ({"training_runs": 2}, "ml_training_run has 2 rows"),
    ({"jobs": [{"status": "succeeded"}]}, "ml_training_prep_job has 1 rows; 0.16.2 is installed before C4 only"),
    ({"migration_account": "aegis_db_owner|false|false"}, "is not a superuser; 0014 cannot be applied"),
    ({"definer_owners": "11|aegis_db_owner"}, "expected 10 SECURITY DEFINER functions, found 11"),
    ({"definer_owners": "10|aegis_db_owner,someone"}, "SECURITY DEFINER functions are owned by 'aegis_db_owner,someone'"),
    ({"function_owner_role": "unexpected"}, "role aegis_function_owner exists with attributes or memberships"),
])
def test_refuses_unsafe_baselines(server, changes, message) -> None:
    done = c1.run_installer(server, "--preflight", **changes)
    assert done.returncode != 0 and message in done.stderr, done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_the_flag_on(server) -> None:
    (server["repo"] / ".env").write_text("POSTGRES_DB=a\nPOSTGRES_USER=b\nAEGIS_ML_WORKER_ENABLED=true\n", encoding="utf-8")
    done = c1.run_installer(server, "--dry-run")
    assert done.returncode != 0 and "must be false or absent for this hotfix" in done.stderr
    c1.assert_nothing_changed(server)


def test_rerun_after_install_has_nothing_pending(server) -> None:
    done = c1.run_installer(server, "--dry-run", registered=[*REGISTERED, "0014"], api_version="0.16.2-working",
                            definer_owners="10|aegis_function_owner", function_owner_role="ok")
    assert done.returncode == 0, done.stderr
    assert "migrations: none pending (0014 already registered)" in done.stdout
    assert "SECURITY DEFINER functions: 10, owner aegis_function_owner" in done.stdout


def test_ci_runs_0_16_1_on_the_0014_schema() -> None:
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["rollback-compat-0162"]
    assert job["env"]["BASELINE_COMMIT"] == "52f61b76fa8ebbe358cd7bde00dd75289cf15596"
    script = "\n".join(step.get("run", "") for step in job["steps"])
    assert '"0014_security_definer_owner_hardening.sql",' in script
    assert "docker build --pull -t aegis-nexus-api:0.16.1-working" in script
    assert "tests/test_v14_6b_prep_worker_pg.py" in script and "tests/test_external_training_api.py" in script
    assert script.count("scripts/v14_6b2_security_checks.sql") == 2
    assert "bash scripts/run_v14_external_dataset_smoke.sh" in script
    assert "python3 -I scripts/v14_6a_release_smoke.py" in script
    assert '"0.16.1-working"' in script
    smoke = "\n".join(step.get("run", "") for step in workflow["jobs"]["release-smoke"]["steps"])
    assert '"0014_security_definer_owner_hardening.sql",' in smoke and "scripts/v14_6b2_security_checks.sql" in smoke
    assert "scripts/v14_6b2_restore_verify.sh" in smoke
