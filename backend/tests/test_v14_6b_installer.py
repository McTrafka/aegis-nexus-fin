"""V14.6b Stage 2C, C0.1: install_v14_6b.sh.

Static checks of the installer, plus real runs of ``--preflight`` and ``--dry-run``
against a throw-away Git repository with test doubles for docker, curl, id and df
(tests/fixtures/v14_6b_stubs). The doubles never reach a Docker daemon or the
network; they log every call so the tests can prove that the read-only modes
change nothing and that the C1 installation never touches the prepare worker.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "install_v14_6b.sh"
README = ROOT / "README_RELEASE_V14_6B.md"
STUBS = Path(__file__).resolve().parent / "fixtures" / "v14_6b_stubs"
RELEASE_FILES = [
    "install_v14_6b.sh", "README_RELEASE_V14_6B.md", "compose.yaml", "compose.backend.yaml", "compose.worker.yaml",
    "migrations/0012_external_training_prep_worker.sql", "scripts/v14_6a_release_checks.sql",
    "scripts/v14_6b_release_checks.sql", "scripts/v14_6a_release_smoke.py", "scripts/run_v14_6a_release_smoke.sh",
    "scripts/v14_6b_worker_activate.sh", "scripts/v14_6b_prepare_smoke.py", "scripts/v14_6b_split_key_id.py",
]
REGISTERED = ["0001", "0002", "0002-ml-foundation", "0003-risk-response", "0004", "0005", "0006", "0007", "0008",
              "0009", "0010", "0011"]


def installer() -> str:
    return INSTALLER.read_text(encoding="utf-8")


def section(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


# ------------------------------------------------------------------ static


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is not installed")
def test_installer_parses() -> None:
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True, check=False).returncode == 0


def test_installer_targets_0_16_from_0_15_1_and_verifies_itself() -> None:
    text = installer()
    assert text.startswith("#!/usr/bin/env bash\nset -Eeuo pipefail")
    assert 'BASELINE_API_VERSION="0.15.1-working"' in text
    assert 'EXPECTED_API_VERSION="0.16.0-working"' in text
    assert 'EXPECTED_API_IMAGE="aegis-nexus-api:0.16.0-working"' in text
    assert 'EXPECTED_FRONTEND_IMAGE="aegis-nexus-frontend:0.5.0-working"' in text
    assert 'git show "${RELEASE}:install_v14_6b.sh" | cmp -s - "$SELF_PATH"' in text
    assert 'git merge-base --is-ancestor "$RELEASE" origin/main' in text
    assert "BASELINE_BRANCHES=(origin/main)" in text
    assert '[[ "$HEAD_COMMIT" == "$BASELINE" ]]' in text
    assert "--preflight) PREFLIGHT=1" in text and "--dry-run) DRY_RUN=1" in text


def test_c1_installer_stays_pinned_to_the_0_16_0_release() -> None:
    """install_v14_6b.sh records C1 (0.15.1 -> 0.16.0, installed 16.11.2026). compose.backend.yaml has
    moved on to the 0.16.1 hotfix, installed by install_v14_6b1.sh; this installer refuses to deploy
    anything but 0.16.0 (runtime check), so it cannot be misused for the hotfix."""
    text = installer()
    assert 'assert version == "0.16.0-working", version' in text
    backend = (ROOT / "compose.backend.yaml").read_text(encoding="utf-8")
    # frontend 0.12.0-working since install_frontend_0_12_0.sh; this installer keeps the running frontend
    assert "image: aegis-nexus-frontend:0.12.0-working" in backend


def test_c1_never_installs_or_starts_the_worker() -> None:
    text = installer()
    assert "COMPOSE_FILES=(-f compose.yaml -f compose.backend.yaml)" in text
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    for forbidden in ("-f compose.worker.yaml", "--profile worker", "ml-worker up", "ALTER ROLE aegis_worker",
                      "LOGIN PASSWORD", "worker_db_password", "ml_split_key ", "AEGIS_ML_WORKER_ENABLED=true"):
        assert forbidden not in code, forbidden
    # Shell overrides of the flag are dropped before compose interpolates .env.
    assert "env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID" in text
    # Preconditions and runtime proofs of a disabled worker.
    assert 'must be false or absent for C1' in text
    assert 'docker ps -a --filter "name=^${WORKER_CONTAINER}\\$"' in text
    runtime = section(text, 'section "RUNTIME CHECKS"', 'section "RESTORE VERIFICATION"')
    assert '"worker": False, "training": False, "inference": False' in runtime
    assert 'refused.code == "ml.worker.disabled"' in runtime
    assert 'not Path("/run/secrets/ml_split_key").exists()' in runtime
    assert "rolcanlogin FROM pg_roles WHERE rolname = 'aegis_worker'" in runtime


def test_migration_is_sequential_idempotent_and_forward_only() -> None:
    text = installer()
    assert re.search(r'V14_6B_MIGRATIONS=\(\n\s+"0012:0012_external_training_prep_worker.sql"\n\)', text)
    assert ("REQUIRED_EARLIER_MIGRATIONS=(0001 0002 0002-ml-foundation 0003-risk-response 0004 0005 0006 0007 0008 "
            "0009 0010 0011)") in text
    block = section(text, 'section "MIGRATIONS 0012"', 'section "DATA CHECKS"')
    assert 'if registered "$version"; then' in block and "skipped" in block
    assert 'registered "$version" || fail "migration $version is not registered after apply"' in block
    assert "ON_ERROR_STOP=1" in block
    rollback = section(text, "rollback_runtime() {", "\nfail() {")
    for forbidden in ("pg_restore", "aegis_restore", "DROP ", "DELETE FROM", "psql"):
        assert forbidden not in rollback
    assert "were NOT reverted" in rollback and "0.15.1" in rollback


def test_order_backup_before_checkout_tests_before_migrations_before_deploy() -> None:
    text = installer()
    order = [
        'section "PRECHECKS"', 'echo "--- approved external dataset versions and feature mappings ---"',
        'if [[ "$PREFLIGHT" == "1" ]]', 'if [[ "$DRY_RUN" == "1" ]]', 'section "BACKUPS"', "aegis_backup.sh",
        "git archive --format=tar.gz", "rollback-pre-v14-6b-", 'section "CHECKOUT RELEASE"', 'section "BUILD"',
        'section "SERVER TESTS"', 'section "MIGRATIONS 0012"', 'section "DATA CHECKS"', 'section "DEPLOY API"',
        'section "DEPLOY FRONTEND"', 'section "RUNTIME CHECKS"', 'section "RESTORE VERIFICATION"',
    ]
    position = 0
    for marker in order:  # each marker must follow the previous one
        position = text.index(marker, position) + len(marker)
    # The real backups come after the dry-run exit, not only in the printed plan.
    assert text.index('section "BACKUPS"') > text.index('section "DRY RUN COMPLETE (no changes made)"')
    assert "trap 'rollback_runtime $?' ERR" in text


def test_data_checks_preserve_versions_and_mappings_and_keep_training_disabled() -> None:
    data = section(installer(), 'section "DATA CHECKS"', 'section "DEPLOY API"')
    assert '"$APPROVED_AFTER" != "$APPROVED_BEFORE"' in data
    assert '"$MAPPINGS_AFTER" != "$MAPPINGS_BEFORE"' in data
    assert "scripts/v14_6a_release_checks.sql" in data
    assert "scripts/v14_6b_release_checks.sql" in data and "-v worker_login=0" in data
    assert 'expect_prep_jobs="$2"' in data and '"$PREP_JOBS_BEFORE"' in data


def test_no_secret_or_row_output() -> None:
    text = installer()
    for forbidden in ("set -x", 'echo "$PASSWORD', 'cat "$PROJECT_DIR/secrets', "print(body", "print(response",
                      "mapping_document", "storage_key"):
        assert forbidden not in text, forbidden


def test_release_documentation_lists_commands_rollback_and_compatibility() -> None:
    readme = README.read_text(encoding="utf-8")
    for required in ("install_v14_6b.sh --preflight", "install_v14_6b.sh --dry-run", "nohup setsid",
                     "run_v14_6a_release_smoke.sh", "v14_6b_release_checks.sql", "## Rollback",
                     "0.15.1 runs on the 0012 schema", "Known limitations", "--keep-queued",
                     "v14_6b_prepare_smoke.py --phase enqueue", "--enable --start-worker",
                     "80f23981ddd5fe2f5df15f8f43407a3a7d12e962"):
        assert required in readme, required


# --------------------------------------------------------- preflight / dry run


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def server(tmp_path):
    """A fake /opt/aegis-nexus: baseline HEAD, release on origin/main, .env and secrets untracked."""
    if shutil.which("git") is None or shutil.which("bash") is None or shutil.which("flock") is None:
        pytest.skip("git, bash and flock are required")
    repo = tmp_path / "aegis-nexus"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "ci@example.invalid")
    git(repo, "config", "user.name", "CI")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / ".gitignore").write_text(".env\nsecrets/\n", encoding="utf-8")
    (repo / "BASELINE").write_text("v0.15.1-working\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "baseline")
    baseline = git(repo, "rev-parse", "HEAD")
    for name in RELEASE_FILES:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        source = ROOT / name
        target.write_bytes(source.read_bytes() if source.exists() else b"placeholder\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "release")
    release = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", release)
    git(repo, "checkout", "-q", "--detach", baseline)
    (repo / ".env").write_text("POSTGRES_DB=aegis_nexus\nPOSTGRES_USER=aegis_db_owner\n", encoding="utf-8")
    (repo / "secrets").mkdir()
    for secret in ("postgres_admin_password", "app_db_password", "ml_fingerprint_key"):
        (repo / "secrets" / secret).write_text("x" * 48, encoding="utf-8")
    script = tmp_path / "install_v14_6b.sh"
    script.write_bytes(INSTALLER.read_bytes())
    state = {
        "registered": REGISTERED,
        "api_version": "0.15.1-working",
        "approved_versions": ["11111111-1111-4111-8111-111111111111|2|approved|aa|bb|impact_score|2|approved:bb"],
        "approved_mappings": ["22222222-2222-4222-8222-222222222222|11111111-1111-4111-8111-111111111111|approved|cc|dd|bb"],
        "training_runs": 0,
        "jobs": [],
    }
    paths = {"repo": repo, "script": script, "state": tmp_path / "state.json", "log": tmp_path / "calls.jsonl",
             "backups": tmp_path / "backups", "baseline": baseline, "release": release}
    paths["state"].write_text(json.dumps(state), encoding="utf-8")
    paths["log"].write_text("", encoding="utf-8")
    return paths


def run_installer(server, *args: str, **state_changes) -> subprocess.CompletedProcess:
    state = json.loads(server["state"].read_text(encoding="utf-8"))
    state.update(state_changes)
    server["state"].write_text(json.dumps(state), encoding="utf-8")
    env = {
        "PATH": f"{STUBS}:{os.environ['PATH']}",
        "HOME": str(server["repo"].parent),
        "STUB_STATE": str(server["state"]),
        "STUB_LOG": str(server["log"]),
        "AEGIS_PROJECT_DIR": str(server["repo"]),
        "AEGIS_BACKUP_ROOT": str(server["backups"]),
        "AEGIS_INSTALL_LOCK": str(server["repo"].parent / "install.lock"),
        "AEGIS_RELEASE_COMMIT": server["release"],
        "AEGIS_BASELINE_COMMIT": server["baseline"],
        # An operator's exported flag must not reach compose (the installer drops it).
        "AEGIS_ML_WORKER_ENABLED": "true",
    }
    return subprocess.run(["bash", str(server["script"]), *args], capture_output=True, text=True, env=env,
                          check=False, timeout=60)


def calls(server) -> list[list[str]]:
    return [json.loads(line)["argv"] for line in server["log"].read_text(encoding="utf-8").splitlines() if line]


MUTATING = ("tag", "build", "up", "run", "kill", "update", "rm", "stop", "restart", "create", "start")


def assert_nothing_changed(server) -> None:
    for argv in calls(server):
        if argv[0] == "compose":
            assert not set(argv) & {"build", "up", "down", "rm", "stop", "run", "start", "restart"}, argv
            assert "compose.worker.yaml" not in argv and "worker" not in argv, argv
        else:
            assert argv[0] not in MUTATING, argv
        if argv[0] == "exec":
            assert "-i" not in argv, argv  # nothing was piped into psql (no migration, no checks run)
    assert git(server["repo"], "rev-parse", "HEAD") == server["baseline"]
    assert not server["backups"].exists()


def test_preflight_passes_and_changes_nothing(server) -> None:
    done = run_installer(server, "--preflight")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "PREFLIGHT PASSED (no changes made)" in done.stdout
    assert "pending V14.6b migrations: 0012:0012_external_training_prep_worker.sql" in done.stdout
    assert "worker flag in .env: absent (worker stays disabled)" in done.stdout
    assert_nothing_changed(server)


def test_dry_run_prints_the_exact_plan_and_changes_nothing(server) -> None:
    done = run_installer(server, "--dry-run")
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "DRY RUN COMPLETE (no changes made)" in out
    import hashlib

    digest = hashlib.sha256((ROOT / "migrations" / "0012_external_training_prep_worker.sql").read_bytes()).hexdigest()
    assert f"migration: 0012_external_training_prep_worker.sql sha256={digest}" in out
    assert f"checkout: git checkout --force --detach {server['release']}" in out
    assert "deploy: AEGIS_ML_WORKER_ENABLED=false; compose.worker.yaml is not used; no aegis-ml-worker" in out
    assert "-f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps api" in out
    assert "approved mappings: 1" in out and "(1 versions, 1 mappings)" in out
    assert "rollback on failure" in out and "0012 is NOT reverted" in out
    assert_nothing_changed(server)


def test_dry_run_on_a_rerun_reports_no_pending_migration(server) -> None:
    done = run_installer(server, "--dry-run", registered=[*REGISTERED, "0012"], api_version="0.16.0-working")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "migrations: none pending (0012 already registered)" in done.stdout
    assert_nothing_changed(server)


@pytest.mark.parametrize("env_line", ["AEGIS_ML_WORKER_ENABLED=true", "AEGIS_ML_WORKER_ENABLED = \"TRUE\"",
                                      "AEGIS_ML_WORKER_ENABLED=1"])
def test_refuses_when_the_flag_is_on_in_env(server, env_line) -> None:
    with open(server["repo"] / ".env", "a", encoding="utf-8") as env:
        env.write(env_line + "\n")
    done = run_installer(server, "--preflight")
    assert done.returncode != 0
    assert "must be false or absent for C1" in done.stderr
    assert_nothing_changed(server)


def test_accepts_an_explicit_false_flag(server) -> None:
    with open(server["repo"] / ".env", "a", encoding="utf-8") as env:
        env.write("AEGIS_ML_WORKER_ENABLED=false\n")
    done = run_installer(server, "--preflight")
    assert done.returncode == 0, done.stderr
    assert "worker flag in .env: false" in done.stdout


@pytest.mark.parametrize("changes,message", [
    ({"worker_container": "exited"}, "container aegis-ml-worker exists"),
    ({"api_version": "0.14.1-working"}, "this upgrade starts from 0.15.1-working"),
    ({"training_runs": 1}, "ml_training_run has 1 rows"),
    ({"registered": REGISTERED[:-1]}, "required earlier migration 0011 is not registered"),
    ({"health": {"aegis-api": "unhealthy"}}, "aegis-api is not healthy"),
])
def test_refuses_unsafe_baselines(server, changes, message) -> None:
    done = run_installer(server, "--preflight", **changes)
    assert done.returncode != 0
    assert message in done.stderr, done.stderr
    assert_nothing_changed(server)


def test_refuses_a_release_that_is_not_on_main(server) -> None:
    git(server["repo"], "update-ref", "refs/remotes/origin/main", server["baseline"])
    done = run_installer(server, "--dry-run")
    assert done.returncode != 0 and "not merged into origin/main" in done.stderr
    assert_nothing_changed(server)


def test_refuses_a_modified_installer(server) -> None:
    server["script"].write_text(server["script"].read_text(encoding="utf-8") + "\n# local edit\n", encoding="utf-8")
    done = run_installer(server, "--preflight")
    assert done.returncode != 0 and "differs from install_v14_6b.sh in the release commit" in done.stderr


def test_refuses_a_dirty_worktree(server) -> None:
    (server["repo"] / "stray.txt").write_text("x", encoding="utf-8")
    done = run_installer(server, "--preflight")
    assert done.returncode != 0 and "Git worktree must be clean" in done.stderr


# ------------------------------------------------------- C0.3 rollback compatibility


def test_ci_runs_the_0_15_1_image_on_the_0012_schema() -> None:
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["rollback-compat"]
    assert job["env"]["BASELINE_TAG"] == "v0.15.1-working"
    assert job["env"]["BASELINE_COMMIT"] == "80f23981ddd5fe2f5df15f8f43407a3a7d12e962"
    script = "\n".join(step.get("run", "") for step in job["steps"])
    assert 'docker build --pull -t aegis-nexus-api:0.15.1-working "$RUNNER_TEMP/baseline/backend"' in script
    assert '"0012_external_training_prep_worker.sql",' in script
    assert 'test "$removed" = 0' in script  # 0012 only adds schema objects
    assert "aegis-nexus-api:0.15.1-working" in script and "--read-only" in script and "--cap-drop ALL" in script
    assert "bash scripts/run_v14_external_dataset_smoke.sh" in script
    assert "python3 -I scripts/v14_6a_release_smoke.py" in script
    assert script.count("scripts/v14_6b_release_checks.sql") == 2
    assert '"0.15.1-working"' in script


# ------------------------------------------- review PR #45: release after baseline


def test_installer_requires_the_release_to_descend_from_the_baseline() -> None:
    text = installer()
    check = 'git merge-base --is-ancestor "$BASELINE" "$RELEASE"'
    assert check in text and "release commit must be a descendant of the baseline" in text
    # Part of the read-only prechecks: before the preflight/dry-run exits and before any backup.
    assert text.index(check) < text.index('if [[ "$PREFLIGHT" == "1" ]]') < text.index('section "BACKUPS"')


@pytest.fixture
def downgrade(server):
    """Both commits on origin/main, but the 'release' is OLDER than the running baseline."""
    repo = server["repo"]
    git(repo, "checkout", "-q", "--detach", server["release"])
    (repo / "NEWER").write_text("a later reviewed commit\n", encoding="utf-8")
    git(repo, "add", "NEWER")
    git(repo, "commit", "-q", "-m", "newer baseline")
    newer = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", newer)
    server["baseline"] = newer
    git(repo, "merge-base", "--is-ancestor", server["release"], "origin/main")  # release reachable from main
    git(repo, "merge-base", "--is-ancestor", newer, "origin/main")  # baseline reachable from main
    return server


@pytest.mark.parametrize("mode", [["--preflight"], ["--dry-run"], []])
def test_an_older_release_than_the_baseline_stops_without_changes(downgrade, mode) -> None:
    done = run_installer(downgrade, *mode)
    assert done.returncode != 0
    assert "release commit must be a descendant of the baseline" in done.stderr
    assert "Running containers were not replaced." in done.stderr
    assert "DRY RUN" not in done.stdout and "PREFLIGHT PASSED" not in done.stdout
    assert_nothing_changed(downgrade)
