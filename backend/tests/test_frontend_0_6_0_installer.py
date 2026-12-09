"""Frontend 0.6.0-working release: install_frontend_0_6_0.sh (frontend 0.5.0 -> 0.6.0 on API 0.16.2).

Static checks plus real --preflight/--dry-run runs against a throw-away Git repository with the
docker/curl/id/df test doubles (tests/fixtures/v14_6b_stubs), as for the V14.6b installers.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

import test_v14_6b_installer as c1

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "install_frontend_0_6_0.sh"
README = ROOT / "README_RELEASE_FRONTEND_0_6_0.md"
RELEASE_FILES = [
    "install_frontend_0_6_0.sh", "README_RELEASE_FRONTEND_0_6_0.md", "compose.yaml", "compose.backend.yaml",
    "frontend/Dockerfile", "frontend/nginx.conf", "frontend/package.json", "frontend/package-lock.json",
]
REGISTERED = [*c1.REGISTERED, "0012", "0013", "0014"]


def installer() -> str:
    return INSTALLER.read_text(encoding="utf-8")


def code() -> str:
    return "\n".join(line for line in installer().splitlines() if not line.lstrip().startswith("#"))


# --------------------------------------------------------------------- static


def test_installer_parses_and_targets_frontend_0_6_0_on_api_0_16_2() -> None:
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True, check=False).returncode == 0
    text = installer()
    assert 'EXPECTED_API_VERSION="0.16.2-working"' in text
    assert 'EXPECTED_API_IMAGE="aegis-nexus-api:0.16.2-working"' in text
    assert 'BASELINE_FRONTEND_IMAGE="aegis-nexus-frontend:0.5.0-working"' in text
    assert 'EXPECTED_FRONTEND_IMAGE="aegis-nexus-frontend:0.6.0-working"' in text
    assert ("REQUIRED_MIGRATIONS=(0001 0002 0002-ml-foundation 0003-risk-response 0004 0005 0006 0007 0008 "
            "0009 0010 0011 0012 0013 0014)") in text
    assert 'git show "${RELEASE}:install_frontend_0_6_0.sh" | cmp -s - "$SELF_PATH"' in text
    assert 'git merge-base --is-ancestor "$BASELINE" "$RELEASE"' in text
    assert 'git merge-base --is-ancestor "$RELEASE" origin/main' in text
    assert "git diff --quiet --ignore-cr-at-eol HEAD --" in text


def test_versions_match_the_installer() -> None:
    # Since install_frontend_0_12_1.sh the compose tag and package version are 0.12.1-working; the 0.6.0
    # installer itself is published and unchanged (it still targets 0.6.0-working).
    backend = (ROOT / "compose.backend.yaml").read_text(encoding="utf-8")
    assert "image: aegis-nexus-frontend:0.12.1-working" in backend
    assert "image: aegis-nexus-api:0.16.2-working" in backend
    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert package["version"] == lock["version"] == lock["packages"][""]["version"] == "0.12.1-working"


def test_only_the_frontend_is_built_and_recreated_nothing_else_is_written() -> None:
    body = code()
    assert "compose build --pull frontend\n" in body
    assert "compose up -d --no-build --force-recreate --no-deps frontend" in body
    for forbidden in ("build --pull api", "--no-deps api", "-f compose.worker.yaml", "--profile worker", "ALTER ",
                      "CREATE ", "GRANT ", "REVOKE ", "INSERT INTO", "UPDATE ", "DELETE ", "DROP ", "pg_restore",
                      "psql -q -X", "migrations/", "AEGIS_ML_WORKER_ENABLED=true", "aegis_backup.sh",
                      "ml_prep_job", "docker exec -i"):
        assert forbidden not in body, forbidden
    assert "env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID" in body
    assert '"the API container was recreated"' in body
    assert '"published OpenAPI changed' in body


def test_order_and_rollback_touch_only_the_frontend() -> None:
    text = installer()
    position = 0
    for marker in ('section "PRECHECKS"', 'if [[ "$PREFLIGHT" == "1" ]]', 'if [[ "$DRY_RUN" == "1" ]]',
                   'section "BACKUPS"', 'docker tag "$FRONTEND_BASELINE_IMAGE_ID" "$FRONTEND_ROLLBACK_REF"',
                   'section "CHECKOUT RELEASE"', 'section "BUILD FRONTEND"', 'section "DEPLOY FRONTEND"',
                   'section "RUNTIME CHECKS"', 'section "INSTALLATION COMPLETE"'):
        position = text.index(marker, position) + len(marker)
    rollback = c1.section(text, "rollback_runtime() {", "\nfail() {")
    assert "compose up -d --no-build --force-recreate --no-deps frontend" in rollback
    assert 'docker tag "$FRONTEND_ROLLBACK_REF" "$FRONTEND_BASELINE_IMAGE_REF"' in rollback
    for forbidden in ("psql", "pg_restore", "--no-deps api", "aegis-api", "DROP ", "ALTER "):
        assert forbidden not in rollback, forbidden


def test_runtime_checks_cover_routes_headers_bundle_proxy_and_hardening() -> None:
    runtime = c1.section(installer(), 'section "RUNTIME CHECKS"', 'section "INSTALLATION COMPLETE"')
    for route in ("/workspace", "/console", "/console/simulation/runs", "/infrastructure", "/simulation/compare"):
        assert route in installer(), route
    for required in ('"${SPA_ROUTES[@]}"', '<div id="root"></div>', "Content-Security-Policy", "Permissions-Policy",
                     "Cache-Control: no-store", '"${BUNDLE_MARKERS[@]}"', "ReadonlyRootfs", "no-new-privileges",
                     "CapDrop", "Privileged", "HostConfig.Memory", "aegis_worker must stay NOLOGIN"):
        assert required in runtime, required


def test_release_documentation() -> None:
    readme = README.read_text(encoding="utf-8")
    for required in ("install_frontend_0_6_0.sh --preflight", "install_frontend_0_6_0.sh --dry-run", "nohup setsid",
                     "## Rollback", "aegis-nexus-frontend:rollback-pre-0-6-0-", "0.5.0-working", "0.16.2-working",
                     "08ede5ab10395ce04f891140f084cdd666f8d5ac", "/workspace", "/console", "OpenAPI"):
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
    (repo / "BASELINE").write_text("0.16.2-working / frontend 0.5.0-working\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "baseline 0.16.2")
    baseline = git(repo, "rev-parse", "HEAD")
    for name in RELEASE_FILES:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        data = (ROOT / name).read_bytes()
        if name == "frontend/package.json":
            # The working tree is at 0.12.1-working; the 0.6.0 release commit carried 0.6.0-working.
            data = data.replace(b'"version": "0.12.1-working"', b'"version": "0.6.0-working"')
        target.write_bytes(data)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "frontend 0.6.0")
    release = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", release)
    git(repo, "checkout", "-q", "--detach", baseline)
    (repo / ".env").write_text("POSTGRES_DB=aegis_nexus\nPOSTGRES_USER=aegis_db_owner\nAEGIS_ML_WORKER_ENABLED=false\n",
                               encoding="utf-8")
    script = tmp_path / "install_frontend_0_6_0.sh"
    script.write_bytes(INSTALLER.read_bytes())
    state = {
        "registered": REGISTERED, "api_version": "0.16.2-working", "worker_login": False, "worker_sessions": 0,
        "images": {"aegis-api": "aegis-nexus-api:0.16.2-working", "aegis-frontend": "aegis-nexus-frontend:0.5.0-working"},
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
    assert "running API version: 0.16.2-working" in out
    assert ("running images: aegis-nexus-api:0.16.2-working (kept) / aegis-nexus-frontend:0.5.0-working (replaced)"
            in out)
    assert "migrations 0001-0014 registered (no migration in this release)" in out
    assert "aegis_worker: NOLOGIN, no sessions" in out
    assert "published OpenAPI (canonical sha256): " in out
    c1.assert_nothing_changed(server)


def test_dry_run_prints_the_exact_plan_and_changes_nothing(server) -> None:
    done = c1.run_installer(server, "--dry-run")
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "aegis-nexus-frontend:rollback-pre-0-6-0-" in out
    assert "no database backup (the database is not written by this release)" in out
    assert f"checkout: git checkout --force --detach {server['release']}" in out
    assert "build --pull frontend -> aegis-nexus-frontend:0.6.0-working (unit tests + production build" in out
    assert "--no-deps frontend (API container not recreated)" in out
    assert "/workspace /console" in out
    assert "rollback on failure: baseline checkout, frontend image tag aegis-nexus-frontend:0.5.0-working" in out
    assert "DRY RUN COMPLETE (no changes made)" in out
    c1.assert_nothing_changed(server)


def test_rerun_on_0_6_0_passes_the_preflight(server) -> None:
    done = c1.run_installer(server, "--preflight", images={"aegis-api": "aegis-nexus-api:0.16.2-working",
                                                           "aegis-frontend": "aegis-nexus-frontend:0.6.0-working"})
    assert done.returncode == 0, done.stderr
    c1.assert_nothing_changed(server)


@pytest.mark.parametrize("changes,message", [
    ({"api_version": "0.16.1-working"}, "frontend 0.6.0 is installed on API 0.16.2-working"),
    ({"images": {"aegis-api": "aegis-nexus-api:0.16.1-working", "aegis-frontend": "aegis-nexus-frontend:0.5.0-working"}},
     "running API image is aegis-nexus-api:0.16.1-working"),
    ({"images": {"aegis-api": "aegis-nexus-api:0.16.2-working", "aegis-frontend": "aegis-nexus-frontend:0.4.1-working"}},
     "this upgrade starts from aegis-nexus-frontend:0.5.0-working"),
    ({"registered": [*c1.REGISTERED, "0012", "0013"]}, "required migration 0014 is not registered"),
    ({"worker_login": True}, "aegis_worker must exist, be NOLOGIN and have no session (found 'true|0')"),
    ({"worker_container": "exited"}, "container aegis-ml-worker exists"),
    ({"health": {"aegis-frontend": "unhealthy"}}, "aegis-frontend is not healthy"),
])
def test_refuses_unsafe_baselines(server, changes, message) -> None:
    done = c1.run_installer(server, "--preflight", **changes)
    assert done.returncode != 0 and message in done.stderr, done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_the_worker_flag_on(server) -> None:
    (server["repo"] / ".env").write_text("POSTGRES_DB=a\nPOSTGRES_USER=b\nAEGIS_ML_WORKER_ENABLED=true\n", encoding="utf-8")
    done = c1.run_installer(server, "--dry-run")
    assert done.returncode != 0 and "AEGIS_ML_WORKER_ENABLED in .env must be false or absent" in done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_a_release_that_is_not_on_main(server) -> None:
    c1.git(server["repo"], "update-ref", "refs/remotes/origin/main", server["baseline"])
    done = c1.run_installer(server, "--dry-run")
    assert done.returncode != 0 and "not merged into origin/main" in done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_a_modified_installer(server) -> None:
    server["script"].write_text(server["script"].read_text(encoding="utf-8") + "\n# local edit\n", encoding="utf-8")
    done = c1.run_installer(server, "--preflight")
    assert done.returncode != 0 and "differs from install_frontend_0_6_0.sh in the release commit" in done.stderr


def test_refuses_a_dirty_worktree(server) -> None:
    (server["repo"] / "stray.txt").write_text("x", encoding="utf-8")
    done = c1.run_installer(server, "--preflight")
    assert done.returncode != 0 and "Git worktree must be clean" in done.stderr

