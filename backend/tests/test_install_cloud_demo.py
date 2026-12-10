"""install_cloud_demo.sh against test doubles (backend/tests/fixtures/cloud_install/bin).

Every host interaction goes through a double: docker (containers, images and a model of the
PostgreSQL schema state; `compose config` itself is the real docker CLI), curl, openssl
s_client, ss, getent, df, firewall-cmd, systemctl, sshd and certbot. Git is real, against a
throw-away repository built from this working tree. The real deploy hook runs. Nothing touches
the host: every path is a temporary directory, no ACME service is contacted, no firewall or
systemd state changes.
"""

from __future__ import annotations

import fcntl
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
INSTALLER = ROOT / "install_cloud_demo.sh"
FAKEBIN = ROOT / "backend" / "tests" / "fixtures" / "cloud_install" / "bin"
HOST = "demo.aegis.test"
IP = "203.0.113.10"
IN_CI = os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("CI", "").lower() in {"true", "1"}
EXPECTED_REGISTRY = ("0001,0002,0002-ml-foundation,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,"
                     "0011,0012,0013,0014,0015,0016,0017,0018")
MIGRATION_ORDER = [
    "0001_foundation.up.sql", "0002_simulation.up.sql", "0002_ml_foundation.sql", "0003_risk_response.sql",
    "0004_migration_registry_repair.sql", "0005_external_ml_dataset_foundation.sql",
    "0006_external_dataset_validation_jobs.sql", "0007_dataset_privacy_quality_provenance.sql",
    "0008_external_dataset_approval.sql", "0009_external_training_mapping.sql",
    "0010_external_mapping_continuous_target.sql", "0011_external_dataset_reprofiling.sql",
    "0012_external_training_prep_worker.sql", "0013_security_definer_hardening.sql",
    "0014_security_definer_owner_hardening.sql", "0015_dataset_use_infrastructure_import.sql",
    "0016_import_dataset_commit_guard.sql", "0017_experimental_external_training.sql",
    "0018_financial_parameters.sql",
]


def _require(tool: str) -> str:
    path = shutil.which(tool)
    if path is None:
        if IN_CI:
            pytest.fail(f"{tool} is required for the installer tests in CI")
        pytest.skip(f"{tool} is not installed")
    return path


@pytest.fixture(scope="module")
def real_docker() -> str:
    docker = _require("docker")
    if subprocess.run([docker, "compose", "version"], capture_output=True).returncode != 0:
        if IN_CI:
            pytest.fail("docker compose is required for the installer tests in CI")
        pytest.skip("docker compose is not available")
    _require("openssl")
    _require("flock")
    return docker


@pytest.fixture(scope="module")
def release_repo(tmp_path_factory, real_docker) -> tuple[str, str]:
    """A bare repository whose main holds this working tree as one commit."""
    base = tmp_path_factory.mktemp("release")
    src = base / "src"
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "-co", "--exclude-standard"],
                           capture_output=True, check=True).stdout.split(b"\0")
    for name in filter(None, (f.decode() for f in files)):
        source = ROOT / name
        if source.is_file() and not source.is_symlink():
            target = src / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    git = ["git", "-c", "user.name=ci", "-c", "user.email=ci@example.invalid", "-c", "commit.gpgsign=false",
           "-c", "core.hooksPath=/dev/null", "-C", str(src)]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "release"], check=True)
    sha = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    bare = base / "origin.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(src), str(bare)], check=True)
    return f"file://{bare}", sha


class Host:
    """One simulated server: temporary paths, doubles on PATH, helpers to run the installer."""

    def __init__(self, tmp: Path, repo: tuple[str, str], real_docker: str) -> None:
        self.tmp = tmp
        self.project = tmp / "opt" / "aegis-nexus"
        self.state = tmp / "var" / "lib" / "aegis-nexus"
        self.logs = tmp / "var" / "log" / "aegis-nexus"
        self.systemd = tmp / "etc" / "systemd" / "system"
        self.sshd = tmp / "etc" / "ssh" / "sshd_config.d"
        self.letsencrypt = tmp / "etc" / "letsencrypt"
        self.home = tmp / "home" / "operator"
        self.fake = tmp / "fake-state"
        self.firewalld = tmp / "etc" / "firewalld"
        (tmp / "var" / "lib" / "docker").mkdir(parents=True)
        (tmp / "run" / "lock").mkdir(parents=True)
        (tmp / "etc").mkdir(parents=True, exist_ok=True)
        (tmp / "etc" / "os-release").write_text('NAME="Rocky Linux"\nID="rocky"\nVERSION_ID="9.5"\n')
        self.fake.mkdir()
        (self.firewalld / "zones").mkdir(parents=True)
        (self.firewalld / "firewalld.conf").write_text("# firewalld.conf\nDefaultZone=public\n")
        self.set_zone("public", services=["cockpit", "dhcpv6-client", "ssh"], ports=["9090/tcp"])
        self.set_zone("docker", target="ACCEPT", interfaces=["docker0"])  # Docker's own zone, never managed
        self.url, self.sha = repo
        self.installer = INSTALLER   # the --upgrade tests install an older release with the installer of that release
        self.repo = None
        owner = f"{os.getuid()}:{os.getgid()}"
        self.env = {
            "PATH": f"{FAKEBIN}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(self.home), "LANG": "C.UTF-8",
            "AEGIS_INSTALL_TEST_MODE": "1", "AEGIS_TEST_OWNER": owner,
            "AEGIS_EDGE_UID": str(os.getuid()), "AEGIS_EDGE_GID": str(os.getgid()),
            "AEGIS_RELEASE_COMMIT": self.sha, "AEGIS_PUBLIC_HOSTNAME": HOST, "AEGIS_EXPECTED_PUBLIC_IP": IP,
            "AEGIS_REPO_URL": self.url,
            "AEGIS_PROJECT_DIR": str(self.project), "AEGIS_STATE_DIR": str(self.state),
            "AEGIS_LOG_DIR": str(self.logs), "AEGIS_LOCK_FILE": str(tmp / "run" / "lock" / "aegis.lock"),
            "AEGIS_SYSTEMD_DIR": str(self.systemd), "AEGIS_SSHD_DROPIN_DIR": str(self.sshd),
            "AEGIS_OS_RELEASE": str(tmp / "etc" / "os-release"), "AEGIS_LETSENCRYPT_DIR": str(self.letsencrypt),
            "AEGIS_DOCKER_DATA_DIR": str(tmp / "var" / "lib" / "docker"),
            "AEGIS_FIREWALLD_DIR": str(self.firewalld),
            "FAKE_STATE": str(self.fake), "FAKE_PROJECT_DIR": str(self.project), "FAKE_HOME": str(self.home),
            "FAKE_SERVED_CERT": str(self.state / "edge-tls" / "current" / "fullchain.pem"),
            "REAL_DOCKER": real_docker,
        }

    def set_zone(self, name: str, **settings) -> None:
        path = self.firewalld / "zones" / f"{name}.xml"
        data = json.loads(path.read_text()) if path.exists() else {}
        data.update(settings)
        path.write_text(json.dumps(data, sort_keys=True, indent=1) + "\n")

    def zone(self, name: str) -> dict:
        return json.loads((self.firewalld / "zones" / f"{name}.xml").read_text())

    def tree(self, root: Path) -> dict[str, tuple]:
        """Bytes and modes of every file under root (for byte-for-byte comparisons)."""
        return {str(p.relative_to(root)): (stat.S_IMODE(p.lstat().st_mode), p.read_bytes() if p.is_file() else b"")
                for p in sorted(root.rglob("*"))}

    def edit_state(self, **changes) -> None:
        state = self.fake_state()
        for key, value in changes.items():
            state[key] = value
        (self.fake / "state.json").write_text(json.dumps(state))

    def install_state(self) -> dict[str, str]:
        text = (self.state / "cloud-install" / "state").read_text()
        return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)

    def run(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return self.run_script(self.installer, *args, **env)

    def run_script(self, script: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        merged = {**self.env, **env}
        done = subprocess.run(["bash", str(script), *args], capture_output=True, text=True, env=merged,
                              cwd=self.tmp, timeout=300)
        done.output = done.stdout + done.stderr  # type: ignore[attr-defined]
        return done

    def fake_state(self) -> dict:
        path = self.fake / "state.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def calls(self, prefix: str = "") -> list[str]:
        path = self.fake / "calls.log"
        lines = path.read_text().splitlines() if path.exists() else []
        return [line for line in lines if line.startswith(prefix)]

    def secret(self, name: str) -> bytes:
        return (self.project / "secrets" / name).read_bytes()

    def secrets(self) -> dict[str, bytes]:
        return {name: self.secret(name) for name in ("postgres_admin_password", "app_db_password", "ml_fingerprint_key")}

    def snapshot(self) -> dict[str, tuple]:
        """Every file and directory under the simulated host except the doubles' own state."""
        result = {}
        for path in sorted(self.tmp.rglob("*")):
            if self.fake in path.parents or path == self.fake:
                continue
            st = path.lstat()
            digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() and not path.is_symlink() else ""
            result[str(path.relative_to(self.tmp))] = (stat.S_IMODE(st.st_mode), st.st_size, st.st_mtime_ns, digest)
        return result

    def logs_text(self) -> str:
        return "\n".join(p.read_text(errors="replace") for p in self.logs.rglob("*") if p.is_file())

    def mutating_docker_calls(self) -> list[str]:
        read_only = ("docker info", "docker compose version", "docker container inspect", "docker image inspect",
                     "docker inspect", "docker network inspect")
        return [c for c in self.calls("docker") if not c.startswith(read_only) and " config " not in f" {c} "]

    def install(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        done = self.run(*args, **env)
        assert done.returncode == 0, done.output[-4000:]
        return done


@pytest.fixture()
def host(tmp_path: Path, release_repo, real_docker) -> Host:
    return Host(tmp_path, release_repo, real_docker)


def _assert_no_secret_in(text: str, h: Host) -> None:
    for name, value in h.secrets().items():
        assert value.strip().decode() not in text, name
    assert "PRIVATE KEY" not in text


# ------------------------------------------------------------------------- parameters


@pytest.mark.parametrize(("variable", "value", "message"), [
    ("AEGIS_RELEASE_COMMIT", "3377018a", "full 40-character"),
    ("AEGIS_RELEASE_COMMIT", "3377018AD38F82D707A207EBF3E49000F76BFBC2", "full 40-character"),
    ("AEGIS_RELEASE_COMMIT", "$(touch /tmp/pwned)" + "0" * 22, "full 40-character"),
    ("AEGIS_PUBLIC_HOSTNAME", "demo.example.org;id", "fully qualified"),
    ("AEGIS_PUBLIC_HOSTNAME", "$(id).example.org", "fully qualified"),
    ("AEGIS_PUBLIC_HOSTNAME", "Demo.Example.org", "fully qualified"),
    ("AEGIS_PUBLIC_HOSTNAME", "localhost", "fully qualified"),
    ("AEGIS_PUBLIC_HOSTNAME", "demo.example.org\nAEGIS_EDGE_MODE=https", "fully qualified"),
    ("AEGIS_EXPECTED_PUBLIC_IP", "203.0.113.300", "IPv4"),
    ("AEGIS_EXPECTED_PUBLIC_IP", "203.0.113.10 ", "IPv4"),
    ("AEGIS_REPO_URL", "https://github.com/x/y.git;id", "https:// URL"),
    ("AEGIS_REPO_URL", "https://github.com/../../etc", "https:// URL"),
    ("AEGIS_REPO_URL", "ssh://git@github.com/x/y.git", "https:// URL"),
    ("AEGIS_PROJECT_DIR", "/tmp/../etc", "plain absolute path"),
    ("AEGIS_STATE_DIR", "relative/path", "plain absolute path"),
    ("AEGIS_LOG_DIR", "/var/log/$(id)", "plain absolute path"),
])
def test_unsafe_parameters_are_refused_before_anything_happens(host: Host, variable: str, value: str, message: str) -> None:
    before = host.snapshot()
    done = host.run("--preflight", **{variable: value})
    assert done.returncode != 0 and message in done.output
    assert host.snapshot() == before and host.calls() == []


@pytest.mark.parametrize("email", ["ops@example.org;id", "ops@example.org -d evil.org", "$(id)@example.org", "ops"])
def test_unsafe_acme_email_is_refused(host: Host, email: str) -> None:
    done = host.run("--dry-run", "--issue-certificate", AEGIS_ACME_EMAIL=email)
    assert done.returncode != 0 and "AEGIS_ACME_EMAIL" in done.output
    assert host.calls() == []


def test_production_paths_are_required_outside_test_mode(host: Host) -> None:
    done = host.run("--preflight", AEGIS_INSTALL_TEST_MODE="0")
    assert done.returncode != 0 and "fixed by the compose files" in done.output


def test_ci_never_requests_a_production_certificate(host: Host) -> None:
    done = host.run("--dry-run", "--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org",
                    AEGIS_CERTBOT="/usr/bin/true", GITHUB_ACTIONS="true")
    assert done.returncode != 0 and "refusing to request a production certificate from CI" in done.output


# ------------------------------------------------------------------------- read-only modes


def test_preflight_passes_and_changes_nothing(host: Host) -> None:
    before = host.snapshot()
    done = host.run("--preflight")
    assert done.returncode == 0, done.output
    assert "PREFLIGHT: all checks passed (nothing was changed)" in done.output
    assert "installation state: fresh" in done.output
    assert host.snapshot() == before
    assert host.mutating_docker_calls() == []
    assert not [c for c in host.calls("firewall-cmd") if "--add" in c or "--remove" in c or "--reload" in c]
    assert host.calls("systemctl") == [] and host.calls("certbot") == []


@pytest.mark.parametrize(("env", "failed"), [
    ({"FAKE_SELINUX": "Permissive"}, "SELinux Enforcing"),
    ({"FAKE_FAIL": "docker-no-selinux"}, "Docker runs with SELinux support"),
    ({"FAKE_COMPOSE_VERSION": "2.23.3"}, "Docker Compose >= 2.24.0"),
    ({"FAKE_DNS": "198.51.100.7"}, "DNS: demo.aegis.test resolves only to 203.0.113.10"),
    ({"FAKE_DNS": "203.0.113.10 198.51.100.7"}, "DNS: demo.aegis.test resolves only to 203.0.113.10"),
    ({"FAKE_PORT80_BUSY": "1"}, "ports 80/443 free"),
    ({"FAKE_FREE_KB": "1048576"}, "free space"),
    ({"FAKE_NTP": "no"}, "clock synchronised"),
    ({"FAKE_ARCH": "aarch64"}, "architecture x86_64"),
    ({"FAKE_NOT_ROOT": "1"}, "running as root"),
    ({"FAKE_FAIL": "unreachable:acme-v02.api.letsencrypt.org"}, "acme-v02.api.letsencrypt.org"),
    ({"FAKE_FAIL": "firewalld-down"}, "firewalld running"),
])
def test_preflight_reports_each_problem_and_still_changes_nothing(host: Host, env: dict, failed: str) -> None:
    before = host.snapshot()
    done = host.run("--preflight", **env)
    assert done.returncode == 1
    assert re.search(r"FAIL: .*" + re.escape(failed), done.output), done.output
    assert host.snapshot() == before and host.mutating_docker_calls() == []


def test_preflight_rejects_a_non_rocky_host(host: Host) -> None:
    (host.tmp / "etc" / "os-release").write_text('ID="ubuntu"\nVERSION_ID="24.04"\n')
    done = host.run("--preflight")
    assert done.returncode == 1 and "FAIL: Rocky Linux 9" in done.output


@pytest.mark.parametrize(("os_id", "version"), [("rocky", "9.5"), ("almalinux", "9.4"), ("almalinux", "9")])
def test_preflight_accepts_rocky_9_and_almalinux_9(host: Host, os_id: str, version: str) -> None:
    (host.tmp / "etc" / "os-release").write_text(f'NAME="x"\nID="{os_id}"\nVERSION_ID="{version}"\n')
    before = host.snapshot()
    done = host.run("--preflight")
    assert done.returncode == 0, done.output
    assert "ok: Rocky Linux 9 or AlmaLinux 9" in done.output
    assert host.snapshot() == before


@pytest.mark.parametrize(("os_id", "version"), [
    ("almalinux", "8.10"), ("rocky", "8.9"), ("almalinux", "90.1"), ("centos", "9"), ("rhel", "9.4"),
    ("fedora", "40"), ("ubuntu", "24.04"),
])
def test_preflight_rejects_other_hosts_with_the_same_checks(host: Host, os_id: str, version: str) -> None:
    (host.tmp / "etc" / "os-release").write_text(f'ID="{os_id}"\nVERSION_ID="{version}"\n')
    done = host.run("--preflight")
    assert done.returncode == 1 and "FAIL: Rocky Linux 9 or AlmaLinux 9" in done.output
    # AlmaLinux gets no weaker checks than Rocky: SELinux is still required
    (host.tmp / "etc" / "os-release").write_text('ID="almalinux"\nVERSION_ID="9.4"\n')
    done = host.run("--preflight", FAKE_SELINUX="Permissive")
    assert done.returncode == 1 and "FAIL: SELinux Enforcing" in done.output


def test_os_release_is_parsed_not_executed(host: Host) -> None:
    marker = host.tmp / "executed"
    (host.tmp / "etc" / "os-release").write_text(f'ID="rocky"\nVERSION_ID="9.5"\n$(touch {marker})\n`touch {marker}`\n')
    host.run("--preflight")
    assert not marker.exists()


def test_dry_run_prints_the_exact_plan_and_changes_nothing(host: Host) -> None:
    before = host.snapshot()
    done = host.run("--dry-run", "--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org")
    assert done.returncode == 0, done.output
    out = done.output
    assert f"release: {host.sha}" in out
    for image in ("postgres:17-alpine", "aegis-nexus-api:0.16.2-working", "aegis-nexus-frontend:0.12.1-working",
                  "nginxinc/nginx-unprivileged:1.27.5-alpine@sha256:65e3e85d"):
        assert image in out
    order = [m for m in re.findall(r"plan: migration (\S+)", out)]
    assert [Path(m).name for m in order] == MIGRATION_ORDER
    assert f"expect schema_migrations = {EXPECTED_REGISTRY}" in out
    assert "--staging" in out and "<AEGIS_ACME_EMAIL>" in out and "ops@example.org" not in out
    assert "compose.worker.yaml" in out and "never" in out
    assert "DRY-RUN: plan complete (nothing was changed)" in out
    assert host.snapshot() == before
    assert host.mutating_docker_calls() == [] and host.calls("certbot") == [] and host.calls("systemctl") == []
    assert not (host.project / "secrets").exists() and not host.project.exists()


# ------------------------------------------------------------------------- full install


def test_fresh_install_without_certificate_stops_in_bootstrap(host: Host) -> None:
    done = host.install()
    out = done.output
    assert "install kind: fresh" in out
    assert "INSTALL COMPLETE (edge in bootstrap mode; certificate pending" in out
    st = host.fake_state()
    assert st["applied"] == MIGRATION_ORDER
    assert ",".join(st["registry"]) == EXPECTED_REGISTRY
    assert list(st["roles"]) == ["aegis_app"]
    assert st["roles"]["aegis_app"]["password"] == host.secret("app_db_password").decode().strip()
    assert "login-check ok" in st["events"]
    assert {n: c["running"] for n, c in st["containers"].items()} == {
        "aegis-postgres": True, "aegis-api": True, "aegis-frontend": True, "aegis-edge": True}
    assert "aegis-ml-worker" not in st["containers"] and "aegis-ollama" not in st["containers"]
    # secrets: generated once, hex, strict modes
    for name, mode in (("postgres_admin_password", 0o600), ("app_db_password", 0o400), ("ml_fingerprint_key", 0o400)):
        path = host.project / "secrets" / name
        assert re.fullmatch(rb"[0-9a-f]{64}\n", path.read_bytes()), name
        assert stat.S_IMODE(path.stat().st_mode) == mode, name
    assert stat.S_IMODE((host.project / "secrets").stat().st_mode) == 0o700
    env = (host.project / ".env").read_text()
    assert stat.S_IMODE((host.project / ".env").stat().st_mode) == 0o600
    for line in ("AEGIS_EDGE_MODE=bootstrap", "AEGIS_EDGE_HSTS_MAX_AGE=0", "AEGIS_ML_WORKER_ENABLED=false",
                 "AEGIS_LLM_DRAFT_ENABLED=false", f"AEGIS_PUBLIC_HOSTNAME={HOST}"):
        assert line in env.splitlines()
    # checkout: detached at the release
    head = subprocess.run(["git", "-C", str(host.project), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert head == host.sha
    # only the cloud stack, never the worker or LLM overlays
    compose_calls = host.calls("docker compose")
    assert compose_calls and all("compose.cloud.yaml" in c for c in compose_calls if " -f " in c)
    assert not any("compose.worker.yaml" in c or "compose.llm.yaml" in c for c in host.calls())
    # no certificate request without --issue-certificate
    assert host.calls("certbot") == []
    # systemd and firewall
    assert (host.systemd / "aegis-certbot-renew.timer").read_bytes() == (ROOT / "deploy/cloud/systemd/aegis-certbot-renew.timer").read_bytes()
    assert st["units"]["enabled"] == ["aegis-certbot-renew.timer"]
    public = host.zone("public")
    assert sorted(public["services"]) == ["http", "https", "ssh"] and public["ports"] == []
    assert host.zone("docker") == {"interfaces": ["docker0"], "target": "ACCEPT"}  # Docker's zone untouched
    # images: built from the release and recorded with their IDs
    recorded = host.install_state()
    assert recorded["image_commit"] == host.sha
    assert recorded["image_api"] == st["images"]["aegis-nexus-api:0.16.2-working"] == st["containers"]["aegis-api"]["image"]
    assert recorded["image_frontend"] == st["images"]["aegis-nexus-frontend:0.12.1-working"] == st["containers"]["aegis-frontend"]["image"]
    # evidence and logs: 0600 files in a 0700 directory, without secrets
    log_dirs = list(host.logs.glob("cloud-install-*"))
    assert len(log_dirs) == 1 and stat.S_IMODE(log_dirs[0].stat().st_mode) == 0o700
    for f in log_dirs[0].iterdir():
        assert stat.S_IMODE(f.stat().st_mode) == 0o600, f
    assert (log_dirs[0] / "summary.txt").exists()
    _assert_no_secret_in(host.logs_text() + out, host)
    assert "VERIFY: all checks passed" in out
    assert "bootstrap_admin" in out


def test_certificate_then_https_with_hsts_off(host: Host) -> None:
    host.install()
    done = host.install("--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org")
    certbot = host.calls("certbot")
    assert len(certbot) == 1
    for part in ("certonly --webroot", f"-d {HOST}", "--cert-name aegis-cloud-demo", "--non-interactive",
                 "--agree-tos", "-m ops@example.org", "--staging", "deploy/cloud/certbot/deploy-hook.sh"):
        assert part in certbot[0]
    env = (host.project / ".env").read_text().splitlines()
    assert "AEGIS_EDGE_MODE=https" in env and "AEGIS_EDGE_HSTS_MAX_AGE=0" in env
    current = host.state / "edge-tls" / "current"
    assert current.is_symlink() and (current / "privkey.pem").exists()
    for check in ("edge https / = 200", "edge /api/docs = 404", "edge /api/openapi.json = 404", "http -> https redirect",
                  "HSTS as configured (max-age 0; 0 = no header)", "TLS 1.1 refused",
                  "served certificate = edge-tls/current/fullchain.pem"):
        assert f"ok: {check}" in done.output, check
    assert "INSTALL COMPLETE" in done.output and "certificate pending" not in done.output
    _assert_no_secret_in(host.logs_text() + done.output, host)


def test_staging_certificate_is_replaced_by_a_production_one(host: Host) -> None:
    host.install()
    host.install("--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org")
    staging = (host.state / "edge-tls" / "current").resolve()
    # staging again: a valid certificate is kept
    again = host.install("--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org")
    assert "not requested again" in again.output and len(host.calls("certbot")) == 1
    # production: the staging certificate is replaced, with --force-renewal and without --staging
    done = host.install("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org")
    assert "comes from the Let's Encrypt STAGING service" in done.output
    last = host.calls("certbot")[-1]
    assert "--force-renewal" in last and "--staging" not in last
    current = (host.state / "edge-tls" / "current").resolve()
    assert current != staging and (host.state / "edge-tls" / "previous").resolve() == staging
    issuer = subprocess.run(["openssl", "x509", "-noout", "-issuer", "-in", str(current / "fullchain.pem")],
                            capture_output=True, text=True).stdout
    assert "STAGING" not in issuer
    # and a further production run keeps it
    assert "not requested again" in host.install("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org").output


def _production_after_staging(host: Host, **env: str) -> subprocess.CompletedProcess[str]:
    host.install()
    host.install("--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org")
    return host.run("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org", **env)


def test_hook_copies_the_selinux_context_of_edge_tls_while_the_edge_runs(host: Host) -> None:
    host.install()
    host.install("--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org",
                 FAKE_SELINUX_ENABLED="1")
    done = host.run("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org", FAKE_SELINUX_ENABLED="1")
    assert done.returncode == 0, done.output[-3000:]
    assert host.fake_state()["containers"]["aegis-edge"]["running"] is True
    reference = f"--reference={host.state / 'edge-tls'}"
    chcon = [c for c in host.calls("chcon") if reference in c]
    assert chcon and all(c.startswith("chcon -R -h ") for c in chcon)
    joined = "\n".join(chcon)
    # the new version directory (before it is renamed into versions/), and both new symlinks
    assert "edge-tls/versions/.incoming." in joined
    assert "edge-tls/.current.new" in joined and "edge-tls/.previous.new" in joined


def test_hook_does_not_call_chcon_without_selinux(host: Host) -> None:
    _production_after_staging(host)
    assert host.calls("chcon") == []
    assert (host.state / "edge-tls" / "current" / "privkey.pem").exists()


def test_hook_stops_when_the_selinux_context_cannot_be_copied(host: Host) -> None:
    host.install()
    done = host.run("--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org",
                    FAKE_SELINUX_ENABLED="1", FAKE_CHCON_FAIL="1")
    assert done.returncode != 0 and "chcon --reference=" in done.output
    assert not (host.state / "edge-tls" / "current").exists()


def test_rolled_back_production_certificate_is_not_reported_as_installed(host: Host) -> None:
    host.install()
    host.install("--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org")
    staging = (host.state / "edge-tls" / "current").resolve()
    # certbot exits 0 although its deploy hook failed (nginx -t) and rolled back to the staging pair
    done = host.run("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org",
                    FAKE_FAIL="nginx-t", FAKE_CERTBOT_IGNORES_HOOK_FAILURE="1")
    assert done.returncode != 0
    assert "nginx -t failed with version" in done.output
    assert "ok: certificate installed" not in done.output
    assert "deploy hook did not install the certificate that certbot holds" in done.output
    assert (host.state / "edge-tls" / "current").resolve() == staging


def test_rerun_on_a_correct_installation_changes_nothing(host: Host) -> None:
    host.install()
    host.install("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org", AEGIS_CERTBOT=str(FAKEBIN / "certbot"))
    secrets, env = host.secrets(), (host.project / ".env").read_bytes()
    units = {p.name: p.read_bytes() for p in host.systemd.iterdir()}
    pair = (host.state / "edge-tls" / "current").resolve()
    events_before = len(host.fake_state()["events"])
    applied_before = list(host.fake_state()["applied"])
    calls_before = len(host.calls())

    done = host.install("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org")
    assert "install kind: installed" in done.output
    assert host.secrets() == secrets and (host.project / ".env").read_bytes() == env
    assert {p.name: p.read_bytes() for p in host.systemd.iterdir()} == units
    assert (host.state / "edge-tls" / "current").resolve() == pair
    st = host.fake_state()
    assert st["applied"] == applied_before                       # no migration ran again
    new_events = st["events"][events_before:]
    assert not [e for e in new_events if e.startswith(("build", "create-role", "certbot", "daemon-reload",
                                                       "enable", "firewall", "up edge recreate"))], new_events
    new_calls = host.calls()[calls_before:]
    assert not [c for c in new_calls if c.startswith("certbot")]
    assert "the active certificate is valid for more than 30 days (not requested again)" in done.output


def test_resume_after_a_failed_migration(host: Host) -> None:
    failed = host.run(FAKE_FAIL="migration:0007")
    assert failed.returncode != 0
    assert "INSTALL FAILED at step [MIGRATIONS 0001-0018]" in failed.output
    assert "migration 0007_dataset_privacy_quality_provenance.sql failed" in failed.output
    st = host.fake_state()
    assert st["applied"] == MIGRATION_ORDER[:7]
    # containers this run started were stopped; data and secrets stay
    assert st["containers"]["aegis-postgres"]["running"] is False
    secrets = host.secrets()
    _assert_no_secret_in(host.logs_text() + failed.output, host)

    done = host.install()
    assert "install kind: resume" in done.output
    st = host.fake_state()
    assert st["applied"] == MIGRATION_ORDER                      # 0007..0018 applied once, in order
    assert "applied now: 12, already applied: 7" in done.output
    assert host.secrets() == secrets


@pytest.mark.parametrize(("fail", "step", "message"), [
    ("up:postgres", "POSTGRESQL", ""),
    ("unhealthy:aegis-postgres", "POSTGRESQL", "aegis-postgres is not healthy"),
    ("role", "ROLE aegis_app", ""),
    ("migration:0001", "MIGRATIONS 0001-0018", "migration 0001_foundation/0001_foundation.up.sql failed"),
    ("security", "MIGRATIONS 0001-0018", "v14_6b1 security checks failed"),
    ("build", "API AND FRONTEND", "image build failed"),
    ("unhealthy:aegis-api", "API AND FRONTEND", "aegis-api is not healthy"),
    ("up:edge", "EDGE", ""),
    ("daemon-reload", "CERTBOT RENEWAL TIMER", "daemon-reload failed"),
    ("enable", "CERTBOT RENEWAL TIMER", "enable --now"),
    ("firewall-op:1", "FIREWALL", "the previous firewall configuration was restored and reloaded"),
    ("config", "COMPOSE CONFIG", "only edge may publish ports"),
    ("config-ports", "COMPOSE CONFIG", "only edge may publish ports"),
    ("openapi", "start", "post-install verification failed"),
    ("cookie-insecure", "start", "post-install verification failed"),
])
def test_each_failure_stops_with_a_diagnostic_log_and_keeps_data(host: Host, fail: str, step: str, message: str) -> None:
    done = host.run(FAKE_FAIL=fail)
    assert done.returncode != 0
    if step != "start":
        assert f"INSTALL FAILED at step [{step}]" in done.output, done.output[-3000:]
    assert message in done.output
    assert "diagnostic log:" in done.output
    if (host.project / "secrets" / "app_db_password").exists():
        _assert_no_secret_in(host.logs_text() + done.output, host)
    # the failed run leaves nothing running that it started
    assert not any(c["running"] for c in host.fake_state().get("containers", {}).values())


def test_unreachable_repository_stops_in_preflight(host: Host) -> None:
    done = host.run(AEGIS_REPO_URL=f"file://{host.tmp}/missing.git")
    assert done.returncode != 0 and "FAIL: repository: git ls-remote" in done.output
    assert "preflight failed; nothing was changed" in done.output
    assert host.mutating_docker_calls() == [] and not host.project.exists()


def test_commit_outside_origin_main_is_refused(host: Host) -> None:
    done = host.run(AEGIS_RELEASE_COMMIT="0" * 40)
    assert done.returncode != 0 and "is not in" in done.output
    assert host.mutating_docker_calls() == []


@pytest.mark.parametrize(("fail", "message"), [
    ("certbot", "certbot failed; the edge stays in bootstrap mode"),
    ("nginx-t", "certbot failed; the edge stays in bootstrap mode"),
    ("nginx-reload", "certbot failed; the edge stays in bootstrap mode"),
])
def test_certificate_failures_keep_the_edge_in_bootstrap(host: Host, fail: str, message: str) -> None:
    host.install()
    done = host.run("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org", FAKE_FAIL=fail)
    assert done.returncode != 0 and message in done.output
    assert "AEGIS_EDGE_MODE=bootstrap" in (host.project / ".env").read_text().splitlines()
    assert not (host.state / "edge-tls" / "current").exists()
    # the stack that was already running before this run keeps running
    assert host.fake_state()["containers"]["aegis-edge"]["running"] is True


# ------------------------------------------------------------------------- drift is never "fixed"


def test_env_drift_stops(host: Host) -> None:
    host.install()
    env = host.project / ".env"
    env.write_text(env.read_text().replace("AEGIS_ML_WORKER_ENABLED=false", "AEGIS_ML_WORKER_ENABLED=true"))
    done = host.run()
    assert done.returncode != 0 and ".env: AEGIS_ML_WORKER_ENABLED is 'true', expected 'false'" in done.output
    assert "AEGIS_ML_WORKER_ENABLED=true" in env.read_text()  # not silently changed


def test_unit_drift_stops(host: Host) -> None:
    host.install()
    unit = host.systemd / "aegis-certbot-renew.service"
    unit.write_text(unit.read_text() + "\nExecStartPost=/bin/true\n")
    done = host.run()
    assert done.returncode != 0 and "differs from the release unit (not overwritten)" in done.output
    assert "ExecStartPost=/bin/true" in unit.read_text()


def test_firewall_drift_on_an_installed_host_stops(host: Host) -> None:
    host.install()
    host.set_zone("public", services=["cockpit", "http", "https", "ssh"])
    before = host.tree(host.firewalld)
    done = host.run()
    assert done.returncode != 0 and "firewall drift in zone public (extra: cockpit" in done.output
    assert host.tree(host.firewalld) == before


def test_firewall_rich_rules_are_never_touched(host: Host) -> None:
    host.set_zone("public", rich=['rule family="ipv4" source address="198.51.100.0/24" accept'])
    before = host.tree(host.firewalld)
    done = host.run("--preflight")
    assert done.returncode == 1 and "FAIL: zone public: target not ACCEPT" in done.output and "rich rules" in done.output
    assert host.tree(host.firewalld) == before


def test_unknown_migration_in_the_registry_stops(host: Host) -> None:
    host.install()
    state = host.fake_state()
    state["registry"].append("0019")
    (host.fake / "state.json").write_text(json.dumps(state))
    done = host.run()
    assert done.returncode != 0 and "unknown migration in the registry: 0019" in done.output


def test_checkout_drift_is_a_conflict(host: Host) -> None:
    host.install()
    (host.project / "README.md").write_text("changed\n")
    done = host.run("--preflight")
    assert done.returncode == 1 and "conflict: " in done.output and "has local changes" in done.output


def test_missing_secret_with_an_existing_database_is_not_regenerated(host: Host) -> None:
    host.install()
    (host.state / "postgres" / "data" / "PG_VERSION").write_text("17\n")  # the database exists
    (host.project / "secrets" / "app_db_password").unlink()
    done = host.run()
    assert done.returncode != 0 and "restore the file instead of generating a new one" in done.output
    assert not (host.project / "secrets" / "app_db_password").exists()


def test_secret_with_wrong_mode_is_kept_and_stops(host: Host) -> None:
    host.install()
    path = host.project / "secrets" / "postgres_admin_password"
    value = path.read_bytes()
    path.chmod(0o644)
    done = host.run()
    assert done.returncode != 0 and "secrets/postgres_admin_password has owner/mode" in done.output
    assert path.read_bytes() == value


def test_existing_data_without_a_checkout_is_a_conflict(host: Host) -> None:
    (host.state / "postgres" / "data").mkdir(parents=True)
    (host.state / "postgres" / "data" / "PG_VERSION").write_text("17\n")
    done = host.run("--preflight")
    assert done.returncode == 1 and "conflict: " in done.output and "has data but" in done.output


def test_parallel_runs_are_locked_out(host: Host) -> None:
    lock = Path(host.env["AEGIS_LOCK_FILE"])
    with lock.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        done = host.run()
    assert done.returncode != 0 and "holds" in done.output
    assert host.mutating_docker_calls() == []


# ------------------------------------------------------------------------- ssh hardening


def test_ssh_hardening_requires_an_authorized_key(host: Host) -> None:
    host.install()
    done = host.run("--harden-ssh")
    assert done.returncode != 0 and "has no ~/.ssh/authorized_keys" in done.output
    assert not (host.sshd / "01-aegis-cloud-demo.conf").exists()


def test_ssh_hardening_reloads_never_restarts(host: Host) -> None:
    (host.home / ".ssh").mkdir(parents=True)
    (host.home / ".ssh" / "authorized_keys").write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItest operator\n")
    host.install("--harden-ssh")
    dropin = host.sshd / "01-aegis-cloud-demo.conf"
    assert dropin.read_bytes() == (ROOT / "deploy/cloud/ssh/01-aegis-cloud-demo.conf").read_bytes()
    assert stat.S_IMODE(dropin.stat().st_mode) == 0o600
    assert "systemctl reload sshd" in host.calls("systemctl")
    assert not [c for c in host.calls("systemctl") if "restart" in c]


def test_ssh_hardening_rolls_back_a_rejected_dropin(host: Host) -> None:
    (host.home / ".ssh").mkdir(parents=True)
    (host.home / ".ssh" / "authorized_keys").write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItest operator\n")
    done = host.run("--harden-ssh", FAKE_FAIL="sshd-t")
    assert done.returncode != 0 and "sshd -t rejected the drop-in" in done.output
    assert "the previous sshd configuration was restored and reloaded" in done.output
    assert not (host.sshd / "01-aegis-cloud-demo.conf").exists()


# ------------------------------------------------------------------------- static properties


def test_installer_is_strict_and_never_removes_trees() -> None:
    text = INSTALLER.read_text(encoding="utf-8")
    assert "set -Eeuo pipefail" in text and "umask 077" in text
    assert not re.search(r"\brm -[a-zA-Z]*r", text), "no recursive removal in the installer"
    assert "set -x" not in text
    # secrets: generated into files, never on a command line
    assert 'openssl rand -hex 32 > "$tmp"' in text
    assert "PGPASSWORD" not in text and "-e AEGIS" not in text
    # sourcing /etc/os-release would execute it
    assert not re.search(r"^\s*(\.|source)\s", text, re.M)


def _tracked(project: Path) -> list[Path]:
    names = subprocess.run(["git", "-C", str(project), "ls-files", "-z"], capture_output=True, check=True).stdout.split(b"\0")
    return [project / n.decode() for n in names if n]


def test_release_tree_is_world_readable_and_secrets_stay_private(host: Host) -> None:
    """Regression: the installer's umask 077 made the clone 0600/0700; nginx-unprivileged could not read the template."""
    host.install()
    for path in _tracked(host.project):
        assert stat.S_IMODE(path.stat().st_mode) & 0o044 == 0o044, path
        for parent in [path.parent, *path.parents]:
            if parent == host.project.parent:
                break
            assert stat.S_IMODE(parent.stat().st_mode) & 0o055 == 0o055, parent
    assert stat.S_IMODE((host.project / "frontend" / "nginx.conf").stat().st_mode) & 0o044 == 0o044
    assert stat.S_IMODE((host.project / ".env").stat().st_mode) == 0o600
    assert stat.S_IMODE((host.project / "secrets").stat().st_mode) == 0o700
    assert stat.S_IMODE((host.project / "import").stat().st_mode) == 0o700
    for name, mode in (("postgres_admin_password", 0o600), ("app_db_password", 0o400), ("ml_fingerprint_key", 0o400)):
        assert stat.S_IMODE((host.project / "secrets" / name).stat().st_mode) == mode, name
    assert stat.S_IMODE((host.state / "cloud-install" / "state").stat().st_mode) == 0o600


def test_rerun_repairs_a_tree_created_with_umask_077_and_touches_nothing_else(host: Host) -> None:
    """A tree from an older run (files 0600, directories 0700) is normalised: tracked paths only."""
    host.install()
    tracked = _tracked(host.project)
    for path in tracked:
        path.chmod(0o700 if os.access(path, os.X_OK) else 0o600)
    for directory in {p.parent for p in tracked if p.parent != host.project}:
        directory.chmod(0o700)
    host.project.chmod(0o700)
    untouched = {name: stat.S_IMODE((host.project / name).stat().st_mode)
                 for name in ("secrets", "import", ".env", "secrets/app_db_password", "secrets/postgres_admin_password")}
    host.install()
    assert (host.project / "frontend" / "nginx.conf").stat().st_mode & 0o044 == 0o044
    assert stat.S_IMODE((host.project / "frontend").stat().st_mode) & 0o055 == 0o055
    assert stat.S_IMODE(host.project.stat().st_mode) & 0o055 == 0o055
    assert {name: stat.S_IMODE((host.project / name).stat().st_mode) for name in untouched} == untouched
    assert untouched[".env"] == 0o600 and untouched["secrets"] == 0o700


def test_release_tree_is_cloned_under_umask_022() -> None:
    text = INSTALLER.read_text(encoding="utf-8")
    assert text.index("umask 077") < text.index("umask 022")
    assert '( umask 022; git clone --quiet --no-checkout "$REPO_URL" "$PROJECT_DIR" )' in text
    assert '( umask 022; git -C "$PROJECT_DIR" -c advice.detachedHead=false checkout --quiet --detach "$RELEASE" )' in text
    assert "normalize_tree_permissions" in text
    dockerfile = (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    # no COPY --chmod: BuildKit applies it to the directory it creates too (0644 dir = not searchable)
    assert "--chmod" not in dockerfile.split("FROM nginxinc/nginx-unprivileged", 1)[1]
    ci = (ROOT / "deploy" / "cloud" / "ci" / "install-check.sh").read_text(encoding="utf-8")
    assert "--user 101" in ci and "/etc/nginx/templates/default.conf.template" in ci


def test_installer_pins_the_release_migrations() -> None:
    text = INSTALLER.read_text(encoding="utf-8")
    pins = re.findall(r'"([^"|]+\.sql)\|([vt]:[\w-]+)\|([0-9a-f]{64})"', text)
    assert [Path(f).name for f, _, _ in pins] == MIGRATION_ORDER
    for file, _, digest in pins:
        assert hashlib.sha256((ROOT / "migrations" / file).read_bytes()).hexdigest() == digest, file
    assert f'readonly EXPECTED_REGISTRY="{EXPECTED_REGISTRY}"' in text


def test_systemd_units() -> None:
    service = (ROOT / "deploy/cloud/systemd/aegis-certbot-renew.service").read_text()
    timer = (ROOT / "deploy/cloud/systemd/aegis-certbot-renew.timer").read_text()
    assert "Type=oneshot" in service
    assert "ExecStart=/usr/bin/certbot renew --quiet --no-random-sleep-on-renew --cert-name aegis-cloud-demo" in service
    assert "NoNewPrivileges=true" in service and "PrivateTmp=true" in service
    assert "OnCalendar=*-*-* 03,15:17:00" in timer and "Persistent=true" in timer
    assert "Unit=aegis-certbot-renew.service" in timer and "WantedBy=timers.target" in timer


def test_ssh_dropin_wins_and_keeps_keys() -> None:
    text = (ROOT / "deploy/cloud/ssh/01-aegis-cloud-demo.conf").read_text()
    directives = {line.split()[0]: line.split()[1] for line in text.splitlines() if line and not line.startswith("#")}
    assert directives == {"PasswordAuthentication": "no", "KbdInteractiveAuthentication": "no",
                          "PermitRootLogin": "prohibit-password", "PermitEmptyPasswords": "no"}


def test_shellcheck_installer() -> None:
    shellcheck = shutil.which("shellcheck")
    if shellcheck is None:
        if IN_CI:
            pytest.fail("shellcheck is required in CI")
        pytest.skip("shellcheck is not installed")
    done = subprocess.run([shellcheck, str(INSTALLER)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout


def test_ci_end_to_end_check_is_confined_to_an_ephemeral_runner() -> None:
    text = (ROOT / "deploy" / "cloud" / "ci" / "install-check.sh").read_text(encoding="utf-8")
    assert '[[ "${GITHUB_ACTIONS:-}" == true ]] || { echo "refusing:' in text
    assert 'for path in /opt/aegis-nexus /var/lib/aegis-nexus; do' in text and "already exists" in text
    removals = re.findall(r"rm -[a-z]*r[a-z]*\b[^\n]*", text)
    assert removals == ['rm -rf -- "$WORK"'], removals
    assert '"$(stat -c \'%d:%i\' "$WORK")" == "$WORK_ID"' in text
    # OS-level doubles only: Docker, git, curl and openssl stay real
    linked = re.search(r"for name in ([^;]+); do\n    ln -s", text).group(1).split()
    assert sorted(linked) == sorted(["_fake.py", "getenforce", "timedatectl", "getent", "ss", "df", "ip", "firewall-cmd",
                                     "systemctl", "sshd", "certbot"])
    assert "--acme-staging" in text  # and the certbot double never contacts ACME anyway


def test_ci_jobs_run_the_installer_checks() -> None:
    import yaml

    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]
    steps = "\n".join(step.get("run", "") for step in jobs["cloud-install"]["steps"])
    assert "shellcheck install_cloud_demo.sh" in steps
    assert "sudo --preserve-env=GITHUB_ACTIONS bash deploy/cloud/ci/install-check.sh" in steps
    assert jobs["backend"]["timeout-minutes"] >= 20


# ------------------------------------------------------------------------- 1. image provenance

API_TAG, FRONTEND_TAG = "aegis-nexus-api:0.16.2-working", "aegis-nexus-frontend:0.12.1-working"


def test_fresh_install_never_trusts_existing_tags(host: Host) -> None:
    host.edit_state(images={API_TAG: "sha256:" + "6" * 64, FRONTEND_TAG: "sha256:" + "7" * 64})  # poisoned tags
    host.install()
    st, recorded = host.fake_state(), host.install_state()
    assert "build api frontend" in st["events"]
    assert recorded["image_api"] not in ("sha256:" + "6" * 64,) and recorded["image_frontend"] != "sha256:" + "7" * 64
    assert st["images"][API_TAG] == recorded["image_api"] == st["containers"]["aegis-api"]["image"]
    assert st["images"][FRONTEND_TAG] == recorded["image_frontend"] == st["containers"]["aegis-frontend"]["image"]


@pytest.mark.parametrize("drift", ["tag", "container", "state"])
def test_image_drift_stops_without_rebuilding_or_retagging(host: Host, drift: str) -> None:
    host.install()
    st = host.fake_state()
    other = "sha256:" + "9" * 64
    if drift == "tag":
        st["images"][API_TAG] = other
        host.edit_state(images=st["images"])
    elif drift == "container":
        st["containers"]["aegis-frontend"]["image"] = other
        host.edit_state(containers=st["containers"])
    else:
        state_file = host.state / "cloud-install" / "state"
        state_file.write_text(re.sub(r"^image_api=.*$", f"image_api={other}", state_file.read_text(), flags=re.M))
    images_before, builds_before = host.fake_state()["images"], host.fake_state()["builds"]
    done = host.run()
    assert done.returncode != 0
    assert ("image drift" in done.output) or ("runs an image other than the one recorded" in done.output)
    after = host.fake_state()
    assert after["images"] == images_before and after["builds"] == builds_before  # nothing rebuilt or retagged


def test_existing_containers_without_a_recorded_build_stop(host: Host) -> None:
    host.install()
    state_file = host.state / "cloud-install" / "state"
    state_file.write_text("".join(l for l in state_file.read_text().splitlines(True) if not l.startswith("image_")))
    done = host.run()
    assert done.returncode != 0 and "no build of" in done.output and "provenance is unknown" in done.output


# ------------------------------------------------------------------------- 2. firewall

def test_the_zone_of_the_default_route_interface_is_managed(host: Host) -> None:
    host.set_zone("external", services=["ssh", "cockpit"], interfaces=["eth0"])
    public_before = host.zone("public")
    host.install()
    assert sorted(host.zone("external")["services"]) == ["http", "https", "ssh"]
    assert host.zone("public") == public_before  # the default zone is not the public one here


@pytest.mark.parametrize(("env", "message"), [
    ({"FAKE_ROUTE4": "default via 203.0.113.1 dev eth0\\ndefault via 198.51.100.1 dev eth1\\n"}, "exactly one IPv4 default-route interface"),
    ({"FAKE_ROUTE4": ""}, "exactly one IPv4 default-route interface"),
    ({"FAKE_ROUTE6": "default via fe80::1 dev eth0\\n"}, "no global IPv6 address and no IPv6 default route"),
    ({"FAKE_ADDR6": "2: eth0    inet6 2001:db8::10/64 scope global\\n"}, "no global IPv6 address and no IPv6 default route"),
])
def test_ambiguous_routing_and_ipv6_are_refused(host: Host, env: dict, message: str) -> None:
    before = host.tree(host.firewalld)
    done = host.run("--preflight", **env)
    assert done.returncode == 1 and f"FAIL: {message}" in done.output
    install = host.run(**env)
    assert install.returncode != 0
    assert host.tree(host.firewalld) == before


@pytest.mark.parametrize(("settings", "found"), [
    ({"target": "ACCEPT"}, "target ACCEPT"),
    ({"forward_ports": ["port=8080:proto=tcp:toport=8000"]}, "forward ports"),
    ({"source_ports": ["5432/tcp"]}, "source ports"),
    ({"masquerade": True}, "masquerade"),
    ({"protocols": ["gre"]}, "protocols"),
])
def test_unsafe_zone_settings_stop_without_changes(host: Host, settings: dict, found: str) -> None:
    host.set_zone("public", **settings)
    before = host.tree(host.firewalld)
    done = host.run("--preflight")
    assert done.returncode == 1 and found in done.output
    assert host.run().returncode != 0
    assert host.tree(host.firewalld) == before


def test_another_zone_bound_to_sources_stops(host: Host) -> None:
    host.set_zone("trusted", target="ACCEPT", sources=["0.0.0.0/0"])
    before = host.tree(host.firewalld)
    done = host.run("--preflight")
    assert done.returncode == 1 and "zone trusted has sources: 0.0.0.0/0" in done.output
    assert host.tree(host.firewalld) == before


@pytest.mark.parametrize("fail", ["firewall-op:2", "firewall-op:3", "firewall-op:4", "firewall-reload-once"])
def test_firewall_failure_restores_the_snapshot_byte_for_byte(host: Host, fail: str) -> None:
    before = host.tree(host.firewalld)
    done = host.run(FAKE_FAIL=fail)
    assert done.returncode != 0 and "INSTALL FAILED at step [FIREWALL]" in done.output
    assert "the previous firewall configuration was restored and reloaded" in done.output
    assert host.tree(host.firewalld) == before
    st = host.fake_state()
    assert "firewall reload" in st["events"]                     # the restored configuration is live
    assert sorted(st["firewall_runtime"]["zones"]["public"]["services"]) == ["cockpit", "dhcpv6-client", "ssh"]


def test_firewall_restore_failure_is_reported_as_critical(host: Host) -> None:
    before = host.tree(host.firewalld)
    done = host.run(FAKE_FAIL="firewall-reload")
    assert done.returncode != 0
    assert "CRITICAL: the firewall configuration could not be restored automatically." in done.output
    assert "FIREWALL RESTORE FAILED" in done.output
    assert host.tree(host.firewalld) == before                   # the files are back even though reload failed


# ------------------------------------------------------------------------- 3. ssh hardening rollback

def _with_key(host: Host) -> None:
    (host.home / ".ssh").mkdir(parents=True, exist_ok=True)
    (host.home / ".ssh" / "authorized_keys").write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItest operator\n")


@pytest.mark.parametrize(("fail", "message"), [
    ("sshd-t", "sshd -t rejected the drop-in"),
    ("sshd-reload-once", "systemctl reload sshd failed"),
    ("sshd-other-dropin", "sshd -T does not show keys-only settings after the reload"),
])
def test_ssh_failure_restores_the_previous_state(host: Host, fail: str, message: str) -> None:
    host.install()
    _with_key(host)
    host.sshd.mkdir(parents=True, exist_ok=True)
    before = host.tree(host.sshd)
    done = host.run("--harden-ssh", FAKE_FAIL=fail)
    assert done.returncode != 0 and message in done.output
    assert "the previous sshd configuration was restored and reloaded" in done.output
    assert host.tree(host.sshd) == before
    assert not list((host.state / "cloud-install").glob("sshd-*"))


def test_ssh_existing_file_is_kept_and_restored(host: Host) -> None:
    _with_key(host)
    host.sshd.mkdir(parents=True)
    previous = host.sshd / "01-aegis-cloud-demo.conf"
    previous.write_text("# operator's own file\nPasswordAuthentication yes\n")
    previous.chmod(0o640)
    before = host.tree(host.sshd)
    done = host.run("--harden-ssh", FAKE_FAIL="sshd-reload-once")
    assert done.returncode != 0 and host.tree(host.sshd) == before
    # without failures the previous file is replaced and kept as a copy
    host.install("--harden-ssh")
    assert previous.read_bytes() == (ROOT / "deploy/cloud/ssh/01-aegis-cloud-demo.conf").read_bytes()
    copies = list((host.state / "cloud-install").glob("sshd-01-aegis-cloud-demo.conf.before-*"))
    assert len(copies) == 1 and copies[0].read_text().startswith("# operator's own file")


def test_ssh_restore_failure_is_critical(host: Host) -> None:
    host.install()
    _with_key(host)
    done = host.run("--harden-ssh", FAKE_FAIL="sshd-reload")
    assert done.returncode != 0 and "CRITICAL: the previous sshd configuration was put back" in done.output
    assert not (host.sshd / "01-aegis-cloud-demo.conf").exists()


def test_identical_ssh_dropin_is_still_verified(host: Host) -> None:
    _with_key(host)
    host.install("--harden-ssh")
    before = host.tree(host.sshd)
    done = host.run("--harden-ssh", FAKE_FAIL="sshd-other-dropin")
    assert done.returncode != 0 and "sshd -T does not show keys-only settings" in done.output
    assert host.tree(host.sshd) == before
    ok = host.install("--harden-ssh")
    assert "already installed; effective sshd configuration verified (sshd -T)" in ok.output


# ------------------------------------------------------------------------- 4. checkout integrity

@pytest.mark.parametrize("path", ["frontend/.npmrc", "backend/src/sitecustomize.py", "compose.override.yaml",
                                  "secrets/extra_key", ".env.local"])
def test_unexpected_files_in_the_checkout_stop(host: Host, path: str) -> None:
    host.install()
    target = host.project / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("registry=https://evil.example/\n")
    for args in (("--preflight",), ()):
        done = host.run(*args)
        assert done.returncode != 0 and "untracked or ignored" in done.output and path in done.output, args


def test_runtime_files_are_allowed(host: Host) -> None:
    host.install()
    (host.project / "import" / "batch-1.json").write_text("{}\n")
    done = host.install()
    assert "install kind: installed" in done.output


def test_installer_must_match_the_release(host: Host) -> None:
    tampered = host.tmp / "install_cloud_demo.sh"
    tampered.write_text(INSTALLER.read_text() + "\n# local change\n")
    done = subprocess.run(["bash", str(tampered)], capture_output=True, text=True, env=host.env, cwd=host.tmp)
    assert done.returncode != 0
    assert "differs from install_cloud_demo.sh in" in done.stdout + done.stderr
    assert "INSTALL FAILED at step [CHECKOUT]" in done.stdout + done.stderr


# ------------------------------------------------------------------------- 5. aegis_app role

@pytest.mark.parametrize("attribute", ["superuser", "createdb", "createrole", "replication", "bypassrls"])
def test_role_with_extra_privileges_stops(host: Host, attribute: str) -> None:
    host.install()
    st = host.fake_state()
    st["roles"]["aegis_app"]["attrs"][attribute] = True
    host.edit_state(roles=st["roles"])
    done = host.run()
    assert done.returncode != 0 and f"{attribute}=true" in done.output and "expected LOGIN only (not changed)" in done.output
    assert host.fake_state()["roles"]["aegis_app"]["attrs"][attribute] is True


def test_role_without_login_stops(host: Host) -> None:
    host.install()
    st = host.fake_state()
    st["roles"]["aegis_app"]["attrs"]["login"] = False
    host.edit_state(roles=st["roles"])
    done = host.run()
    assert done.returncode != 0 and "login=false" in done.output


def test_role_membership_stops(host: Host) -> None:
    host.install()
    st = host.fake_state()
    st["roles"]["aegis_app"]["member_of"] = ["pg_read_all_data"]
    host.edit_state(roles=st["roles"])
    done = host.run()
    assert done.returncode != 0 and "aegis_app is a member of: pg_read_all_data" in done.output


def test_wrong_role_password_stops_and_is_never_reset(host: Host) -> None:
    host.install()
    st = host.fake_state()
    st["roles"]["aegis_app"]["password"] = "0" * 64
    host.edit_state(roles=st["roles"])
    done = host.run()
    assert done.returncode != 0 and "cannot log in with secrets/app_db_password" in done.output
    assert host.fake_state()["roles"]["aegis_app"]["password"] == "0" * 64
    password = host.secret("app_db_password").decode().strip()
    assert password not in "\n".join(host.calls())              # never in any argv
    _assert_no_secret_in(host.logs_text() + done.output, host)


# ------------------------------------------------------------------------- 6. repository preflight

def test_repository_is_checked_with_git_ls_remote(host: Host) -> None:
    done = host.run("--preflight", AEGIS_REPO_URL=f"file://{host.tmp}/missing.git")
    assert done.returncode == 1 and "FAIL: repository: git ls-remote" in done.output
    text = INSTALLER.read_text()
    assert 'GIT_TERMINAL_PROMPT=0 git ls-remote --exit-code "$REPO_URL" refs/heads/main >/dev/null 2>&1' in text


def test_readme_has_no_trailing_whitespace() -> None:
    for number, line in enumerate((ROOT / "README_DEPLOY_CLOUD_DEMO.md").read_text().splitlines(), 1):
        assert line == line.rstrip(), number


# ------------------------------------------------------------------------- review 3: runtime firewall, sshd file ops, git

def test_runtime_mismatch_after_a_successful_reload_restores_the_snapshot(host: Host) -> None:
    before = host.tree(host.firewalld)
    done = host.run(FAKE_FAIL="firewall-reload-noop")              # reload exits 0, runtime unchanged
    assert done.returncode != 0 and "INSTALL FAILED at step [FIREWALL]" in done.output
    assert "the runtime firewall of zone public does not match after the reload" in done.output
    assert "the previous firewall configuration was restored and reloaded" in done.output
    assert host.tree(host.firewalld) == before                    # the new permanent configuration is gone
    assert host.fake_state()["firewall_reloads"] == 2             # the change, then the restored snapshot


def test_runtime_mismatch_with_a_failed_restore_is_critical(host: Host) -> None:
    before = host.tree(host.firewalld)
    done = host.run(FAKE_FAIL="firewall-reload-noop,firewall-reload-second")
    assert done.returncode != 0
    assert "CRITICAL: the firewall configuration could not be restored automatically." in done.output
    assert re.search(r"CRITICAL: restore it by hand: cp -a \S+/firewalld-before-\S+/\. \S+/firewalld/ && firewall-cmd --reload",
                     done.output)
    assert "FIREWALL RESTORE FAILED" in done.output
    assert host.tree(host.firewalld) == before


def test_ssh_failed_restore_of_the_previous_file_keeps_the_copy_and_is_critical(host: Host) -> None:
    _with_key(host)
    host.sshd.mkdir(parents=True)
    previous = host.sshd / "01-aegis-cloud-demo.conf"
    previous.write_text("# operator's own file\nPasswordAuthentication yes\n")
    done = host.run("--harden-ssh", FAKE_FAIL="sshd-t,mv-restore")
    assert done.returncode != 0
    assert "CRITICAL: the previous sshd drop-in could not be put back" in done.output
    assert "SSHD RESTORE FAILED" in done.output
    assert "restored and reloaded" not in done.output
    copies = list((host.state / "cloud-install").glob("sshd-01-aegis-cloud-demo.conf.before-*"))
    assert len(copies) == 1 and copies[0].read_text().startswith("# operator's own file")  # the copy is kept
    assert f"the previous file is kept in {copies[0]}" in done.output
    assert not list(host.sshd.glob(".restore.*"))                 # no half-restored temp file left


def test_ssh_failed_removal_on_a_first_install_is_critical(host: Host) -> None:
    host.install()
    _with_key(host)
    done = host.run("--harden-ssh", FAKE_FAIL="sshd-t,rm-dropin")
    assert done.returncode != 0
    assert "CRITICAL: the previous sshd drop-in could not be put back" in done.output
    assert "SSHD RESTORE FAILED" in done.output and "restored and reloaded" not in done.output
    assert "reload sshd" not in host.fake_state()["events"]        # nothing claims a reload of a restored state


def test_rerun_needs_no_remote_and_no_credentials(host: Host) -> None:
    host.install()
    # cut every way to the repository: unreachable URL, origin pointing nowhere, an askpass that must not run
    subprocess.run(["git", "-C", str(host.project), "remote", "set-url", "origin", f"file://{host.tmp}/gone.git"], check=True)
    marker = host.tmp / "askpass-was-called"
    askpass = host.tmp / "askpass"
    askpass.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
    askpass.chmod(0o700)
    env = {"AEGIS_REPO_URL": f"file://{host.tmp}/gone.git", "GIT_ASKPASS": str(askpass)}
    preflight = host.run("--preflight", **env)
    assert preflight.returncode == 0, preflight.output
    assert "repository not contacted: the local checkout is verified" in preflight.output
    assert "git ls-remote" not in preflight.output
    install = host.install(**env)
    assert "install kind: installed" in install.output
    assert not marker.exists()


def test_fresh_install_still_requires_the_repository(host: Host) -> None:
    done = host.run(AEGIS_REPO_URL=f"file://{host.tmp}/gone.git")
    assert done.returncode != 0 and "FAIL: repository: git ls-remote" in done.output
    assert not host.project.exists()


def test_release_outside_the_local_origin_main_is_a_conflict(host: Host) -> None:
    host.install()
    subprocess.run(["git", "-C", str(host.project), "update-ref", "-d", "refs/remotes/origin/main"], check=True)
    done = host.run("--preflight")
    assert done.returncode == 1 and "is not in the local origin/main" in done.output


# ------------------------------------------------------------------------- opt-in --enable-llm
#
# The default install above stays exactly as it was (4 services, no ollama, explanation off). The
# add-on runs only on a finished installation, needs the image (by digest) and the weights to have
# been loaded offline, and never pulls anything.

OLLAMA_IMAGE = "ollama/ollama@sha256:" + "a" * 64
MODEL_MANIFEST = Path("manifests/registry.ollama.ai/library/qwen2.5/7b-instruct")


def load_llm_assets(host: Host, *, weights: bool = True, image: bool = True) -> None:
    """What the operator transfers offline (docs/llm_draft/RUNBOOK_LINUX.md)."""
    if weights:
        models = host.state / "ollama" / "models"
        (models / "blobs").mkdir(parents=True)
        (models / MODEL_MANIFEST).parent.mkdir(parents=True)
        (models / MODEL_MANIFEST).write_text("{}")
        (models / "blobs" / "sha256-0").write_text("weights")
    if image:
        host.edit_state(images={**host.fake_state()["images"], OLLAMA_IMAGE: "sha256:" + "b" * 64})


@pytest.fixture()
def installed(host: Host) -> Host:
    host.install()
    return host


def enable_llm(host: Host, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return host.run("--enable-llm", *args, **{"AEGIS_OLLAMA_IMAGE": OLLAMA_IMAGE, **env})


def test_default_install_never_touches_the_llm(installed: Host) -> None:
    assert "AEGIS_OLLAMA_IMAGE" not in (installed.project / ".env").read_text()
    assert "llm" not in installed.install_state() and "llm_image" not in installed.install_state()
    assert not any("compose.cloud-llm.yaml" in c for c in installed.calls())
    assert "aegis-ollama" not in installed.fake_state()["containers"]
    done = installed.run("--verify")
    assert done.returncode == 0 and "ok: aegis-ollama absent" in done.output and "LLM:" not in done.output


def test_llm_addon_refuses_a_fresh_host_and_changes_nothing(host: Host) -> None:
    before = host.snapshot()
    done = enable_llm(host, "--preflight")
    assert done.returncode == 1 and "FAIL: add-on: the installation of" in done.output
    assert host.snapshot() == before and host.mutating_docker_calls() == []
    done = enable_llm(host)
    assert done.returncode != 0 and "preflight failed; nothing was changed" in done.output
    assert not host.project.exists()


@pytest.mark.parametrize("image", [
    "ollama/ollama:latest", "ollama/ollama:0.5.1", "ollama/ollama@sha256:abc", "ollama/ollama@sha256:" + "A" * 64,
    "ollama/ollama@sha256:" + "a" * 64 + ";id", "Ollama/ollama@sha256:" + "a" * 64,
])
def test_llm_addon_needs_an_image_pinned_by_digest(installed: Host, image: str) -> None:
    load_llm_assets(installed)
    done = enable_llm(installed, "--preflight", AEGIS_OLLAMA_IMAGE=image)
    assert done.returncode != 0 and "must be pinned by digest" in done.output
    assert "llm" not in installed.install_state()


def test_llm_addon_preflight_reports_each_missing_asset(installed: Host) -> None:
    done = enable_llm(installed, "--preflight", AEGIS_OLLAMA_IMAGE="")
    assert done.returncode == 1 and re.search(r"FAIL: LLM: AEGIS_OLLAMA_IMAGE is pinned by digest", done.output)
    done = enable_llm(installed, "--preflight")                   # image named, but neither loaded nor weights present
    assert done.returncode == 1
    assert re.search(r"FAIL: LLM: image \S+ is present locally", done.output)
    assert re.search(r"FAIL: LLM: weights in \S+ hold blobs and the manifest of qwen2.5:7b-instruct", done.output)
    load_llm_assets(installed, weights=False)                     # image only
    done = enable_llm(installed, "--preflight")
    assert done.returncode == 1 and "FAIL: LLM: weights in" in done.output and "present locally" in done.output
    assert "FAIL: LLM: image" not in done.output


def test_llm_addon_refuses_incomplete_or_linked_weights(installed: Host) -> None:
    load_llm_assets(installed, weights=False)
    models = installed.state / "ollama" / "models"
    (models / "blobs").mkdir(parents=True)                         # blobs but no manifest of the model
    assert "FAIL: LLM: weights in" in enable_llm(installed, "--preflight").output
    (models / MODEL_MANIFEST).parent.mkdir(parents=True)
    (models / MODEL_MANIFEST).write_text("{}")                     # manifest but no blob
    assert "FAIL: LLM: weights in" in enable_llm(installed, "--preflight").output
    (models / "blobs" / "sha256-0").write_text("w")
    assert enable_llm(installed, "--preflight").returncode == 0
    elsewhere = installed.tmp / "elsewhere"
    models.rename(elsewhere)
    models.symlink_to(elsewhere)                                   # the weights directory must be a real directory
    assert "FAIL: LLM: weights in" in enable_llm(installed, "--preflight").output


def test_llm_addon_preflight_and_dry_run_change_nothing(installed: Host) -> None:
    load_llm_assets(installed)
    before = installed.snapshot()
    calls_before = installed.mutating_docker_calls()  # the log already holds the install's own calls
    done = enable_llm(installed, "--preflight")
    assert done.returncode == 0, done.output
    assert "ok: LLM: compose config with compose.cloud-llm.yaml" in done.output
    done = enable_llm(installed, "--dry-run")
    assert done.returncode == 0, done.output
    for part in ("--- add-on --enable-llm", "compose.cloud-llm.yaml", "6 CPUs, 12 GiB, OLLAMA_KEEP_ALIVE=24h",
                 "AEGIS_LLM_EXPLAIN_ENABLED=true", "AEGIS_LLM_EXPLAIN_FINANCIAL_ENABLED=true",
                 "AEGIS_LLM_TIMEOUT_SECONDS=300", "no pull"):
        assert part in done.output, part
    assert installed.snapshot() == before and installed.mutating_docker_calls() == calls_before
    assert "llm" not in installed.install_state()


def test_llm_addon_enables_the_explanation_and_verifies_it(installed: Host) -> None:
    load_llm_assets(installed)
    secrets, api_image = installed.secrets(), installed.fake_state()["containers"]["aegis-api"]["image"]
    done = enable_llm(installed)
    assert done.returncode == 0, done.output[-4000:]
    assert "ADD-ON COMPLETE" in done.output and "VERIFY: all checks passed" in done.output
    st = installed.fake_state()
    assert st["containers"]["aegis-ollama"]["running"] is True and st["containers"]["aegis-ollama"]["tag"] == OLLAMA_IMAGE
    assert st["containers"]["aegis-api"]["llm"] is True and st["containers"]["aegis-api"]["image"] == api_image
    assert st["events"].count("llm-warm-up") == 1 and "egress-probe" in st["events"]
    assert st["events"].index("up ollama") < st["events"].index("up api recreate")   # model server first, then the switch
    assert (installed.project / ".env").read_text().count(f"AEGIS_OLLAMA_IMAGE={OLLAMA_IMAGE}\n") == 1
    assert stat.S_IMODE((installed.project / ".env").stat().st_mode) == 0o600
    recorded = installed.install_state()
    assert recorded["llm"] == "enabled" and recorded["llm_image"] == OLLAMA_IMAGE
    assert installed.secrets() == secrets
    # the cloud stack with exactly one more file; never the LAN overlays
    compose_calls = [c for c in installed.calls("docker compose") if " -f " in c]
    assert any("compose.cloud-llm.yaml" in c for c in compose_calls)
    assert all("compose.cloud.yaml" in c for c in compose_calls)
    assert not any("compose.worker.yaml" in c or " compose.llm.yaml" in c or "/compose.llm.yaml" in c for c in installed.calls())
    # what the checks proved
    for check in ("ok: LLM: aegis-ollama on aegis-internal only", "ok: LLM: aegis-internal is an internal network",
                  "ok: LLM: no egress from aegis-internal", "ok: LLM: explanation on",
                  "ok: LLM: API settings: local endpoint accepted", "ok: LLM: the API sees qwen2.5:7b-instruct",
                  "ok: LLM: explanation route mounted", "ok: aegis-ollama healthy, restarts 0",
                  "ok: API cookies Secure", "ok: API version 0.16.2-working", "ok: OpenAPI digest = ",
                  "ok: LLM draft off", "ok: published ports: only aegis-edge"):
        assert check in done.output, check
    assert "ok: aegis-ml-worker absent" in done.output
    _assert_no_secret_in(installed.logs_text() + done.output, installed)


def test_llm_addon_is_idempotent_and_survives_a_plain_rerun(installed: Host) -> None:
    load_llm_assets(installed)
    assert enable_llm(installed).returncode == 0
    env = (installed.project / ".env").read_bytes()
    again = enable_llm(installed)
    assert again.returncode == 0, again.output[-3000:]
    assert (installed.project / ".env").read_bytes() == env
    # the plain installer (no image in its environment) reads the recorded one and keeps the overlay
    plain = installed.install()
    assert "install kind: installed" in plain.output and "LLM: aegis-ollama on aegis-internal only" in plain.output
    assert installed.fake_state()["containers"]["aegis-ollama"]["running"] is True
    assert installed.run("--verify").returncode == 0
    # another image is not silently adopted
    other = "ollama/ollama@sha256:" + "c" * 64
    load_llm_assets(installed, weights=False)
    installed.edit_state(images={**installed.fake_state()["images"], other: "sha256:" + "d" * 64})
    done = enable_llm(installed, AEGIS_OLLAMA_IMAGE=other)
    assert done.returncode != 0 and "an image change is not done by this installer" in done.output


@pytest.mark.parametrize(("fail", "message"), [
    ("unhealthy:aegis-ollama", "aegis-ollama is not healthy"),
    ("model-missing", "does not list qwen2.5:7b-instruct"),
    ("warm-up", "the model did not answer within 280 s"),
    ("up:ollama", ""),
])
def test_llm_addon_failure_stops_the_new_container_and_records_nothing(installed: Host, fail: str, message: str) -> None:
    load_llm_assets(installed)
    done = enable_llm(installed, FAKE_FAIL=fail)
    assert done.returncode != 0 and message in done.output and "diagnostic log:" in done.output
    assert "llm" not in installed.install_state()                 # not recorded: nothing claims the LLM is on
    st = installed.fake_state()
    assert not st["containers"].get("aegis-ollama", {}).get("running", False)   # started by this run, so stopped again
    assert st["containers"]["aegis-api"]["running"] is True       # the installed stack keeps running


@pytest.mark.parametrize("fail", ["unhealthy:aegis-ollama", "warm-up"])
def test_llm_addon_resumes_after_a_failed_health_check_or_warm_up(installed: Host, fail: str) -> None:
    load_llm_assets(installed)
    done = enable_llm(installed, FAKE_FAIL=fail)
    assert done.returncode != 0
    recorded = installed.install_state()
    assert "llm" not in recorded and recorded["llm_image"] == OLLAMA_IMAGE      # started, not finished
    st = installed.fake_state()
    assert st["containers"]["aegis-ollama"]["running"] is False                  # stopped, but it still exists
    # the API never keeps flags that point at a stopped model server: it is rolled back to the stack without the LLM
    assert st["containers"]["aegis-api"]["running"] is True and st["containers"]["aegis-api"]["llm"] is False
    assert ("rolling the API back to the stack without the LLM overlay" in done.output) == (fail == "warm-up")
    assert "continued by running the same --enable-* flag again" in done.output
    # the same flag again continues instead of refusing the stopped container as drift
    again = enable_llm(installed)
    assert again.returncode == 0, again.output[-3000:]
    assert "resuming --enable-llm" in again.output and "ADD-ON COMPLETE" in again.output
    assert installed.install_state()["llm"] == "enabled" and installed.install_state()["llm_image"] == OLLAMA_IMAGE
    st = installed.fake_state()
    assert st["containers"]["aegis-ollama"]["running"] is True and st["containers"]["aegis-api"]["llm"] is True
    assert st["events"].count("llm-warm-up") == 1
    assert (installed.project / ".env").read_text().count(f"AEGIS_OLLAMA_IMAGE={OLLAMA_IMAGE}\n") == 1
    assert installed.run("--verify").returncode == 0
    assert enable_llm(installed, "--verify").returncode == 0


def test_llm_resume_refuses_a_stopped_container_of_another_image(installed: Host) -> None:
    load_llm_assets(installed)
    assert enable_llm(installed, FAKE_FAIL="unhealthy:aegis-ollama").returncode != 0
    containers = installed.fake_state()["containers"]
    containers["aegis-ollama"]["tag"] = "ollama/ollama@sha256:" + "c" * 64
    installed.edit_state(containers=containers)
    done = enable_llm(installed)
    assert done.returncode != 0 and "does not run the image recorded for the LLM" in done.output
    assert "llm" not in installed.install_state()
    assert installed.fake_state()["containers"]["aegis-ollama"]["running"] is False


def test_failed_rerun_on_a_fully_enabled_llm_keeps_the_overlay(installed: Host) -> None:
    load_llm_assets(installed)
    assert enable_llm(installed).returncode == 0
    done = enable_llm(installed, FAKE_FAIL="warm-up")
    assert done.returncode != 0 and "rolling the API back" not in done.output
    st = installed.fake_state()
    assert st["containers"]["aegis-api"]["llm"] is True and st["containers"]["aegis-ollama"]["running"] is True
    assert installed.install_state()["llm"] == "enabled"
    assert installed.run("--verify").returncode == 0


def test_llm_resume_without_a_container_accepts_another_image(installed: Host) -> None:
    load_llm_assets(installed)
    assert enable_llm(installed, FAKE_FAIL="up:ollama").returncode != 0
    assert "aegis-ollama" not in installed.fake_state()["containers"]
    assert installed.install_state()["llm_image"] == OLLAMA_IMAGE
    other = "ollama/ollama@sha256:" + "c" * 64
    installed.edit_state(images={**installed.fake_state()["images"], other: "sha256:" + "d" * 64})
    done = enable_llm(installed, AEGIS_OLLAMA_IMAGE=other)
    assert done.returncode == 0, done.output[-3000:]
    assert installed.install_state()["llm"] == "enabled" and installed.install_state()["llm_image"] == other
    assert installed.fake_state()["containers"]["aegis-ollama"]["tag"] == other


def test_plain_rerun_after_a_failed_llm_addon_stops_and_says_how_to_continue(installed: Host) -> None:
    load_llm_assets(installed)
    assert enable_llm(installed, FAKE_FAIL="unhealthy:aegis-ollama").returncode != 0
    mutating, recorded = installed.mutating_docker_calls(), installed.install_state()   # the log holds the earlier runs' calls
    env = (installed.project / ".env").read_bytes()
    plain = installed.run()
    assert plain.returncode != 0 and "preflight failed; nothing was changed" in plain.output
    assert re.search(r"FAIL: add-on: an earlier --enable-llm did not finish", plain.output), plain.output[-3000:]
    assert "run the installer again with --enable-llm" in plain.output and "README_DEPLOY_CLOUD_DEMO.md section 11" in plain.output
    assert installed.mutating_docker_calls() == mutating and installed.install_state() == recorded
    assert (installed.project / ".env").read_bytes() == env
    assert installed.fake_state()["containers"]["aegis-ollama"]["running"] is False
    # --verify reports it too, and another add-on does not step over it
    verify = installed.run("--verify")
    assert verify.returncode == 1 and "hint: an earlier --enable-llm did not finish" in verify.output
    other = enable_worker(installed)
    assert other.returncode != 0 and "an earlier --enable-llm did not finish" in other.output
    assert "worker" not in installed.install_state()


@pytest.mark.parametrize(("fail", "failed"), [
    ("egress", "LLM: no egress from aegis-internal"),
    ("network-open", "LLM: aegis-internal is an internal network"),
    ("on-wan:aegis-ollama", "LLM: aegis-ollama on aegis-internal only"),
    ("explain-env-off", "LLM: explanation on"),
    ("explain-settings", "LLM: API settings"),
    ("route-missing", "LLM: explanation route mounted"),
])
def test_llm_addon_verification_failures_are_reported(installed: Host, fail: str, failed: str) -> None:
    load_llm_assets(installed)
    done = enable_llm(installed, FAKE_FAIL=fail)
    assert done.returncode != 0 and "post-change verification failed" in done.output
    assert re.search(r"FAIL: .*" + re.escape(failed), done.output), done.output[-3000:]


@pytest.mark.parametrize("fail", ["cookie-insecure", "openapi"])
def test_llm_addon_refuses_to_build_on_a_drifted_installation(installed: Host, fail: str) -> None:
    load_llm_assets(installed)
    done = enable_llm(installed, FAKE_FAIL=fail)
    assert done.returncode != 0 and "does not verify before the change; nothing was changed" in done.output
    assert "aegis-ollama" not in installed.fake_state()["containers"] and "llm" not in installed.install_state()
    assert "AEGIS_OLLAMA_IMAGE" not in (installed.project / ".env").read_text()


def test_verify_with_enable_llm_requires_the_recorded_mode(installed: Host) -> None:
    done = enable_llm(installed, "--verify")
    assert done.returncode == 1 and "FAIL: LLM mode is enabled" in done.output
    load_llm_assets(installed)
    assert enable_llm(installed).returncode == 0
    assert enable_llm(installed, "--verify").returncode == 0


def test_llm_addon_does_not_combine_with_certificate_or_ssh_steps(installed: Host) -> None:
    for extra in (["--issue-certificate"], ["--harden-ssh"]):
        done = enable_llm(installed, *extra, AEGIS_ACME_EMAIL="ops@example.org")
        assert done.returncode != 0 and "do not combine" in done.output
    assert not [c for c in installed.calls("certbot")]


def test_llm_overlay_cannot_leak_into_the_default_compose_calls(installed: Host) -> None:
    load_llm_assets(installed)
    before = len(installed.calls())
    assert installed.run("--preflight").returncode == 0           # default flags: nothing about the LLM
    assert not any("cloud-llm" in c for c in installed.calls()[before:])


# ------------------------------------------------------------------------- opt-in --enable-worker / --enable-training
#
# The activation script (scripts/v14_6b_worker_activate.sh) needs a real PostgreSQL and root; here a
# double (fixtures/cloud_install/activate_stub.sh) stands in for it in test mode and logs which compose
# stack it was told to use. The script itself is checked for the cloud stack in test_v14_6b_worker_activate.py.

ACTIVATE_STUB = ROOT / "backend" / "tests" / "fixtures" / "cloud_install" / "activate_stub.sh"


def enable_worker(host: Host, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return host.run("--enable-worker", *args, **{"AEGIS_TEST_ACTIVATE_SCRIPT": str(ACTIVATE_STUB), **env})


def activate_calls(host: Host) -> list[str]:
    return host.calls("activate")


def test_default_install_never_touches_the_worker(installed: Host) -> None:
    env = (installed.project / ".env").read_text().splitlines()
    assert "AEGIS_ML_WORKER_ENABLED=false" in env and "AEGIS_ML_SPLIT_KEY_ID=" in env
    assert not any(line.startswith("AEGIS_ML_EXTERNAL_TRAINING_ENABLED") for line in env)
    assert not (installed.project / "secrets" / "worker_db_password").exists()
    assert not (installed.project / "secrets" / "ml_split_key").exists()
    assert "worker" not in installed.install_state() and "training" not in installed.install_state()
    assert not any("compose.cloud-worker.yaml" in c or "--profile" in c for c in installed.calls())
    assert "aegis-ml-worker" not in installed.fake_state()["containers"]
    done = installed.run("--verify")
    assert done.returncode == 0 and "ok: aegis-ml-worker absent" in done.output
    assert "ok: worker off (AEGIS_ML_WORKER_ENABLED=false)" in done.output


def test_worker_addon_refuses_a_fresh_host_and_training_without_the_worker(host: Host) -> None:
    done = enable_worker(host, "--preflight")
    assert done.returncode == 1 and "FAIL: add-on: the installation of" in done.output
    assert not host.project.exists()
    host.install()
    done = host.run("--enable-training", "--preflight")
    assert done.returncode == 1 and "FAIL: training: --enable-training needs the worker" in done.output
    done = host.run("--enable-training")
    assert done.returncode != 0 and "preflight failed; nothing was changed" in done.output
    assert "training" not in host.install_state()


def test_worker_addon_preflight_and_dry_run_change_nothing(installed: Host) -> None:
    before = installed.snapshot()
    calls_before, activate_before = installed.mutating_docker_calls(), activate_calls(installed)  # install's own calls
    done = enable_worker(installed, "--enable-training", "--preflight")
    assert done.returncode == 0, done.output
    assert "ok: worker: release files" in done.output
    assert "info: the worker secrets do not exist yet" in done.output
    done = enable_worker(installed, "--enable-training", "--dry-run")
    assert done.returncode == 0, done.output
    for part in ("--- add-on --enable-worker", "AEGIS_ACTIVATE_STACK=cloud", "compose.cloud-worker.yaml",
                 "always behind compose.cloud.yaml", "--start-worker", "--- add-on --enable-training",
                 "aegis_set_external_training", "NOT done here: the experimental_ml grant"):
        assert part in done.output, part
    assert (installed.snapshot() == before and installed.mutating_docker_calls() == calls_before
            and activate_calls(installed) == activate_before)
    assert "worker" not in installed.install_state()


def test_worker_addon_enables_prepare_worker_on_the_cloud_stack_only(installed: Host) -> None:
    secrets = installed.secrets()
    done = enable_worker(installed)
    assert done.returncode == 0, done.output[-4000:]
    assert "ADD-ON COMPLETE" in done.output and "VERIFY: all checks passed" in done.output
    # the activation script ran in order, always told to use the cloud stack
    calls = activate_calls(installed)
    assert [c.split(" stack=")[0] for c in calls] == ["activate --prepare", "activate --enable", "activate --enable --start-worker"]
    assert all(" stack=cloud " in c for c in calls)
    st = installed.fake_state()
    assert st["containers"]["aegis-ml-worker"]["running"] is True and st["worker_login"] is True
    env = (installed.project / ".env").read_text().splitlines()
    assert "AEGIS_ML_WORKER_ENABLED=true" in env
    key_id = next(line.split("=", 1)[1] for line in env if line.startswith("AEGIS_ML_SPLIT_KEY_ID="))
    assert re.fullmatch(r"[0-9a-f]{64}", key_id)
    recorded = installed.install_state()
    assert recorded["worker"] == "enabled" and recorded["worker_split_key_id"] == key_id and "training" not in recorded
    # the three base secrets are untouched; the two worker secrets are 0400
    assert installed.secrets() == secrets
    for name in ("worker_db_password", "ml_split_key"):
        assert stat.S_IMODE((installed.project / "secrets" / name).stat().st_mode) == 0o400
    # every compose call that knows the worker also knows the cloud overlay, loaded after it (no LAN port, no insecure cookie)
    worker_calls = [c for c in installed.calls("docker compose") if "compose.worker.yaml" in c]
    assert worker_calls
    for call in worker_calls:
        assert call.index("compose.worker.yaml") < call.index("compose.cloud.yaml") < call.index("compose.cloud-worker.yaml"), call
    assert not [c for c in installed.calls("docker compose") if " -f " in c and "compose.cloud.yaml" not in c]
    assert st["containers"]["aegis-api"]["worker_flag"] == "true"
    for check in ("ok: aegis-ml-worker healthy, restarts 0", "ok: worker: aegis-ml-worker on aegis-internal only",
                  "ok: worker: no egress from aegis-internal", "ok: worker: API enabled (AEGIS_ML_WORKER_ENABLED=true)",
                  "ok: worker: aegis_worker may log in", "ok: worker: the split key is not mounted into the API",
                  "ok: worker: secrets worker_db_password and ml_split_key are 0400", "ok: training off",
                  "ok: API cookies Secure", "ok: published ports: only aegis-edge", "ok: API version 0.16.2-working"):
        assert check in done.output, check
    assert "ok: LLM:" not in done.output                           # the LLM stays off unless asked for
    for name in ("worker_db_password", "ml_split_key"):
        value = (installed.project / "secrets" / name).read_text().strip()
        assert value not in installed.logs_text() + done.output, name
    _assert_no_secret_in(installed.logs_text() + done.output, installed)


def test_worker_addon_is_idempotent_and_survives_a_plain_rerun(installed: Host) -> None:
    assert enable_worker(installed).returncode == 0
    env, calls = (installed.project / ".env").read_bytes(), len(activate_calls(installed))
    again = enable_worker(installed)
    assert again.returncode == 0, again.output[-3000:]
    assert len(activate_calls(installed)) == calls                 # nothing was prepared, enabled or started twice
    assert (installed.project / ".env").read_bytes() == env
    plain = installed.install()                                    # the plain installer keeps the worker overlay and its .env
    assert "install kind: installed" in plain.output and "ok: worker: aegis-ml-worker on aegis-internal only" in plain.output
    assert "security checks v14_6b1, v14_6b2 and release checks v14_6b passed (worker LOGIN, any number of prepare jobs)" in plain.output
    assert enable_worker(installed, "--verify").returncode == 0
    assert installed.run("--verify").returncode == 0


@pytest.mark.parametrize(("fail", "message"), [
    ("activate:--prepare", "worker activation (--prepare) failed; nothing is enabled"),
    ("activate:--enable", "worker activation (--enable) failed; the script restored the disabled state"),
])
def test_worker_addon_failure_in_activation_records_nothing(installed: Host, fail: str, message: str) -> None:
    done = enable_worker(installed, FAKE_FAIL=fail)
    assert done.returncode != 0 and message in done.output and "diagnostic log:" in done.output
    assert "worker" not in installed.install_state()
    assert "aegis-ml-worker" not in installed.fake_state()["containers"]


def test_worker_addon_resumes_after_a_failed_worker_start(installed: Host) -> None:
    done = enable_worker(installed, FAKE_FAIL="activate:--enable --start-worker")
    assert done.returncode != 0 and "starting aegis-ml-worker failed" in done.output
    assert "worker" not in installed.install_state()
    assert "AEGIS_ML_WORKER_ENABLED=true" in (installed.project / ".env").read_text().splitlines()   # the API is already enabled
    # a plain run refuses to continue silently: the flag in .env is not the default one
    plain = installed.run()
    assert plain.returncode != 0 and "AEGIS_ML_WORKER_ENABLED is 'true', expected 'false'" in plain.output
    done = enable_worker(installed)
    assert done.returncode == 0, done.output[-3000:]
    assert "resuming --enable-worker" in done.output
    assert [c.split(" stack=")[0] for c in activate_calls(installed)] == [
        "activate --prepare", "activate --enable", "activate --enable --start-worker", "activate --enable --start-worker"]
    assert installed.install_state()["worker"] == "enabled"


@pytest.mark.parametrize(("fail", "failed"), [
    ("egress", "worker: no egress from aegis-internal"),
    ("on-wan:aegis-ml-worker", "worker: aegis-ml-worker on aegis-internal only"),
    ("worker-nologin", "worker: aegis_worker may log in"),
    ("split-key-in-api", "worker: the split key is not mounted into the API"),
    ("unhealthy:aegis-ml-worker", "aegis-ml-worker is not healthy"),
])
def test_worker_addon_verification_failures_are_reported(installed: Host, fail: str, failed: str) -> None:
    done = enable_worker(installed, FAKE_FAIL=fail)
    assert done.returncode != 0
    assert re.search(r"(FAIL: .*|STOP \[.*\]: .*)" + re.escape(failed), done.output), done.output[-3000:]


def test_worker_and_llm_together_use_both_overlays_in_order(installed: Host) -> None:
    load_llm_assets(installed)
    done = installed.run("--enable-llm", "--enable-worker", AEGIS_OLLAMA_IMAGE=OLLAMA_IMAGE,
                         AEGIS_TEST_ACTIVATE_SCRIPT=str(ACTIVATE_STUB))
    assert done.returncode == 0, done.output[-4000:]
    state = installed.install_state()
    assert state["llm"] == "enabled" and state["worker"] == "enabled"
    assert all(" llm=1 " in c for c in activate_calls(installed))   # the activation script keeps the LLM overlay
    calls = [c for c in installed.calls("docker compose") if "compose.cloud-worker.yaml" in c and "compose.cloud-llm.yaml" in c]
    assert calls and all(c.index("compose.cloud-worker.yaml") < c.index("compose.cloud-llm.yaml") for c in calls)
    st = installed.fake_state()
    assert st["containers"]["aegis-api"]["llm"] is True and st["containers"]["aegis-api"]["worker_flag"] == "true"


def test_training_addon_switches_flag_and_database_on_and_leaves_the_grant_to_the_operator(installed: Host) -> None:
    assert enable_worker(installed).returncode == 0
    done = installed.run("--enable-training")
    assert done.returncode == 0, done.output[-4000:]
    st = installed.fake_state()
    assert st["training_switch"] is True and "training-switch-on" in st["events"]
    assert "AEGIS_ML_EXTERNAL_TRAINING_ENABLED=true" in (installed.project / ".env").read_text().splitlines()
    assert installed.install_state()["training"] == "enabled"
    assert st["containers"]["aegis-api"]["training_flag"] == "true" and st["containers"]["aegis-ml-worker"]["training_flag"] == "true"
    for check in ("ok: training: server flag on for the API and the worker", "ok: training: the worker carries the same flag",
                  "ok: training: database switch on", "ok: worker: aegis-ml-worker on aegis-internal only",
                  "ok: worker: no egress from aegis-internal", "ok: API cookies Secure"):
        assert check in done.output, check
    assert "experimental_ml grant is still to be given by the operator" in done.output
    assert not any("aegis_grant_dataset_use" in c for c in installed.calls())   # the installer never grants the right
    # a plain re-run: the v14_6b checks assert ml_training_run = 0 and are skipped with a warning
    plain = installed.install()
    assert "the v14_6b security checks (ml_training_run = 0) are skipped" in plain.output
    assert installed.run("--verify").returncode == 0
    # asking for both together again is harmless
    again = installed.run("--enable-worker", "--enable-training", AEGIS_TEST_ACTIVATE_SCRIPT=str(ACTIVATE_STUB))
    assert again.returncode == 0, again.output[-3000:]


def test_training_addon_failure_keeps_it_unrecorded(installed: Host) -> None:
    assert enable_worker(installed).returncode == 0
    done = installed.run("--enable-training", FAKE_FAIL="training-switch")
    assert done.returncode != 0 and "did not enable the database switch" in done.output
    assert "training" not in installed.install_state()


def test_training_addon_resumes_after_a_failed_health_wait(installed: Host) -> None:
    assert enable_worker(installed).returncode == 0
    done = installed.run("--enable-training", FAKE_FAIL="unhealthy:aegis-ml-worker")
    assert done.returncode != 0 and "aegis-ml-worker is not healthy" in done.output
    recorded = installed.install_state()
    assert "training" not in recorded and "training_started" in recorded
    assert "AEGIS_ML_EXTERNAL_TRAINING_ENABLED=true" in (installed.project / ".env").read_text().splitlines()
    assert installed.fake_state()["training_switch"] is True                    # the half-done state a plain run would call drift
    # a plain re-run stops with a message that names the way on
    plain = installed.run()
    assert plain.returncode != 0 and "preflight failed; nothing was changed" in plain.output
    assert re.search(r"FAIL: add-on: an earlier --enable-training did not finish", plain.output), plain.output[-3000:]
    assert "run the installer again with --enable-training" in plain.output and "README_DEPLOY_CLOUD_DEMO.md section 12" in plain.output
    assert "training" not in installed.install_state()
    # the same flag again continues
    again = installed.run("--enable-training")
    assert again.returncode == 0, again.output[-3000:]
    assert "resuming --enable-training" in again.output and "ADD-ON COMPLETE" in again.output
    assert installed.install_state()["training"] == "enabled"
    st = installed.fake_state()
    assert st["events"].count("training-switch-on") == 1                        # the database switch is not set twice
    assert st["containers"]["aegis-api"]["training_flag"] == "true" and st["containers"]["aegis-ml-worker"]["training_flag"] == "true"
    assert st["containers"]["aegis-ml-worker"]["health"] == "healthy"
    assert installed.run("--verify").returncode == 0


def test_worker_addons_do_not_combine_with_certificate_or_ssh_steps(installed: Host) -> None:
    for flag in ("--enable-worker", "--enable-training"):
        done = installed.run(flag, "--harden-ssh")
        assert done.returncode != 0 and "do not combine" in done.output


# ------------------------------------------------------------------------- --upgrade
#
# A finished installation moves to a newer commit of the same history without a reinstall: the stack is
# verified, a backup is taken, the target is checked out, images are rebuilt, the target's migrations are
# applied, the containers are recreated with the recorded add-on overlays; a failure puts the previous
# images and checkout back. The stand is installed at a BASE commit whose installer lacks migration 0018
# (so the upgrade has a real migration to apply) and upgraded to a TARGET commit that carries the installer
# under test, a changed systemd timer and a new file. A third commit (SIDE) and a merge of both give a
# commit that is in main but is not a descendant of the target.

BACKUP_STUB = ROOT / "backend" / "tests" / "fixtures" / "cloud_install" / "backup_stub.sh"
API_TAG = "aegis-nexus-api:0.16.2-working"
FRONTEND_TAG = "aegis-nexus-frontend:0.12.1-working"
TIMER_FILE = "deploy/cloud/systemd/aegis-certbot-renew.timer"
UPGRADE_KEYS = ("upgrade_started", "upgrade_from", "upgrade_to", "upgrade_phase", "upgrade_backup",
                "upgrade_prev_image_commit", "upgrade_prev_image_api", "upgrade_prev_image_frontend",
                "upgrade_prev_tag_api", "upgrade_prev_tag_frontend", "upgrade_migrating", "upgrade_recreated")


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-c", "user.name=ci", "-c", "user.email=ci@example.invalid", "-c", "commit.gpgsign=false",
                           "-c", "core.hooksPath=/dev/null", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return done.stdout.strip()


class UpgradeSource:
    def __init__(self, path: Path, base: str, target: str, side: str, merge: str, base_installer: str) -> None:
        self.path, self.base, self.target, self.side, self.merge = path, base, target, side, merge
        self.base_installer = base_installer


@pytest.fixture(scope="module")
def upgrade_source(tmp_path_factory, real_docker) -> UpgradeSource:
    work = tmp_path_factory.mktemp("upgrade-source")
    src = work / "src"
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "-co", "--exclude-standard"],
                           capture_output=True, check=True).stdout.split(b"\0")
    for name in filter(None, (f.decode() for f in files)):
        source = ROOT / name
        if source.is_file() and not source.is_symlink():
            target = src / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    installer = src / "install_cloud_demo.sh"
    real = installer.read_text()
    older = re.sub(r'^  "0018_financial_parameters\.sql\|[^\n]*\n', "", real, flags=re.M).replace(',0017,0018"', ',0017"')
    assert "0018_financial_parameters.sql|v:0018" not in older and ",0017,0018" not in older.split("EXPECTED_REGISTRY=")[1][:200]
    _git(src, "init", "-q", "-b", "main")
    installer.write_text(older)
    _git(src, "add", "-A")
    _git(src, "commit", "-q", "-m", "base: installer without migration 0018")
    base = _git(src, "rev-parse", "HEAD")
    _git(src, "checkout", "-q", "-b", "target")
    installer.write_text(real)
    (src / "docs").mkdir(exist_ok=True)
    (src / "docs" / "upgrade-target.txt").write_text("target\n")
    timer = src / TIMER_FILE
    timer.write_text(timer.read_text() + "# changed by the target release\n")
    _git(src, "add", "-A")
    _git(src, "commit", "-q", "-m", "target")
    target = _git(src, "rev-parse", "HEAD")
    _git(src, "checkout", "-q", "-b", "side", base)
    installer.write_text(real)
    (src / "docs").mkdir(exist_ok=True)
    (src / "docs" / "upgrade-side.txt").write_text("side\n")
    _git(src, "add", "-A")
    _git(src, "commit", "-q", "-m", "side")
    side = _git(src, "rev-parse", "HEAD")
    _git(src, "checkout", "-q", "target")
    _git(src, "merge", "-q", "--no-edit", "side")
    merge = _git(src, "rev-parse", "HEAD")
    for name, sha in (("target", target), ("side", side), ("merge", merge)):
        _git(src, "update-ref", f"refs/aegis/{name}", sha)
    _git(src, "checkout", "-q", "main")
    _git(src, "branch", "-q", "-D", "target", "side")
    mirror = work / "source.git"
    subprocess.run(["git", "clone", "-q", "--mirror", str(src), str(mirror)], check=True)
    return UpgradeSource(mirror, base, target, side, merge, older)


class UpgradeRepo:
    """A private copy of the source repository whose main the test moves (refs/aegis/* are never cloned)."""

    def __init__(self, directory: Path, source: UpgradeSource) -> None:
        self.path = directory / "origin.git"
        subprocess.run(["git", "clone", "-q", "--mirror", str(source.path), str(self.path)], check=True)
        self.url = f"file://{self.path}"
        self.base, self.target, self.side, self.merge = source.base, source.target, source.side, source.merge
        self.base_installer = directory / "install_cloud_demo.base.sh"
        self.base_installer.write_text(source.base_installer)
        self.advance(self.base)

    def advance(self, sha: str) -> None:
        _git(self.path, "update-ref", "refs/heads/main", sha)


def _upgrade_host(tmp_path: Path, tmp_path_factory, source: UpgradeSource, real_docker: str, *, main: str, install: str) -> Host:
    repo = UpgradeRepo(tmp_path_factory.mktemp("origin"), source)
    repo.advance(getattr(repo, main))
    host = Host(tmp_path, (repo.url, getattr(repo, install)), real_docker)
    host.repo = repo
    host.env["AEGIS_BACKUP_ROOT"] = str(tmp_path / "backups")
    host.env["AEGIS_TEST_BACKUP_SCRIPT"] = str(BACKUP_STUB)
    return host


@pytest.fixture()
def old_stand(tmp_path, tmp_path_factory, upgrade_source, real_docker) -> Host:
    """A finished installation of BASE (made by the installer of BASE); main is still at BASE."""
    host = _upgrade_host(tmp_path, tmp_path_factory, upgrade_source, real_docker, main="base", install="base")
    host.installer = host.repo.base_installer
    host.install()
    return host


@pytest.fixture()
def stand(old_stand: Host) -> Host:
    """The same stand, with the target published on main."""
    old_stand.repo.advance(old_stand.repo.target)
    return old_stand


@pytest.fixture()
def merged_stand(tmp_path, tmp_path_factory, upgrade_source, real_docker) -> Host:
    """A finished installation of TARGET (real installer) whose main also holds SIDE (merged)."""
    host = _upgrade_host(tmp_path, tmp_path_factory, upgrade_source, real_docker, main="merge", install="target")
    host.install()
    return host


def upgrade(host: Host, *args: str, target: str | None = None, **env: str) -> subprocess.CompletedProcess[str]:
    """The installer under test (the one of the target commit) with --upgrade."""
    env = {"AEGIS_RELEASE_COMMIT": target or host.repo.target, **env}
    return host.run_script(INSTALLER, "--upgrade", *args, **env)


def head_of(host: Host) -> str:
    return _git(host.project, "rev-parse", "HEAD")


def stack(host: Host) -> dict[str, str]:
    st = host.fake_state()
    return {"api": st["images"][API_TAG], "frontend": st["images"][FRONTEND_TAG],
            "api_container": st["containers"]["aegis-api"]["image"],
            "frontend_container": st["containers"]["aegis-frontend"]["image"]}


def firewall_changes(host: Host) -> list[str]:
    return [c for c in host.calls("firewall-cmd") if "--add" in c or "--remove" in c or "--reload" in c]


def test_upgrade_preflight_and_dry_run_change_nothing(stand: Host) -> None:
    before, mutating = stand.snapshot(), stand.mutating_docker_calls()
    systemctl_before = stand.calls("systemctl")
    done = upgrade(stand, "--preflight")
    assert done.returncode == 0, done.output
    assert "installation state: upgrade" in done.output
    assert "ok: upgrade: repository: git ls-remote" in done.output and "is fetched during the upgrade" in done.output
    assert "ok: upgrade: deploy/cloud/backup.sh is in the installed checkout" in done.output
    assert "PREFLIGHT: all checks passed (nothing was changed)" in done.output
    plan = upgrade(stand, "--dry-run")
    assert plan.returncode == 0, plan.output
    for part in (f"from {stand.repo.base} to {stand.repo.target}", "verify the stack as installed BEFORE any change",
                 "backup: deploy/cloud/backup.sh", "compose build --pull api frontend", "forward only",
                 "DATABASE MIGRATIONS ARE NOT ROLLED BACK", "DRY-RUN: plan complete (nothing was changed)"):
        assert part in plan.output, part
    assert stand.snapshot() == before and stand.mutating_docker_calls() == mutating
    assert stand.calls("backup-stub") == [] and head_of(stand) == stand.repo.base
    assert stand.calls("systemctl") == systemctl_before
    assert "upgrade_started" not in stand.install_state()


def test_upgrade_moves_the_stand_and_keeps_everything_else(stand: Host) -> None:
    old = stack(stand)
    old_state = stand.install_state()
    env, secrets = (stand.project / ".env").read_bytes(), stand.secrets()
    firewall, calls = firewall_changes(stand), len(stand.calls())
    old_timer = (stand.systemd / "aegis-certbot-renew.timer").read_bytes()
    done = upgrade(stand)
    assert done.returncode == 0, done.output[-5000:]
    out = done.output
    for part in (f"install kind: upgrade ({stand.repo.base} -> {stand.repo.target})", "applying 0018_financial_parameters.sql",
                 "VERIFY: all checks passed", "UPGRADE COMPLETE", "backup: OK "):
        assert part in out, part
    state, st = stand.install_state(), stand.fake_state()
    assert state["completed"] == state["commit"] == state["image_commit"] == stand.repo.target
    assert state["release_previous"] == stand.repo.base
    assert not [k for k in UPGRADE_KEYS if k in state]
    assert state["upgrade_last_backup"].startswith(str(stand.tmp / "backups" / "aegis_cloud_stub_"))
    assert Path(state["upgrade_last_backup"]).is_dir() and state["upgrade_last_backup"] in out
    assert head_of(stand) == stand.repo.target
    # new images, recorded after the build, running in the recreated containers; the previous ones are kept
    new = stack(stand)
    assert state["image_api"] == new["api"] == new["api_container"] and new["api"] != old["api"]
    assert state["image_frontend"] == new["frontend"] == new["frontend_container"] and new["frontend"] != old["frontend"]
    assert st["images"][f"aegis-nexus-rollback/api:{stand.repo.base[:12]}"] == old["api"] == old_state["image_api"]
    assert st["images"][f"aegis-nexus-rollback/frontend:{stand.repo.base[:12]}"] == old["frontend"]
    # the migration of the target (and only that) was applied; the registry is the target's
    assert st["applied"][-1] == "0018_financial_parameters.sql" and st["applied"].count("0018_financial_parameters.sql") == 1
    assert ",".join(st["registry"]) == EXPECTED_REGISTRY
    # backup first, then the build
    new_calls = stand.calls()[calls:]
    first_backup = next(i for i, c in enumerate(new_calls) if c.startswith("backup-stub"))
    first_build = next(i for i, c in enumerate(new_calls) if c.startswith("docker compose") and " build " in c)
    assert first_backup < first_build
    assert f"state={stand.state}" in new_calls[first_backup] and f"project={stand.project}" in new_calls[first_backup]
    # what is kept
    assert (stand.project / ".env").read_bytes() == env and stand.secrets() == secrets
    assert firewall_changes(stand) == firewall and stand.calls("certbot") == []
    assert {n: c["running"] for n, c in st["containers"].items()} == {
        "aegis-postgres": True, "aegis-api": True, "aegis-frontend": True, "aegis-edge": True}
    # the unit of the target replaced the (unchanged) unit of the previous release; the timer was restarted
    new_timer = (stand.systemd / "aegis-certbot-renew.timer").read_bytes()
    assert new_timer == (stand.project / TIMER_FILE).read_bytes() and new_timer != old_timer
    assert "restart aegis-certbot-renew.timer" in st["events"] and st["units"]["enabled"] == ["aegis-certbot-renew.timer"]
    assert (stand.project / "docs" / "upgrade-target.txt").exists()
    # tracked files of the new tree are readable for the non-root container users
    assert stat.S_IMODE((stand.project / "docs" / "upgrade-target.txt").stat().st_mode) & 0o044 == 0o044
    _assert_no_secret_in(stand.logs_text() + out, stand)
    # --verify (as before) and a plain re-run of the target's installer are happy on the upgraded stand
    verify = stand.run_script(INSTALLER, "--verify", AEGIS_RELEASE_COMMIT=stand.repo.target)
    assert verify.returncode == 0 and "VERIFY: all checks passed" in verify.output, verify.output[-3000:]
    plain = stand.run_script(INSTALLER, AEGIS_RELEASE_COMMIT=stand.repo.target)
    assert plain.returncode == 0, plain.output[-3000:]
    assert "install kind: installed" in plain.output and "applied now: 0, already applied: 19" in plain.output
    assert "images verified against the install state" in plain.output
    assert stack(stand) == new


def test_upgrade_keeps_worker_training_and_llm_and_updates_their_images(old_stand: Host) -> None:
    load_llm_assets(old_stand)
    env = {"AEGIS_OLLAMA_IMAGE": OLLAMA_IMAGE, "AEGIS_TEST_ACTIVATE_SCRIPT": str(ACTIVATE_STUB)}
    assert old_stand.run("--enable-llm", "--enable-worker", **env).returncode == 0
    assert old_stand.run("--enable-training", **env).returncode == 0
    old_stand.repo.advance(old_stand.repo.target)
    old_api = old_stand.fake_state()["containers"]["aegis-api"]["image"]
    dotenv, calls = (old_stand.project / ".env").read_bytes(), len(old_stand.calls("docker compose"))
    done = upgrade(old_stand)
    assert done.returncode == 0, done.output[-5000:]
    assert "the v14_6b security checks (ml_training_run = 0) are skipped" in done.output
    state, st = old_stand.install_state(), old_stand.fake_state()
    assert (state["worker"], state["training"], state["llm"], state["llm_image"]) == ("enabled", "enabled", "enabled", OLLAMA_IMAGE)
    assert state["completed"] == old_stand.repo.target
    c = st["containers"]
    assert all(c[n]["running"] for n in ("aegis-api", "aegis-frontend", "aegis-edge", "aegis-ml-worker", "aegis-ollama"))
    assert c["aegis-api"]["image"] == c["aegis-ml-worker"]["image"] == state["image_api"] and state["image_api"] != old_api
    assert c["aegis-api"]["llm"] is True and c["aegis-ollama"]["tag"] == OLLAMA_IMAGE
    assert c["aegis-api"]["worker_flag"] == c["aegis-ml-worker"]["worker_flag"] == "true"
    assert c["aegis-api"]["training_flag"] == c["aegis-ml-worker"]["training_flag"] == "true"
    assert (old_stand.project / ".env").read_bytes() == dotenv and st["training_switch"] is True
    recreate = [c for c in old_stand.calls("docker compose")[calls:] if " up " in c]
    assert recreate and all("compose.cloud-worker.yaml" in c and "compose.cloud-llm.yaml" in c for c in recreate)
    assert any(" ml-worker" in c for c in recreate) and not any("compose.llm.yaml" in c.replace("compose.cloud-llm.yaml", "") for c in recreate)
    assert old_stand.run_script(INSTALLER, "--verify", AEGIS_RELEASE_COMMIT=old_stand.repo.target).returncode == 0


@pytest.mark.parametrize(("which", "message"), [
    ("base", "is older than the installed release"),
    ("side", "is not a descendant of the installed release"),
    ("target", "is the release that is installed already"),
])
def test_upgrade_refuses_same_older_and_unrelated_commits(merged_stand: Host, which: str, message: str) -> None:
    before, mutating, state = merged_stand.snapshot(), merged_stand.mutating_docker_calls(), merged_stand.install_state()
    target = getattr(merged_stand.repo, which)
    done = upgrade(merged_stand, "--preflight", target=target)
    assert done.returncode == 1 and "FAIL: installation state: conflict: " in done.output and message in done.output, done.output
    assert merged_stand.snapshot() == before
    done = upgrade(merged_stand, target=target)
    assert done.returncode != 0 and "preflight failed; nothing was changed" in done.output and message in done.output
    assert merged_stand.mutating_docker_calls() == mutating and merged_stand.install_state() == state
    assert merged_stand.calls("backup-stub") == [] and head_of(merged_stand) == merged_stand.repo.target


def test_upgrade_refuses_a_commit_that_is_not_in_main_after_the_fetch(stand: Host) -> None:
    state, calls = stand.install_state(), len(stand.calls())
    for target in (stand.repo.side, "0123456789abcdef0123456789abcdef01234567"):   # exists but not on main / does not exist
        done = upgrade(stand, target=target)
        assert done.returncode != 0 and "is not in the checkout (not in main of the repository?)" in done.output
        assert stand.install_state() == state and head_of(stand) == stand.repo.base
    assert stand.calls("backup-stub") == [] and not [c for c in stand.calls()[calls:] if " build " in c]


def test_upgrade_refuses_the_installer_of_another_commit(stand: Host) -> None:
    done = stand.run_script(stand.repo.base_installer, "--upgrade", AEGIS_RELEASE_COMMIT=stand.repo.target)
    assert done.returncode != 0 and f"differs from install_cloud_demo.sh in {stand.repo.target}" in done.output
    assert stand.calls("backup-stub") == [] and head_of(stand) == stand.repo.base
    assert "upgrade_started" not in stand.install_state()


def test_upgrade_refuses_an_unfinished_addon(stand: Host) -> None:
    with (stand.state / "cloud-install" / "state").open("a") as handle:
        handle.write("training_started=2026-01-01T00:00:00Z\n")
    done = upgrade(stand, "--preflight")
    assert done.returncode == 1 and "FAIL: add-on: an earlier --enable-training did not finish" in done.output
    done = upgrade(stand)
    assert done.returncode != 0 and "preflight failed; nothing was changed" in done.output
    assert stand.calls("backup-stub") == [] and head_of(stand) == stand.repo.base


def test_upgrade_needs_a_finished_installation(host: Host) -> None:
    host.install()
    state = host.state / "cloud-install" / "state"
    state.write_text("".join(line + "\n" for line in state.read_text().splitlines() if not line.startswith("completed=")))
    done = host.run_script(INSTALLER, "--upgrade", "--preflight")
    assert done.returncode == 1 and "no finished installation is recorded" in done.output


@pytest.mark.parametrize(("args", "message"), [
    (("--upgrade", "--enable-worker"), "--upgrade does not combine with --enable-*"),
    (("--upgrade", "--issue-certificate"), "--upgrade does not combine with --enable-*"),
    (("--upgrade", "--harden-ssh"), "--upgrade does not combine with --enable-*"),
    (("--upgrade", "--verify"), "run --verify on its own after the upgrade"),
    (("--rollback-upgrade",), "--rollback-upgrade is used together with --upgrade"),
])
def test_upgrade_flag_combinations_are_refused(host: Host, args: tuple[str, ...], message: str) -> None:
    done = host.run_script(INSTALLER, *args, AEGIS_ACME_EMAIL="ops@example.org")
    assert done.returncode != 0 and message in done.output
    assert host.calls() == []


def test_upgrade_stops_when_the_backup_fails_and_changes_nothing(stand: Host) -> None:
    state, old = stand.install_state(), stack(stand)
    builds = [c for c in stand.calls("docker compose") if " build " in c]
    done = upgrade(stand, FAKE_FAIL="backup")
    assert done.returncode != 0 and "the backup failed; nothing was changed" in done.output
    assert stand.install_state() == state and head_of(stand) == stand.repo.base and stack(stand) == old
    assert [c for c in stand.calls("docker compose") if " build " in c] == builds
    # the next run, with a working backup, goes through
    assert upgrade(stand).returncode == 0


def test_upgrade_refuses_a_drifted_systemd_unit_before_changing_anything(stand: Host) -> None:
    unit = stand.systemd / "aegis-certbot-renew.timer"
    unit.write_text(unit.read_text() + "# edited by hand\n")
    done = upgrade(stand)
    assert done.returncode != 0 and "differs from the release unit of both" in done.output
    assert stand.calls("backup-stub") == [] and "upgrade_started" not in stand.install_state() and head_of(stand) == stand.repo.base


def test_upgrade_reads_the_repository_from_the_checkout_when_no_url_is_given(stand: Host) -> None:
    done = upgrade(stand, "--preflight", AEGIS_REPO_URL="")
    assert done.returncode == 0 and f"git ls-remote {stand.url}" in done.output, done.output
    done = upgrade(stand, AEGIS_REPO_URL="")
    assert done.returncode == 0, done.output[-3000:]
    assert f"git fetch {stand.url} main" in done.output and stand.install_state()["completed"] == stand.repo.target


def test_upgrade_failure_in_the_build_puts_the_previous_release_back(stand: Host) -> None:
    old, state = stack(stand), stand.install_state()
    dotenv, secrets = (stand.project / ".env").read_bytes(), stand.secrets()
    done = upgrade(stand, FAKE_FAIL="build")
    out = done.output
    assert done.returncode != 0 and "image build failed" in out and "UPGRADE ROLLBACK to" in out
    assert f"rolled back: {stand.repo.base} is installed again and verifies" in out
    assert "the upgrade can be started again with the same command" in out
    after = stand.install_state()
    assert after["completed"] == after["commit"] == after["image_commit"] == stand.repo.base
    assert after["image_api"] == state["image_api"] and after["image_frontend"] == state["image_frontend"]
    assert not [k for k in UPGRADE_KEYS if k in after] and "upgrade_last_rollback" in after
    assert head_of(stand) == stand.repo.base and stack(stand) == old
    assert (stand.project / ".env").read_bytes() == dotenv and stand.secrets() == secrets
    assert "0018_financial_parameters.sql" not in stand.fake_state()["applied"]      # the build failed before the migration
    assert len(stand.calls("backup-stub")) == 1
    # resumable: the same command succeeds once the cause is gone (and takes a backup of its own)
    again = upgrade(stand)
    assert again.returncode == 0, again.output[-3000:]
    assert stand.install_state()["completed"] == stand.repo.target and len(stand.calls("backup-stub")) == 2


def test_upgrade_failure_in_the_final_verification_restores_images_and_says_migrations_stay(stand: Host) -> None:
    old = stack(stand)
    done = upgrade(stand, FAKE_FAIL="openapi")
    out = done.output
    assert done.returncode != 0 and "FAIL: OpenAPI digest" in out and "post-upgrade verification failed" in out
    assert f"rolled back: {stand.repo.base} is installed again and verifies" in out
    assert "database migrations cannot be rolled back" in out and str(stand.tmp / "backups" / "aegis_cloud_stub_") in out
    assert head_of(stand) == stand.repo.base and stack(stand) == old                 # tags and containers: the previous images
    state = stand.install_state()
    assert state["completed"] == state["image_commit"] == stand.repo.base and not [k for k in UPGRADE_KEYS if k in state]
    assert "0018" in stand.fake_state()["registry"]                                    # the database was not rolled back
    # the same command finishes it: the migration is already applied
    again = upgrade(stand)
    assert again.returncode == 0, again.output[-3000:]
    assert "applied now: 0, already applied: 19" in again.output
    assert stand.install_state()["completed"] == stand.repo.target and stack(stand)["api"] != old["api"]


def test_upgrade_failure_in_a_migration_rolls_back_to_the_previous_images(stand: Host) -> None:
    old = stack(stand)
    done = upgrade(stand, FAKE_FAIL="migration:0018")
    assert done.returncode != 0 and "migration 0018_financial_parameters.sql failed" in done.output
    assert f"rolled back: {stand.repo.base} is installed again and verifies" in done.output
    assert head_of(stand) == stand.repo.base and stack(stand) == old
    assert "database migrations cannot be rolled back" in done.output
    assert not [k for k in UPGRADE_KEYS if k in stand.install_state()]


def test_upgrade_that_cannot_roll_back_keeps_its_state_and_resumes(stand: Host) -> None:
    done = upgrade(stand, FAKE_FAIL="unhealthy:aegis-api")      # the new API never gets healthy, nor does the rolled-back one
    out = done.output
    assert done.returncode != 0 and "aegis-api is not healthy" in out and "CRITICAL: the previous release could not be put back" in out
    state = stand.install_state()
    assert state["upgrade_started"] and state["upgrade_phase"] == "recreating"
    assert (state["upgrade_from"], state["upgrade_to"]) == (stand.repo.base, stand.repo.target) and state["completed"] == stand.repo.base
    assert Path(state["upgrade_backup"]).is_dir()
    # a plain run and another target are refused with the way out
    plain = stand.run_script(INSTALLER, AEGIS_RELEASE_COMMIT=stand.repo.target)
    assert plain.returncode != 0 and "an upgrade from" in plain.output and "did not finish" in plain.output
    other = upgrade(stand, target=stand.repo.merge)
    assert other.returncode != 0 and f"an upgrade to {stand.repo.target} was started and did not finish" in other.output
    # the same command continues: no second backup, then the full verification
    again = upgrade(stand)
    assert again.returncode == 0, again.output[-3000:]
    assert "continuing the upgrade started" in again.output and "not repeated" in again.output
    assert len(stand.calls("backup-stub")) == 1
    state = stand.install_state()
    assert state["completed"] == stand.repo.target and not [k for k in UPGRADE_KEYS if k in state]


def test_upgrade_rollback_upgrade_puts_the_previous_release_back(stand: Host) -> None:
    old = stack(stand)
    assert upgrade(stand, FAKE_FAIL="unhealthy:aegis-api").returncode != 0
    nothing = upgrade(stand, "--rollback-upgrade", target=stand.repo.merge)
    assert nothing.returncode != 0 and "was started and did not finish" in nothing.output
    done = upgrade(stand, "--rollback-upgrade")
    assert done.returncode == 0, done.output[-3000:]
    assert "UPGRADE ROLLED BACK" in done.output and f"rolled back: {stand.repo.base} is installed again" in done.output
    state = stand.install_state()
    assert state["completed"] == stand.repo.base and not [k for k in UPGRADE_KEYS if k in state] and "upgrade_last_rollback" in state
    assert head_of(stand) == stand.repo.base and stack(stand) == old
    # nothing left to roll back
    again = upgrade(stand, "--rollback-upgrade")
    assert again.returncode != 0 and "nothing to roll back" in again.output
