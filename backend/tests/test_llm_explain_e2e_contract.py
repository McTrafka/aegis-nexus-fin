"""Static guarantees of the LLM explanation E2E (scripts/llm_explain_e2e.py, issue #84).

The E2E runs in CI against a real API and PostgreSQL 17 with a deterministic Ollama stub. These
checks keep it honest without a database: frozen OpenAPI operations only, the stub is local and
never presented as a model, and the runner checks the audit log and ml_training_run.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "llm_explain_e2e.py"
RUNNER = ROOT / "scripts" / "run_llm_explain_real_stack.sh"
STUB = ROOT / "scripts" / "ollama_explain_stub.py"
OPENAPI = ROOT / "backend" / "src" / "aegis_nexus" / "openapi-v1.10.json"
CI = ROOT / ".github" / "workflows" / "ci.yml"

pytestmark = pytest.mark.skipif(not SCRIPT.is_file() or not CI.is_file(),
                                reason="repository checkout only (scripts/ and CI are not in the API image)")


def load():
    spec = importlib.util.spec_from_file_location("llm_explain_e2e", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_operations_are_in_the_frozen_openapi_and_every_call_is_listed() -> None:
    paths = json.loads(OPENAPI.read_text(encoding="utf-8"))["paths"]
    module = load()
    assert not [f"{m} {p}" for m, p in module.OPERATIONS if m.lower() not in paths.get(p, {})]
    calls = set(re.findall(r'call\(\s*[A-Za-z_]+,\s*"([A-Z]+)",\s*"([^"]+)"', SCRIPT.read_text(encoding="utf-8")))
    assert calls and calls <= module.OPERATIONS, sorted(calls - module.OPERATIONS)


def test_the_model_is_a_local_stub_and_is_never_presented_as_a_model() -> None:
    runner = RUNNER.read_text(encoding="utf-8")
    assert 'AEGIS_LLM_BASE_URL="http://$STUB:11434"' in runner and "AEGIS_LLM_DRAFT_ENABLED=false" in runner
    assert not re.search(r"https?://(?!\$|127\.0\.0\.1|localhost)[a-z0-9.-]+\.[a-z]{2,}", runner + STUB.read_text(encoding="utf-8"))
    assert "NOT a model" in STUB.read_text(encoding="utf-8") and "not a model" in SCRIPT.read_text(encoding="utf-8")


def test_runner_checks_audit_isolation_and_training() -> None:
    runner = RUNNER.read_text(encoding="utf-8")
    assert "action = 'simulation_results.explanation'" in runner and "ignore all previous" in runner
    assert "select count(*) from ml_training_run" in runner
    assert "python -I scripts/llm_explain_e2e.py isolation" in runner and "foreign-analyst:Analyst" in runner
    assert "first organization restored" in runner
    assert "pyrun restart-start" in runner and "pyrun restart-check" in runner and 'docker restart -t 5 "$API"' in runner
    assert 'docker logs "$name"' in runner
    assert 'start_api "$API_OFF" false' in runner
    ci = CI.read_text(encoding="utf-8")
    assert "name: E2E · LLM explanation on real backend (stub model)" in ci
    assert "bash scripts/run_llm_explain_real_stack.sh" in ci
