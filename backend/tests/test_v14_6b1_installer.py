"""V14.6b.1 security hotfix: install_v14_6b1.sh (0.16.0/0012 -> 0.16.1/0013).

Static checks plus real --preflight/--dry-run runs against a throw-away Git repository
with the docker/curl/id/df test doubles (tests/fixtures/v14_6b_stubs), as for C1.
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
INSTALLER = ROOT / "install_v14_6b1.sh"
README = ROOT / "README_RELEASE_V14_6B1.md"
RELEASE_FILES = [
    "install_v14_6b1.sh", "README_RELEASE_V14_6B1.md", "compose.yaml", "compose.backend.yaml", "compose.worker.yaml",
    "migrations/0013_security_definer_hardening.sql", "scripts/v14_6a_release_checks.sql",
    "scripts/v14_6b_release_checks.sql", "scripts/v14_6b1_security_checks.sql", "scripts/v14_6a_release_smoke.py",
    "scripts/run_v14_6a_release_smoke.sh", "scripts/v14_6b_worker_activate.sh",
]
REGISTERED = [*c1.REGISTERED, "0012"]


def installer() -> str:
    return INSTALLER.read_text(encoding="utf-8")


def code() -> str:
    return "\n".join(line for line in installer().splitlines() if not line.lstrip().startswith("#"))


# --------------------------------------------------------------------- static


def test_installer_parses_and_targets_0_16_1_from_0_16_0() -> None:
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True, check=False).returncode == 0
    text = installer()
    assert 'BASELINE_API_VERSION="0.16.0-working"' in text
    assert 'EXPECTED_API_VERSION="0.16.1-working"' in text
    assert 'EXPECTED_API_IMAGE="aegis-nexus-api:0.16.1-working"' in text
    assert 'EXPECTED_FRONTEND_IMAGE="aegis-nexus-frontend:0.5.0-working"' in text
    assert re.search(r'V14_6B_MIGRATIONS=\(\n\s+"0013:0013_security_definer_hardening.sql"\n\)', text)
    assert "REQUIRED_EARLIER_MIGRATIONS=(0001 0002 0002-ml-foundation 0003-risk-response 0004 0005 0006 0007 0008 0009 0010 0011 0012)" in text
    assert 'git show "${RELEASE}:install_v14_6b1.sh" | cmp -s - "$SELF_PATH"' in text
    assert 'git merge-base --is-ancestor "$BASELINE" "$RELEASE"' in text
    assert 'git merge-base --is-ancestor "$RELEASE" origin/main' in text


def test_hotfix_installer_stays_pinned_to_the_0_16_1_release() -> None:
    """install_v14_6b1.sh records the 0.16.1 hotfix (installed 17.11.2026, tag
    v0.16.1-security-definer-hardening). compose.*.yaml have moved on to 0.16.2 (installed by
    install_v14_6b2.sh); this installer refuses to deploy anything but 0.16.1 (runtime check)."""
    text = installer()
    assert 'assert version == "0.16.1-working", version' in text
    backend = (ROOT / "compose.backend.yaml").read_text(encoding="utf-8")
    # frontend 0.12.0-working since install_frontend_0_12_0.sh; this installer keeps the running frontend
    assert "image: aegis-nexus-frontend:0.12.0-working" in backend


def test_only_the_api_is_built_and_recreated_and_the_worker_stays_off() -> None:
    body = code()
    assert "compose build --pull api\n" in body and "build --pull api frontend" not in body
    assert "--no-deps frontend" not in body and "rollback-pre-v14-6b1-" in body
    assert 'compose up -d --no-build --force-recreate --no-deps api' in body
    assert '"the frontend container was recreated"' in body
    for forbidden in ("-f compose.worker.yaml", "--profile worker", "ALTER ROLE aegis_worker", "worker_db_password",
                      "AEGIS_ML_WORKER_ENABLED=true", "CREATE TEMP", "GRANT TEMPORARY"):
        assert forbidden not in body, forbidden
    assert "env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID" in body
    assert "aegis_worker must exist, be NOLOGIN and have no session" in body


def test_security_checks_and_unchanged_openapi_are_verified() -> None:
    text = installer()
    data = c1.section(text, 'section "DATA CHECKS"', 'section "DEPLOY API"')
    for script in ("v14_6a_release_checks.sql", "v14_6b_release_checks.sql", "v14_6b1_security_checks.sql"):
        assert f"scripts/{script}" in data, script
    assert "-v worker_login=0" in data
    assert 'OPENAPI_BEFORE="$(curl' in text and '[[ "$OPENAPI_AFTER" == "$OPENAPI_BEFORE" ]]' in text
    runtime = c1.section(text, 'section "RUNTIME CHECKS"', 'section "RESTORE VERIFICATION"')
    assert 'assert version == "0.16.1-working", version' in runtime
    assert 'refused.code == "ml.worker.disabled"' in runtime


def test_order_and_rollback_never_revert_0013() -> None:
    text = installer()
    position = 0
    for marker in ('section "PRECHECKS"', 'if [[ "$PREFLIGHT" == "1" ]]', 'if [[ "$DRY_RUN" == "1" ]]',
                   'section "BACKUPS"', "aegis_backup.sh", 'section "CHECKOUT RELEASE"', 'section "BUILD"',
                   'section "SERVER TESTS"', 'section "MIGRATIONS 0013"', 'section "DATA CHECKS"',
                   'section "DEPLOY API"', 'section "RUNTIME CHECKS"', 'section "RESTORE VERIFICATION"'):
        position = text.index(marker, position) + len(marker)
    rollback = c1.section(text, "rollback_runtime() {", "\nfail() {")
    for forbidden in ("pg_restore", "aegis_restore", "DROP ", "psql", "frontend"):
        assert forbidden not in rollback, forbidden
    assert "were NOT reverted" in rollback and "0.16.0" in rollback


def test_release_documentation() -> None:
    readme = README.read_text(encoding="utf-8")
    for required in ("install_v14_6b1.sh --preflight", "install_v14_6b1.sh --dry-run", "nohup setsid",
                     "v14_6b1_security_checks.sql", "## Rollback", "0.16.0 on the 0013 schema",
                     "ba530507fb41d5bcca1a749b31fbdc5c9ce06b9a", "pg_catalog, public, pg_temp",
                     "byte-identical", "REVOKE TEMPORARY"):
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
    (repo / "BASELINE").write_text("0.16.0-working (C1)\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "baseline C1")
    baseline = git(repo, "rev-parse", "HEAD")
    for name in RELEASE_FILES:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "hotfix 0.16.1")
    release = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", release)
    git(repo, "checkout", "-q", "--detach", baseline)
    (repo / ".env").write_text("POSTGRES_DB=aegis_nexus\nPOSTGRES_USER=aegis_db_owner\nAEGIS_ML_WORKER_ENABLED=false\n",
                               encoding="utf-8")
    (repo / "secrets").mkdir()
    for secret in ("postgres_admin_password", "app_db_password", "ml_fingerprint_key"):
        (repo / "secrets" / secret).write_text("x" * 48, encoding="utf-8")
    script = tmp_path / "install_v14_6b1.sh"
    script.write_bytes(INSTALLER.read_bytes())
    state = {
        "registered": REGISTERED, "api_version": "0.16.0-working", "training_runs": 0, "jobs": [],
        "worker_login": False, "worker_sessions": 0,
        "images": {"aegis-api": "aegis-nexus-api:0.16.0-working", "aegis-frontend": "aegis-nexus-frontend:0.5.0-working"},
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
    assert "PREFLIGHT PASSED (no changes made)" in done.stdout
    assert "pending V14.6b migrations: 0013:0013_security_definer_hardening.sql" in done.stdout
    assert "aegis_worker: NOLOGIN, no sessions" in done.stdout
    assert "published OpenAPI (canonical sha256): " in done.stdout
    c1.assert_nothing_changed(server)


def test_dry_run_prints_the_exact_plan_and_changes_nothing(server) -> None:
    done = c1.run_installer(server, "--dry-run")
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    digest = hashlib.sha256((ROOT / "migrations" / "0013_security_definer_hardening.sql").read_bytes()).hexdigest()
    assert f"migration: 0013_security_definer_hardening.sql sha256={digest}" in out
    assert "build --pull api -> aegis-nexus-api:0.16.1-working (frontend aegis-nexus-frontend:0.5.0-working kept)" in out
    assert "--no-deps api (frontend container not recreated)" in out
    assert "v14_6b1_security_checks.sql (search_path with pg_temp last, no TEMP/CREATE)" in out
    assert "rollback on failure: baseline checkout, API image tag, API container; 0013 is NOT reverted" in out
    assert "aegis-nexus-frontend:rollback" not in out
    assert "DRY RUN COMPLETE (no changes made)" in out
    c1.assert_nothing_changed(server)


@pytest.mark.parametrize("changes,message", [
    ({"worker_login": True}, "aegis_worker must exist, be NOLOGIN and have no session (found 'true|0')"),
    ({"worker_sessions": 1}, "found 'false|1'"),
    ({"worker_container": "exited"}, "container aegis-ml-worker exists"),
    ({"api_version": "0.15.1-working"}, "this upgrade starts from 0.16.0-working"),
    ({"registered": c1.REGISTERED}, "required earlier migration 0012 is not registered"),
    ({"images": {"aegis-api": "aegis-nexus-api:0.16.0-working", "aegis-frontend": "aegis-nexus-frontend:0.4.1-working"}},
     "running frontend is aegis-nexus-frontend:0.4.1-working"),
    ({"training_runs": 2}, "ml_training_run has 2 rows"),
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
    done = c1.run_installer(server, "--dry-run", registered=[*REGISTERED, "0013"], api_version="0.16.1-working")
    assert done.returncode == 0, done.stderr
    assert "migrations: none pending (0013 already registered)" in done.stdout


def test_ci_runs_0_16_0_on_the_0013_schema() -> None:
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["rollback-compat-0161"]
    assert job["env"]["BASELINE_COMMIT"] == "ba530507fb41d5bcca1a749b31fbdc5c9ce06b9a"
    script = "\n".join(step.get("run", "") for step in job["steps"])
    assert '"0013_security_definer_hardening.sql",' in script
    assert "docker build --pull -t aegis-nexus-api:0.16.0-working" in script
    assert "tests/test_v14_6b_prep_worker_pg.py" in script and "tests/test_external_training_api.py" in script
    assert script.count("scripts/v14_6b1_security_checks.sql") == 2
    assert "bash scripts/run_v14_external_dataset_smoke.sh" in script
    assert "python3 -I scripts/v14_6a_release_smoke.py" in script
    assert '"0.16.0-working"' in script
