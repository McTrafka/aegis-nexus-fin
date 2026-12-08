"""Backend upgrade installer: install_backend_0_22_0.sh (contract 0.21.0 -> 0.22.0, simulator 0.11.0, python-multipart 0.0.34).

Static checks plus real runs of the script (preflight, dry run, install, automatic rollback, re-run)
against a throw-away Git repository with docker/curl/id/df/sleep test doubles written by this module.
The docker double is stateful: images by tag, containers (ID, image, health), and what the API of an
image publishes (contract, version label, simulator, python-multipart), so that the rollback is proven
by the tag and by the contract that the recreated API serves.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "install_backend_0_22_0.sh"
README = ROOT / "README_RELEASE_BACKEND_0_22_0.md"
CONTRACT = "frontend/contract/openapi-0.22.0-working.json"
API_IMAGE = "aegis-nexus-api:0.16.2-working"
OLD_ID = "sha256:" + "a" * 64
NEW_ID = "sha256:" + "b" * 64
REGISTERED = ("0001,0002,0002-ml-foundation,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,0011,"
              "0012,0013,0014,0015,0016,0017")
RELEASE_FILES = [
    "install_backend_0_22_0.sh", "README_RELEASE_BACKEND_0_22_0.md", "compose.yaml", "compose.backend.yaml",
    "compose.cloud.yaml", "compose.lan-hardening.yaml", "backend/Dockerfile", "backend/requirements-resolved.txt",
    "backend/src/aegis_nexus/simulation_engine.py", CONTRACT,
]

DOCKER = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
argv = sys.argv[1:]
state_path = Path(os.environ["STUB_STATE"])
state = json.loads(state_path.read_text(encoding="utf-8"))
API = "aegis-nexus-api:0.16.2-working"
def save():
    state_path.write_text(json.dumps(state), encoding="utf-8")
def logged():
    with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps({"argv": argv}) + "\n")
def done(text="", code=0):
    logged()
    if text:
        print(text)
    sys.exit(code)
def profile():
    return state["profiles"][state["container_image_ids"]["aegis-api"]]
if argv[:2] == ["compose", "version"]:
    done("Docker Compose version v2.29.0")
if argv and argv[0] == "compose":
    if "config" in argv:
        done("", 1 if state.get("compose_invalid") else 0)
    if "build" in argv:
        logged()
        if state.get("build_fails"):
            print("failed to solve: simulated build failure", file=sys.stderr)
            sys.exit(1)
        state["image_ids"][API] = state.get("built_image_id", "sha256:" + "b" * 64)
        save()
        sys.exit(0)
    if "up" in argv:
        state["ups"] = state.get("ups", 0) + 1
        if state["ups"] == 1 and state.get("up_fails"):
            save()
            done("Error response from daemon: simulated deploy failure", 1)
        state["container_image_ids"]["aegis-api"] = state["image_ids"][API]
        state["container_ids"]["aegis-api"] = "api-%d" % state["ups"]
        state["health"]["aegis-api"] = state.get("health_after_up", "healthy") if state["ups"] == 1 else "healthy"
        save()
        done()
if argv and argv[0] == "ps":
    done("aegis-edge" if state.get("edge") and any("aegis-edge" in a for a in argv) else
         ("aegis-ml-worker" if state.get("worker_container") and any("aegis-ml-worker" in a for a in argv) else ""))
if argv and argv[0] == "info":
    done(state["docker_root"])
if argv[:2] == ["image", "inspect"]:
    if argv[2] in state["image_ids"]:
        done(state["image_ids"][argv[2]])
    done("Error: No such image", 1)
if argv and argv[0] == "tag":
    state["image_ids"][argv[2]] = state["image_ids"].get(argv[1], argv[1])
    save()
    done()
if argv and argv[0] == "inspect":
    name, fmt = argv[1], argv[argv.index("--format") + 1]
    if "State.Health" in fmt:
        done(state["health"].get(name, "healthy"))
    if fmt == "{{.Id}}":
        done(state["container_ids"][name])
    if fmt == "{{.Config.Image}}":
        done(state["container_images"][name])
    if fmt == "{{.Image}}":
        done(state["container_image_ids"][name])
    done("", 1)
if argv[:3] == ["exec", "aegis-api", "python"]:
    script, prof = argv[-1], profile()
    if "openapi.json" in script:
        logged()
        sys.stdout.write(Path(prof["openapi_file"]).read_text(encoding="utf-8"))
        sys.exit(0)
    if "health/ready" in script:
        done(prof.get("ready", "200"), 0 if prof.get("ready", "200") != "fail" else 1)
    if "v1/version" in script:
        done(prof["api_version"])
    if "SIMULATOR_VERSION" in script:
        done(prof["simulator"])
    if "python-multipart" in script:
        done(prof["multipart"])
if argv[:2] == ["exec", "aegis-postgres"]:
    script = " ".join(argv)
    if "pg_dumpall" in script:
        done(state.get("roles_sql", "CREATE ROLE aegis_app NOLOGIN;\nCREATE ROLE aegis_db_owner SUPERUSER LOGIN;"))
    if "pg_dump" in script:
        logged()
        sys.stdout.write("PGDMP-stub-archive")
        sys.exit(0)
    if "schema_migrations" in script:
        done(state["registered"])
done("unexpected docker call", 99)
'''

CURL = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
argv = sys.argv[1:]
with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"argv": ["curl", *argv]}) + "\n")
state = json.loads(Path(os.environ["STUB_STATE"]).read_text(encoding="utf-8"))
code = state.get("edge_code", "200")
sys.stdout.write(code)
sys.exit(0 if code != "000" else 7)
'''

STUBS = {
    "docker": DOCKER,
    "curl": CURL,
    "id": '#!/bin/sh\n[ "$1" = "-u" ] && { echo 0; exit 0; }\nexec /usr/bin/id "$@"\n',
    "df": "#!/bin/sh\nprintf 'Filesystem 1024-blocks Used Available Capacity Mounted\\nstub 104857600 52428800 %s 50%% /\\n' \"${STUB_FREE_KB:-52428800}\"\n",
    "sleep": "#!/bin/sh\nexit 0\n",
}


def installer() -> str:
    return INSTALLER.read_text(encoding="utf-8")


def code() -> str:
    return "\n".join(line for line in installer().splitlines() if not line.lstrip().startswith("#"))


def section(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin:text.index(end, begin + len(start))]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


# --------------------------------------------------------------------- static


def test_installer_parses_is_executable_and_targets_the_0_22_0_contract() -> None:
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True, check=False).returncode == 0
    assert os.access(INSTALLER, os.X_OK)
    if shutil.which("git") and (ROOT / ".git").exists():  # the API image has no git (in-image test job)
        mode = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-s", "install_backend_0_22_0.sh"],
                              capture_output=True, text=True, check=False).stdout
        if mode:
            assert mode.startswith("100755"), mode
    text = installer()
    assert text.startswith("#!/usr/bin/env bash\nset -Eeuo pipefail")
    for constant in ('EXPECTED_API_VERSION="0.16.2-working"', f'EXPECTED_API_IMAGE="{API_IMAGE}"',
                     'BASELINE_CONTRACT_VERSION="0.21.0-working"', 'EXPECTED_CONTRACT_VERSION="0.22.0-working"',
                     f'CONTRACT_FILE="{CONTRACT}"', 'EXPECTED_SIMULATOR_VERSION="0.11.0"',
                     'EXPECTED_MULTIPART_VERSION="0.0.34"', 'BACKUP_ROOT="${AEGIS_BACKUP_ROOT:-/var/backups/aegis}"',
                     'PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"',
                     "--preflight) PREFLIGHT=1", "--dry-run) DRY_RUN=1",
                     '[[ "$RELEASE" =~ ^[0-9a-f]{40}$ ]]', '[[ "$BASELINE" =~ ^[0-9a-f]{40}$ ]]', '[[ "$(id -u)" == "0" ]]',
                     "flock -n 9", 'git show "${RELEASE}:install_backend_0_22_0.sh" | cmp -s - "$SELF_PATH"',
                     'git merge-base --is-ancestor "$RELEASE" origin/main', 'git merge-base --is-ancestor "$BASELINE" "$RELEASE"',
                     "git diff --quiet --ignore-cr-at-eol HEAD --"):
        assert constant in text, constant
    assert 'EXPECTED_MIGRATIONS="0001 0002 0003 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014 0015 0016 0017"' in text


def test_versions_match_the_repository() -> None:
    assert "SIMULATOR_VERSION = \"0.11.0\"" in (ROOT / "backend/src/aegis_nexus/simulation_engine.py").read_text(encoding="utf-8")
    assert "python-multipart==0.0.34" in (ROOT / "backend/requirements-resolved.txt").read_text(encoding="utf-8")
    contract = json.loads((ROOT / CONTRACT).read_text(encoding="utf-8"))
    assert contract["info"]["version"] == "0.22.0-working"
    backend = (ROOT / "compose.backend.yaml").read_text(encoding="utf-8")
    assert f"image: {API_IMAGE}" in backend and "AEGIS_APP_VERSION: 0.16.2-working" in backend
    defined = sorted({p.name[:4] for p in (ROOT / "migrations").iterdir()})
    # the 0.22.0 installer ships 0001-0017; later forward-only migrations (0018+, FIN-1.0) come with later releases
    assert " ".join(defined[:17]) == "0001 0002 0003 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014 0015 0016 0017"
    assert all(version > "0017" for version in defined[17:])


def test_only_the_api_is_built_and_recreated_no_migration_no_role_changes() -> None:
    body = code()
    assert "compose build --pull api\n" in body
    assert "compose up -d --no-build --force-recreate --no-deps api" in body
    assert "--no-deps frontend" not in body and "--no-deps postgres" not in body and "--no-deps edge" not in body
    assert "build --pull api frontend" not in body and "up -d --no-build --force-recreate --no-deps api frontend" not in body
    for forbidden in ("-f compose.worker.yaml", "--profile worker", "ALTER ", "CREATE ROLE", "CREATE ", "DROP ", "GRANT ",
                      "REVOKE ", "INSERT INTO", "UPDATE ", "DELETE FROM", "pg_restore", "apply_migrations",
                      "AEGIS_ML_WORKER_ENABLED=true", "rm -rf"):
        assert forbidden not in body, forbidden
    # The only SQL the installer sends to the database is one SELECT of the migration registry.
    assert re.findall(r'psql_scalar "([^"]+)"', body) == ["SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations"]
    assert "env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID" in body
    assert "--no-role-passwords" in body and "--roles-only" in body and "pg_dump --format=custom" in body


def test_layouts_choose_the_compose_set() -> None:
    text = installer()
    assert 'COMPOSE_FILES=(-f compose.yaml -f compose.backend.yaml)' in text
    edge = section(text, "    EDGE=1\n", "elif [[ \"$LAN_HARDENING\"")
    assert "COMPOSE_FILES+=(-f compose.cloud.yaml)" in edge and "COMPOSE_FILES+=(-f compose.lan-hardening.yaml)" not in edge
    assert "COMPOSE_FILES+=(-f compose.lan-hardening.yaml)" in text
    assert "AEGIS_PUBLIC_HOSTNAME" in edge and "AEGIS_EDGE_MODE" in edge and "AEGIS_EDGE_BIND_IPV4" in edge


def test_order_backups_before_build_and_rollback_order() -> None:
    text = installer()
    position = 0
    for marker in ('section "PRECHECKS"', 'if [[ "$NOTHING_PENDING" == "1" ]]', 'if [[ "$PREFLIGHT" == "1" ]]',
                   'if [[ "$DRY_RUN" == "1" ]]', 'section "BACKUPS"', "pg_dump --format=custom", "pg_dumpall --roles-only",
                   "sha256sum aegis_nexus.dump", 'docker tag "$API_BASELINE_IMAGE_ID" "$API_ROLLBACK_REF"',
                   'section "CHECKOUT RELEASE"', 'section "BUILD API"', 'section "DEPLOY API"', 'section "RUNTIME CHECKS"',
                   'section "INSTALLATION COMPLETE"'):
        position = text.index(marker, position) + len(marker)
    rollback = section(text, "rollback_runtime() {", "\nfail() {")
    order = [rollback.index(m) for m in ('git checkout --quiet --force --detach "$BASELINE"',
                                           'docker tag "$API_ROLLBACK_REF" "$EXPECTED_API_IMAGE"',
                                           "compose up -d --no-build --force-recreate --no-deps api",
                                           'openapi_version', "The database was not changed")]
    assert order == sorted(order)
    for forbidden in ("psql", "pg_restore", "frontend", "ALTER "):
        assert forbidden not in rollback.replace("postgres, the frontend and the edge", ""), forbidden
    assert 'API_ROLLBACK_REF="aegis-nexus-api:rollback-pre-0-22-0-${STAMP}"' in text
    assert 'BACKUP_DIR="$BACKUP_ROOT/${STAMP}"' in text and "install -d -m 0700" in text


def test_runtime_checks_cover_the_required_facts() -> None:
    runtime = section(installer(), 'section "RUNTIME CHECKS"', 'section "INSTALLATION COMPLETE"')
    for needle in ("api_ready", "EXPECTED_API_VERSION", "EXPECTED_CONTRACT_VERSION", "CONTRACT_DIGEST", "simulator_version",
                   "multipart_version", '"$(registry)" == "$REGISTERED"', "POSTGRES_CONTAINER_ID", "FRONTEND_CONTAINER_ID",
                   "EDGE_CONTAINER_ID", "edge_code /api/v1/health/ready"):
        assert needle in runtime, needle
    helpers = installer()
    assert "from aegis_nexus.simulation_engine import SIMULATOR_VERSION" in helpers
    assert 'm.version("python-multipart")' in helpers
    assert "--resolve" in helpers and "-k " in helpers


def test_release_documentation() -> None:
    readme = README.read_text(encoding="utf-8")
    for required in ("install_backend_0_22_0.sh --preflight", "install_backend_0_22_0.sh --dry-run", "nohup setsid",
                     "/var/backups/aegis", "rollback-pre-0-22-0-", "0.21.0-working", "0.22.0-working", "0.11.0", "0.0.34",
                     "install_frontend_0_10_0.sh", "Manual rollback", "NOTHING PENDING", "0.10.0", "stay explainable",
                     "no migration", "compose.cloud.yaml", "compose.lan-hardening.yaml", "<RELEASE_SHA>", "<CURRENT_SHA>",
                     "192.168.1.192", "aegis.lan"):
        assert required in readme, required


def test_published_installers_are_not_modified() -> None:
    names = ["install_v14_6b2.sh", "install_frontend_0_10_0.sh", "README_RELEASE_V14_6B2.md", "README_RELEASE_FRONTEND_0_10_0.md"]
    if shutil.which("git") and (ROOT / ".git").exists():
        diff = subprocess.run(["git", "-C", str(ROOT), "diff", "--name-only", "origin/main", "--", *names],
                              capture_output=True, text=True, check=False)
        if diff.returncode == 0:
            assert diff.stdout.strip() == ""


# ----------------------------------------------------------------- run helpers


def make_server(tmp_path: Path, *, extra_release: dict[str, str] | None = None, edge: bool = True, env_text: str | None = None):
    if shutil.which("git") is None or shutil.which("bash") is None or shutil.which("flock") is None:
        pytest.skip("git, bash and flock are required")
    repo = tmp_path / "aegis-nexus"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "ci@example.invalid")
    git(repo, "config", "user.name", "CI")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / ".gitignore").write_text(".env\n", encoding="utf-8")
    (repo / "BASELINE").write_text("API 0.16.2-working / contract 0.21.0-working\n", encoding="utf-8")
    if env_text and "AEGIS_LAN_HARDENING" in env_text:  # a stand that runs with the overlay has it in its checkout
        (repo / "compose.lan-hardening.yaml").write_bytes((ROOT / "compose.lan-hardening.yaml").read_bytes())
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "baseline")
    baseline = git(repo, "rev-parse", "HEAD")
    for name in RELEASE_FILES:
        if (repo / name).exists():
            continue
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
    # The 0.22.0 release defined migrations 0001-0017; later forward-only migrations (0018 FIN-1.0)
    # belong to later releases with their own installers, so the simulated 0.22.0 release omits them.
    shutil.copytree(ROOT / "migrations", repo / "migrations",
                    ignore=lambda folder, names: [n for n in names
                                                  if Path(folder) == ROOT / "migrations" and n[:4] > "0017"])
    for name, content in (extra_release or {}).items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(content, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "release")
    release = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", release)
    git(repo, "checkout", "-q", "--detach", baseline)
    (repo / ".env").write_text(env_text if env_text is not None else (
        "POSTGRES_DB=aegis_nexus\nPOSTGRES_USER=aegis_db_owner\nAEGIS_PUBLIC_HOSTNAME=aegis.lan\nAEGIS_EDGE_MODE=https\n"
        "AEGIS_EDGE_BIND_IPV4=192.168.1.192\nAEGIS_EDGE_HSTS_MAX_AGE=0\n"), encoding="utf-8")
    new_contract = tmp_path / "openapi_new.json"
    new_contract.write_bytes((ROOT / CONTRACT).read_bytes())
    old = json.loads(new_contract.read_text(encoding="utf-8"))
    old["info"]["version"] = "0.21.0-working"
    old_contract = tmp_path / "openapi_old.json"
    old_contract.write_text(json.dumps(old), encoding="utf-8")
    state = {
        "edge": edge, "registered": REGISTERED, "docker_root": str(tmp_path),
        "image_ids": {API_IMAGE: OLD_ID},
        "container_ids": {"aegis-api": "api-0", "aegis-postgres": "pg-0", "aegis-frontend": "fe-0", "aegis-edge": "edge-0"},
        "container_images": {"aegis-api": API_IMAGE, "aegis-postgres": "postgres:16", "aegis-frontend": "aegis-nexus-frontend:0.9.0-working",
                             "aegis-edge": "nginx"},
        "container_image_ids": {"aegis-api": OLD_ID},
        "health": {},
        "profiles": {
            OLD_ID: {"openapi_file": str(old_contract), "api_version": "0.16.2-working", "simulator": "0.10.0", "multipart": "0.0.20"},
            NEW_ID: {"openapi_file": str(new_contract), "api_version": "0.16.2-working", "simulator": "0.11.0", "multipart": "0.0.34"},
        },
    }
    paths = {"repo": repo, "script": tmp_path / "install_backend_0_22_0.sh", "state": tmp_path / "state.json",
             "log": tmp_path / "calls.jsonl", "backups": tmp_path / "backups", "baseline": baseline, "release": release,
             "tmp": tmp_path, "new_contract": new_contract, "old_contract": old_contract}
    paths["script"].write_bytes(INSTALLER.read_bytes())
    paths["state"].write_text(json.dumps(state), encoding="utf-8")
    paths["log"].write_text("", encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, body in STUBS.items():
        (stubs / name).write_text(body, encoding="utf-8")
        (stubs / name).chmod(0o755 | stat.S_IXUSR)
    paths["stubs"] = stubs
    return paths


@pytest.fixture
def server(tmp_path):
    return make_server(tmp_path)


def run(server, *args: str, env: dict[str, str] | None = None, **state_changes) -> subprocess.CompletedProcess:
    state = json.loads(server["state"].read_text(encoding="utf-8"))
    for key, value in state_changes.items():
        if isinstance(value, dict) and isinstance(state.get(key), dict) and key in ("profiles", "container_ids", "health", "container_images", "image_ids"):
            for sub, patch in value.items():
                state[key][sub] = {**state[key].get(sub, {}), **patch} if isinstance(patch, dict) else patch
        else:
            state[key] = value
    server["state"].write_text(json.dumps(state), encoding="utf-8")
    full_env = {
        "PATH": f"{server['stubs']}:{os.environ['PATH']}", "HOME": str(server["tmp"]),
        "STUB_STATE": str(server["state"]), "STUB_LOG": str(server["log"]),
        "AEGIS_PROJECT_DIR": str(server["repo"]), "AEGIS_BACKUP_ROOT": str(server["backups"]),
        "AEGIS_INSTALL_LOCK": str(server["tmp"] / "install.lock"),
        "AEGIS_RELEASE_COMMIT": server["release"], "AEGIS_BASELINE_COMMIT": server["baseline"],
        "AEGIS_ML_WORKER_ENABLED": "true",  # an operator's exported flag must not reach compose
        **(env or {}),
    }
    return subprocess.run(["bash", str(server["script"]), *args], capture_output=True, text=True, env=full_env,
                          check=False, timeout=120)


def calls(server) -> list[list[str]]:
    return [json.loads(line)["argv"] for line in server["log"].read_text(encoding="utf-8").splitlines() if line]


def state_of(server) -> dict:
    return json.loads(server["state"].read_text(encoding="utf-8"))


def assert_nothing_changed(server) -> None:
    for argv in calls(server):
        assert not (argv[0] == "tag"), argv
        assert not (argv[0] == "compose" and ("build" in argv or "up" in argv)), argv
    assert git(server["repo"], "rev-parse", "HEAD") == server["baseline"]
    assert not server["backups"].exists()
    assert set(state_of(server)["image_ids"]) == {API_IMAGE}


# ------------------------------------------------------- preflight / dry run


def test_preflight_passes_on_the_edge_stand_and_changes_nothing(server) -> None:
    done = run(server, "--preflight")
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "PREFLIGHT PASSED (no changes made)" in out
    assert "layout: HTTPS edge (aegis-edge, https://aegis.lan via 192.168.1.192, compose.cloud.yaml overlay)" in out
    assert "compose files: -f compose.yaml -f compose.backend.yaml -f compose.cloud.yaml" in out
    assert "running API version: 0.16.2-working" in out
    assert "published contract: 0.21.0-working" in out
    assert "running simulator: 0.10.0" in out
    assert "migration registry equals the release set (nothing to apply)" in out
    assert "release migrations: 0001 0002" in out
    assert_nothing_changed(server)


def test_preflight_passes_on_the_lan_layout(tmp_path) -> None:
    lan = make_server(tmp_path, edge=False, env_text="POSTGRES_DB=a\nPOSTGRES_USER=b\n")
    done = run(lan, "--preflight")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "layout: LAN, base compose files" in done.stdout
    assert "compose files: -f compose.yaml -f compose.backend.yaml\n" in done.stdout
    assert_nothing_changed(lan)


def test_lan_hardening_overlay_is_added_on_request_and_never_with_the_edge(tmp_path) -> None:
    lan = make_server(tmp_path, edge=False, env_text="POSTGRES_DB=a\nPOSTGRES_USER=b\nAEGIS_LAN_HARDENING=1\n")
    done = run(lan, "--dry-run")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "compose files: -f compose.yaml -f compose.backend.yaml -f compose.lan-hardening.yaml" in done.stdout
    assert "-f compose.cloud.yaml" not in done.stdout
    (tmp_path / "edge").mkdir()
    edge_server = make_server(tmp_path / "edge")
    refused = run(edge_server, "--preflight", env={"AEGIS_LAN_HARDENING": "1"})
    assert refused.returncode != 0 and "never together" in refused.stderr
    assert_nothing_changed(edge_server)


def test_dry_run_prints_the_exact_plan_and_changes_nothing(server) -> None:
    done = run(server, "--dry-run")
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    digest = subprocess.run(["python3", "-c", "import json,sys,hashlib; print(hashlib.sha256(json.dumps(json.load(open(sys.argv[1])), sort_keys=True).encode()).hexdigest())",
                             str(server["new_contract"])], capture_output=True, text=True, check=True).stdout.strip()
    assert f"backup: mkdir -m 0700 {server['backups']}/" in out
    assert "pg_dump -Fc -> " in out and "pg_dumpall --roles-only --no-role-passwords" in out and "SHA256SUMS" in out
    assert f"docker tag {OLD_ID} aegis-nexus-api:rollback-pre-0-22-0-" in out
    assert f"git checkout --force --detach {server['release']}" in out
    assert "build --pull api -> aegis-nexus-api:0.16.2-working (only the API is built)" in out
    assert "--no-deps api (postgres, frontend, edge not recreated; no migration is applied)" in out
    assert f"canonical sha256 {digest}" in out and "simulator 0.11.0" in out and "python-multipart 0.0.34" in out
    assert "curl -k --resolve aegis.lan:443:192.168.1.192 https://aegis.lan/api/v1/health/ready = 200" in out
    assert "the database is untouched (no migrations)" in out
    assert "DRY RUN COMPLETE (no changes made)" in out
    assert_nothing_changed(server)


@pytest.mark.parametrize("changes,message", [
    ({"profiles": {OLD_ID: {"openapi_file": "@wrong_contract"}}}, "the API publishes the contract 0.20.0-working"),
    ({"profiles": {OLD_ID: {"api_version": "0.16.1-working"}}}, "this upgrade starts from 0.16.2-working"),
    ({"registered": REGISTERED + ",0018"}, "unknown migration 0018 in schema_migrations"),
    ({"registered": "0001,0002,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,0011,0012,0013,0014,0015,0016"},
     "differs from the release"),
    ({"registered": REGISTERED + ",0017_extra-Bad"}, "unknown migration 0017_extra-Bad"),
    ({"worker_container": True}, "container aegis-ml-worker exists"),
    ({"health": {"aegis-api": "unhealthy"}}, "aegis-api is not healthy"),
    ({"health": {"aegis-edge": "unhealthy"}}, "aegis-edge is not healthy"),
    ({"container_images": {"aegis-api": "aegis-nexus-api:0.16.1-working"}}, "running API image is aegis-nexus-api:0.16.1-working"),
    ({"image_ids": {API_IMAGE: "sha256:" + "c" * 64}}, "does not point at the running API image"),
    ({"compose_invalid": True}, "baseline compose configuration is invalid"),
])
def test_refuses_unsafe_state(server, changes, message) -> None:
    if "profiles" in changes and changes["profiles"].get(OLD_ID, {}).get("openapi_file") == "@wrong_contract":
        wrong = json.loads(server["old_contract"].read_text(encoding="utf-8"))
        wrong["info"]["version"] = "0.20.0-working"
        path = server["tmp"] / "openapi_wrong.json"
        path.write_text(json.dumps(wrong), encoding="utf-8")
        changes = {"profiles": {OLD_ID: {"openapi_file": str(path)}}}
    done = run(server, "--preflight", **changes)
    assert done.returncode != 0 and message in done.stderr, done.stderr
    assert_nothing_changed(server)


def test_refuses_a_digest_mismatch_on_an_already_0_22_0_label(server) -> None:
    wrong = json.loads(server["new_contract"].read_text(encoding="utf-8"))
    wrong["info"]["description"] = "tampered"
    path = server["tmp"] / "openapi_tampered.json"
    path.write_text(json.dumps(wrong), encoding="utf-8")
    done = run(server, "--preflight", profiles={OLD_ID: {"openapi_file": str(path)}})
    assert done.returncode != 0 and "differs from frontend/contract/openapi-0.22.0-working.json" in done.stderr


def test_refuses_the_worker_flag_on(server) -> None:
    with (server["repo"] / ".env").open("a", encoding="utf-8") as env:
        env.write("AEGIS_ML_WORKER_ENABLED=true\n")
    done = run(server, "--dry-run")
    assert done.returncode != 0 and "AEGIS_ML_WORKER_ENABLED in .env must be false or absent" in done.stderr
    assert_nothing_changed(server)


def test_refuses_low_disk_space(server) -> None:
    done = run(server, "--preflight", env={"STUB_FREE_KB": "1024"})
    assert done.returncode != 0 and "less than 5 GiB free" in done.stderr
    assert_nothing_changed(server)


@pytest.mark.parametrize("which", ["AEGIS_RELEASE_COMMIT", "AEGIS_BASELINE_COMMIT"])
def test_refuses_short_shas(server, which) -> None:
    done = run(server, "--preflight", env={which: server["release"][:7]})
    assert done.returncode != 0 and "must be a full 40-character commit SHA" in done.stderr
    assert_nothing_changed(server)


def test_refuses_a_release_that_is_not_on_main(server) -> None:
    git(server["repo"], "update-ref", "refs/remotes/origin/main", server["baseline"])
    done = run(server, "--preflight")
    assert done.returncode != 0 and "not merged into origin/main" in done.stderr
    assert_nothing_changed(server)


def test_refuses_a_release_that_does_not_descend_from_the_baseline(server) -> None:
    repo = server["repo"]
    git(repo, "checkout", "-q", "--detach", server["baseline"])
    (repo / "OTHER").write_text("side\n", encoding="utf-8")
    git(repo, "add", "OTHER")
    git(repo, "commit", "-q", "-m", "side line")
    side = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", server["release"])
    done = run(server, "--preflight", env={"AEGIS_BASELINE_COMMIT": side})
    assert done.returncode != 0 and "must be a descendant of the baseline" in done.stderr


def test_refuses_a_head_that_differs_from_the_baseline_and_a_dirty_worktree(server) -> None:
    other = run(server, "--preflight", env={"AEGIS_BASELINE_COMMIT": "1" * 40})
    assert other.returncode != 0
    (server["repo"] / "stray.txt").write_text("x", encoding="utf-8")
    dirty = run(server, "--preflight")
    assert dirty.returncode != 0 and "Git worktree must be clean" in dirty.stderr


def test_refuses_a_modified_installer(server) -> None:
    server["script"].write_text(installer() + "\n# local edit\n", encoding="utf-8")
    done = run(server, "--preflight")
    assert done.returncode != 0 and "differs from install_backend_0_22_0.sh in the release commit" in done.stderr
    assert_nothing_changed(server)


def test_refuses_a_release_that_needs_a_new_migration(tmp_path) -> None:
    server = make_server(tmp_path, extra_release={"migrations/0018_new_thing.sql": "SELECT 1;\n"})
    done = run(server, "--preflight", registered=REGISTERED + ",0018")
    assert done.returncode != 0 and "applies none" in done.stderr and "needs its own installer" in done.stderr
    assert_nothing_changed(server)


def test_refuses_a_release_with_other_versions(tmp_path) -> None:
    server = make_server(tmp_path, extra_release={
        "backend/requirements-resolved.txt": "python-multipart==0.0.33\n"})
    done = run(server, "--preflight")
    assert done.returncode != 0 and "python-multipart==0.0.34" in done.stderr
    assert_nothing_changed(server)


# --------------------------------------------------------------- full install


def digest_of(path: Path) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(json.loads(path.read_text(encoding="utf-8")), sort_keys=True).encode()).hexdigest()


def test_full_install_upgrades_only_the_api(server) -> None:
    done = run(server)
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "INSTALLATION COMPLETE" in out
    assert "contract 0.22.0-working, simulator 0.11.0, python-multipart 0.0.34" in out
    assert f"canonical sha256 {digest_of(server['new_contract'])}" in out
    assert "https://aegis.lan/api/v1/health/ready = 200 through the edge" in out
    assert "install_frontend_0_10_0.sh" in out and "0.10.0 and stay explainable" in out
    assert "no migrations applied" in out
    st = state_of(server)
    assert st["container_image_ids"]["aegis-api"] == NEW_ID and st["image_ids"][API_IMAGE] == NEW_ID
    rollback_tags = [k for k in st["image_ids"] if k.startswith("aegis-nexus-api:rollback-pre-0-22-0-")]
    assert len(rollback_tags) == 1 and st["image_ids"][rollback_tags[0]] == OLD_ID
    # Other containers are untouched.
    assert [st["container_ids"][n] for n in ("aegis-postgres", "aegis-frontend", "aegis-edge")] == ["pg-0", "fe-0", "edge-0"]
    assert git(server["repo"], "rev-parse", "HEAD") == server["release"]
    seen = calls(server)
    builds = [a for a in seen if a[0] == "compose" and "build" in a]
    ups = [a for a in seen if a[0] == "compose" and "up" in a]
    assert len(builds) == 1 and builds[0][-2:] == ["--pull", "api"] and "-f" in builds[0] and "compose.cloud.yaml" in builds[0]
    assert len(ups) == 1
    assert ups[0][-3:] == ["--force-recreate", "--no-deps", "api"] and "--no-build" in ups[0]
    for argv in seen:
        assert not (argv[0] == "compose" and any(s in argv for s in ("frontend", "postgres", "edge", "worker"))), argv
    # Backup and tag happen before the build.
    tag_at = next(i for i, a in enumerate(seen) if a[0] == "tag")
    build_at = next(i for i, a in enumerate(seen) if a[0] == "compose" and "build" in a)
    dump_at = next(i for i, a in enumerate(seen) if a[:2] == ["exec", "aegis-postgres"] and "pg_dump --format" in " ".join(a))
    assert dump_at < tag_at < build_at
    assert any(a[0] == "curl" and "--resolve" in a and "aegis.lan:443:192.168.1.192" in a and "-k" in a for a in seen)


def test_backup_directory_is_private_and_verified(server) -> None:
    done = run(server)
    assert done.returncode == 0, done.stdout + done.stderr
    dirs = [p for p in server["backups"].iterdir() if p.is_dir()]
    assert len(dirs) == 1
    backup = dirs[0]
    assert stat.S_IMODE(backup.stat().st_mode) == 0o700
    assert re.fullmatch(r"\d{8}_\d{6}", backup.name)
    for name in ("aegis_nexus.dump", "roles.sql", "SHA256SUMS", "MANIFEST.txt", "openapi-served-before.json"):
        assert (backup / name).is_file(), name
        assert stat.S_IMODE((backup / name).stat().st_mode) & 0o077 == 0, name
    assert (backup / "aegis_nexus.dump").read_bytes().startswith(b"PGDMP")
    assert "PASSWORD" not in (backup / "roles.sql").read_text(encoding="utf-8").upper()
    assert subprocess.run(["sha256sum", "--check", "--quiet", "SHA256SUMS"], cwd=backup, check=False).returncode == 0


def test_lan_install_with_hardening_uses_that_compose_set(tmp_path) -> None:
    lan = make_server(tmp_path, edge=False, env_text="POSTGRES_DB=a\nPOSTGRES_USER=b\nAEGIS_LAN_HARDENING=1\n")
    done = run(lan)
    assert done.returncode == 0, done.stdout + done.stderr
    ups = [a for a in calls(lan) if a[0] == "compose" and "up" in a]
    assert "compose.lan-hardening.yaml" in ups[0] and "compose.cloud.yaml" not in ups[0]
    assert not any(a[0] == "curl" for a in calls(lan))


def assert_rolled_back(server, done, *, deployed: bool) -> None:
    assert done.returncode != 0
    st = state_of(server)
    assert st["image_ids"][API_IMAGE] == OLD_ID, "the API tag must point at the previous image again"
    assert git(server["repo"], "rev-parse", "HEAD") == server["baseline"]
    assert "The database was not changed (this installer applies no migrations)" in done.stderr
    assert st["container_image_ids"]["aegis-api"] == OLD_ID
    assert [st["container_ids"][n] for n in ("aegis-postgres", "aegis-frontend", "aegis-edge")] == ["pg-0", "fe-0", "edge-0"]
    ups = [a for a in calls(server) if a[0] == "compose" and "up" in a]
    if deployed:
        assert len(ups) == 2 and "Rollback verified: the API publishes the contract 0.21.0-working again." in done.stderr
        assert st["container_ids"]["aegis-api"] == "api-2"
    else:
        assert not ups and "Running containers were not replaced." in done.stderr
    assert "Backups: " in done.stderr


def test_failed_build_rolls_back_without_replacing_containers(server) -> None:
    done = run(server, build_fails=True)
    assert_rolled_back(server, done, deployed=False)


def test_failed_deploy_rolls_back(server) -> None:
    done = run(server, up_fails=True)
    assert done.returncode != 0
    st = state_of(server)
    assert st["image_ids"][API_IMAGE] == OLD_ID and git(server["repo"], "rev-parse", "HEAD") == server["baseline"]
    assert st["container_image_ids"]["aegis-api"] == OLD_ID
    assert "Rollback verified" in done.stderr


@pytest.mark.parametrize("patch,message", [
    ({"profiles": {NEW_ID: {"ready": "fail"}}}, "health/ready does not answer 200"),
    ({"profiles": {NEW_ID: {"api_version": "0.17.0-working"}}}, "API version is not 0.16.2-working"),
    ({"profiles": {NEW_ID: {"simulator": "0.10.0"}}}, "simulator version in the image is not 0.11.0"),
    ({"profiles": {NEW_ID: {"multipart": "0.0.20"}}}, "python-multipart in the image is not 0.0.34"),
    ({"health_after_up": "unhealthy"}, "the API did not become healthy"),
    ({"edge_code": "502"}, "through the edge is not 200"),
    ({"built_image_id": OLD_ID}, "the build did not produce a new image"),
])
def test_failure_after_the_build_rolls_back(server, patch, message) -> None:
    done = run(server, **patch)
    assert message in done.stderr, done.stderr
    deployed = "the build did not produce" not in message
    assert_rolled_back(server, done, deployed=deployed)


def test_a_wrong_contract_digest_after_the_deploy_rolls_back(server) -> None:
    other = json.loads(server["new_contract"].read_text(encoding="utf-8"))
    other["info"]["description"] = "different"
    path = server["tmp"] / "openapi_other.json"
    path.write_text(json.dumps(other), encoding="utf-8")
    done = run(server, profiles={NEW_ID: {"openapi_file": str(path)}})
    assert "differs from frontend/contract/openapi-0.22.0-working.json of the release" in done.stderr
    assert_rolled_back(server, done, deployed=True)


def test_a_changed_migration_registry_after_the_deploy_rolls_back(server) -> None:
    # The registry double answers differently on the second read.
    state = state_of(server)
    state["registered_after_deploy"] = REGISTERED + ",0018"
    server["state"].write_text(json.dumps(state), encoding="utf-8")
    stub = (server["stubs"] / "docker").read_text(encoding="utf-8")
    stub = stub.replace('done(state["registered"])',
                        'done(state["registered_after_deploy"] if state.get("ups") else state["registered"])')
    (server["stubs"] / "docker").write_text(stub, encoding="utf-8")
    done = run(server)
    assert "the migration registry changed" in done.stderr
    assert_rolled_back(server, done, deployed=True)


# ------------------------------------------------------------------- re-run


def test_rerun_on_an_upgraded_api_has_nothing_pending(server) -> None:
    repo = server["repo"]
    git(repo, "checkout", "-q", "--detach", server["release"])
    done = run(server, profiles={OLD_ID: {"openapi_file": str(server["new_contract"]), "simulator": "0.11.0", "multipart": "0.0.34"}})
    assert done.returncode == 0, done.stdout + done.stderr
    assert "NOTHING PENDING" in done.stdout and "no changes made" in done.stdout
    assert "install_frontend_0_10_0.sh" in done.stdout
    assert not [a for a in calls(server) if a[0] == "tag" or (a[0] == "compose" and ("build" in a or "up" in a))]
    assert not server["backups"].exists()
    assert state_of(server)["image_ids"] == {API_IMAGE: OLD_ID}


def test_rerun_refuses_an_inconsistent_upgraded_api(server) -> None:
    stale = run(server, "--dry-run", profiles={OLD_ID: {"openapi_file": str(server["new_contract"]), "simulator": "0.10.0", "multipart": "0.0.34"}})
    assert stale.returncode != 0 and "runs simulator 0.10.0, expected 0.11.0" in stale.stderr


def test_no_grep_q_at_the_end_of_a_pipeline() -> None:
    """Under `set -o pipefail`, `producer | grep -q` fails at random: grep exits on the first match and the
    producer gets SIGPIPE (exit 141) — it failed the release-pin check in CI. The installer reads the whole
    input instead (`grep ... >/dev/null`)."""
    text = INSTALLER.read_text(encoding="utf-8")
    assert "set -Eeuo pipefail" in text
    assert not re.search(r"\|\s*grep\s+-q", text)
