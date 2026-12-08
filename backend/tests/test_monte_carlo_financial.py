"""FIN-1.0 phase B: the Monte Carlo iteration observer and the financial accumulator fed by it."""

from decimal import Decimal
from uuid import UUID

from aegis_nexus.financial import MonteCarloFinancialAccumulator, service_event_loss
from aegis_nexus.monte_carlo import run_monte_carlo
from test_monte_carlo import SOURCE, TARGET, inputs

SERVICE = UUID("00000000-0000-0000-0000-000000000021")


def _with_service() -> dict[str, object]:
    data = inputs()
    data["services"] = [
        {"id": SERVICE, "external_key": "svc", "name": "svc", "rto_target_minutes": 2, "rpo_target_minutes": None}
    ]
    data["service_components"] = [
        {"service_id": SERVICE, "component_id": SOURCE, "mandatory": True, "weight": Decimal("1"), "redundancy_group_id": None}
    ]
    data["recoveries"] = [
        {"component_id": SOURCE, "recovery_start_delay_steps": 0, "recovery_time_steps": 1},
        {"component_id": TARGET, "recovery_start_delay_steps": 0, "recovery_time_steps": 1},
    ]
    return data


def test_iteration_observer_does_not_change_the_result_and_sees_every_iteration() -> None:
    plain = run_monte_carlo(master_seed=31, iterations=60, **_with_service())
    seen: list[dict] = []
    observed = run_monte_carlo(master_seed=31, iterations=60, iteration_observer=seen.append, **_with_service())
    assert observed == plain  # the observer has no effect on any returned value
    assert len(seen) == 60
    assert all("service_results" in item and "impact_score" in item for item in seen)


def test_accumulator_matches_a_recomputation_over_the_observed_iterations() -> None:
    params = {
        str(SERVICE): {
            "revenue_loss_per_hour_kzt": Decimal("600000"),
            "incident_fixed_cost_kzt": Decimal("1000"),
            "rto_breach_penalty_kzt": Decimal("50000"),
            "is_synthetic": True,
            "row_version": 1,
        }
    }
    accumulator = MonteCarloFinancialAccumulator(params, max_steps=4, step_duration_minutes=Decimal("1"))
    seen: list[dict] = []

    def observe(iteration: dict) -> None:
        seen.append(iteration)
        accumulator.add_iteration(iteration["service_results"])

    run_monte_carlo(master_seed=31, iterations=60, iteration_observer=observe, **_with_service())
    block = accumulator.build([SERVICE], None)
    losses = [
        service_event_loss(
            item["service_results"][0], params[str(SERVICE)], max_steps=4, step_duration_minutes=Decimal("1")
        )["loss_kzt"]
        for item in seen
    ]
    mean = sum(losses, Decimal("0")) / Decimal(60)
    assert block["total"]["mean_kzt"] == format(mean.quantize(Decimal("0.01")), "f")
    affected = sum(1 for item in seen if item["service_results"][0]["first_impact_step"] is not None)
    assert 0 < affected < 60
    assert block["services"][0]["monte_carlo"]["affected_share"] == format(
        (Decimal(affected) / Decimal(60)).quantize(Decimal("0.000001")), "f"
    )
    assert block["mode"] == "monte_carlo"
