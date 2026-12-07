"""Static release checks for V14 deployment configuration (compose, nginx, installer)."""

from pathlib import Path
import re

import pytest


ROOT = Path(__file__).resolve().parents[2]
yaml = pytest.importorskip("yaml")


def compose() -> dict:
    return yaml.safe_load((ROOT / "compose.backend.yaml").read_text(encoding="utf-8"))


def test_release_versions_and_image_tags() -> None:
    services = compose()["services"]
    assert services["api"]["image"] == "aegis-nexus-api:0.16.2-working"
    assert services["api"]["environment"]["AEGIS_APP_VERSION"] == "0.16.2-working"
    assert services["frontend"]["image"] == "aegis-nexus-frontend:0.11.2-working"
    package = (ROOT / "frontend" / "package.json").read_text(encoding="utf-8")
    assert '"version": "0.11.2-working"' in package
    assert "contract/openapi-0.23.0-working.json" in package


@pytest.mark.parametrize("name", ["api", "frontend"])
def test_container_hardening(name: str) -> None:
    service = compose()["services"][name]
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in service["security_opt"]
    assert service["init"] is True
    assert service["mem_limit"] and service["pids_limit"] and service["cpus"]
    assert "healthcheck" in service
    for port in service["ports"]:
        assert re.match(r"^\d+\.\d+\.\d+\.\d+:\d+:\d+$", port), "ports must bind to an explicit address"


def test_quarantine_and_fingerprint_key_are_mounted_safely() -> None:
    api = compose()["services"]["api"]
    # Shared label :z since V14.6b Stage 2C (C0.6): the read-only prepare worker mounts it too.
    assert "/var/lib/aegis-nexus/ml-quarantine:/var/lib/aegis-nexus/ml-quarantine:z" in api["volumes"]
    assert api["environment"]["AEGIS_ML_FINGERPRINT_KEY_FILE"] == "/run/secrets/ml_fingerprint_key"
    assert "ml_fingerprint_key" in api["secrets"]
    assert compose()["secrets"]["ml_fingerprint_key"]["file"] == "./secrets/ml_fingerprint_key"
    assert re.search(r"^/?secrets/?$", (ROOT / ".gitignore").read_text(encoding="utf-8"), re.M)


def test_frontend_nginx_security_headers() -> None:
    config = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "server_tokens off;" in config
    for header in (
        "Content-Security-Policy",
        "X-Content-Type-Options",
        "Referrer-Policy",
        "X-Frame-Options",
        "Permissions-Policy",
    ):
        assert f"add_header {header}" in config
        assert f"proxy_hide_header {header};" in config
    assert "frame-ancestors 'none'" in config and "'unsafe-inline'" not in config
    # Location blocks must not use add_header, which would drop the server-level set.
    for block in re.findall(r"location [^{]+\{([^}]*)\}", config):
        assert "add_header" not in block


def test_installer_and_smoke_are_present_and_strict() -> None:
    installer = (ROOT / "install_v14.sh").read_text(encoding="utf-8")
    smoke = (ROOT / "scripts" / "run_v14_external_dataset_smoke.sh").read_text(encoding="utf-8")
    assert installer.startswith("#!/usr/bin/env bash\nset -Eeuo pipefail")
    assert smoke.startswith("#!/usr/bin/env bash\nset -Eeuo pipefail")
    for migration in (
        "0005_external_ml_dataset_foundation.sql",
        "0006_external_dataset_validation_jobs.sql",
        "0007_dataset_privacy_quality_provenance.sql",
        "0008_external_dataset_approval.sql",
    ):
        assert migration in installer
    for earlier in ("0001_foundation", "0002_simulation", "0003_risk_response.sql", "0004_migration"):
        assert f"apply_migration {earlier}" not in installer
    for step in ("git status --porcelain", "aegis_backup.sh", "aegis_restore_verify.sh", "rollback_runtime"):
        assert step in installer
    for secret_output in ("set -x", "echo \"$PASSWORD", "cat \"$PROJECT_DIR/secrets"):
        assert secret_output not in installer and secret_output not in smoke


def test_server_tests_use_image_packages() -> None:
    script = (ROOT / "scripts" / "run_v14_server_tests.sh").read_text(encoding="utf-8")
    installer = (ROOT / "install_v14.sh").read_text(encoding="utf-8")
    assert 'scripts/run_v14_server_tests.sh" "$EXPECTED_API_IMAGE" "$TEST_TREE"' in installer
    assert "docker run" not in installer.split('section "SERVER TESTS"')[1].split('section "MIGRATIONS')[0]
    # Runtime packages must come from the image: only test-only extras are installed.
    assert '-r /src/backend/requirements-dev.txt' not in script
    assert '--constraint /src/backend/requirements-resolved.txt' in script
    assert 'grep -vE "^[[:space:]]*(-r|#|$)"' in script
    assert "PYTHONPATH=/app/src:/tmp/testdeps" in script
    # Executable isolated test tmpfs (PR #25); native modules still come from the image.
    assert "--tmpfs /tmp:rw,exec,nosuid,nodev,size=256m,mode=1777" in script
    assert '-name "*.so"' in script
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "bash scripts/run_v14_server_tests.sh aegis-nexus-backend:ci" in workflow


def test_selinux_check_follows_docker_daemon_support() -> None:
    installer = (ROOT / "install_v14.sh").read_text(encoding="utf-8")
    assert '"$DOCKER_SECURITY_OPTIONS" == *name=selinux*' in installer
    hardening = installer.split('echo "--- container hardening ---"')[1].split('section "RESTORE VERIFICATION"')[0]
    # Labels are enforced only when Docker applies them; otherwise a visible warning.
    assert 'if [[ "$DOCKER_SELINUX" == "1" ]]; then' in hardening
    assert "container_file_t" in hardening and "container_t" in hardening
    assert "WARNING: SELinux label check skipped" in hardening
