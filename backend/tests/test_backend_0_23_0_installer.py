"""Backend upgrade installer: install_backend_0_23_0.sh (contract 0.22.0 -> 0.23.0, migration 0018 FIN-1.0).

Static checks plus real runs of the script (preflight, dry run, install, automatic rollback, re-run)
against a throw-away Git repository with docker/curl/id/df/sleep test doubles written by this module.
The docker double is stateful: images by tag, containers (ID, image, health), the migration registry,
the objects of migration 0018 and what the API of an image publishes (contract, version label, simulator,
python-multipart, the answer of the financial route), so that the rollback is proven by the tag, by the
contract that the recreated API serves and by the fact that migration 0018 stays registered.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "install_backend_0_23_0.sh"
README = ROOT / "README_RELEASE_BACKEND_0_23_0.md"
CONTRACT = "frontend/contract/openapi-0.23.0-working.json"
OLD_CONTRACT = "frontend/contract/openapi-0.22.0-working.json"
MIGRATION = "migrations/0018_financial_parameters.sql"
API_IMAGE = "aegis-nexus-api:0.16.2-working"
OLD_ID = "sha256:" + "a" * 64
NEW_ID = "sha256:" + "b" * 64
REGISTERED_OLD = ("0001,0002,0002-ml-foundation,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,0011,"
                  "0012,0013,0014,0015,0016,0017")
REGISTERED_NEW = REGISTERED_OLD + ",0018"
RELEASE_FILES = [
    "install_backend_0_23_0.sh", "README_RELEASE_BACKEND_0_23_0.md", "compose.yaml", "compose.backend.yaml",
    "compose.cloud.yaml", "compose.lan-hardening.yaml", "backend/Dockerfile", "backend/requirements-resolved.txt",
    "backend/src/aegis_nexus/simulation_engine.py", CONTRACT, MIGRATION,
]
FIN_ROUTES = ["/api/v1/models/{model_id}/business-services/financials",
              "/api/v1/models/{model_id}/business-services/{service_id}/financials",
              "/api/v1/control-sets/{control_set_id}/financials"]

DOCKER = r'''#!/usr/bin/env python3
import hashlib, json, os, sys
from pathlib import Path
argv = sys.argv[1:]
state_path = Path(os.environ["STUB_STATE"])
state = json.loads(state_path.read_text(encoding="utf-8"))
API = "aegis-nexus-api:0.16.2-working"
def save():
    state_path.write_text(json.dumps(state), encoding="utf-8")
def logged(extra=None):
    with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps({"argv": argv, **(extra or {})}) + "\n")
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
    if "business-services/financials" in script:
        done(prof.get("fin_probe", "401"))
    if "health/ready" in script:
        done(prof.get("ready", "200"), 0 if prof.get("ready", "200") != "fail" else 1)
    if "v1/version" in script:
        done(prof["api_version"])
    if "SIMULATOR_VERSION" in script:
        done(prof["simulator"])
    if "python-multipart" in script:
        done(prof["multipart"])
if argv[:2] == ["exec", "aegis-postgres"] or argv[:3] == ["exec", "-i", "aegis-postgres"]:
    script = " ".join(argv)
    if "pg_dumpall" in script:
        done(state.get("roles_sql", "CREATE ROLE aegis_app NOLOGIN;\nCREATE ROLE aegis_db_owner SUPERUSER LOGIN;"))
    if "pg_dump" in script:
        logged()
        sys.stdout.write("PGDMP-stub-archive")
        sys.exit(0)
    if "-tAc" in script:
        for tag, key, default in (("q:fin_objects", "fin_objects", "0"), ("q:definer_owners", "definers", "17|aegis_function_owner"),
                                  ("q:fin_grants", "fin_grants", "business_service_financials:ok,control_set_financials:ok"),
                                  ("q:fin_functions", "fin_functions", "2|aegis_db_owner"),
                                  ("q:migration_account", "migration_account", "aegis_db_owner|true"),
                                  ("q:app_role", "app_role", "1")):
            if tag in script:
                done(str(state.get(key, default)))
        if "schema_migrations" in script:
            done(state["registered"])
    elif "psql" in script and "ON_ERROR_STOP" in script:
        sql = sys.stdin.buffer.read()
        logged({"applied_sql_sha256": hashlib.sha256(sql).hexdigest()})
        if state.get("migration_fails"):
            print("ERROR: simulated migration failure", file=sys.stderr)
            sys.exit(3)
        state["registered"] = state["registered"] + ",0018"
        state["fin_objects"] = "6"
        save()
        sys.exit(0)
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


def digest_of(path: Path) -> str:
    return hashlib.sha256(json.dumps(json.loads(path.read_text(encoding="utf-8")), sort_keys=True).encode()).hexdigest()


# --------------------------------------------------------------------- static


def test_installer_parses_is_executable_and_targets_the_0_23_0_contract() -> None:
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True, check=False).returncode == 0
    assert os.access(INSTALLER, os.X_OK)
    if shutil.which("git") and (ROOT / ".git").exists():  # the API image has no git (in-image test job)
        mode = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-s", "install_backend_0_23_0.sh"],
                              capture_output=True, text=True, check=False).stdout
        if mode:
            assert mode.startswith("100755"), mode
    text = installer()
    assert text.startswith("#!/usr/bin/env bash\nset -Eeuo pipefail")
    for constant in ('EXPECTED_API_VERSION="0.16.2-working"', f'EXPECTED_API_IMAGE="{API_IMAGE}"',
                     'BASELINE_CONTRACT_VERSION="0.22.0-working"', 'EXPECTED_CONTRACT_VERSION="0.23.0-working"',
                     f'CONTRACT_FILE="{CONTRACT}"', 'EXPECTED_SIMULATOR_VERSION="0.11.0"',
                     'EXPECTED_MULTIPART_VERSION="0.0.34"', 'BACKUP_ROOT="${AEGIS_BACKUP_ROOT:-/var/backups/aegis}"',
                     'PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"',
                     "--preflight) PREFLIGHT=1", "--dry-run) DRY_RUN=1",
                     '[[ "$RELEASE" =~ ^[0-9a-f]{40}$ ]]', '[[ "$BASELINE" =~ ^[0-9a-f]{40}$ ]]', '[[ "$(id -u)" == "0" ]]',
                     "flock -n 9", 'git show "${RELEASE}:install_backend_0_23_0.sh" | cmp -s - "$SELF_PATH"',
                     'git merge-base --is-ancestor "$RELEASE" origin/main', 'git merge-base --is-ancestor "$BASELINE" "$RELEASE"',
                     "git diff --quiet --ignore-cr-at-eol HEAD --", f'MIGRATION_FILE="{MIGRATION}"',
                     'MIGRATION_VERSION="0018"', 'EXPECTED_DEFINERS="17|aegis_function_owner"'):
        assert constant in text, constant
    assert 'BASELINE_MIGRATIONS="0001 0002 0003 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014 0015 0016 0017"' in text
    assert 'EXPECTED_MIGRATIONS="$BASELINE_MIGRATIONS 0018"' in text
    for route in FIN_ROUTES:
        assert f'"{route}"' in text, route


def test_versions_match_the_repository() -> None:
    settings = (ROOT / "backend/src/aegis_nexus/settings.py").read_text(encoding="utf-8")
    assert "SIMULATOR_VERSION = \"0.11.0\"" in (ROOT / "backend/src/aegis_nexus/simulation_engine.py").read_text(encoding="utf-8")
    assert "python-multipart==0.0.34" in (ROOT / "backend/requirements-resolved.txt").read_text(encoding="utf-8")
    contract = json.loads((ROOT / CONTRACT).read_text(encoding="utf-8"))
    assert contract["info"]["version"] == "0.23.0-working"
    assert all(route in contract["paths"] for route in FIN_ROUTES)
    assert json.loads((ROOT / OLD_CONTRACT).read_text(encoding="utf-8"))["info"]["version"] == "0.22.0-working"
    # app_version is not changed by this release: the label stays 0.16.2-working
    assert 'app_version: str = "0.16.2-working"' in settings
    assert 'api_contract_version: ClassVar[str] = "0.23.0-working"' in settings
    backend = (ROOT / "compose.backend.yaml").read_text(encoding="utf-8")
    assert f"image: {API_IMAGE}" in backend and "AEGIS_APP_VERSION: 0.16.2-working" in backend
    defined = sorted({p.name[:4] for p in (ROOT / "migrations").iterdir()})
    # the 0.23.0 installer ships 0001-0018; later forward-only migrations come with later releases
    assert " ".join(defined[:18]) == "0001 0002 0003 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014 0015 0016 0017 0018"
    assert all(version > "0018" for version in defined[18:])
    migration = hashlib.sha256((ROOT / MIGRATION).read_bytes()).hexdigest()
    assert f'MIGRATION_SHA256="{migration}"' in installer()


RELEASE_0_22_0_REF = "735e6242cb3a0fb36f25ea36c77a97eb560e7256"  # main with the backend 0.22.0 API, before FIN-1.0


def test_migration_0018_is_additive_for_the_previous_api() -> None:
    """The 0.22.0 API keeps working on the 0018 schema: the new columns are nullable (no default, no NOT NULL),
    the new tables are not referenced by the old API, nothing existing is altered or dropped."""
    sql = (ROOT / MIGRATION).read_text(encoding="utf-8")
    alter = section(sql, "ALTER TABLE risk_assessment", "INSERT INTO schema_migrations")
    assert "annual_frequency numeric(12,4)" in alter and "residual_annual_frequency numeric(12,4)" in alter
    assert not re.search(r"(?<!IS )NOT NULL", alter) and "DEFAULT" not in alter
    body = "\n".join(line for line in sql.splitlines() if not line.startswith("--"))
    assert not re.search(r"^\s*(UPDATE|DELETE FROM|TRUNCATE|DROP|ALTER COLUMN)\b", body, re.M)
    assert "RENAME" not in body and "SECURITY DEFINER" not in body
    assert re.findall(r"^ALTER TABLE (\w+)", body, re.M) == ["risk_assessment"]
    grant = section(sql, "GRANT SELECT", ";")
    assert grant == "GRANT SELECT, INSERT, UPDATE ON business_service_financials, control_set_financials TO aegis_app"
    # the 0.22.0 API (pinned commit of the 0.22.0 release line, not a moving ref) names its columns on risk_assessment
    # and never touches the new ones; skipped when the commit is not in the clone (shallow checkout)
    if shutil.which("git") and (ROOT / ".git").exists():
        shown = subprocess.run(["git", "-C", str(ROOT), "show", f"{RELEASE_0_22_0_REF}:backend/src/aegis_nexus/routers/risks.py"],
                               capture_output=True, text=True, check=False)
        if shown.returncode == 0 and "INSERT INTO risk_assessment" in shown.stdout:
            assert "annual_frequency" not in shown.stdout
            assert "INSERT INTO risk_assessment (" in shown.stdout and "risk_assessment.*" not in shown.stdout


def test_only_the_api_is_built_and_recreated_only_0018_is_applied() -> None:
    body = code()
    assert "compose build --pull api\n" in body
    assert "compose up -d --no-build --force-recreate --no-deps api" in body
    assert "--no-deps frontend" not in body and "--no-deps postgres" not in body and "--no-deps edge" not in body
    assert "build --pull api frontend" not in body and "up -d --no-build --force-recreate --no-deps api frontend" not in body
    for forbidden in ("-f compose.worker.yaml", "--profile worker", "ALTER ", "CREATE ROLE", "CREATE ", "DROP ", "GRANT ",
                      "REVOKE ", "INSERT INTO", "UPDATE ", "DELETE FROM", "pg_restore", "apply_migrations",
                      "AEGIS_ML_WORKER_ENABLED=true", "rm -rf"):
        assert forbidden not in body, forbidden
    # Every query the installer sends is a SELECT; the only write is the one migration file.
    queries = re.findall(r'psql_scalar "([^"]+)"', body)
    assert queries and all(re.match(r"(/\* q:[a-z_]+ \*/ )?SELECT ", q) for q in queries), queries
    assert body.count("docker exec -i aegis-postgres") == 1
    assert '< "$PROJECT_DIR/$MIGRATION_FILE"' in body and "-v ON_ERROR_STOP=1" in body
    assert "env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID" in body
    assert "--no-role-passwords" in body and "--roles-only" in body and "pg_dump --format=custom" in body


def test_layouts_choose_the_compose_set() -> None:
    text = installer()
    assert 'COMPOSE_FILES=(-f compose.yaml -f compose.backend.yaml)' in text
    edge = section(text, "    EDGE=1\n", "elif [[ \"$LAN_HARDENING\"")
    assert "COMPOSE_FILES+=(-f compose.cloud.yaml)" in edge and "COMPOSE_FILES+=(-f compose.lan-hardening.yaml)" not in edge
    assert "COMPOSE_FILES+=(-f compose.lan-hardening.yaml)" in text
    assert "AEGIS_PUBLIC_HOSTNAME" in edge and "AEGIS_EDGE_MODE" in edge and "AEGIS_EDGE_BIND_IPV4" in edge


def test_order_backups_before_build_migration_after_build_and_rollback_order() -> None:
    text = installer()
    position = 0
    for marker in ('section "PRECHECKS"', 'if [[ "$NOTHING_PENDING" == "1" ]]', 'if [[ "$PREFLIGHT" == "1" ]]',
                   'if [[ "$DRY_RUN" == "1" ]]', 'section "BACKUPS"', "pg_dump --format=custom", "pg_dumpall --roles-only",
                   "sha256sum aegis_nexus.dump", 'docker tag "$API_BASELINE_IMAGE_ID" "$API_ROLLBACK_REF"',
                   'section "CHECKOUT RELEASE"', 'section "BUILD API"', 'section "MIGRATION $MIGRATION_VERSION"',
                   "docker exec -i aegis-postgres", 'section "DEPLOY API"', 'section "RUNTIME CHECKS"',
                   'section "INSTALLATION COMPLETE"'):
        position = text.index(marker, position) + len(marker)
    rollback = section(text, "rollback_runtime() {", "\nfail() {")
    order = [rollback.index(m) for m in ('git checkout --quiet --force --detach "$BASELINE"',
                                           'docker tag "$API_ROLLBACK_REF" "$EXPECTED_API_IMAGE"',
                                           "compose up -d --no-build --force-recreate --no-deps api",
                                           'openapi_version', "STAYS applied")]
    assert order == sorted(order)
    for forbidden in ("psql ", "pg_restore", "ALTER ", "DROP ", "DELETE "):
        assert forbidden not in rollback, forbidden
    assert 'API_ROLLBACK_REF="aegis-nexus-api:rollback-pre-0-23-0-${STAMP}"' in text
    assert 'BACKUP_DIR="$BACKUP_ROOT/${STAMP}"' in text and "install -d -m 0700" in text


def test_runtime_checks_cover_the_required_facts() -> None:
    runtime = section(installer(), 'section "RUNTIME CHECKS"', 'section "INSTALLATION COMPLETE"')
    for needle in ("api_ready", "EXPECTED_API_VERSION", "EXPECTED_CONTRACT_VERSION", "CONTRACT_DIGEST", "simulator_version",
                   "multipart_version", "fin_routes_present", "fin_probe_status", "verify_financials", "REGISTRY_AFTER",
                   "POSTGRES_CONTAINER_ID", "FRONTEND_CONTAINER_ID", "EDGE_CONTAINER_ID", "edge_code /api/v1/health/ready"):
        assert needle in runtime, needle
    helpers = installer()
    for needle in ("from aegis_nexus.simulation_engine import SIMULATOR_VERSION", 'm.version("python-multipart")',
                   "NOT has_table_privilege('aegis_app', t, 'DELETE')", "NOT prosecdef", "--resolve", "-k "):
        assert needle in helpers, needle


def test_release_documentation() -> None:
    readme = README.read_text(encoding="utf-8")
    for required in ("install_backend_0_23_0.sh --preflight", "install_backend_0_23_0.sh --dry-run", "nohup setsid",
                     "/var/backups/aegis", "rollback-pre-0-23-0-", "0.22.0-working", "0.23.0-working", "0.11.0", "0.0.34",
                     "Manual rollback", "NOTHING PENDING", "0018_financial_parameters.sql", "0001", "0017",
                     "is NOT reverted", "additive", "business-services/financials", "compose.cloud.yaml",
                     "compose.lan-hardening.yaml", "<RELEASE_SHA>", "<CURRENT_SHA>", "192.168.1.192", "aegis.lan",
                     "SECURITY DEFINER", "aegis_function_owner", "DELETE"):
        assert required in readme, required


def test_published_installers_are_not_modified() -> None:
    names = ["install_v14_6b2.sh", "install_backend_0_22_0.sh", "install_frontend_0_10_0.sh", "README_RELEASE_V14_6B2.md",
             "README_RELEASE_BACKEND_0_22_0.md", "README_RELEASE_FRONTEND_0_10_0.md"]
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
    (repo / "BASELINE").write_text("API 0.16.2-working / contract 0.22.0-working / migrations 0001-0017\n", encoding="utf-8")
    if env_text and "AEGIS_LAN_HARDENING" in env_text:  # a stand that runs with the overlay has it in its checkout
        (repo / "compose.lan-hardening.yaml").write_bytes((ROOT / "compose.lan-hardening.yaml").read_bytes())
    # The baseline carries the 0.22.0 migrations 0001-0017 (the release adds 0018 and nothing else).
    shutil.copytree(ROOT / "migrations", repo / "migrations",
                    ignore=lambda folder, names: [n for n in names
                                                  if Path(folder) == ROOT / "migrations" and n[:4] > "0017"])
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "baseline")
    baseline = git(repo, "rev-parse", "HEAD")
    for name in RELEASE_FILES:
        if (repo / name).exists():
            continue
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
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
    old_contract = tmp_path / "openapi_old.json"
    old_contract.write_bytes((ROOT / OLD_CONTRACT).read_bytes())
    state = {
        "edge": edge, "registered": REGISTERED_OLD, "fin_objects": "0", "docker_root": str(tmp_path),
        "image_ids": {API_IMAGE: OLD_ID},
        "container_ids": {"aegis-api": "api-0", "aegis-postgres": "pg-0", "aegis-frontend": "fe-0", "aegis-edge": "edge-0"},
        "container_images": {"aegis-api": API_IMAGE, "aegis-postgres": "postgres:16", "aegis-frontend": "aegis-nexus-frontend:0.9.0-working",
                             "aegis-edge": "nginx"},
        "container_image_ids": {"aegis-api": OLD_ID},
        "health": {},
        "profiles": {
            OLD_ID: {"openapi_file": str(old_contract), "api_version": "0.16.2-working", "simulator": "0.11.0", "multipart": "0.0.34",
                     "fin_probe": "404"},
            NEW_ID: {"openapi_file": str(new_contract), "api_version": "0.16.2-working", "simulator": "0.11.0", "multipart": "0.0.34",
                     "fin_probe": "401"},
        },
    }
    paths = {"repo": repo, "script": tmp_path / "install_backend_0_23_0.sh", "state": tmp_path / "state.json",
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


def calls_full(server) -> list[dict]:
    return [json.loads(line) for line in server["log"].read_text(encoding="utf-8").splitlines() if line]


def calls(server) -> list[list[str]]:
    return [entry["argv"] for entry in calls_full(server)]


def state_of(server) -> dict:
    return json.loads(server["state"].read_text(encoding="utf-8"))


def migration_applications(server) -> list[dict]:
    return [e for e in calls_full(server) if "applied_sql_sha256" in e]


def assert_nothing_changed(server) -> None:
    for argv in calls(server):
        assert not (argv[0] == "tag"), argv
        assert not (argv[0] == "compose" and ("build" in argv or "up" in argv)), argv
    assert not migration_applications(server)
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
    assert "published contract: 0.22.0-working" in out
    assert "migration registry = 0001-0017: migration 0018 is pending" in out
    assert "migration account: aegis_db_owner (superuser)" in out and "SECURITY DEFINER functions: 17|aegis_function_owner" in out
    assert "objects of 0018 present: 0 of 6" in out
    assert "release migrations: 0001 0002" in out and "0017 0018 (only 0018 is applied" in out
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
    migration_sha = hashlib.sha256((ROOT / MIGRATION).read_bytes()).hexdigest()
    assert f"backup: mkdir -m 0700 {server['backups']}/" in out
    assert "pg_dump -Fc -> " in out and "pg_dumpall --roles-only --no-role-passwords" in out and "SHA256SUMS" in out
    assert f"docker tag {OLD_ID} aegis-nexus-api:rollback-pre-0-23-0-" in out
    assert f"git checkout --force --detach {server['release']}" in out
    assert "build --pull api -> aegis-nexus-api:0.16.2-working (only the API is built)" in out
    assert f"migration: psql as aegis_db_owner (superuser) -v ON_ERROR_STOP=1 < {MIGRATION} (sha256 {migration_sha}; one transaction, forward-only" in out
    assert "--no-deps api (postgres, frontend, edge not recreated)" in out
    assert f"canonical sha256 {digest_of(server['new_contract'])}" in out and "simulator 0.11.0" in out and "python-multipart 0.0.34" in out
    assert "/api/v1/models/{model_id}/business-services/financials" in out and "schema_migrations = 0001-0018" in out
    assert "aegis_app select, insert, update and no delete on business_service_financials" in out and "17|aegis_function_owner SECURITY DEFINER functions unchanged" in out
    assert "curl -k --resolve aegis.lan:443:192.168.1.192 https://aegis.lan/api/v1/health/ready = 200" in out
    assert "migration 0018 is NOT reverted" in out
    assert "DRY RUN COMPLETE (no changes made)" in out
    assert_nothing_changed(server)


@pytest.mark.parametrize("changes,message", [
    ({"profiles": {OLD_ID: {"openapi_file": "@wrong_contract"}}}, "the API publishes the contract 0.21.0-working"),
    ({"profiles": {OLD_ID: {"api_version": "0.16.1-working"}}}, "this upgrade starts from 0.16.2-working"),
    ({"registered": REGISTERED_NEW + ",0019"}, "unknown migration 0019 in schema_migrations"),
    ({"registered": "0001,0002,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,0011,0012,0013,0014,0015,0016"},
     "is neither the baseline"),
    ({"registered": REGISTERED_OLD + ",0017_extra-Bad"}, "unknown migration 0017_extra-Bad"),
    ({"registered": REGISTERED_NEW}, "registered but only 0 of its 6 objects exist"),
    ({"fin_objects": "6"}, "is not registered but 6 of its 6 objects exist"),
    ({"fin_objects": "3"}, "is not registered but 3 of its 6 objects exist"),
    ({"migration_account": "aegis_db_owner|false"}, "is not a superuser"),
    ({"app_role": "0"}, "role aegis_app is missing"),
    ({"definers": "10|aegis_function_owner"}, "SECURITY DEFINER functions are '10|aegis_function_owner', expected 17|aegis_function_owner"),
    ({"definers": "17|aegis_db_owner"}, "expected 17|aegis_function_owner"),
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
        wrong["info"]["version"] = "0.21.0-working"
        path = server["tmp"] / "openapi_wrong.json"
        path.write_text(json.dumps(wrong), encoding="utf-8")
        changes = {"profiles": {OLD_ID: {"openapi_file": str(path)}}}
    done = run(server, "--preflight", **changes)
    assert done.returncode != 0 and message in done.stderr, done.stderr
    assert_nothing_changed(server)


def test_refuses_a_digest_mismatch_on_an_already_0_23_0_label(server) -> None:
    wrong = json.loads(server["new_contract"].read_text(encoding="utf-8"))
    wrong["info"]["description"] = "tampered"
    path = server["tmp"] / "openapi_tampered.json"
    path.write_text(json.dumps(wrong), encoding="utf-8")
    done = run(server, "--preflight", profiles={OLD_ID: {"openapi_file": str(path)}}, registered=REGISTERED_NEW, fin_objects="6")
    assert done.returncode != 0 and "differs from frontend/contract/openapi-0.23.0-working.json" in done.stderr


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
    assert done.returncode != 0 and "differs from install_backend_0_23_0.sh in the release commit" in done.stderr
    assert_nothing_changed(server)


def test_refuses_a_release_with_migration_0019(tmp_path) -> None:
    server = make_server(tmp_path, extra_release={"migrations/0019_new_thing.sql": "SELECT 1;\n"})
    done = run(server, "--preflight")
    assert done.returncode != 0 and "expects exactly" in done.stderr and "needs its own installer" in done.stderr
    assert "0019" in done.stderr
    assert_nothing_changed(server)


def test_refuses_a_release_with_migration_0019_when_0018_is_registered(tmp_path) -> None:
    server = make_server(tmp_path, extra_release={"migrations/0019_new_thing.sql": "SELECT 1;\n"})
    done = run(server, "--preflight", registered=REGISTERED_NEW, fin_objects="6")
    assert done.returncode != 0 and "needs its own installer" in done.stderr
    assert_nothing_changed(server)


def test_refuses_a_release_with_a_changed_migration_0018(tmp_path) -> None:
    server = make_server(tmp_path, extra_release={MIGRATION: (ROOT / MIGRATION).read_text(encoding="utf-8") + "\n-- edited\n"})
    done = run(server, "--preflight")
    assert done.returncode != 0 and "does not have the approved sha256" in done.stderr
    assert_nothing_changed(server)


def test_refuses_a_release_that_changes_an_applied_migration(tmp_path) -> None:
    server = make_server(tmp_path, extra_release={
        "migrations/0017_experimental_external_training.sql": "-- changed after it was applied\n"})
    done = run(server, "--preflight")
    assert done.returncode != 0 and "migrations differ between the baseline and the release" in done.stderr
    assert_nothing_changed(server)


def test_refuses_a_release_with_other_versions(tmp_path) -> None:
    server = make_server(tmp_path, extra_release={
        "backend/requirements-resolved.txt": "python-multipart==0.0.33\n"})
    done = run(server, "--preflight")
    assert done.returncode != 0 and "python-multipart==0.0.34" in done.stderr
    assert_nothing_changed(server)


# --------------------------------------------------------------- full install


def test_full_install_upgrades_the_api_and_applies_only_0018(server) -> None:
    done = run(server)
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "INSTALLATION COMPLETE" in out
    assert "contract 0.23.0-working, simulator 0.11.0, python-multipart 0.0.34" in out
    assert f"canonical sha256 {digest_of(server['new_contract'])}" in out
    assert "https://aegis.lan/api/v1/health/ready = 200 through the edge" in out
    assert "migration 0018 registered" in out and "applied in this run: yes" in out and "NOT reverted by any rollback" in out
    assert "PASS: the running 0.22.0-working API is healthy and ready on the 0001-0018 schema" in out
    assert "PASS: routes /api/v1/models/{model_id}/business-services/financials" in out and "401 without a session" in out
    assert "aegis_app has select, insert, update and no delete" in out
    assert "the 2 functions of 0018 are not SECURITY DEFINER (owner aegis_db_owner); 17|aegis_function_owner SECURITY DEFINER functions unchanged" in out
    assert "schema_migrations = 0001-0018" in out
    st = state_of(server)
    assert st["registered"] == REGISTERED_NEW
    assert st["container_image_ids"]["aegis-api"] == NEW_ID and st["image_ids"][API_IMAGE] == NEW_ID
    rollback_tags = [k for k in st["image_ids"] if k.startswith("aegis-nexus-api:rollback-pre-0-23-0-")]
    assert len(rollback_tags) == 1 and st["image_ids"][rollback_tags[0]] == OLD_ID
    # Other containers are untouched.
    assert [st["container_ids"][n] for n in ("aegis-postgres", "aegis-frontend", "aegis-edge")] == ["pg-0", "fe-0", "edge-0"]
    assert git(server["repo"], "rev-parse", "HEAD") == server["release"]
    # Exactly the approved file was applied, once.
    (applied,) = migration_applications(server)
    assert applied["applied_sql_sha256"] == hashlib.sha256((ROOT / MIGRATION).read_bytes()).hexdigest()
    assert applied["argv"][:3] == ["exec", "-i", "aegis-postgres"] and "ON_ERROR_STOP=1" in applied["argv"][-1]
    seen = calls(server)
    builds = [a for a in seen if a[0] == "compose" and "build" in a]
    ups = [a for a in seen if a[0] == "compose" and "up" in a]
    assert len(builds) == 1 and builds[0][-2:] == ["--pull", "api"] and "-f" in builds[0] and "compose.cloud.yaml" in builds[0]
    assert len(ups) == 1
    assert ups[0][-3:] == ["--force-recreate", "--no-deps", "api"] and "--no-build" in ups[0]
    for argv in seen:
        assert not (argv[0] == "compose" and any(s in argv for s in ("frontend", "postgres", "edge", "worker"))), argv
    # Order: backup dump, rollback tag, build, migration, deploy.
    tag_at = next(i for i, a in enumerate(seen) if a[0] == "tag")
    build_at = next(i for i, a in enumerate(seen) if a[0] == "compose" and "build" in a)
    dump_at = next(i for i, a in enumerate(seen) if a[:2] == ["exec", "aegis-postgres"] and "pg_dump --format" in " ".join(a))
    migrate_at = next(i for i, a in enumerate(seen) if a[:3] == ["exec", "-i", "aegis-postgres"])
    up_at = next(i for i, a in enumerate(seen) if a[0] == "compose" and "up" in a)
    assert dump_at < tag_at < build_at < migrate_at < up_at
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
    assert f"registry={REGISTERED_OLD}" in (backup / "MANIFEST.txt").read_text(encoding="utf-8")
    assert subprocess.run(["sha256sum", "--check", "--quiet", "SHA256SUMS"], cwd=backup, check=False).returncode == 0


def test_lan_install_with_hardening_uses_that_compose_set(tmp_path) -> None:
    lan = make_server(tmp_path, edge=False, env_text="POSTGRES_DB=a\nPOSTGRES_USER=b\nAEGIS_LAN_HARDENING=1\n")
    done = run(lan)
    assert done.returncode == 0, done.stdout + done.stderr
    ups = [a for a in calls(lan) if a[0] == "compose" and "up" in a]
    assert "compose.lan-hardening.yaml" in ups[0] and "compose.cloud.yaml" not in ups[0]
    assert not any(a[0] == "curl" for a in calls(lan))


def assert_rolled_back(server, done, *, deployed: bool, migrated: bool) -> None:
    """API image tag, checkout and (if replaced) the API container are back; migration 0018 is never reverted."""
    assert done.returncode != 0
    st = state_of(server)
    assert st["image_ids"][API_IMAGE] == OLD_ID, "the API tag must point at the previous image again"
    assert git(server["repo"], "rev-parse", "HEAD") == server["baseline"]
    assert st["container_image_ids"]["aegis-api"] == OLD_ID
    assert [st["container_ids"][n] for n in ("aegis-postgres", "aegis-frontend", "aegis-edge")] == ["pg-0", "fe-0", "edge-0"]
    ups = [a for a in calls(server) if a[0] == "compose" and "up" in a]
    if deployed:
        assert len(ups) == 2 and "Rollback verified: the API publishes the contract 0.22.0-working again." in done.stderr
        assert st["container_ids"]["aegis-api"] == "api-2"
    else:
        assert not ups and "Running containers were not replaced." in done.stderr
    if migrated:
        assert st["registered"] == REGISTERED_NEW and st["fin_objects"] == "6"
        assert "Migration 0018 STAYS applied" in done.stderr and "It is not reverted" in done.stderr
    else:
        assert st["registered"] == REGISTERED_OLD and st["fin_objects"] == "0"
    # The installer never reverts or restores anything in the database.
    assert not [a for a in calls(server) if "pg_restore" in " ".join(a)]
    assert "Backups: " in done.stderr


def test_failed_build_rolls_back_without_touching_the_database(server) -> None:
    done = run(server, build_fails=True)
    assert_rolled_back(server, done, deployed=False, migrated=False)
    assert "No migration was applied by this run; the database was not changed." in done.stderr
    assert not migration_applications(server)


def test_failed_migration_leaves_the_database_as_before(server) -> None:
    done = run(server, migration_fails=True)
    assert_rolled_back(server, done, deployed=False, migrated=False)
    assert "Migration 0018 is not registered: its transaction did not commit" in done.stderr
    assert len(migration_applications(server)) == 1


def test_failed_deploy_rolls_back_the_api_but_not_the_migration(server) -> None:
    done = run(server, up_fails=True)
    assert_rolled_back(server, done, deployed=True, migrated=True)
    assert len(migration_applications(server)) == 1


def test_rerun_after_a_failed_deploy_skips_the_registered_migration(server) -> None:
    failed = run(server, up_fails=True)
    assert failed.returncode != 0
    assert state_of(server)["registered"] == REGISTERED_NEW
    again = run(server, up_fails=False, ups=0)
    assert again.returncode == 0, again.stdout + again.stderr
    assert "migration registry = 0001-0018: migration 0018 is already registered (skipped)" in again.stdout
    assert "migration 0018 already registered: skipped" in again.stdout and "applied in this run: no (already registered)" in again.stdout
    assert len(migration_applications(server)) == 1  # only the first run applied it
    assert state_of(server)["container_image_ids"]["aegis-api"] == NEW_ID


def test_the_previous_api_not_ready_on_the_new_schema_stops_before_the_deploy(server) -> None:
    done = run(server, profiles={OLD_ID: {"ready": "fail"}})
    assert "ERROR" in done.stderr
    assert_rolled_back(server, done, deployed=False, migrated=True)


def test_wrong_grants_after_the_migration_stop_before_the_deploy(server) -> None:
    done = run(server, fin_grants="business_service_financials:ok,control_set_financials:bad")
    assert "grants on the financial tables differ from the approved set" in done.stderr
    assert_rolled_back(server, done, deployed=False, migrated=True)


@pytest.mark.parametrize("patch,message", [
    ({"profiles": {NEW_ID: {"ready": "fail"}}}, "health/ready does not answer 200"),
    ({"profiles": {NEW_ID: {"api_version": "0.17.0-working"}}}, "API version is not 0.16.2-working"),
    ({"profiles": {NEW_ID: {"simulator": "0.10.0"}}}, "simulator version in the image is not 0.11.0"),
    ({"profiles": {NEW_ID: {"multipart": "0.0.20"}}}, "python-multipart in the image is not 0.0.34"),
    ({"profiles": {NEW_ID: {"fin_probe": "404"}}}, "answered 404, expected 401 or 403"),
    ({"profiles": {NEW_ID: {"fin_probe": "500"}}}, "answered 500, expected 401 or 403"),
    ({"health_after_up": "unhealthy"}, "the API did not become healthy"),
    ({"edge_code": "502"}, "through the edge is not 200"),
    ({"built_image_id": OLD_ID}, "the build did not produce a new image"),
])
def test_failure_after_the_build_rolls_back(server, patch, message) -> None:
    done = run(server, **patch)
    assert message in done.stderr, done.stderr
    never_deployed = "the build did not produce" in message
    assert_rolled_back(server, done, deployed=not never_deployed, migrated=not never_deployed)


def test_a_wrong_contract_digest_after_the_deploy_rolls_back(server) -> None:
    other = json.loads(server["new_contract"].read_text(encoding="utf-8"))
    other["info"]["description"] = "different"
    path = server["tmp"] / "openapi_other.json"
    path.write_text(json.dumps(other), encoding="utf-8")
    done = run(server, profiles={NEW_ID: {"openapi_file": str(path)}})
    assert "differs from frontend/contract/openapi-0.23.0-working.json of the release" in done.stderr
    assert_rolled_back(server, done, deployed=True, migrated=True)


def test_missing_financial_routes_after_the_deploy_roll_back(tmp_path) -> None:
    # The release contract itself lacks the routes, so the digest matches and only the routes check can fail.
    stripped = json.loads((ROOT / CONTRACT).read_text(encoding="utf-8"))
    for route in FIN_ROUTES:
        del stripped["paths"][route]
    server = make_server(tmp_path, extra_release={CONTRACT: json.dumps(stripped)})
    path = tmp_path / "openapi_stripped.json"
    path.write_text(json.dumps(stripped), encoding="utf-8")
    done = run(server, profiles={NEW_ID: {"openapi_file": str(path)}})
    assert "the published OpenAPI lacks the financial routes" in done.stderr
    assert_rolled_back(server, done, deployed=True, migrated=True)


def test_a_changed_migration_registry_after_the_deploy_rolls_back(server) -> None:
    stub = (server["stubs"] / "docker").read_text(encoding="utf-8")
    stub = stub.replace('done(state["registered"])',
                        'done(state["registered"] + ",0019" if state.get("ups") else state["registered"])')
    (server["stubs"] / "docker").write_text(stub, encoding="utf-8")
    done = run(server)
    assert "schema_migrations is not 0001-0018" in done.stderr
    assert_rolled_back(server, done, deployed=True, migrated=True)


# ------------------------------------------------------------------- re-run


def upgraded(server, *args: str, **extra) -> subprocess.CompletedProcess:
    """The stand after a completed upgrade: release checked out, 0018 registered, the new API running."""
    git(server["repo"], "checkout", "-q", "--detach", server["release"])
    profile = {"openapi_file": str(server["new_contract"]), "fin_probe": "401"}
    extra_profile = extra.pop("profile", {})
    return run(server, *args, profiles={OLD_ID: {**profile, **extra_profile}}, registered=REGISTERED_NEW, fin_objects="6", **extra)


def test_rerun_on_an_upgraded_stand_has_nothing_pending(server) -> None:
    done = upgraded(server)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "NOTHING PENDING" in done.stdout and "no changes made" in done.stdout
    assert "PASS: financial routes published and answered by the router (401 without a session)" in done.stdout
    assert "aegis_app has select, insert, update and no delete" in done.stdout
    assert not [a for a in calls(server) if a[0] == "tag" or (a[0] == "compose" and ("build" in a or "up" in a))]
    assert not migration_applications(server)
    assert not server["backups"].exists()
    assert state_of(server)["image_ids"] == {API_IMAGE: OLD_ID}


def test_rerun_refuses_an_inconsistent_upgraded_api(server) -> None:
    stale = upgraded(server, profile={"simulator": "0.10.0"})
    assert stale.returncode != 0 and "runs simulator 0.10.0, expected 0.11.0" in stale.stderr


def test_rerun_refuses_an_upgraded_api_without_the_migration(server) -> None:
    git(server["repo"], "checkout", "-q", "--detach", server["release"])
    done = run(server, profiles={OLD_ID: {"openapi_file": str(server["new_contract"])}})
    assert done.returncode != 0 and "but migration 0018 is not registered" in done.stderr
    assert not migration_applications(server)


@pytest.mark.parametrize("patch,message", [
    ({"fin_grants": "business_service_financials:ok,control_set_financials:bad"}, "grants on the financial tables"),
    ({"fin_functions": "1|aegis_db_owner"}, "not plain (not SECURITY DEFINER) functions"),
    ({"fin_functions": "2|aegis_function_owner"}, "not plain (not SECURITY DEFINER) functions of aegis_db_owner"),
    ({"profile": {"fin_probe": "404"}}, "answered 404, expected 401 or 403"),
])
def test_rerun_checks_the_financial_state_read_only(server, patch, message) -> None:
    done = upgraded(server, **patch)
    assert done.returncode != 0 and message in done.stderr, done.stderr
    assert not migration_applications(server)


def test_no_grep_q_at_the_end_of_a_pipeline() -> None:
    """Under `set -o pipefail`, `producer | grep -q` fails at random: grep exits on the first match and the
    producer gets SIGPIPE (exit 141) — it failed the release-pin check in CI. The installer reads the whole
    input instead (`grep ... >/dev/null`)."""
    text = INSTALLER.read_text(encoding="utf-8")
    assert "set -Eeuo pipefail" in text
    assert not re.search(r"\|\s*grep\s+-q", text)
