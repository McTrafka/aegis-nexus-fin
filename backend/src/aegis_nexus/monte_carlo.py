from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
import random
from typing import Any, Callable

from aegis_nexus.simulation_engine import run_deterministic
from aegis_nexus.simulation_foundation import MonteCarloPlan


ProgressCallback = Callable[[int, int], bool]
IterationObserver = Callable[[dict[str, Any]], None]


class MonteCarloCancelled(Exception):
    """Raised when a caller requests cancellation between iterations."""


def _decimal(value: Any, default: str = "0") -> Decimal:
    if value is None:
        return Decimal(default)
    return Decimal(str(value))


def _probability(value: Any, default: str = "1") -> float:
    return float(max(Decimal("0"), min(Decimal("1"), _decimal(value, default))))


def _quantile(values: list[Decimal], fraction: Decimal) -> Decimal:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = fraction * Decimal(len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - Decimal(lower)
    return ordered[lower] * (Decimal("1") - weight) + ordered[upper] * weight


def _mean(values: list[Decimal]) -> Decimal:
    return sum(values, Decimal("0")) / Decimal(len(values))


def _confidence_interval(values: list[Decimal]) -> dict[str, Decimal]:
    average = _mean(values)
    if len(values) == 1:
        return {"level": Decimal("0.95"), "lower": average, "upper": average}
    variance = sum(((value - average) ** 2 for value in values), Decimal("0")) / Decimal(
        len(values) - 1
    )
    margin = Decimal("1.96") * (variance / Decimal(len(values))).sqrt()
    return {
        "level": Decimal("0.95"),
        "lower": max(Decimal("0"), average - margin),
        "upper": min(Decimal("100"), average + margin),
    }


def _sample_inputs(
    *,
    rng: random.Random,
    seeds: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    common_causes: list[dict[str, Any]],
    common_cause_targets: list[dict[str, Any]],
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    sampled_seeds = [
        item
        for item in seeds
        if rng.random() < _probability(item.get("initial_failure_probability"), "1")
    ]

    sampled_dependencies: list[dict[str, Any]] = []
    for dependency in dependencies:
        effective = _decimal(dependency.get("weight"), "1") * _decimal(
            dependency.get("propagation_probability"), "1"
        )
        if rng.random() < _probability(effective):
            sampled_dependencies.append(
                {**dependency, "weight": Decimal("1"), "propagation_probability": Decimal("1")}
            )

    targets_by_event: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for target in common_cause_targets:
        targets_by_event[target["common_cause_event_id"]].append(target)

    sampled_causes: list[dict[str, Any]] = []
    sampled_targets: list[dict[str, Any]] = []
    for event in common_causes:
        if rng.random() >= _probability(event.get("conditional_probability"), "1"):
            continue
        hits = [
            target
            for target in targets_by_event[event["id"]]
            if rng.random() < _probability(event["shock_strength"])
        ]
        if hits:
            sampled_causes.append({**event, "conditional_probability": Decimal("1")})
            sampled_targets.extend(hits)

    return sampled_seeds, sampled_dependencies, sampled_causes, sampled_targets


def run_monte_carlo(
    *,
    master_seed: int,
    iterations: int,
    components: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    seeds: list[dict[str, Any]],
    recoveries: list[dict[str, Any]],
    services: list[dict[str, Any]],
    service_components: list[dict[str, Any]],
    common_causes: list[dict[str, Any]],
    common_cause_targets: list[dict[str, Any]],
    redundancy_groups: list[dict[str, Any]],
    redundancy_members: list[dict[str, Any]],
    max_steps: int,
    step_duration_minutes: Decimal,
    progress_callback: ProgressCallback | None = None,
    iteration_observer: IterationObserver | None = None,
) -> dict[str, Any]:
    plan = MonteCarloPlan(master_seed=master_seed, iterations=iterations)
    results: list[dict[str, Any]] = []

    for index in range(iterations):
        iteration_seed = plan.iteration_seed(index)
        rng = random.Random(iteration_seed)
        sampled = _sample_inputs(
            rng=rng,
            seeds=seeds,
            dependencies=dependencies,
            common_causes=common_causes,
            common_cause_targets=common_cause_targets,
        )
        result = run_deterministic(
            components=components,
            dependencies=sampled[1],
            seeds=sampled[0],
            recoveries=recoveries,
            services=services,
            service_components=service_components,
            common_causes=sampled[2],
            common_cause_targets=sampled[3],
            redundancy_groups=redundancy_groups,
            redundancy_members=redundancy_members,
            max_steps=max_steps,
            step_duration_minutes=step_duration_minutes,
            propagation_threshold=Decimal("0.5"),
        )
        results.append(result)
        if iteration_observer is not None:
            iteration_observer(result)
        if progress_callback is not None and not progress_callback(index + 1, iterations):
            raise MonteCarloCancelled

    # The per-iteration IMPACT-1.0 impact_score (already rounded to 6 decimals by
    # run_deterministic) is the one value both the quantiles and the zero-impact share use.
    scores = [_decimal(item["impact_score"]) for item in results]
    zero_impact_iterations = sum(1 for score in scores if score == 0)
    quantiles = {
        "p05": _quantile(scores, Decimal("0.05")).quantize(Decimal("0.000001")),
        "p10": _quantile(scores, Decimal("0.10")).quantize(Decimal("0.000001")),
        "p50": _quantile(scores, Decimal("0.50")).quantize(Decimal("0.000001")),
        "p90": _quantile(scores, Decimal("0.90")).quantize(Decimal("0.000001")),
        "p95": _quantile(scores, Decimal("0.95")).quantize(Decimal("0.000001")),
    }
    interval = {
        key: value.quantize(Decimal("0.000001"))
        for key, value in _confidence_interval(scores).items()
    }
    average_score = _mean(scores).quantize(Decimal("0.000001"))
    representative = min(results, key=lambda item: abs(_decimal(item["impact_score"]) - quantiles["p50"]))

    component_runs: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for result in results:
        for item in result["component_results"]:
            component_runs[item["component_id"]].append(item)
    representative_components = {
        item["component_id"]: item for item in representative["component_results"]
    }
    component_results: list[dict[str, Any]] = []
    for component_id in sorted(component_runs, key=str):
        rows = component_runs[component_id]
        base = representative_components[component_id]
        component_results.append(
            {
                **base,
                "failure_frequency": _mean(
                    [_decimal(item["failure_frequency"]) for item in rows]
                ),
                "contribution": _mean([_decimal(item["contribution"]) for item in rows]),
            }
        )

    service_runs: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for result in results:
        for item in result["service_results"]:
            service_runs[item["service_id"]].append(item)
    representative_services = {
        item["service_id"]: item for item in representative["service_results"]
    }
    service_results: list[dict[str, Any]] = []
    for service_id in sorted(service_runs, key=str):
        rows = service_runs[service_id]
        base = representative_services[service_id]
        service_results.append(
            {
                **base,
                "availability": _mean([_decimal(item["availability"]) for item in rows]),
                "service_impact": _mean([_decimal(item["service_impact"]) for item in rows]),
            }
        )

    warnings = sorted({warning for result in results for warning in result["warnings"]})
    return {
        "impact_score": average_score,
        "component_results": component_results,
        "service_results": service_results,
        "trace": representative["trace"],
        "warnings": warnings,
        "assumptions": [
            "synthetic Monte Carlo execution",
            "seed and dependency occurrence sampled independently",
            "common-cause occurrence and target shock sampled independently",
            "representative trace is closest to the P50 impact score",
            "zero impact: an iteration whose impact_score (the value of the quantiles) is 0.000000",
            "IMPACT-1.0 is a criticality-weighted time-severity score",
        ],
        "aggregates": {
            **representative["aggregates"],
            "iterations": iterations,
            "mean_impacted_component_count": str(
                _mean(
                    [
                        Decimal(item["aggregates"]["impacted_component_count"])
                        for item in results
                    ]
                )
            ),
        },
        "monte_carlo": {
            "iterations": iterations,
            "master_seed": master_seed,
            "quantiles": quantiles,
            "confidence_interval_95": interval,
            "representative_trace": "closest_to_p50",
            "zero_impact_iterations": zero_impact_iterations,
            "zero_impact_share": (Decimal(zero_impact_iterations) / Decimal(iterations)).quantize(Decimal("0.000001")),
        },
        "quantiles": quantiles,
        "confidence_intervals": {"impact_score_95": interval},
    }
