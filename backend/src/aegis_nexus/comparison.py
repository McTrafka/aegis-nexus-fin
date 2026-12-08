from __future__ import annotations

from decimal import Decimal
from typing import Any


COMPARISON_SCHEMA_VERSION = "1.0"
COMPARISON_METHOD_VERSION = "PAIRED-SEED-1.0"


def _decimal(value: Any) -> Decimal:
    return Decimal(str(value))


def _delta(before: Any, after: Any) -> Decimal:
    return _decimal(before) - _decimal(after)


def compare_results(
    *,
    baseline_run_id: str,
    treated_run_id: str,
    baseline: dict[str, Any],
    treated: dict[str, Any],
    financial: dict[str, Any] | None = None,
) -> dict[str, Any]:
    baseline_score = _decimal(baseline["impact_score"])
    treated_score = _decimal(treated["impact_score"])
    reduction = baseline_score - treated_score
    relative = (
        reduction / baseline_score * Decimal("100")
        if baseline_score != 0
        else Decimal("0")
    )

    baseline_quantiles = (baseline.get("monte_carlo") or {}).get("quantiles") or {}
    treated_quantiles = (treated.get("monte_carlo") or {}).get("quantiles") or {}
    quantile_reduction = {
        key: _delta(baseline_quantiles[key], treated_quantiles[key])
        for key in ("p50", "p90", "p95")
        if key in baseline_quantiles and key in treated_quantiles
    }

    baseline_services = {
        item["service_id"]: item for item in baseline.get("service_results", [])
    }
    treated_services = {
        item["service_id"]: item for item in treated.get("service_results", [])
    }
    service_deltas = [
        {
            "service_id": service_id,
            "availability_change": _decimal(treated_services[service_id]["availability"])
            - _decimal(item["availability"]),
            "impact_reduction": _delta(
                item["service_impact"], treated_services[service_id]["service_impact"]
            ),
        }
        for service_id, item in sorted(baseline_services.items())
        if service_id in treated_services
    ]

    baseline_components = {
        item["component_id"]: item for item in baseline.get("component_results", [])
    }
    treated_components = {
        item["component_id"]: item for item in treated.get("component_results", [])
    }
    component_deltas = [
        {
            "component_id": component_id,
            "failure_frequency_reduction": _delta(
                item["failure_frequency"],
                treated_components[component_id]["failure_frequency"],
            ),
        }
        for component_id, item in sorted(baseline_components.items())
        if component_id in treated_components
    ]

    return {
        "schema_version": COMPARISON_SCHEMA_VERSION,
        "method_version": COMPARISON_METHOD_VERSION,
        "paired": True,
        "synthetic_only": True,
        "baseline_run_id": baseline_run_id,
        "treated_run_id": treated_run_id,
        "control_set": treated.get("control_set"),
        "impact_score": {
            "baseline": baseline_score,
            "treated": treated_score,
            "absolute_reduction": reduction,
            "relative_reduction_percent": relative.quantize(Decimal("0.000001")),
            "improved": reduction > 0,
        },
        "quantile_reduction": quantile_reduction,
        "service_deltas": service_deltas,
        "component_deltas": component_deltas,
        "assumptions": [
            "baseline and treated runs use identical immutable inputs and master seed",
            "positive reduction means the treated result has lower simulated impact",
            "comparison is synthetic-only",
        ],
        # 0.23.0 (FIN-1.0 section 5): ALE reduction / ROSI, calculated by financial.comparison_financial.
        "financial": financial,
    }
