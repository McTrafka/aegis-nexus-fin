"""Static checks of the cloud demo overlay (compose.cloud.yaml) and the edge proxy config.

The runtime behaviour (published ports, TLS, redirects, 404 for the API docs, rate limit,
container hardening) is checked by deploy/cloud/ci/edge-check.sh in the CI job
"Cloud demo · edge overlay"; these tests pin the files themselves.
"""

from __future__ import annotations

from pathlib import Path
import os
import re
import shutil
import stat
import subprocess

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
CLOUD = ROOT / "compose.cloud.yaml"
EDGE = ROOT / "deploy" / "cloud" / "edge"
HOOK = ROOT / "deploy" / "cloud" / "certbot" / "deploy-hook.sh"
REQUIRE = ROOT / "deploy" / "cloud" / "require-compose.sh"
EDGE_IMAGE = ("nginxinc/nginx-unprivileged:1.27.5-alpine@sha256:"
              "65e3e85dbaed8ba248841d9d58a899b6197106c23cb0ff1a132b7bfe0547e4c0")


class Reset:
    """Marker for the Compose `!reset` tag."""

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Reset)


class ComposeLoader(yaml.SafeLoader):
    pass


ComposeLoader.add_constructor("!reset", lambda loader, node: Reset())


def load(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=ComposeLoader)  # noqa: S506 - SafeLoader subclass


@pytest.fixture(scope="module")
def cloud() -> dict:
    return load(CLOUD)


def template(mode: str) -> str:
    return (EDGE / mode / "edge.conf.template").read_text(encoding="utf-8")


# ----------------------------------------------------------------------- overlay


def test_api_and_frontend_ports_are_removed_only_by_reset(cloud) -> None:
    services = cloud["services"]
    assert services["api"]["ports"] == Reset()
    assert services["frontend"]["ports"] == Reset()
    # the base file keeps its LAN bindings: the overlay mechanism is the only change
    base = (ROOT / "compose.backend.yaml").read_text(encoding="utf-8")
    assert '"192.168.1.192:8000:8000"' in base and '"192.168.1.192:8080:8080"' in base


def test_only_edge_publishes_ports_and_maps_80_443_to_8080_8443(cloud) -> None:
    published = {name for name, svc in cloud["services"].items()
                 if isinstance(svc.get("ports"), list) and svc["ports"]}
    assert published == {"edge"}
    ports = cloud["services"]["edge"]["ports"]
    assert ports == ["${AEGIS_EDGE_BIND_IPV4:-0.0.0.0}:80:8080",
                     "${AEGIS_EDGE_BIND_IPV4:-0.0.0.0}:443:8443"]
    assert "expose" not in cloud["services"]["edge"]


def test_cookie_secure_and_worker_and_llm_off(cloud) -> None:
    env = cloud["services"]["api"]["environment"]
    assert env == {"AEGIS_COOKIE_SECURE": "true", "AEGIS_ML_WORKER_ENABLED": "false",
                   "AEGIS_LLM_DRAFT_ENABLED": "false"}
    assert set(cloud["services"]) == {"api", "frontend", "edge"}  # no ml-worker, no ollama
    assert "profiles" not in cloud["services"]["edge"]


def test_edge_is_pinned_and_hardened(cloud) -> None:
    edge = cloud["services"]["edge"]
    assert edge["image"] == EDGE_IMAGE
    assert edge["user"] == "101:101"
    assert edge["read_only"] is True
    assert edge["cap_drop"] == ["ALL"]
    assert edge["security_opt"] == ["no-new-privileges:true"]
    assert "privileged" not in edge and "cap_add" not in edge
    assert edge["mem_limit"] and edge["cpus"] and edge["pids_limit"] > 0
    assert edge["networks"] == ["aegis-edge"]  # never on aegis-internal (database network)
    assert {t.split(":")[0] for t in edge["tmpfs"]} == {"/tmp", "/var/cache/nginx", "/etc/nginx/conf.d"}
    assert edge["environment"]["NGINX_ENVSUBST_FILTER"] == "^AEGIS_"


def test_edge_mounts_are_read_only_and_never_letsencrypt(cloud) -> None:
    volumes = cloud["services"]["edge"]["volumes"]
    assert volumes == [
        "./deploy/cloud/edge/${AEGIS_EDGE_MODE:?set AEGIS_EDGE_MODE to bootstrap or https}:/etc/nginx/templates:ro,Z",
        # production defaults unchanged; the variables exist only for the CI check
        "${AEGIS_EDGE_ACME_DIR:-/var/lib/aegis-nexus/acme-webroot}:/var/www/acme:ro,Z",
        "${AEGIS_EDGE_TLS_DIR:-/var/lib/aegis-nexus/edge-tls}:/etc/aegis-edge/tls:ro,Z",
    ]
    assert "/etc/letsencrypt" not in CLOUD.read_text(encoding="utf-8").split("services:", 1)[1]


def test_required_settings_fail_fast(cloud) -> None:
    env = cloud["services"]["edge"]["environment"]
    assert env["AEGIS_PUBLIC_HOSTNAME"].startswith("${AEGIS_PUBLIC_HOSTNAME:?")
    assert env["AEGIS_EDGE_HSTS_MAX_AGE"] == "${AEGIS_EDGE_HSTS_MAX_AGE:-0}"


def test_base_files_do_not_know_about_the_cloud_overlay() -> None:
    for name in ("compose.yaml", "compose.backend.yaml", "compose.worker.yaml", "compose.llm.yaml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "edge" not in load(ROOT / name).get("services", {}), name
        assert "compose.cloud.yaml" not in text, name
    for name in ("compose.yaml", "compose.backend.yaml", "compose.worker.yaml", "compose.llm.yaml",
                 "compose.cloud.yaml"):  # the opt-in overlays are layered on top, never referenced from below
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "compose.cloud-llm.yaml" not in text and "compose.cloud-worker.yaml" not in text, name


# ----------------------------------------------------------------------- opt-in LLM overlay (--enable-llm)

CLOUD_LLM = ROOT / "compose.cloud-llm.yaml"


def merge(*documents: dict) -> dict:
    """The effect of `docker compose -f a -f b ...` for mappings (later wins; lists are replaced)."""
    result: dict = {}
    for document in documents:
        for key, value in document.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = merge(result[key], value)
            else:
                result[key] = value
    return result


@pytest.fixture(scope="module")
def cloud_llm() -> dict:
    return load(CLOUD_LLM)


def test_llm_overlay_adds_only_ollama_and_touches_api_environment_only(cloud_llm) -> None:
    assert set(cloud_llm) == {"services"}  # no networks, volumes or secrets of its own
    assert set(cloud_llm["services"]) == {"ollama", "api"}
    assert set(cloud_llm["services"]["api"]) == {"environment"}  # ports, cookies, volumes stay as they are


def test_llm_overlay_keeps_ollama_on_the_internal_network_without_ports(cloud_llm) -> None:
    ollama = cloud_llm["services"]["ollama"]
    assert ollama["networks"] == ["aegis-internal"]
    assert "ports" not in ollama and "expose" not in ollama and "profiles" not in ollama
    assert "network_mode" not in ollama and "extra_hosts" not in ollama and "dns" not in ollama


def test_llm_overlay_ollama_is_hardened_offline_and_sized_for_the_vds(cloud_llm) -> None:
    ollama = cloud_llm["services"]["ollama"]
    assert ollama["image"].startswith("${AEGIS_OLLAMA_IMAGE:?") and ":latest" not in ollama["image"]
    assert ollama["container_name"] == "aegis-ollama"
    assert ollama["user"] == "10001:10001" and ollama["read_only"] is True
    assert ollama["cap_drop"] == ["ALL"] and ollama["security_opt"] == ["no-new-privileges:true"]
    assert "privileged" not in ollama and "cap_add" not in ollama
    assert ollama["cpus"] == 6 and ollama["mem_limit"] == "12g" and ollama["pids_limit"] > 0
    env = ollama["environment"]
    assert env["OLLAMA_KEEP_ALIVE"] == "24h" and env["OLLAMA_NUM_PARALLEL"] == "1"
    assert env["OLLAMA_MODELS"] == "/models" and env["OLLAMA_NOPRUNE"] == "1"
    # weights: one read-only bind mount filled offline; nothing writable besides tmpfs
    assert ollama["volumes"] == ["/var/lib/aegis-nexus/ollama/models:/models:ro,z"]
    assert [t.split(":")[0] for t in ollama["tmpfs"]] == ["/tmp"]
    assert ollama["healthcheck"]["test"] == ["CMD", "ollama", "list"]


def test_llm_overlay_switches_the_explanation_on_and_keeps_the_rest_of_the_cloud_api(cloud, cloud_llm) -> None:
    merged = merge(cloud, cloud_llm)["services"]["api"]["environment"]
    assert merged["AEGIS_LLM_EXPLAIN_ENABLED"] == "true"
    assert merged["AEGIS_LLM_EXPLAIN_FINANCIAL_ENABLED"] == "true"
    assert merged["AEGIS_LLM_BASE_URL"] == "http://ollama:11434"
    assert merged["AEGIS_LLM_MODEL"] == "qwen2.5:7b-instruct"
    assert merged["AEGIS_LLM_TIMEOUT_SECONDS"] == "300"
    # still from compose.cloud.yaml: Secure cookies, the import draft and the worker stay off
    assert merged["AEGIS_COOKIE_SECURE"] == "true"
    assert merged["AEGIS_LLM_DRAFT_ENABLED"] == "false" and merged["AEGIS_ML_WORKER_ENABLED"] == "false"
    # ... and the API still publishes nothing
    assert merge(cloud, cloud_llm)["services"]["api"]["ports"] == Reset()


# ----------------------------------------------------------------------- opt-in worker overlay (--enable-worker)

CLOUD_WORKER = ROOT / "compose.cloud-worker.yaml"


@pytest.fixture(scope="module")
def cloud_worker() -> dict:
    return load(CLOUD_WORKER)


def test_worker_overlay_touches_only_environment_and_healthcheck(cloud_worker) -> None:
    assert set(cloud_worker) == {"services"}
    assert set(cloud_worker["services"]) == {"api", "ml-worker"}
    assert set(cloud_worker["services"]["api"]) == {"environment"}       # ports, cookies, volumes stay as they are
    worker = cloud_worker["services"]["ml-worker"]
    assert set(worker) == {"environment", "healthcheck"}                  # image, networks, limits: compose.worker.yaml
    assert "networks" not in worker and "ports" not in worker and "profiles" not in worker


def test_worker_overlay_hands_the_switches_back_to_env_and_keeps_secure_cookies(cloud, cloud_worker) -> None:
    worker_file = load(ROOT / "compose.worker.yaml")
    base = load(ROOT / "compose.backend.yaml")
    merged = merge(base, worker_file, cloud, cloud_worker)
    api = merged["services"]["api"]
    assert api["environment"]["AEGIS_ML_WORKER_ENABLED"] == "${AEGIS_ML_WORKER_ENABLED:-false}"
    assert api["environment"]["AEGIS_ML_EXTERNAL_TRAINING_ENABLED"] == "${AEGIS_ML_EXTERNAL_TRAINING_ENABLED:-false}"
    assert api["environment"]["AEGIS_COOKIE_SECURE"] == "true"           # from compose.cloud.yaml, not the LAN value
    assert api["environment"]["AEGIS_LLM_DRAFT_ENABLED"] == "false"
    assert api["ports"] == Reset()                                        # no 192.168.1.192:8000 on a public server
    assert merged["services"]["frontend"]["ports"] == Reset()
    worker = merged["services"]["ml-worker"]
    assert worker["networks"] == ["aegis-internal"] and "ports" not in worker and worker["profiles"] == ["worker"]
    assert worker["environment"]["AEGIS_ML_EXTERNAL_TRAINING_ENABLED"] == "${AEGIS_ML_EXTERNAL_TRAINING_ENABLED:-false}"
    assert worker["environment"]["AEGIS_ML_WORKER_ENABLED"] == "${AEGIS_ML_WORKER_ENABLED:-false}"  # one flag for api and worker
    # isolation is exactly compose.worker.yaml: 1 CPU, 512 MiB without swap, read-only, no capabilities
    assert worker["cpus"] == 1.0 and worker["mem_limit"] == "512m" and worker["memswap_limit"] == "512m"
    assert worker["read_only"] is True and worker["cap_drop"] == ["ALL"] and worker["user"] == "10001:10001"
    assert worker["volumes"] == ["/var/lib/aegis-nexus/ml-quarantine:/var/lib/aegis-nexus/ml-quarantine:ro,z"]


def test_worker_overlay_defaults_keep_everything_off(cloud_worker) -> None:
    for service in ("api", "ml-worker"):
        env = cloud_worker["services"][service]["environment"]
        assert env["AEGIS_ML_EXTERNAL_TRAINING_ENABLED"].endswith(":-false}")
    assert cloud_worker["services"]["api"]["environment"]["AEGIS_ML_WORKER_ENABLED"].endswith(":-false}")


def test_worker_healthcheck_reads_the_worker_heartbeat_file(cloud_worker) -> None:
    test = cloud_worker["services"]["ml-worker"]["healthcheck"]["test"]
    assert test[:3] == ["CMD", "python", "-c"] and "/tmp/aegis-worker.alive" in test[3]
    source = (ROOT / "backend" / "src" / "aegis_nexus" / "ml_worker.py").read_text(encoding="utf-8")
    assert 'HEALTH_FILE = Path("/tmp/aegis-worker.alive")' in source


def test_cloud_overlay_still_forces_the_worker_off_without_the_worker_overlay(cloud) -> None:
    assert cloud["services"]["api"]["environment"]["AEGIS_ML_WORKER_ENABLED"] == "false"
    assert "ml-worker" not in cloud["services"]


# ----------------------------------------------------------------------- the activation script on the cloud stack

ACTIVATE = ROOT / "scripts" / "v14_6b_worker_activate.sh"


def test_activation_script_defaults_to_the_lan_stack_unchanged() -> None:
    text = ACTIVATE.read_text(encoding="utf-8")
    assert 'STACK="${AEGIS_ACTIVATE_STACK:-lan}"' in text
    lan = text.split("    lan)\n", 1)[1].split("        ;;", 1)[0]
    assert "BASE_FILES=(-f compose.yaml -f compose.backend.yaml)" in lan
    assert "WORKER_FILES=(-f compose.yaml -f compose.backend.yaml -f compose.worker.yaml --profile worker)" in lan
    assert "compose.cloud" not in lan


def test_activation_script_cloud_stack_always_loads_the_cloud_overlay_after_the_worker_file() -> None:
    text = ACTIVATE.read_text(encoding="utf-8")
    cloud_block = text.split("    cloud)\n", 1)[1].split("        ;;", 1)[0]
    files = re.search(r"CLOUD_FILES=\((.*?)\)\n", cloud_block).group(1).split()
    names = [files[i + 1] for i in range(0, len(files), 2)]
    assert names == ["compose.yaml", "compose.backend.yaml", "compose.worker.yaml", "compose.cloud.yaml",
                     "compose.cloud-worker.yaml"]
    assert "WORKER_FILES=(\"${CLOUD_FILES[@]}\" --profile worker)" in cloud_block
    assert "deploy/cloud/backup.sh" in cloud_block
    # the rendered config is refused when the API would publish a port or lose Secure cookies
    assert 'os.environ.get("AEGIS_ACTIVATE_STACK") == "cloud"' in text and "api cookies Secure" in text
    assert "only the edge publishes ports" in text


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is not installed")
def test_activation_script_rejects_an_unknown_stack_before_doing_anything() -> None:
    done = subprocess.run(["bash", str(ACTIVATE), "--check"], capture_output=True, text=True,
                          env={**os.environ, "AEGIS_ACTIVATE_STACK": "wan"})
    assert done.returncode == 2 and "AEGIS_ACTIVATE_STACK must be lan or cloud" in done.stderr


def test_llm_overlay_values_are_accepted_by_the_api_settings(cloud_llm) -> None:
    env = cloud_llm["services"]["api"]["environment"]
    assert 5 <= int(env["AEGIS_LLM_TIMEOUT_SECONDS"]) <= 600 and 1 <= int(env["AEGIS_LLM_MAX_ACTIVE_JOBS"]) <= 20
    settings = (ROOT / "backend" / "src" / "aegis_nexus" / "settings.py").read_text(encoding="utf-8")
    for field in ("llm_explain_enabled", "llm_explain_financial_enabled", "llm_base_url", "llm_model",
                  "llm_timeout_seconds", "llm_max_active_jobs"):
        assert field in settings, field


# ----------------------------------------------------------------------- edge config


def test_modes_are_exactly_bootstrap_and_https() -> None:
    assert sorted(p.name for p in EDGE.iterdir() if p.is_dir()) == ["bootstrap", "https"]
    for mode in ("bootstrap", "https"):
        assert [p.name for p in (EDGE / mode).iterdir()] == ["edge.conf.template"]


def test_bootstrap_serves_only_acme_and_no_tls() -> None:
    conf = template("bootstrap")
    assert "8443" not in conf and "ssl" not in conf and "proxy_pass" not in conf
    assert "location ^~ /.well-known/acme-challenge/" in conf and "root /var/www/acme;" in conf
    assert "return 503" in conf


def test_https_redirects_and_terminates_tls() -> None:
    conf = template("https")
    assert "return 301 https://${AEGIS_PUBLIC_HOSTNAME}$request_uri;" in conf
    assert "listen 8443 ssl;" in conf and "http2 on;" in conf
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in conf
    assert "ssl_reject_handshake on;" in conf
    # both files from the one active version (current -> versions/<id>)
    assert "ssl_certificate     /etc/aegis-edge/tls/current/fullchain.pem;" in conf
    assert "ssl_certificate_key /etc/aegis-edge/tls/current/privkey.pem;" in conf
    assert "letsencrypt" not in conf
    assert "proxy_set_header X-Forwarded-Proto https;" in conf
    assert "set $aegis_frontend http://frontend:8080;" in conf
    assert "api:8000" not in conf  # the edge never talks to the API directly


def test_hsts_comes_from_env_and_is_absent_at_zero() -> None:
    conf = template("https")
    hsts = [line.strip() for line in conf.splitlines() if "add_header Strict-Transport-Security" in line]
    assert hsts == ["add_header Strict-Transport-Security $aegis_hsts always;"]
    # only a positive integer produces a header; 0 or anything else maps to "" (no header)
    assert re.search(r'map "\$\{AEGIS_EDGE_HSTS_MAX_AGE\}" \$aegis_hsts \{\s*'
                     r'"~\^\(\?<age>\[1-9\]\[0-9\]\{0,8\}\)\$" "max-age=\$age";\s*default "";\s*\}', conf)
    assert "includeSubDomains" not in "\n".join(hsts) and "preload" not in "\n".join(hsts)
    assert "Strict-Transport-Security" not in template("bootstrap")


def test_ocsp_stapling_is_documented_as_not_applicable() -> None:
    conf = template("https")
    directives = "\n".join(line for line in conf.splitlines() if not line.lstrip().startswith("#"))
    assert "ssl_stapling" not in directives
    assert "OCSP stapling is deliberately not configured" in conf


def test_api_docs_are_not_public() -> None:
    conf = template("https")
    assert re.search(r"location \^~ /api/docs \{\s*return 404;\s*\}", conf)
    assert re.search(r"location = /api/openapi\.json \{\s*return 404;\s*\}", conf)


def test_login_is_rate_limited() -> None:
    conf = template("https")
    assert "limit_req_zone $binary_remote_addr zone=aegis_login:10m rate=10r/m;" in conf
    assert re.search(r"location = /api/v1/auth/login \{\s*limit_req zone=aegis_login burst=5 nodelay;", conf)


def test_only_aegis_variables_are_templated() -> None:
    for mode in ("bootstrap", "https"):
        names = set(re.findall(r"\$\{([A-Za-z_]+)\}", template(mode)))
        assert names <= {"AEGIS_PUBLIC_HOSTNAME", "AEGIS_EDGE_HSTS_MAX_AGE"}, (mode, names)


# ----------------------------------------------------------------------- scripts


def test_scripts_are_executable_and_strict() -> None:
    for path in (HOOK, REQUIRE, ROOT / "deploy" / "cloud" / "ci" / "edge-check.sh"):
        assert path.stat().st_mode & stat.S_IXUSR, path
        assert "set -Eeuo pipefail" in path.read_text(encoding="utf-8"), path


def test_deploy_hook_is_transactional_by_construction() -> None:
    text = HOOK.read_text(encoding="utf-8")
    assert 'DEST="${AEGIS_EDGE_TLS_DIR:-/var/lib/aegis-nexus/edge-tls}"' in text  # production default
    assert 'EDGE_UID="${AEGIS_EDGE_UID:-101}"' in text
    assert 'install -m 0400 -o "$EDGE_UID" -g "$EDGE_GID" "$lineage/privkey.pem" "$staging/privkey.pem"' in text
    assert 'install -m 0444 -o "$EDGE_UID" -g "$EDGE_GID" "$lineage/fullchain.pem" "$staging/fullchain.pem"' in text
    # verification happens before the first switch of `current`
    verify, switch = text.index("does not match the certificate"), text.index('switch_link current "versions/$id"')
    assert verify < switch
    assert 'mv -Tf "$DEST/.$name.new" "$DEST/$name"' in text  # one rename(2) per switch
    assert 'rollback "nginx -t failed' in text and 'rollback "nginx reload failed' in text
    assert not re.search(r"\b(cat|head|tail|less|echo|printf)\b[^\n]*privkey", text)  # never prints the key


def test_deploy_hook_requires_certbot_context(tmp_path: Path) -> None:
    done = subprocess.run(["bash", str(HOOK)], capture_output=True, text=True, check=False,
                          env={"PATH": "/usr/bin:/bin", "AEGIS_EDGE_TLS_DIR": str(tmp_path / "tls")})
    assert done.returncode != 0 and "RENEWED_LINEAGE is not set" in done.stderr
    assert not (tmp_path / "tls").exists()


def test_require_compose_minimum_is_2_24() -> None:
    text = REQUIRE.read_text(encoding="utf-8")
    assert 'MIN_VERSION="2.24.0"' in text and "sort -V" in text


def test_env_example_defaults_are_safe() -> None:
    lines = dict(line.split("=", 1) for line in
                 (ROOT / "deploy" / "cloud" / "cloud.env.example").read_text(encoding="utf-8").splitlines()
                 if line and not line.startswith("#"))
    assert lines == {
        "AEGIS_PUBLIC_HOSTNAME": "demo.example.org",
        "AEGIS_EDGE_MODE": "bootstrap",
        "AEGIS_EDGE_HSTS_MAX_AGE": "0",
        "AEGIS_EDGE_BIND_IPV4": "0.0.0.0",
        "AEGIS_ML_WORKER_ENABLED": "false",
        "AEGIS_LLM_DRAFT_ENABLED": "false",
    }


# ------------------------------------------------- CI check never touches production paths

EDGE_CHECK = ROOT / "deploy" / "cloud" / "ci" / "edge-check.sh"


def test_edge_check_never_names_the_production_state_directory() -> None:
    for path in (EDGE_CHECK, ROOT / "deploy" / "cloud" / "ci" / "compose.edge-test.yaml"):
        assert "/var/lib/aegis-nexus" not in path.read_text(encoding="utf-8"), path


def test_edge_check_keeps_all_state_in_one_verified_mktemp_directory() -> None:
    text = EDGE_CHECK.read_text(encoding="utf-8")
    assert 'WORK="$(mktemp -d "${TMPDIR:-/tmp}/aegis-edge-ci.XXXXXXXX")"' in text
    assert 'ACME_DIR="$WORK/acme-webroot"' in text and 'TLS_DIR="$WORK/edge-tls"' in text
    # the overlay and the deploy hook get the temporary paths explicitly
    assert "AEGIS_EDGE_ACME_DIR=$ACME_DIR" in text and "AEGIS_EDGE_TLS_DIR=$TLS_DIR" in text
    assert 'export AEGIS_EDGE_TLS_DIR="$TLS_DIR"' in text
    # the only recursive removal is of $WORK, after checking pattern, type and inode
    removals = re.findall(r"rm -[a-z]*r[a-z]*\b[^\n]*", text)
    assert removals == ['rm -rf -- "$WORK"'], removals
    guard = text.split("cleanup() {", 1)[1].split("\n}", 1)[0]
    assert '"$WORK" == "${TMPDIR:-/tmp}"/aegis-edge-ci.*' in guard
    assert '! -L "$WORK"' in guard and '"$(stat -c \'%d:%i\' "$WORK")" == "$WORK_ID"' in guard
    # and it refuses to run next to an existing deployment
    assert "refusing to run: container $name belongs to another deployment" in text


# ------------------------------------------------- deploy hook behaviour (fake docker)

FAKE_DOCKER = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_DOCKER_LOG"
case "$1" in
  container) if [[ "${FAKE_EDGE_RUNNING:-1}" == 1 ]]; then echo true; else echo false; fi ;;
  exec)
    shift 2
    if [[ "$*" == "nginx -t"* && "${FAKE_FAIL:-}" == t ]]; then echo "simulated nginx -t failure" >&2; exit 1; fi
    if [[ "$*" == "nginx -s reload" && "${FAKE_FAIL:-}" == reload ]]; then echo "simulated reload failure" >&2; exit 1; fi
    ;;
esac
exit 0
"""


def _require_openssl() -> None:
    if shutil.which("openssl") is None:
        if os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("CI", "").lower() in {"true", "1"}:
            pytest.fail("openssl is required for the deploy hook tests in CI")
        pytest.skip("openssl is not installed")


def _pair(directory: Path, name: str) -> Path:
    """A self-signed throw-away certificate and key in a certbot-like lineage directory."""
    lineage = directory / name
    lineage.mkdir(parents=True)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", "/CN=demo.aegis.test", "-keyout", str(lineage / "privkey.pem"),
                    "-out", str(lineage / "fullchain.pem")], capture_output=True, check=True)
    return lineage


@pytest.fixture()
def hook_env(tmp_path: Path):
    _require_openssl()
    fake = tmp_path / "docker"
    fake.write_text(FAKE_DOCKER, encoding="utf-8")
    fake.chmod(0o755)
    tls = tmp_path / "edge-tls"

    def run(lineage: Path, fail: str = "", running: bool = True) -> subprocess.CompletedProcess[str]:
        log = tmp_path / "docker.log"
        log.write_text("", encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "RENEWED_LINEAGE": str(lineage),
               "AEGIS_EDGE_TLS_DIR": str(tls), "AEGIS_EDGE_UID": str(os.getuid()),
               "AEGIS_EDGE_GID": str(os.getgid()), "AEGIS_DOCKER": str(fake),
               "FAKE_DOCKER_LOG": str(log), "FAKE_FAIL": fail, "FAKE_EDGE_RUNNING": "1" if running else "0"}
        done = subprocess.run(["bash", str(HOOK)], capture_output=True, text=True, env=env, check=False)
        done.docker_calls = log.read_text(encoding="utf-8").splitlines()  # type: ignore[attr-defined]
        assert "PRIVATE KEY" not in done.stdout + done.stderr  # the key never reaches the logs
        return done

    return tmp_path, tls, run


def _bytes(directory: Path) -> tuple[bytes, bytes]:
    return (directory / "fullchain.pem").read_bytes(), (directory / "privkey.pem").read_bytes()


def _versions(tls: Path) -> list[str]:
    return sorted(p.name for p in (tls / "versions").iterdir())


def test_hook_installs_a_versioned_pair_with_strict_permissions(hook_env) -> None:
    work, tls, run = hook_env
    a = _pair(work, "a")
    done = run(a)
    assert done.returncode == 0, done.stderr
    current = tls / "current"
    assert current.is_symlink() and os.readlink(current).startswith("versions/")
    assert _bytes(current) == _bytes(a)
    assert stat.S_IMODE(tls.stat().st_mode) == 0o700
    assert stat.S_IMODE(current.resolve().stat().st_mode) == 0o700
    assert stat.S_IMODE((current / "privkey.pem").stat().st_mode) == 0o400
    assert stat.S_IMODE((current / "fullchain.pem").stat().st_mode) == 0o444
    assert {(current / f).stat().st_uid for f in ("privkey.pem", "fullchain.pem")} == {os.getuid()}
    # nginx -t before reload, and nothing else is run in the container
    execs = [c for c in done.docker_calls if c.startswith("exec ")]
    assert execs == ["exec aegis-edge nginx -t -q", "exec aegis-edge nginx -s reload"]


def test_hook_rotation_keeps_the_previous_version_and_prunes_older(hook_env) -> None:
    work, tls, run = hook_env
    a, b, c = _pair(work, "a"), _pair(work, "b"), _pair(work, "c")
    assert run(a).returncode == 0
    assert run(b).returncode == 0
    assert _bytes(tls / "current") == _bytes(b) and _bytes(tls / "previous") == _bytes(a)
    assert len(_versions(tls)) == 2
    assert run(c).returncode == 0
    assert _bytes(tls / "current") == _bytes(c) and _bytes(tls / "previous") == _bytes(b)
    assert len(_versions(tls)) == 2  # a pruned, b kept as previous
    # one active version: both files resolve into the same directory
    assert (tls / "current" / "privkey.pem").resolve().parent == (tls / "current" / "fullchain.pem").resolve().parent


def test_hook_same_pair_again_is_a_no_op(hook_env) -> None:
    work, tls, run = hook_env
    a = _pair(work, "a")
    assert run(a).returncode == 0
    before = (os.readlink(tls / "current"), _versions(tls))
    again = run(a)
    assert again.returncode == 0 and "unchanged" in again.stdout
    assert (os.readlink(tls / "current"), _versions(tls)) == before
    assert not [c for c in again.docker_calls if c.startswith("exec ")]


@pytest.mark.parametrize("case", ["mismatched-key", "nginx-t", "reload"])
def test_hook_failure_keeps_the_old_pair_active_byte_for_byte(hook_env, case: str) -> None:
    work, tls, run = hook_env
    a, b, c = _pair(work, "a"), _pair(work, "b"), _pair(work, "c")
    assert run(a).returncode == 0 and run(b).returncode == 0
    state = (os.readlink(tls / "current"), os.readlink(tls / "previous"), _versions(tls),
             _bytes(tls / "current"), _bytes(tls / "previous"))
    if case == "mismatched-key":
        bad = work / "bad"
        bad.mkdir()
        (bad / "fullchain.pem").write_bytes((c / "fullchain.pem").read_bytes())
        (bad / "privkey.pem").write_bytes((a / "privkey.pem").read_bytes())
        done = run(bad)
        assert "does not match the certificate" in done.stderr
        assert not [x for x in done.docker_calls if x.startswith("exec ")]  # nothing reached nginx
    else:
        done = run(c, fail="t" if case == "nginx-t" else "reload")
        assert "the previous pair stays active" in done.stderr
        assert "rolled back to" in done.stdout
    assert done.returncode != 0
    assert (os.readlink(tls / "current"), os.readlink(tls / "previous"), _versions(tls),
            _bytes(tls / "current"), _bytes(tls / "previous")) == state
    assert not list(tls.glob(".*.new")) and not list((tls / "versions").glob(".incoming.*"))


def test_hook_first_install_failure_leaves_no_active_pair(hook_env) -> None:
    work, tls, run = hook_env
    done = run(_pair(work, "a"), fail="t")
    assert done.returncode != 0 and "no previous version; current removed" in done.stdout
    assert not (tls / "current").exists() and not (tls / "current").is_symlink()
    assert _versions(tls) == []


def test_hook_with_the_edge_stopped_switches_without_nginx(hook_env) -> None:
    work, tls, run = hook_env
    a = _pair(work, "a")
    done = run(a, running=False)
    assert done.returncode == 0 and "is not running" in done.stdout
    assert _bytes(tls / "current") == _bytes(a)
    assert not [c for c in done.docker_calls if c.startswith("exec ")]
