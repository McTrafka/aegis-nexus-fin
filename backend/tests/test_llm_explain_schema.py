"""The explain output schema (Ollama grammar) enforces the arity of every template (no database, no model)."""

from __future__ import annotations

from itertools import product
import json
from typing import Any

import pytest

from aegis_nexus import llm_explain as le
from aegis_nexus.llm_explain import LlmExplainError, build_facts, explain, validate_statements

from test_llm_explain import DOCUMENT, NAMES, SERVICES, answer, facts
from test_llm_explain_financial import det_doc, fin_facts, mc_doc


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
                     chat=lambda url, model, text, timeout, **kw: raw).result
    assert len(result["statements"]) == 4 and all(s["text"] for s in result["statements"])


# ------------------------------------------------------------------ per-request schema built from the facts
def _branches(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {b["properties"]["template"]["const"]: b["properties"]["fact_ids"]
            for b in schema["properties"]["statements"]["items"]["anyOf"]}


def _accepted(raw_facts: list[dict[str, Any]], template: str, ids: list[str]) -> bool:
    try:
        validate_statements(answer((template, ids)), raw_facts)
    except LlmExplainError:
        return False
    return True


def test_schema_from_monte_carlo_facts_classic() -> None:
    schema = le.build_output_schema(facts())
    branches = _branches(schema)
    assert set(branches) == set(le.TEMPLATES)
    assert branches["mode_meaning"]["items"]["enum"] == ["F-MODE"]
    assert branches["low_tail"]["items"]["enum"] == ["F-P05", "F-P10"]
    assert branches["no_impact_share"] == {"anyOf": [{"const": ["F-ZERO", "F-ITER"]}]}
    pairs = [c["const"] for c in branches["typical_and_tail"]["anyOf"]]
    assert ["F-P50", "F-P95"] in pairs and ["F-P95", "F-P50"] not in pairs and len(pairs) == 10
    assert all(f.startswith("F-ASSET-") for f in branches["asset_affected"]["items"]["enum"])
    assert all(f.startswith("F-SERVICE-") for f in branches["service_affected"]["items"]["enum"])
    assert schema["properties"]["statements"]["maxItems"] == le.MAX_STATEMENTS


def test_schema_from_deterministic_facts_drops_templates_without_facts() -> None:
    deterministic = build_facts({**DOCUMENT, "parameter_set": {"mode": "deterministic"}, "monte_carlo": None}, NAMES, SERVICES)
    branches = _branches(le.build_output_schema(deterministic))
    assert not {"typical_and_tail", "low_tail", "no_impact_share"} & set(branches)
    assert {"mode_meaning", "overall_impact", "asset_affected"} <= set(branches)


def test_schema_from_financial_facts_both_modes() -> None:
    mc = le.build_output_schema(fin_facts(mc_doc()))
    branches = _branches(mc)
    assert branches["financial_mean"]["items"]["enum"] == ["F-FIN-MEAN"]
    assert [c["const"] for c in branches["financial_typical_and_tail"]["anyOf"]] == [
        ["F-FIN-P50", "F-FIN-P90"], ["F-FIN-P50", "F-FIN-P95"], ["F-FIN-P90", "F-FIN-P95"]]
    assert branches["financial_total"]["items"]["enum"] == ["F-FIN-TOTAL"]
    assert all(f.startswith("F-FIN-SERVICE-") for f in branches["service_loss"]["items"]["enum"])
    assert all(f.startswith("F-FIN-NOTE-") for f in branches["financial_note"]["items"]["enum"])
    assert mc["properties"]["statements"]["maxItems"] == le.MAX_STATEMENTS_FIN
    det = _branches(le.build_output_schema(fin_facts(det_doc())))
    assert "financial_mean" not in det and "financial_typical_and_tail" not in det and "financial_total" in det


def test_schema_rejects_wrong_order_and_wrong_kind_ids() -> None:
    schema = le.build_output_schema(facts())
    assert _matches(schema, _statement("typical_and_tail", ["F-P50", "F-P95"]))
    assert not _matches(schema, _statement("typical_and_tail", ["F-P95", "F-P50"]))
    assert not _matches(schema, _statement("typical_and_tail", ["F-P50", "F-P50"]))
    assert not _matches(schema, _statement("asset_affected", ["F-SERVICE-01"]))
    assert not _matches(schema, _statement("service_affected", ["F-ASSET-01"]))
    assert not _matches(schema, _statement("asset_affected", ["F-ASSET-99"]))
    assert not _matches(schema, _statement("no_impact_share", ["F-ITER", "F-ZERO"]))
    assert not _matches(schema, _statement("financial_note", ["F-MODE"]))
    fin = le.build_output_schema(fin_facts(mc_doc()))
    assert not _matches(fin, _statement("financial_typical_and_tail", ["F-FIN-P95", "F-FIN-P50"]))
    assert not _matches(fin, _statement("financial_note", ["F-FIN-SERVICE-01"]))
    assert not _matches(fin, _statement("service_loss", ["F-FIN-NOTE-data_loss_not_calculated"]))
    assert not _matches(fin, _statement("financial_mean", ["F-FIN-P50"]))


def test_no_usable_template_falls_back_to_the_static_schema() -> None:
    assert le.build_output_schema([{"fact_id": "F-X", "kind": "unknown"}]) == le.OUTPUT_SCHEMA


@pytest.mark.parametrize("name", ["classic_mc", "classic_det", "fin_mc", "fin_det"])
def test_schema_and_validator_agree_on_every_single_statement(name: str) -> None:
    """Exhaustive over every template and every id combination of the fact set: a statement is valid under
    the schema exactly when the validator accepts it (the schema is sound and complete for one statement)."""
    fact_set = {
        "classic_mc": facts(),
        "classic_det": build_facts({**DOCUMENT, "parameter_set": {"mode": "deterministic"}, "monte_carlo": None}, NAMES, SERVICES),
        "fin_mc": fin_facts(mc_doc()),
        "fin_det": fin_facts(det_doc()),
    }[name]
    schema = le.build_output_schema(fact_set)
    templates = le.FIN_TEMPLATES if le.is_financial(fact_set) else le.TEMPLATES
    ids = [f["fact_id"] for f in fact_set] + ["F-UNKNOWN"]
    checked = valid = 0
    for template, kinds in templates.items():
        for combo in product(ids, repeat=len(kinds)):
            by_schema = _matches(schema, _statement(template, list(combo)))
            by_validator = _accepted(fact_set, template, list(combo))
            assert by_schema == by_validator, (template, combo)
            checked += 1
            valid += by_schema
    assert checked > 50 and valid >= 5
