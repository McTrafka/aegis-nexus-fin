"""deploy/cloud/backup.sh and deploy/cloud/restore-verify.sh against test doubles.

The doubles (backend/tests/fixtures/cloud_backup/bin: docker, df, id) model the running cloud
stack; git, sha256sum, mktemp, mv and python are real. Everything lives under tmp_path. The real
PostgreSQL 17 cycle (backup -> new temporary server -> scripts/v14_6b2_restore_verify.sh), the real
ENOSPC and the real failed restore run in the CI job "Cloud demo · backup and restore"
(deploy/cloud/ci/backup-check.sh), not here.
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
BACKUP = ROOT / "deploy" / "cloud" / "backup.sh"
VERIFY = ROOT / "deploy" / "cloud" / "restore-verify.sh"
STAND = ROOT / "deploy" / "cloud" / "restore-stand.sh"
FAKEBIN = ROOT / "backend" / "tests" / "fixtures" / "cloud_backup" / "bin"
SECRET_APP = "a1" * 32
SECRET_ADMIN = "b2" * 32
SECRET_KEY = "c3" * 32
NAME_RE = re.compile(r"^aegis_cloud_\d{8}T\d{6}Z_[0-9a-f]{12}$")

pytestmark = pytest.mark.skipif(any(shutil.which(tool) is None for tool in ("bash", "git", "sha256sum", "python3")),
                                reason="needs bash, git, coreutils and python3 (not in the API image)")


@pytest.fixture()
def stack(tmp_path: Path) -> dict:
    project = tmp_path / "opt"
    state = tmp_path / "state"
    (project / "secrets").mkdir(parents=True)
    (state / "cloud-install").mkdir(parents=True)
    git = ["git", "-C", str(project), "-c", "user.email=ci@example.org", "-c", "user.name=ci"]
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "release"], check=True)
    commit = subprocess.run(["git", "-C", str(project), "rev-parse", "HEAD"], check=True,
                            capture_output=True, text=True).stdout.strip()
    (project / ".env").write_text("POSTGRES_DB=aegis_nexus\nPOSTGRES_USER=aegis_db_owner\n"
                                  f"AEGIS_TEST_ONLY_PASSWORD={SECRET_ADMIN}\n")
    (project / "secrets" / "app_db_password").write_text(SECRET_APP + "\n")
    (project / "secrets" / "postgres_admin_password").write_text(SECRET_ADMIN + "\n")
    (project / "secrets" / "ml_fingerprint_key").write_text(SECRET_KEY + "\n")
    (project / "import").mkdir(mode=0o700)
    (state / "ml-quarantine").mkdir(mode=0o700, parents=True)
    (state / "cloud-install" / "state").write_text(f"commit={commit}\ncompleted={commit}\n")
    fake = tmp_path / "fake"
    fake.mkdir()
    env = {
        "PATH": f"{FAKEBIN}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "LANG": "C.UTF-8",
        "FAKE_DIR": str(fake),
        "AEGIS_PROJECT_DIR": str(project),
        "AEGIS_STATE_DIR": str(state),
        "AEGIS_BACKUP_ROOT": str(tmp_path / "backups"),
        "AEGIS_RESTORE_WORK_ROOT": str(tmp_path),
        "AEGIS_BACKUP_MARGIN_MIB": "1",
    }
    return {"env": env, "root": tmp_path / "backups", "fake": fake, "commit": commit, "tmp": tmp_path,
            "quarantine": state / "ml-quarantine", "import": project / "import", "project": project}


def run(script: Path, stack: dict, *args: str, **extra: str) -> subprocess.CompletedProcess:
    env = dict(stack["env"], **extra)
    return subprocess.run(["bash", str(script), *args], env=env, capture_output=True, text=True, timeout=120)


def backups(root: Path) -> list[str]:
    return sorted(p.name for p in root.glob("aegis_cloud_*")) if root.exists() else []


def leftovers(root: Path) -> list[str]:
    return sorted(p.name for p in root.glob(".incomplete-*")) if root.exists() else []


def calls(stack: dict) -> str:
    path = stack["fake"] / "calls.log"
    return path.read_text() if path.exists() else ""


def assert_no_secret(stack: dict, *texts: str) -> None:
    corpus = "\n".join(texts) + calls(stack)
    for path in stack["root"].rglob("*") if stack["root"].exists() else []:
        if path.is_file():
            corpus += path.read_bytes().decode("utf-8", "replace")
    assert SECRET_APP not in corpus
    assert SECRET_ADMIN not in corpus
    assert SECRET_KEY not in corpus


def make_backup(stack: dict) -> Path:
    result = run(BACKUP, stack)
    assert result.returncode == 0, result.stderr
    (name,) = backups(stack["root"])
    return stack["root"] / name


# ------------------------------------------------------------------ backup.sh


def test_backup_success_format_modes_and_manifest(stack: dict) -> None:
    result = run(BACKUP, stack)
    assert result.returncode == 0, result.stderr
    (name,) = backups(stack["root"])
    assert NAME_RE.match(name) and name.endswith(stack["commit"][:12])
    backup = stack["root"] / name
    assert sorted(p.name for p in backup.iterdir()) == ["SHA256SUMS", "aegis_nexus.dump", "files.tar", "manifest.json", "roles.sql"]
    assert stat.S_IMODE(stack["root"].stat().st_mode) == 0o700
    assert stat.S_IMODE(backup.stat().st_mode) == 0o700
    for path in backup.iterdir():
        assert stat.S_IMODE(path.stat().st_mode) == 0o600, path.name
    assert leftovers(stack["root"]) == []
    subprocess.run(["sha256sum", "--check", "--strict", "--quiet", "SHA256SUMS"], cwd=backup, check=True)

    manifest = json.loads((backup / "manifest.json").read_text())
    assert manifest["format"] == "aegis-cloud-backup/1"
    assert manifest["release_commit"] == stack["commit"]
    assert manifest["database"]["migrations"].split(",")[-1] == "0018"
    assert manifest["database"]["owner_acl_fingerprint"] == "0123456789abcdef0123456789abcdef|240"
    assert manifest["versions"] == {"api": "0.16.2-working", "postgres_server": "17.6"}
    assert manifest["openapi_sha256"] == "ab" * 32
    assert set(manifest["containers"]) == {"aegis-postgres", "aegis-api", "aegis-frontend", "aegis-edge"}
    assert manifest["dump"] == {"format": "pg_dump custom", "owners": True, "acl": True, "acl_entries": 3,
                                "role_passwords": False}
    assert manifest["database"]["acl"] == "=c/aegis_db_owner,aegis_db_owner=CTc/aegis_db_owner"
    assert manifest["containers"]["aegis-postgres"]["repo_digests"] == ["postgres@sha256:" + "ef" * 32]
    for file in ("aegis_nexus.dump", "roles.sql"):
        assert manifest["files"][file]["sha256"] == hashlib.sha256((backup / file).read_bytes()).hexdigest()
    assert "OK " in result.stdout and "restore-verify.sh" in result.stdout
    assert_no_secret(stack, result.stdout, result.stderr)


def test_backup_keeps_owners_acl_and_only_reads_the_live_database(stack: dict) -> None:
    result = run(BACKUP, stack)
    assert result.returncode == 0, result.stderr
    log = calls(stack)
    dump = [line for line in log.splitlines() if "exec pg_dump " in line]
    dumpall = [line for line in log.splitlines() if "exec pg_dumpall " in line]
    assert len(dump) == 1 and "--format=custom" in dump[0]
    assert len(dumpall) == 1 and "--roles-only" in dumpall[0] and "--no-role-passwords" in dumpall[0]
    assert "--no-owner" not in log and "--no-acl" not in log
    assert " run " not in log and " rm " not in log and " restart " not in log and " stop " not in log
    statements = (stack["fake"] / "sql.log").read_text().splitlines()
    assert statements, "no SQL recorded"
    for sql in statements:
        assert re.match(r"^\s*(SELECT|SHOW)\b", sql), sql
        code = re.sub(r"'[^']*'", "''", sql)
        assert not re.search(r"\b(INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|GRANT|REVOKE|TRUNCATE|COPY|SET)\b", code, re.I), sql


@pytest.mark.parametrize(
    ("fail", "message"),
    [
        ("pg_dump", "pg_dump failed"),
        ("pg_dump_partial", "pg_dump failed"),
        ("pg_dumpall", "pg_dumpall --roles-only failed"),
        ("listing", "pg_restore cannot read the dump"),
        ("roles_password", "roles.sql contains password material"),
        ("unhealthy", "aegis-postgres is not healthy"),
    ],
)
def test_backup_failure_leaves_no_backup(stack: dict, fail: str, message: str) -> None:
    result = run(BACKUP, stack, FAKE_FAIL=fail)
    assert result.returncode != 0
    assert message in result.stderr
    assert backups(stack["root"]) == []
    assert leftovers(stack["root"]) == []
    assert_no_secret(stack, result.stdout, result.stderr)


def test_backup_refuses_when_space_is_short(stack: dict) -> None:
    result = run(BACKUP, stack, FAKE_DF_AVAIL_KIB="100")
    assert result.returncode != 0
    assert "not enough space" in result.stderr
    assert not stack["root"].exists() or list(stack["root"].iterdir()) == []
    assert "pg_dump" not in calls(stack)


def test_backup_refuses_an_incomplete_installation(stack: dict) -> None:
    (Path(stack["env"]["AEGIS_STATE_DIR"]) / "cloud-install" / "state").write_text("commit=x\n")
    result = run(BACKUP, stack)
    assert result.returncode != 0 and "is not complete" in result.stderr
    assert calls(stack) == ""


def test_backup_never_puts_secrets_on_a_command_line() -> None:
    text = BACKUP.read_text()
    assert "--no-owner" not in text.replace("no --no-owner/--no-acl", "")
    # the only secret read is the ML key, by python (never argv), to record its HMAC check value
    assert re.findall(r"secrets/[a-z_]+", "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))) \
        == ["secrets/ml_fingerprint_key", "secrets/ml_fingerprint_key"]
    assert 'key-check "$PROJECT_DIR/secrets/ml_fingerprint_key"' in text
    assert "PGPASSWORD" not in text and "POSTGRES_PASSWORD" not in text


# ------------------------------------------------------------------ restore-verify.sh: refused before any server starts


def reseal(backup: Path) -> None:
    manifest = json.loads((backup / "manifest.json").read_text())
    for name in ("aegis_nexus.dump", "roles.sql", "files.tar"):
        data = (backup / name).read_bytes()
        manifest["files"][name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    (backup / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    lines = [f"{hashlib.sha256((backup / n).read_bytes()).hexdigest()}  {n}"
             for n in ("aegis_nexus.dump", "roles.sql", "files.tar", "manifest.json")]
    (backup / "SHA256SUMS").write_text("\n".join(lines) + "\n")


def tamper_dump(backup: Path) -> None:
    data = bytearray((backup / "aegis_nexus.dump").read_bytes())
    data[100] ^= 0xFF
    (backup / "aegis_nexus.dump").write_bytes(bytes(data))


def tamper_manifest(backup: Path) -> None:
    manifest = json.loads((backup / "manifest.json").read_text())
    manifest["database"]["owner_acl_fingerprint"] = "f" * 32 + "|1"
    (backup / "manifest.json").write_text(json.dumps(manifest))


def wrong_registry_resealed(backup: Path) -> None:
    manifest = json.loads((backup / "manifest.json").read_text())
    manifest["database"]["migrations"] = "0001,0002"
    (backup / "manifest.json").write_text(json.dumps(manifest))
    reseal(backup)


def extra_file(backup: Path) -> None:
    (backup / "notes.txt").write_text("x")


def sums_missing_entry(backup: Path) -> None:
    lines = (backup / "SHA256SUMS").read_text().splitlines()
    (backup / "SHA256SUMS").write_text("\n".join(lines[1:]) + "\n")


def dump_replaced_resealed_sums_only(backup: Path) -> None:
    # SHA256SUMS recomputed, manifest.json not: the dump no longer matches the manifest.
    (backup / "aegis_nexus.dump").write_bytes(b"PGDMP" + b"\1" * 4096)
    lines = [f"{hashlib.sha256((backup / n).read_bytes()).hexdigest()}  {n}"
             for n in ("aegis_nexus.dump", "roles.sql", "files.tar", "manifest.json")]
    (backup / "SHA256SUMS").write_text("\n".join(lines) + "\n")


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (tamper_dump, "sha256 mismatch"),
        (tamper_manifest, "sha256 mismatch"),
        (extra_file, "must contain exactly"),
        (sums_missing_entry, "SHA256SUMS must list exactly"),
        (dump_replaced_resealed_sums_only, "manifest.json does not match"),
        (wrong_registry_resealed, "expected 0001-0018"),
    ],
)
def test_restore_verify_refuses_damaged_backups_before_starting_a_server(stack: dict, damage, message: str) -> None:
    backup = make_backup(stack)
    damage(backup)
    before = calls(stack)
    result = run(VERIFY, stack, str(backup))
    assert result.returncode != 0
    assert message in result.stderr
    new_calls = calls(stack)[len(before):]
    assert "docker run" not in new_calls
    assert "aegis-postgres" not in new_calls, "restore-verify must never address the production container"
    (evidence,) = (stack["root"] / "evidence").glob(f"{backup.name}.restore-verify-*.json")
    data = json.loads(evidence.read_text())
    assert data["result"] == "FAIL" and data["failed_step"] == "integrity"
    assert stat.S_IMODE(evidence.stat().st_mode) == 0o600
    assert not list(stack["tmp"].glob("aegis-restore-verify.*"))
    assert_no_secret(stack, result.stdout, result.stderr)


def test_restore_verify_refuses_when_the_backup_image_is_missing(stack: dict) -> None:
    backup = make_backup(stack)
    result = run(VERIFY, stack, str(backup), FAKE_FAIL="no_image")
    assert result.returncode != 0
    assert "is not on this host" in result.stderr
    # the refusal names exactly the registry digest recorded at backup time; nothing is pulled
    assert "get exactly this image with: docker pull postgres@sha256:" + "ef" * 32 in result.stderr
    assert "pull" not in calls(stack)
    assert "docker run" not in calls(stack)


def test_restore_verify_start_failure_cleans_up_and_records_fail(stack: dict) -> None:
    backup = make_backup(stack)
    result = run(VERIFY, stack, str(backup))
    assert result.returncode != 0
    assert "could not start the temporary PostgreSQL" in result.stderr
    run_calls = [line for line in calls(stack).splitlines() if line.startswith("docker run ")]
    assert len(run_calls) == 1
    argv = run_calls[0]
    assert "--network none" in argv and "--label aegis.restore-verify=aegis-restore-verify-" in argv
    assert "--name aegis-restore-verify-" in argv and "aegis-postgres" not in argv
    assert "-p " not in argv and "--publish" not in argv
    assert "sha256:" + "ab" * 32 in argv, "the restore must use the image ID recorded in the manifest"
    (evidence,) = (stack["root"] / "evidence").glob(f"{backup.name}.restore-verify-*.json")
    data = json.loads(evidence.read_text())
    assert data["result"] == "FAIL" and data["failed_step"] == "temporary server"
    assert data["checks_passed"][:3] == ["SHA256SUMS: aegis_nexus.dump, roles.sql, files.tar, manifest.json",
                                         "manifest.json: format, file checksums, migrations 0001-0018",
                                         "files.tar = storage inventory (0 stored object(s), sha256 recomputed)"]
    assert not list(stack["tmp"].glob("aegis-restore-verify.*")), "the temporary data directory must be removed"
    assert_no_secret(stack, result.stdout, result.stderr)


def test_restore_verify_rejects_paths_that_are_not_backups(stack: dict, tmp_path: Path) -> None:
    other = tmp_path / "not-a-backup"
    other.mkdir()
    result = run(VERIFY, stack, str(other))
    assert result.returncode != 0 and "not a backup directory name" in result.stderr
    assert calls(stack) == ""


def test_evidence_has_no_secret_data_or_dump_fields(stack: dict) -> None:
    backup = make_backup(stack)
    run(VERIFY, stack, str(backup))
    (evidence,) = (stack["root"] / "evidence").glob("*.json")
    data = json.loads(evidence.read_text())
    assert set(data) == {"format", "backup", "result", "failed_step", "release_commit", "versions",
                         "containers_at_backup", "openapi_sha256", "migrations", "owner_acl_fingerprint",
                         "backup_files_sha256", "restore_server", "checks_passed", "v14_6b2_restore_verify"}
    assert "PGDMP" not in evidence.read_text()


# ------------------------------------------------------------------ CI wiring


def test_ci_runs_the_backup_cycle_outside_backend_pytest() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    jobs = re.split(r"\n  (?=[a-z0-9-]+:\n)", workflow)
    backup_jobs = [job for job in jobs if "deploy/cloud/ci/backup-check.sh" in job]
    assert len(backup_jobs) == 1
    job = backup_jobs[0]
    assert "name: Cloud demo · backup and restore" in job
    assert "AEGIS_CI_KEEP_STACK=1" in job and "install-check.sh" in job
    assert "restore-stand-check.sh prepare" in job
    assert 'AEGIS_CI_AFTER_INSTALL="deploy/cloud/ci/restore-stand-check.sh restore"' in job
    assert "timeout-minutes:" in job
    backend = [j for j in jobs if "name: Backend · pytest" in j]
    assert backend and "backup-check.sh" not in backend[0]


# ------------------------------------------------------------------ restore-stand.sh: refusals before any change


def stand_changes(stack: dict) -> list[str]:
    """Every docker call that would change the stand (stop, start, rename, restore, password)."""
    changing = re.compile(r"docker (stop|start|rm|run)\b|pg_restore --create|ALTER|DROP")
    sql = (stack["fake"] / "sql.log").read_text() if (stack["fake"] / "sql.log").exists() else ""
    return [line for line in (calls(stack) + sql).splitlines() if changing.search(line)]


@pytest.mark.parametrize(
    ("args", "extra", "message"),
    [
        ((), {}, "--new-stand is required"),
        (("--new-stand",), {}, "--ml-fingerprint-key FILE is required"),
        (("--new-stand", "--ml-fingerprint-key", "/nonexistent"), {}, "--ml-fingerprint-key must name a regular file"),
        (("--new-stand", "--ml-fingerprint-key", "WRONG"), {}, "is not the ml_fingerprint_key of the source stand"),
        (("--new-stand", "--ml-fingerprint-key", "KEY"), {"FAKE_FAIL": "stand_image"}, "the backup was made with sha256:"),
        (("--new-stand", "--ml-fingerprint-key", "KEY"), {"NONEMPTY": "1"}, "is not empty: not a new stand"),
    ],
)
def test_restore_stand_refuses_before_any_change(stack: dict, args: tuple, extra: dict, message: str) -> None:
    backup = make_backup(stack)
    key, wrong = stack["tmp"] / "source.key", stack["tmp"] / "wrong.key"
    key.write_text(SECRET_KEY + "\n")
    wrong.write_text("d4" * 32 + "\n")
    args = tuple(str(key) if a == "KEY" else str(wrong) if a == "WRONG" else a for a in args)
    if extra.pop("NONEMPTY", None):
        (stack["quarantine"] / "leftover").write_text("x")
    (stack["fake"] / "sql.log").write_text("")
    before = calls(stack)
    result = run(STAND, stack, str(backup), *args, **extra)
    assert result.returncode != 0
    assert message in result.stderr
    stack["fake"].joinpath("calls.log").write_text(calls(stack)[len(before):])
    assert stand_changes(stack) == []
    assert_no_secret(stack, result.stdout, result.stderr)


def test_restore_stand_refuses_another_release(stack: dict) -> None:
    backup = make_backup(stack)
    project = Path(stack["env"]["AEGIS_PROJECT_DIR"])
    subprocess.run(["git", "-C", str(project), "-c", "user.email=ci@example.org", "-c", "user.name=ci",
                    "commit", "-q", "--allow-empty", "-m", "next"], check=True)
    key = stack["tmp"] / "source.key"
    key.write_text(SECRET_KEY + "\n")
    result = run(STAND, stack, str(backup), "--new-stand", "--ml-fingerprint-key", str(key))
    assert result.returncode != 0 and "install exactly that commit first" in result.stderr


def test_restore_stand_runs_the_trial_restore_first_and_stops_on_its_failure(stack: dict) -> None:
    backup = make_backup(stack)
    key = stack["tmp"] / "source.key"
    key.write_text(SECRET_KEY + "\n")
    (stack["fake"] / "sql.log").write_text("")
    before = calls(stack)
    result = run(STAND, stack, str(backup), "--new-stand", "--ml-fingerprint-key", str(key))
    assert result.returncode != 0
    assert "ERROR [trial restore]" in result.stderr
    new = calls(stack)[len(before):]
    assert "docker run" in new                      # the temporary server of restore-verify.sh
    assert "docker stop" not in new and "pg_restore --create" not in new.replace("aegis-restore-verify", "")
    (evidence,) = (stack["root"] / "evidence").glob(f"{backup.name}.restore-stand-*.json")
    data = json.loads(evidence.read_text())
    assert data["result"] == "FAIL" and data["failed_step"] == "trial restore" and data["rolled_back"] == "no"
    assert data["empty_database_kept_as"] is None


def test_restore_stand_never_applies_roles_sql() -> None:
    text = STAND.read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "/roles.sql" not in code                  # the file is never read, let alone applied
    assert "roles.sql is never applied over existing roles" in code
    assert "DROP DATABASE IF EXISTS" in code and code.count("DROP DATABASE") == 1   # rollback of its own restore only


# ------------------------------------------------------------------ stored files (quarantine and import)

BACKUP_FILES = ROOT / "deploy" / "cloud" / "backup_files.py"
ASSET = "5e1f2c4a-0000-4000-8000-0000000a55e1"
PACKAGE = "5e1f2c4a-0000-4000-8000-0000000a1b01"


def package_digest(directory: Path) -> str:
    digest = hashlib.sha256()
    for item in sorted(directory.iterdir(), key=lambda p: p.name):
        digest.update(item.name.encode() + b"\0" + item.read_bytes())
    return digest.hexdigest()


def fill_storage(stack: dict) -> Path:
    """A non-empty quarantine and import area, and the rows (as $FAKE_REFS) that refer to them."""
    asset = stack["quarantine"] / ASSET
    asset.write_bytes(b"id,value\n1,10\n2,20\n")
    asset.chmod(0o600)
    package = stack["import"] / PACKAGE
    package.mkdir(mode=0o750)
    (package / "services.json").write_bytes(b'{"ci": true}\n')
    (package / "extra.csv").write_bytes(b"a,b\n")
    refs = stack["tmp"] / "refs.tsv"
    size = sum(p.stat().st_size for p in package.iterdir())
    refs.write_text(f"asset\t{ASSET}\t{hashlib.sha256(asset.read_bytes()).hexdigest()}\t{asset.stat().st_size}\n"
                    f"import\t{PACKAGE}\t{package_digest(package)}\t{size}\n")
    stack["env"]["FAKE_REFS"] = str(refs)
    return refs


def test_backup_includes_the_files_rows_refer_to(stack: dict) -> None:
    fill_storage(stack)
    (stack["quarantine"] / ".upload-unreferenced").write_bytes(b"partial")   # not referenced: not backed up
    result = run(BACKUP, stack)
    assert result.returncode == 0, result.stderr
    assert "stored files: 1 quarantined dataset file(s), 1 import package(s)" in result.stdout
    (name,) = backups(stack["root"])
    backup = stack["root"] / name
    import tarfile
    with tarfile.open(backup / "files.tar") as tar:
        names = sorted(m.name for m in tar.getmembers())
        modes = {m.name: m.mode & 0o777 for m in tar.getmembers()}
    assert names == [f"import/{PACKAGE}", f"import/{PACKAGE}/extra.csv", f"import/{PACKAGE}/services.json", f"ml-quarantine/{ASSET}"]
    assert modes[f"ml-quarantine/{ASSET}"] == 0o600 and modes[f"import/{PACKAGE}"] == 0o750
    manifest = json.loads((backup / "manifest.json").read_text())
    assert [e["key"] for e in manifest["storage"]["ml_quarantine"]] == [ASSET]
    assert manifest["storage"]["import"][0]["files"] == 2
    assert manifest["files"]["files.tar"]["sha256"] == hashlib.sha256((backup / "files.tar").read_bytes()).hexdigest()
    import hmac
    assert manifest["ml_fingerprint_key_check"] == hmac.new(SECRET_KEY.encode(), b"aegis-nexus ml_fingerprint_key check v1",
                                                             "sha256").hexdigest()
    assert_no_secret(stack, result.stdout, result.stderr)
    # the archive is checked against the inventory before anything else in restore-verify.sh
    verify = run(VERIFY, stack, str(backup))
    assert "PASS: files.tar = storage inventory (2 stored object(s), sha256 recomputed)" in verify.stdout


@pytest.mark.parametrize("damage", ["missing asset", "changed asset", "changed package", "extra package entry"])
def test_backup_refuses_rows_that_refer_to_missing_or_changed_files(stack: dict, damage: str) -> None:
    fill_storage(stack)
    if damage == "missing asset":
        (stack["quarantine"] / ASSET).unlink()
    elif damage == "changed asset":
        (stack["quarantine"] / ASSET).write_bytes(b"id,value\n1,10\n2,99\n")
    elif damage == "changed package":
        (stack["import"] / PACKAGE / "extra.csv").write_bytes(b"a,c\n")
    else:
        (stack["import"] / PACKAGE / "nested").mkdir()
    result = run(BACKUP, stack)
    assert result.returncode != 0
    assert "database rows refer to missing or changed files (no backup made)" in result.stderr
    assert backups(stack["root"]) == [] and leftovers(stack["root"]) == []


def test_restore_verify_refuses_a_files_tar_that_differs_from_its_inventory(stack: dict) -> None:
    fill_storage(stack)
    backup = make_backup(stack)
    import io, tarfile
    out = io.BytesIO()
    with tarfile.open(backup / "files.tar") as source, tarfile.open(fileobj=out, mode="w") as tar:
        for member in source.getmembers():
            data = source.extractfile(member).read() if member.isreg() else None
            if member.name == f"ml-quarantine/{ASSET}":
                data = data.replace(b"20", b"99")
            tar.addfile(member, io.BytesIO(data) if data is not None else None)
    (backup / "files.tar").write_bytes(out.getvalue())
    reseal(backup)                      # SHA256SUMS and the file digest agree; the inventory does not
    result = run(VERIFY, stack, str(backup))
    assert result.returncode != 0
    assert f"files.tar: ml_dataset_asset {ASSET} differs from the inventory" in result.stderr
    assert "docker run" not in calls(stack)


def test_unpack_restores_verifies_and_check_resolves_every_row(stack: dict, tmp_path: Path) -> None:
    refs = fill_storage(stack)
    backup = make_backup(stack)
    q, i = tmp_path / "new-q", tmp_path / "new-i"
    q.mkdir(mode=0o700); i.mkdir(mode=0o700)
    moved = tmp_path / "moved"
    py = ["python3", "-I", str(BACKUP_FILES)]
    subprocess.run(py + ["unpack", str(backup / "files.tar"), str(backup / "manifest.json"), str(q), str(i), str(moved)],
                   check=True, capture_output=True)
    assert moved.read_text().splitlines() == [f"ml-quarantine\t{ASSET}", f"import\t{PACKAGE}"]
    assert (q / ASSET).read_bytes() == (stack["quarantine"] / ASSET).read_bytes()
    assert stat.S_IMODE((q / ASSET).stat().st_mode) == 0o600 and stat.S_IMODE((i / PACKAGE).stat().st_mode) == 0o750
    assert sorted(p.name for p in q.iterdir()) == [ASSET] and sorted(p.name for p in i.iterdir()) == [PACKAGE]  # no staging left
    done = subprocess.run(py + ["check", str(refs), str(q), str(i)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    # a row whose file is missing on the restored stand fails the check
    (q / ASSET).unlink()
    missing = subprocess.run(py + ["check", str(refs), str(q), str(i)], capture_output=True, text=True)
    assert missing.returncode == 1 and f"ml_dataset_asset {ASSET}: missing" in missing.stderr
    # an object that already exists is never overwritten
    again = subprocess.run(py + ["unpack", str(backup / "files.tar"), str(backup / "manifest.json"), str(q), str(i), str(moved)],
                           capture_output=True, text=True)
    assert again.returncode == 1 and "already exists on the stand" in again.stderr


def test_covers_refuses_rows_without_files_in_the_backup(stack: dict, tmp_path: Path) -> None:
    refs = fill_storage(stack)
    backup = make_backup(stack)
    extra = tmp_path / "refs-plus.tsv"
    extra.write_text(refs.read_text() + f"asset\tffffffff-0000-4000-8000-000000000000\t{'0' * 64}\t1\n")
    py = ["python3", "-I", str(BACKUP_FILES)]
    ok = subprocess.run(py + ["covers", str(refs), str(backup / "manifest.json")], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    bad = subprocess.run(py + ["covers", str(extra), str(backup / "manifest.json")], capture_output=True, text=True)
    assert bad.returncode == 1 and "1 database rows refer to files that are not in the backup" in bad.stderr


@pytest.mark.parametrize("name", ["../evil", "ml-quarantine/../../x", "/abs", "import/a/b/c"])
def test_unsafe_archive_members_are_refused(stack: dict, tmp_path: Path, name: str) -> None:
    import io, tarfile
    backup = make_backup(stack)
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        info = tarfile.TarInfo(name)
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    (backup / "files.tar").write_bytes(out.getvalue())
    done = subprocess.run(["python3", "-I", str(BACKUP_FILES), "verify", str(backup / "files.tar"), str(backup / "manifest.json")],
                          capture_output=True, text=True)
    assert done.returncode == 1 and "files.tar" in done.stderr
