"""The explain output schema (Ollama grammar) enforces the arity of every template (no database, no model)."""

from __future__ import annotations

import json
from typing import Any

from aegis_nexus import llm_explain as le
from aegis_nexus.llm_explain import explain

from test_llm_explain import answer, facts


def _matches(schema: dict[str, Any], value: Any) -> bool:
    """Tiny JSON-schema matcher for the keywords the explain schema uses (jsonschema is not a dependency)."""
    if "anyOf" in schema:
        return any(_matches(branch, value) for branch in schema["anyOf"])
    if "const" in schema and value != schema["const"]:
        return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict) or any(key not in value for key in schema.get("required", [])):
            return False
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False and set(value) - set(props):
            return False
        return all(_matches(props[key], item) for key, item in value.items() if key in props)
    if kind == "array":
        if not isinstance(value, list) or not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value)):
            return False
        return all(_matches(schema["items"], item) for item in value)
    if kind == "string" and not isinstance(value, str):
        return False
    return True


def _statement(template: str, ids: list[str]) -> dict[str, Any]:
    return {"statements": [{"template": template, "fact_ids": ids}]}


def test_schema_has_one_branch_per_template_with_exact_arity() -> None:
    for schema, templates in ((le.OUTPUT_SCHEMA, le.TEMPLATES), (le.FIN_OUTPUT_SCHEMA, le.FIN_TEMPLATES)):
        branches = schema["properties"]["statements"]["items"]["anyOf"]
        assert [b["properties"]["template"]["const"] for b in branches] == sorted(templates)
        for branch in branches:
            ids = branch["properties"]["fact_ids"]
            arity = len(templates[branch["properties"]["template"]["const"]])
            assert ids["minItems"] == ids["maxItems"] == arity
    static = {b["properties"]["template"]["const"]: b["properties"]["fact_ids"]["items"]
              for b in le.FIN_OUTPUT_SCHEMA["properties"]["statements"]["items"]["anyOf"]}
    assert static["low_tail"]["enum"] == ["F-P05", "F-P10"] and static["financial_mean"]["enum"] == ["F-FIN-MEAN"]
    assert static["financial_typical_and_tail"]["enum"] == ["F-FIN-P50", "F-FIN-P90", "F-FIN-P95"]
    assert "enum" not in static["asset_affected"]


def test_schema_rejects_the_observed_wrong_arity_statements() -> None:
    for schema in (le.OUTPUT_SCHEMA, le.FIN_OUTPUT_SCHEMA):
        assert not _matches(schema, _statement("asset_affected", ["F-ASSET-01", "F-ASSET-02"]))
        assert not _matches(schema, _statement("service_affected", ["F-SERVICE-01", "F-SERVICE-02"]))
        assert not _matches(schema, _statement("typical_and_tail", ["F-P50"]))
        assert not _matches(schema, _statement("low_tail", ["F-P50"]))
        assert not _matches(schema, _statement("mode_meaning", ["F-MODE", "F-IMPACT"]))
        assert _matches(schema, _statement("asset_affected", ["F-ASSET-01"]))
        assert _matches(schema, _statement("typical_and_tail", ["F-P50", "F-P95"]))
        assert _matches(schema, _statement("no_impact_share", ["F-ZERO", "F-ITER"]))
    assert not _matches(le.OUTPUT_SCHEMA, _statement("financial_total", ["F-FIN-TOTAL"]))
    assert _matches(le.FIN_OUTPUT_SCHEMA, _statement("financial_total", ["F-FIN-TOTAL"]))
    assert not _matches(le.FIN_OUTPUT_SCHEMA, _statement("financial_mean", ["F-FIN-P50"]))
    assert not _matches(le.FIN_OUTPUT_SCHEMA, _statement("financial_typical_and_tail", ["F-FIN-P50"]))


def test_multi_statement_answer_valid_under_schema_and_validator() -> None:
    raw = answer(("overall_impact", ["F-IMPACT"]), ("asset_affected", ["F-ASSET-01"]), ("asset_affected", ["F-ASSET-02"]),
                 ("service_affected", ["F-SERVICE-01"]))
    assert _matches(le.OUTPUT_SCHEMA, json.loads(raw))
    result = explain(facts(), base_url="http://ollama:11434", llm_model="stub", timeout_seconds=5,
                     chat=lambda url, model, text, timeout: raw).result
    assert len(result["statements"]) == 4 and all(s["text"] for s in result["statements"])
