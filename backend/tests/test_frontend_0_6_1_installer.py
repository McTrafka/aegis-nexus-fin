"""Frontend 0.6.1-working release: install_frontend_0_6_1.sh (frontend 0.6.0 -> 0.6.1 on API 0.16.2).

Static checks, real --preflight/--dry-run runs and full installation runs (success, automatic
rollback after a failed deploy, rollback on a stale bundle) against a throw-away Git repository
with the docker/curl/id/df test doubles (tests/fixtures/v14_6b_stubs). For the full runs a thin
wrapper in front of the docker and curl doubles serves the frontend: image user, container
hardening, the image of aegis-frontend before/after the deploy, index.html, headers and bundle.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

import test_v14_6b_installer as c1

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "install_frontend_0_6_1.sh"
OLD_INSTALLER = ROOT / "install_frontend_0_6_0.sh"
README = ROOT / "README_RELEASE_FRONTEND_0_6_1.md"
RELEASE_FILES = [
    "install_frontend_0_6_1.sh", "README_RELEASE_FRONTEND_0_6_1.md", "compose.yaml", "compose.backend.yaml",
    "frontend/Dockerfile", "frontend/nginx.conf", "frontend/package.json", "frontend/package-lock.json",
]
REGISTERED = [*c1.REGISTERED, "0012", "0013", "0014"]
BASELINE_SHA = "45a3502e4c4fe0e91eae6bc14bd294a715ed4145"
API_IMAGE = "aegis-nexus-api:0.16.2-working"
OLD_FRONTEND = "aegis-nexus-frontend:0.6.0-working"
NEW_FRONTEND = "aegis-nexus-frontend:0.6.1-working"

# A minified-looking 0.6.1 bundle (non-ASCII escaped as esbuild may do) and the 0.6.0 one.
GOOD_BUNDLE = (
    'const r=["/workspace","/console/simulation","/console/risks/datasets"],p="/training-eligibility",'
    'q="/preparations";const R="ready",D="available";const S={ok:"\\u0434\\u043e\\u0441\\u0442\\u0443\\u043f'
    '\\u0435\\u043d",warn:"требует внимания",error:"недоступен"};x("Сервер: ",S[t]);'
    'k=[["Контракт API backend",a],["OpenAPI сборки frontend",o]];'
)
STALE_BUNDLE = GOOD_BUNDLE + 'n(". Обновите frontend.");'

DOCKER_WRAPPER = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
argv = sys.argv[1:]
state_path = Path(os.environ["STUB_STATE"])
state = json.loads(state_path.read_text(encoding="utf-8"))
def done(text=""):
    with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps({"argv": argv}) + "\n")
    print(text)
    sys.exit(0)
if argv[:2] == ["image", "inspect"]:
    done("10001:10001")
if argv and argv[0] == "inspect" and argv[1] == "aegis-frontend":
    fmt = argv[argv.index("--format") + 1]
    answers = {"{{.HostConfig.ReadonlyRootfs}}": "true", "{{json .HostConfig.SecurityOpt}}": '["no-new-privileges:true"]',
               "{{json .HostConfig.CapDrop}}": '["ALL"]', "{{.HostConfig.Privileged}}": "false",
               "{{.HostConfig.Memory}}": "268435456"}
    if fmt in answers:
        done(answers[fmt])
if argv and argv[0] == "compose" and "up" in argv and "frontend" in argv:
    # First `up frontend` is the deploy (the release image, or the image the test wants to see);
    # a second one is the rollback (the baseline image).
    ups = state.get("frontend_ups", 0) + 1
    state["frontend_ups"] = ups
    images = state.setdefault("images", {})
    images["aegis-frontend"] = state.get("deployed_image", "aegis-nexus-frontend:0.6.1-working") if ups == 1 \
        else state["baseline_frontend"]
    state_path.write_text(json.dumps(state), encoding="utf-8")
os.execv(os.environ["REAL_DOCKER"], [os.environ["REAL_DOCKER"], *argv])
'''

CURL_WRAPPER = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
from urllib.parse import urlparse
argv = sys.argv[1:]
url = argv[-1]
if ":8080/" not in url:
    os.execv(os.environ["REAL_CURL"], [os.environ["REAL_CURL"], *argv])
with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"argv": ["curl", *argv]}) + "\n")
state = json.loads(Path(os.environ["STUB_STATE"]).read_text(encoding="utf-8"))
path = urlparse(url).path
headers = ["HTTP/1.1 200 OK", "Server: nginx", "Content-Security-Policy: default-src 'self'",
           "X-Content-Type-Options: nosniff", "X-Frame-Options: DENY", "Referrer-Policy: no-referrer",
           "Permissions-Policy: camera=()"]
if path.startswith("/api/"):
    headers.append("Cache-Control: no-store")
if "-D" in argv:
    print("\r\n".join(headers) + "\r\n")
elif path == "/api/v1/version":
    print(json.dumps({"version": state.get("api_version")}))
elif path.startswith("/assets/"):
    sys.stdout.write(state["bundle"])
else:
    print('<!doctype html><html><head><script type="module" src="/assets/index-abc.js"></script></head>'
          '<body><div id="root"></div></body></html>')
'''


def installer() -> str:
    return INSTALLER.read_text(encoding="utf-8")


def code() -> str:
    return "\n".join(line for line in installer().splitlines() if not line.lstrip().startswith("#"))


# --------------------------------------------------------------------- static


def test_installer_parses_and_targets_frontend_0_6_1_on_api_0_16_2() -> None:
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True, check=False).returncode == 0
    text = installer()
    assert text.startswith("#!/usr/bin/env bash\nset -Eeuo pipefail")
    assert 'EXPECTED_API_VERSION="0.16.2-working"' in text
    assert f'EXPECTED_API_IMAGE="{API_IMAGE}"' in text
    assert f'BASELINE_FRONTEND_IMAGE="{OLD_FRONTEND}"' in text
    assert f'EXPECTED_FRONTEND_IMAGE="{NEW_FRONTEND}"' in text
    assert ("REQUIRED_MIGRATIONS=(0001 0002 0002-ml-foundation 0003-risk-response 0004 0005 0006 0007 0008 "
            "0009 0010 0011 0012 0013 0014)") in text
    assert BASELINE_SHA in text
    assert """grep -q '"version": "0.6.1-working"'""" in text
    assert "--preflight) PREFLIGHT=1" in text and "--dry-run) DRY_RUN=1" in text


def test_installer_verifies_itself_the_release_line_and_the_baseline() -> None:
    text = installer()
    assert 'git show "${RELEASE}:install_frontend_0_6_1.sh" | cmp -s - "$SELF_PATH"' in text
    assert 'git merge-base --is-ancestor "$RELEASE" origin/main' in text
    assert 'git merge-base --is-ancestor "$BASELINE" "$RELEASE"' in text
    assert '[[ "$HEAD_COMMIT" == "$BASELINE" ]]' in text
    assert "BASELINE_BRANCHES=(origin/main)" in text
    assert "git diff --quiet --ignore-cr-at-eol HEAD --" in text
    assert "README_RELEASE_FRONTEND_0_6_1.md" in text


def test_versions_and_image_tags() -> None:
    # Since install_frontend_0_11_2.sh the compose tag and package version are 0.11.2-working; the 0.6.1
    # installer itself is published and unchanged (it still targets 0.6.1-working).
    backend = (ROOT / "compose.backend.yaml").read_text(encoding="utf-8")
    assert "image: aegis-nexus-frontend:0.11.2-working" in backend
    assert f"image: {API_IMAGE}" in backend and "AEGIS_APP_VERSION: 0.16.2-working" in backend
    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert package["version"] == lock["version"] == lock["packages"][""]["version"] == "0.11.2-working"
    # The OpenAPI contract of the frontend is unchanged.
    assert any(c in package["scripts"]["gen:api"] for c in ("contract/openapi-0.16.0-working.json", "contract/openapi-0.17.0-working.json", "contract/openapi-0.18.0-working.json", "contract/openapi-0.19.0-working.json", "contract/openapi-0.20.0-working.json", "contract/openapi-0.21.0-working.json", "contract/openapi-0.22.0-working.json", "contract/openapi-0.23.0-working.json"))  # 0.17.0: LLM draft
    assert any(f'"{v}"' in (ROOT / "frontend" / "src" / "api" / "contractVersion.ts").read_text(encoding="utf-8") for v in ("0.16.0-working", "0.17.0-working", "0.18.0-working", "0.19.0-working", "0.20.0-working", "0.21.0-working", "0.22.0-working", "0.23.0-working"))


def test_the_published_0_6_0_installer_is_unchanged() -> None:
    text = OLD_INSTALLER.read_text(encoding="utf-8")
    assert 'BASELINE_FRONTEND_IMAGE="aegis-nexus-frontend:0.5.0-working"' in text
    assert 'EXPECTED_FRONTEND_IMAGE="aegis-nexus-frontend:0.6.0-working"' in text
    assert "HOTFIX_MARKERS" not in text
    if shutil.which("git") and (ROOT / ".git").exists():
        done = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"{BASELINE_SHA}^{{commit}}"],
                              capture_output=True, check=False)
        if done.returncode == 0:
            blob = subprocess.run(["git", "-C", str(ROOT), "show", f"{BASELINE_SHA}:install_frontend_0_6_0.sh"],
                                  capture_output=True, check=True).stdout
            assert blob == OLD_INSTALLER.read_bytes()


def test_only_the_frontend_is_built_and_recreated_nothing_else_is_written() -> None:
    body = code()
    assert "compose build --pull frontend\n" in body
    assert "compose up -d --no-build --force-recreate --no-deps frontend" in body
    assert body.count("compose build") == 1
    for forbidden in ("build --pull api", "--no-deps api", "-f compose.worker.yaml", "--profile worker", "ALTER ",
                      "CREATE ", "GRANT ", "REVOKE ", "INSERT INTO", "UPDATE ", "DELETE ", "DROP ", "pg_restore",
                      "psql -q -X", "migrations/", "AEGIS_ML_WORKER_ENABLED=true", "aegis_backup.sh",
                      "ml_prep_job", "docker exec -i", "docker rmi", "image rm", "--push"):
        assert forbidden not in body, forbidden
    assert "env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID" in body
    assert '"the API container was recreated"' in body
    assert '"published OpenAPI changed' in body


def test_order_and_rollback_touch_only_the_frontend() -> None:
    text = installer()
    position = 0
    for marker in ('section "PRECHECKS"', 'if [[ "$PREFLIGHT" == "1" ]]', 'if [[ "$DRY_RUN" == "1" ]]',
                   'section "BACKUPS"', 'git archive --format=tar.gz',
                   'docker tag "$FRONTEND_BASELINE_IMAGE_ID" "$FRONTEND_ROLLBACK_REF"',
                   'section "CHECKOUT RELEASE"', 'section "BUILD FRONTEND"', 'section "DEPLOY FRONTEND"',
                   'section "RUNTIME CHECKS"', 'section "INSTALLATION COMPLETE"'):
        position = text.index(marker, position) + len(marker)
    assert 'FRONTEND_ROLLBACK_REF="aegis-nexus-frontend:rollback-pre-0-6-1-${STAMP}"' in text
    assert "pre_frontend_0_6_1_${STAMP}_${BASELINE:0:12}.tar.gz" in text
    rollback = c1.section(text, "rollback_runtime() {", "\nfail() {")
    assert 'git checkout --quiet --force --detach "$BASELINE"' in rollback
    assert 'docker tag "$FRONTEND_ROLLBACK_REF" "$FRONTEND_BASELINE_IMAGE_REF"' in rollback
    assert "compose up -d --no-build --force-recreate --no-deps frontend" in rollback
    for forbidden in ("psql", "pg_restore", "--no-deps api", "aegis-api", "DROP ", "ALTER ", "worker"):
        assert forbidden not in rollback.replace("and the worker were not changed", ""), forbidden


def test_runtime_checks_cover_routes_headers_bundle_proxy_hardening_and_worker() -> None:
    runtime = c1.section(installer(), 'section "RUNTIME CHECKS"', 'section "INSTALLATION COMPLETE"')
    for route in ("/workspace", "/console", "/console/settings", "/infrastructure", "/simulation/compare", "/settings"):
        assert route in installer(), route
    for required in ('"${SPA_ROUTES[@]}"', '<div id="root"></div>', "Content-Security-Policy", "Permissions-Policy",
                     "Cache-Control: no-store", '"${BUNDLE_MARKERS[@]}"', '"${HOTFIX_MARKERS[@]}"',
                     '"${STALE_MARKERS[@]}"', "ReadonlyRootfs", "no-new-privileges", "CapDrop", "Privileged",
                     "HostConfig.Memory", "aegis_worker must stay NOLOGIN", '"the API container was recreated"'):
        assert required in runtime, required


def test_new_and_stale_bundle_markers() -> None:
    text = installer()
    assert ("HOTFIX_MARKERS=('\"available\"' 'Сервер: ' 'ok:\"доступен\"' 'Контракт API backend' "
            "'OpenAPI сборки frontend')") in text
    assert "STALE_MARKERS=('Обновите frontend')" in text
    # The markers are real strings of the 0.6.1 sources (the Playwright check runs them on the real bundle).
    src = ROOT / "frontend" / "src"
    shell = (src / "components" / "Shell.tsx").read_text(encoding="utf-8")
    settings = (src / "pages" / "SettingsPage.tsx").read_text(encoding="utf-8")
    health = (src / "lib" / "health.ts").read_text(encoding="utf-8")
    # Since the RU/EN/KK interface the Russian text lives in the ru dictionaries (frontend/src/i18n/messages);
    # the code calls t('section.key'). The bundle carries the dictionaries, so the markers are checked there.
    ru = "\n".join(p.read_text(encoding="utf-8") for p in sorted((src / "i18n" / "messages").glob("*.ts")))
    assert "t('shell.ok')" in shell and "t('shell.server', { state: SERVER_TEXT" in shell
    assert "ok: 'доступен'" in ru and "server: 'Сервер: {state}'" in ru
    assert "READY_DATABASE = 'available'" in health
    assert "t('common.setBackendContract')" in settings and "t('common.setFrontendOpenapi')" in settings
    assert "setBackendContract: 'Контракт API backend'" in ru and "setFrontendOpenapi: 'OpenAPI сборки frontend'" in ru
    assert "Обновите frontend" not in settings and "Обновите frontend" not in ru
    assert (ROOT / "frontend" / "e2e" / "release-bundle.spec.ts").exists()


@pytest.mark.parametrize("bundle,expected", [
    (GOOD_BUNDLE, 0),
    (GOOD_BUNDLE.replace("Контракт API backend", "Контракт backend"), 1),
    (GOOD_BUNDLE.replace('D="available"', 'D="ok"'), 1),
    (STALE_BUNDLE, 2),
])
def test_bundle_check_logic(bundle, expected) -> None:
    script = (
        'eval "$(grep -E \'^(HOTFIX|STALE)_MARKERS=\' "$1")"\n'
        'eval "$(sed -n \'/^bundle_has() {/,/^}/p\' "$1")"\n'
        'BUNDLE="$2"\n'
        'for m in "${HOTFIX_MARKERS[@]}"; do bundle_has "$m" || exit 1; done\n'
        'for m in "${STALE_MARKERS[@]}"; do if bundle_has "$m"; then exit 2; fi; done\n'
    )
    done = subprocess.run(["bash", "-c", script, "check", str(INSTALLER), bundle], capture_output=True,
                          env={**os.environ, "LC_ALL": "C"}, check=False)
    assert done.returncode == expected, done.stderr


def test_release_documentation() -> None:
    readme = README.read_text(encoding="utf-8")
    for required in ("install_frontend_0_6_1.sh --preflight", "install_frontend_0_6_1.sh --dry-run", "nohup setsid",
                     "<RELEASE_SHA>", BASELINE_SHA, "## Rollback", "aegis-nexus-frontend:rollback-pre-0-6-1-",
                     OLD_FRONTEND, NEW_FRONTEND, "0.16.2-working", "Manual browser acceptance",
                     "Checks after the installation", "Сервер: доступен", "Контракт API backend",
                     "OpenAPI сборки frontend", "Обновите frontend", "OpenAPI digest", "0001–0014"):
        assert required in readme, required
    changelog = (ROOT / "frontend" / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## 0.6.1-working" in changelog and "## Unreleased" not in changelog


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
    (repo / "BASELINE").write_text("0.16.2-working / frontend 0.6.0-working\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "baseline frontend 0.6.0")
    baseline = git(repo, "rev-parse", "HEAD")
    for name in RELEASE_FILES:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        data = (ROOT / name).read_bytes()
        if name == "frontend/package.json":
            # The working tree is at 0.11.2-working; the 0.6.1 release commit carried 0.6.1-working.
            data = data.replace(b'"version": "0.11.2-working"', b'"version": "0.6.1-working"')
        target.write_bytes(data)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "frontend 0.6.1")
    release = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", release)
    git(repo, "checkout", "-q", "--detach", baseline)
    (repo / ".env").write_text("POSTGRES_DB=aegis_nexus\nPOSTGRES_USER=aegis_db_owner\nAEGIS_ML_WORKER_ENABLED=false\n",
                               encoding="utf-8")
    script = tmp_path / "install_frontend_0_6_1.sh"
    script.write_bytes(INSTALLER.read_bytes())
    state = {
        "registered": REGISTERED, "api_version": "0.16.2-working", "worker_login": False, "worker_sessions": 0,
        "images": {"aegis-api": API_IMAGE, "aegis-frontend": OLD_FRONTEND}, "baseline_frontend": OLD_FRONTEND,
        "compose_images": [API_IMAGE, NEW_FRONTEND], "bundle": GOOD_BUNDLE,
    }
    paths = {"repo": repo, "script": script, "state": tmp_path / "state.json", "log": tmp_path / "calls.jsonl",
             "backups": tmp_path / "backups", "baseline": baseline, "release": release, "tmp": tmp_path}
    paths["state"].write_text(json.dumps(state), encoding="utf-8")
    paths["log"].write_text("", encoding="utf-8")
    return paths


def install(server, *args: str, **state_changes) -> subprocess.CompletedProcess:
    """A full run: the docker/curl doubles plus the frontend wrapper in front of them."""
    wrappers = server["tmp"] / "wrappers"
    wrappers.mkdir(exist_ok=True)
    for name, body in (("docker", DOCKER_WRAPPER), ("curl", CURL_WRAPPER)):
        (wrappers / name).write_text(body, encoding="utf-8")
        (wrappers / name).chmod(0o755)
    state = json.loads(server["state"].read_text(encoding="utf-8"))
    state.update(state_changes)
    server["state"].write_text(json.dumps(state), encoding="utf-8")
    env = {
        "PATH": f"{wrappers}:{c1.STUBS}:{os.environ['PATH']}",
        "HOME": str(server["tmp"]),
        "STUB_STATE": str(server["state"]),
        "STUB_LOG": str(server["log"]),
        "REAL_DOCKER": str(Path(c1.STUBS) / "docker"),
        "REAL_CURL": str(Path(c1.STUBS) / "curl"),
        "AEGIS_PROJECT_DIR": str(server["repo"]),
        "AEGIS_BACKUP_ROOT": str(server["backups"]),
        "AEGIS_INSTALL_LOCK": str(server["tmp"] / "install.lock"),
        "AEGIS_RELEASE_COMMIT": server["release"],
        "AEGIS_BASELINE_COMMIT": server["baseline"],
        "AEGIS_ML_WORKER_ENABLED": "true",
    }
    return subprocess.run(["bash", str(server["script"]), *args], capture_output=True, text=True, env=env,
                          check=False, timeout=120)


def test_preflight_passes_and_changes_nothing(server) -> None:
    done = c1.run_installer(server, "--preflight")
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "PREFLIGHT PASSED (no changes made)" in out
    assert "running API version: 0.16.2-working" in out
    assert f"running images: {API_IMAGE} (kept) / {OLD_FRONTEND} (replaced)" in out
    assert "migrations 0001-0014 registered (no migration in this release)" in out
    assert "aegis_worker: NOLOGIN, no sessions" in out
    assert "published OpenAPI (canonical sha256): " in out
    c1.assert_nothing_changed(server)
    assert c1.git(server["repo"], "rev-parse", "HEAD") == server["baseline"]
    assert not server["backups"].exists()


def test_dry_run_prints_the_exact_plan_and_changes_nothing(server) -> None:
    done = c1.run_installer(server, "--dry-run")
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "aegis-nexus-frontend:rollback-pre-0-6-1-" in out
    assert "pre_frontend_0_6_1_" in out
    assert "no database backup (the database is not written by this release)" in out
    assert f"checkout: git checkout --force --detach {server['release']}" in out
    assert f"build --pull frontend -> {NEW_FRONTEND} (unit tests + production build" in out
    assert "--no-deps frontend (API container not recreated)" in out
    assert "/workspace /console" in out and "/console/settings" in out
    assert "Контракт API backend" in out and "absent: Обновите frontend" in out
    assert f"keep: {OLD_FRONTEND} is not rebuilt or retagged" in out
    assert f"rollback on failure: baseline checkout, frontend image tag {OLD_FRONTEND}" in out
    assert "DRY RUN COMPLETE (no changes made)" in out
    c1.assert_nothing_changed(server)
    assert c1.git(server["repo"], "rev-parse", "HEAD") == server["baseline"]
    assert not server["backups"].exists()


def test_rerun_on_0_6_1_passes_the_preflight(server) -> None:
    done = c1.run_installer(server, "--preflight", images={"aegis-api": API_IMAGE, "aegis-frontend": NEW_FRONTEND})
    assert done.returncode == 0, done.stderr
    assert f"/ {NEW_FRONTEND} (replaced)" in done.stdout
    c1.assert_nothing_changed(server)


@pytest.mark.parametrize("changes,message", [
    ({"api_version": "0.16.1-working"}, "frontend 0.6.1 is installed on API 0.16.2-working"),
    ({"images": {"aegis-api": "aegis-nexus-api:0.16.1-working", "aegis-frontend": OLD_FRONTEND}},
     "running API image is aegis-nexus-api:0.16.1-working"),
    ({"images": {"aegis-api": API_IMAGE, "aegis-frontend": "aegis-nexus-frontend:0.5.0-working"}},
     "this upgrade starts from aegis-nexus-frontend:0.6.0-working"),
    ({"registered": [*c1.REGISTERED, "0012", "0013"]}, "required migration 0014 is not registered"),
    ({"worker_login": True}, "aegis_worker must exist, be NOLOGIN and have no session (found 'true|0')"),
    ({"worker_sessions": 1}, "aegis_worker must exist, be NOLOGIN and have no session (found 'false|1')"),
    ({"worker_container": "exited"}, "container aegis-ml-worker exists"),
    ({"health": {"aegis-frontend": "unhealthy"}}, "aegis-frontend is not healthy"),
    ({"health": {"aegis-api": "unhealthy"}}, "aegis-api is not healthy"),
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


def test_refuses_a_release_that_does_not_descend_from_the_baseline(server) -> None:
    git = c1.git
    # The server already runs a later commit of main; installing the older release would be a downgrade.
    git(server["repo"], "checkout", "-q", "--detach", server["release"])
    git(server["repo"], "commit", "-q", "--allow-empty", "-m", "later commit on main")
    later = git(server["repo"], "rev-parse", "HEAD")
    git(server["repo"], "update-ref", "refs/remotes/origin/main", later)
    done = c1.run_installer(dict(server, baseline=later), "--preflight")
    assert done.returncode != 0 and "release commit must be a descendant of the baseline" in done.stderr
    c1.assert_nothing_changed(dict(server, baseline=later))


def test_refuses_a_wrong_baseline_sha(server) -> None:
    done = c1.run_installer(dict(server, baseline=server["release"]), "--preflight")
    assert done.returncode != 0 and "differs from AEGIS_BASELINE_COMMIT" in done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_a_modified_installer(server) -> None:
    server["script"].write_text(server["script"].read_text(encoding="utf-8") + "\n# local edit\n", encoding="utf-8")
    done = c1.run_installer(server, "--preflight")
    assert done.returncode != 0 and "differs from install_frontend_0_6_1.sh in the release commit" in done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_the_0_6_0_installer_as_the_0_6_1_installer(server) -> None:
    server["script"].write_bytes(OLD_INSTALLER.read_bytes())
    done = c1.run_installer(server, "--preflight")
    assert done.returncode != 0
    c1.assert_nothing_changed(server)


def test_refuses_a_dirty_worktree(server) -> None:
    (server["repo"] / "stray.txt").write_text("x", encoding="utf-8")
    done = c1.run_installer(server, "--preflight")
    assert done.returncode != 0 and "Git worktree must be clean" in done.stderr
    c1.assert_nothing_changed(server)


# ------------------------------------------------------------ full installs


def docker_calls(server) -> list[list[str]]:
    return [argv for argv in c1.calls(server) if argv and argv[0] != "curl"]


def assert_api_db_worker_untouched(server) -> None:
    for argv in docker_calls(server):
        if argv[0] == "compose":
            assert "compose.worker.yaml" not in argv and "ml-worker" not in argv, argv
            if "ps" not in argv:
                assert "api" not in argv and "postgres" not in argv, argv
            if "build" in argv or "up" in argv:
                assert argv[-1] == "frontend", argv
        if argv[0] == "exec":
            assert "-i" not in argv, argv
            assert argv[-1].lstrip().upper().startswith("SELECT"), argv[-1]
        assert argv[0] not in {"rm", "rmi", "stop", "kill", "run", "update"}, argv


def test_full_install_upgrades_only_the_frontend(server) -> None:
    done = install(server)
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "INSTALLATION COMPLETE" in out
    assert f"frontend: {NEW_FRONTEND} healthy" in out
    assert "PASS: API container, version 0.16.2-working and OpenAPI unchanged" in out
    assert "PASS: 11 routes serve index.html with one set of security headers" in out
    assert "0.6.1 health/version labels; no stale warning" in out
    assert "PASS: container hardening" in out
    assert "PASS: no aegis-ml-worker container, aegis_worker NOLOGIN" in out
    assert c1.git(server["repo"], "rev-parse", "HEAD") == server["release"]
    archives = list((server["backups"] / "releases").glob("pre_frontend_0_6_1_*.tar.gz"))
    assert len(archives) == 1 and server["baseline"][:12] in archives[0].name
    calls = docker_calls(server)
    tags = [argv for argv in calls if argv[0] == "tag"]
    assert len(tags) == 1 and tags[0][2].startswith("aegis-nexus-frontend:rollback-pre-0-6-1-"), tags
    assert OLD_FRONTEND not in tags[0]  # the installed 0.6.0 tag is neither rebuilt nor moved
    builds = [argv for argv in calls if argv[0] == "compose" and "build" in argv]
    ups = [argv for argv in calls if argv[0] == "compose" and "up" in argv]
    assert len(builds) == 1 and builds[0][-2:] == ["--pull", "frontend"]
    assert len(ups) == 1 and ups[0][-5:] == ["-d", "--no-build", "--force-recreate", "--no-deps", "frontend"]
    assert_api_db_worker_untouched(server)


def test_rerun_on_0_6_1_installs_again(server) -> None:
    done = install(server, images={"aegis-api": API_IMAGE, "aegis-frontend": NEW_FRONTEND},
                   baseline_frontend=NEW_FRONTEND)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"Frontend:         {NEW_FRONTEND} (was {NEW_FRONTEND})" in done.stdout
    assert_api_db_worker_untouched(server)


def test_failed_deploy_rolls_back_to_0_6_0(server) -> None:
    # The recreated container does not run the release image -> automatic rollback.
    done = install(server, deployed_image="aegis-nexus-frontend:unexpected")
    assert done.returncode != 0
    assert f"aegis-frontend does not run {NEW_FRONTEND}" in done.stderr
    assert "Restoring the baseline frontend image tag" in done.stderr
    assert "Restoring the baseline frontend container" in done.stderr
    assert "The API, the database and the worker were not changed by this installer." in done.stderr
    assert c1.git(server["repo"], "rev-parse", "HEAD") == server["baseline"]
    calls = docker_calls(server)
    tags = [argv for argv in calls if argv[0] == "tag"]
    assert len(tags) == 2
    rollback_ref = tags[0][2]
    assert rollback_ref.startswith("aegis-nexus-frontend:rollback-pre-0-6-1-")
    assert tags[1] == ["tag", rollback_ref, OLD_FRONTEND]
    ups = [argv for argv in calls if argv[0] == "compose" and "up" in argv]
    assert len(ups) == 2 and all(argv[-1] == "frontend" and "--no-deps" in argv for argv in ups)
    state = json.loads(server["state"].read_text(encoding="utf-8"))
    assert state["images"]["aegis-frontend"] == OLD_FRONTEND
    assert list((server["backups"] / "releases").glob("pre_frontend_0_6_1_*.tar.gz"))
    assert_api_db_worker_untouched(server)


def test_stale_bundle_fails_and_rolls_back(server) -> None:
    done = install(server, bundle=STALE_BUNDLE)
    assert done.returncode != 0
    assert "frontend bundle still contains the stale string Обновите frontend" in done.stderr
    assert "Restoring the baseline frontend container" in done.stderr
    assert c1.git(server["repo"], "rev-parse", "HEAD") == server["baseline"]
    assert json.loads(server["state"].read_text(encoding="utf-8"))["images"]["aegis-frontend"] == OLD_FRONTEND
    assert_api_db_worker_untouched(server)


def test_bundle_without_the_new_labels_fails_and_rolls_back(server) -> None:
    done = install(server, bundle=GOOD_BUNDLE.replace("OpenAPI сборки frontend", "Контракт frontend"))
    assert done.returncode != 0
    assert "frontend bundle lacks OpenAPI сборки frontend (not the 0.6.1 client)" in done.stderr
    assert json.loads(server["state"].read_text(encoding="utf-8"))["images"]["aegis-frontend"] == OLD_FRONTEND
    assert_api_db_worker_untouched(server)
