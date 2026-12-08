"""Тесты FIN-1.0 (чистые функции, без БД)."""

from decimal import Decimal

from aegis_nexus import financial as fin
from aegis_nexus.monte_carlo import _quantile

STEP = Decimal("15")
PARAMS = {
    "revenue_loss_per_hour_kzt": "1500000",
    "incident_fixed_cost_kzt": "2000000",
    "rto_breach_penalty_kzt": "5000000",
    "is_synthetic": True,
    "row_version": 3,
}


def sr(service_id="s1", impact=2, recovery=90, rto=60):
    return {
        "service_id": service_id,
        "first_impact_step": impact,
        "simulated_recovery_minutes": recovery,
        "rto_target_minutes": rto,
    }


def calc(result, params=PARAMS, max_steps=10):
    return fin.service_event_loss(
        result, params, max_steps=max_steps, step_duration_minutes=STEP
    )


def det(results, params, control=None, max_steps=10):
    return fin.build_deterministic_financial(
        results, params, control, max_steps=max_steps, step_duration_minutes=STEP
    )


def test_constants():
    assert fin.FIN_METHOD_VERSION == "FIN-1.0"
    assert fin.CURRENCY == "KZT"
    assert fin.LIKELIHOOD_FREQUENCY_SCALE[5] == Decimal("10")


def test_spec_example_9_250_000():
    loss = calc(sr())
    assert loss["status"] == "calculated"
    assert loss["rto_breached"] is True
    assert loss["loss_kzt"] == Decimal("9250000")
    block = det([sr()], {"s1": PARAMS})
    service = block["services"][0]
    assert service["downtime_minutes"] == "90"
    assert service["downtime_hours"] == "1.5000"
    assert service["revenue_loss_kzt"] == "2250000.00"
    assert service["rto_breach_penalty_kzt"] == "5000000.00"
    assert service["incident_fixed_cost_kzt"] == "2000000.00"
    assert service["loss_kzt"] == "9250000.00"
    assert block["total"]["loss_kzt"] == "9250000.00"
    assert block["total"]["complete"] is True
    assert block["mode"] == "deterministic"
    assert block["is_synthetic"] is True
    assert block["notes"] == [
        "data_loss_not_calculated",
        "deterministic_conditional",
        "synthetic_parameters",
    ]


def test_not_affected_service_is_zero():
    loss = calc(sr(impact=None, recovery=None))
    assert loss["affected"] is False
    assert loss["loss_kzt"] == Decimal("0")
    assert loss["rto_breached"] is False
    block = det([sr(impact=None, recovery=None)], {"s1": PARAMS})
    assert block["services"][0]["loss_kzt"] == "0.00"
    assert block["total"]["loss_kzt"] == "0.00"


def test_no_rto_means_not_breached_null_and_no_penalty():
    loss = calc(sr(rto=None))
    assert loss["rto_breached"] is None
    assert loss["rto_breach_penalty_kzt"] == Decimal("0")
    assert loss["loss_kzt"] == Decimal("4250000")


def test_unrecovered_to_horizon():
    # (10 + 1 - 4) * 15 = 105 минут
    result = sr(impact=4, recovery=None)
    loss = calc(result, {"revenue_loss_per_hour_kzt": "1000000"})
    assert loss["unrecovered_to_horizon"] is True
    assert loss["downtime_minutes"] == Decimal("105")
    assert loss["revenue_loss_kzt"] == Decimal("1750000")
    block = det([result], {"s1": PARAMS})
    assert block["services"][0]["unrecovered_to_horizon"] is True
    assert block["services"][0]["downtime_minutes"] == "105"
    assert "unrecovered_to_horizon" in block["notes"]


def test_partial_parameters():
    params = {"revenue_loss_per_hour_kzt": "1000000"}
    block = det([sr()], {"s1": params})
    service = block["services"][0]
    assert service["status"] == "calculated"
    assert service["incident_fixed_cost_kzt"] is None
    assert service["rto_breach_penalty_kzt"] is None
    assert service["loss_kzt"] == "1500000.00"
    assert service["missing_parameters"] == [
        "incident_fixed_cost_kzt",
        "rto_breach_penalty_kzt",
    ]
    assert "partial_parameters" in block["notes"]
    assert block["total"]["complete"] is False


def test_service_without_parameters_and_mixed_total():
    block = det([sr("s1"), sr("s2")], {"s1": PARAMS})
    second = block["services"][1]
    assert second["status"] == "no_parameters"
    assert second["loss_kzt"] is None
    assert second["downtime_minutes"] == "90"
    assert "service_without_parameters" in block["notes"]
    assert block["total"]["loss_kzt"] == "9250000.00"
    assert block["total"]["services_calculated"] == 1
    assert block["total"]["services_without_parameters"] == 1
    assert block["total"]["complete"] is False
    snap = block["params_snapshot"]["services"]
    assert snap[1]["revenue_loss_per_hour_kzt"] is None
    assert snap[1]["row_version"] is None
    assert snap[0]["row_version"] == 3
    assert snap[0]["revenue_loss_per_hour_kzt"] == "1500000.00"


def test_model_without_parameters():
    block = det([sr("s1"), sr("s2")], {})
    assert block["total"]["loss_kzt"] is None
    assert block["total"]["complete"] is False
    assert "no_parameters_in_model" in block["notes"]
    assert "service_without_parameters" in block["notes"]
    assert block["is_synthetic"] is False
    assert block["params_snapshot"]["control_set"] is None


def test_round_half_up_at_0_005():
    block = det([sr(recovery=60)], {"s1": {"revenue_loss_per_hour_kzt": "0.005"}})
    assert block["services"][0]["loss_kzt"] == "0.01"
    assert block["total"]["loss_kzt"] == "0.01"


def test_total_is_sum_of_rounded_services():
    params = {"revenue_loss_per_hour_kzt": "0.005"}
    block = det([sr("a", recovery=60), sr("b", recovery=60)], {"a": params, "b": params})
    assert block["total"]["loss_kzt"] == "0.02"


def test_control_set_snapshot_and_keys_are_str():
    control = {
        "control_set_id": 7,
        "implementation_cost_kzt": Decimal("12000000"),
        "annual_maintenance_kzt": "3000000",
        "is_synthetic": True,
        "row_version": 1,
    }
    block = det([sr(service_id=5)], {5: PARAMS}, control)
    assert block["services"][0]["service_id"] == "5"
    assert block["params_snapshot"]["services"][0]["service_id"] == "5"
    assert block["params_snapshot"]["control_set"] == {
        "control_set_id": "7",
        "implementation_cost_kzt": "12000000.00",
        "annual_maintenance_kzt": "3000000.00",
        "is_synthetic": True,
        "row_version": 1,
    }


def mc_iteration(minutes):
    if minutes == 0:
        return [sr(impact=None, recovery=None, rto=100)]
    return [sr(impact=1, recovery=minutes, rto=100)]


def test_monte_carlo_aggregates_match_quantile():
    params = {"revenue_loss_per_hour_kzt": "100", "incident_fixed_cost_kzt": "0",
              "rto_breach_penalty_kzt": "0"}
    acc = fin.MonteCarloFinancialAccumulator(
        {"s1": params}, max_steps=10, step_duration_minutes=STEP
    )
    for minutes in (0, 60, 120, 180):
        acc.add_iteration(mc_iteration(minutes))
    block = acc.build(["s1"], None)
    losses = [Decimal(v) for v in (0, 100, 200, 300)]
    total = block["total"]
    assert block["mode"] == "monte_carlo"
    assert total["mean_kzt"] == "150.00"
    assert total["loss_kzt"] == total["mean_kzt"]
    for key, fraction in (("p50_kzt", "0.50"), ("p90_kzt", "0.90"), ("p95_kzt", "0.95")):
        expected = _quantile(losses, Decimal(fraction)).quantize(Decimal("0.01"))
        assert total[key] == format(expected, "f")
    assert (total["p50_kzt"], total["p90_kzt"], total["p95_kzt"]) == (
        "150.00", "270.00", "285.00",
    )
    service = block["services"][0]
    assert service["loss_kzt"] == "150.00"
    assert service["downtime_minutes"] is None
    assert service["rto_breached"] is None
    assert service["monte_carlo"]["mean_kzt"] == "150.00"
    assert service["monte_carlo"]["affected_share"] == "0.750000"
    assert service["monte_carlo"]["unrecovered_share"] == "0.000000"
    assert service["monte_carlo"]["rto_breach_share"] == "0.500000"
    assert "deterministic_conditional" not in block["notes"]
    assert total["complete"] is True


def test_monte_carlo_complete_and_unrecovered_note():
    acc = fin.MonteCarloFinancialAccumulator(
        {"s1": PARAMS}, max_steps=10, step_duration_minutes=STEP
    )
    acc.add_iteration([sr(impact=4, recovery=None)])
    acc.add_iteration([sr(impact=None, recovery=None)])
    block = acc.build(["s1"], None)
    assert block["total"]["complete"] is True
    assert "unrecovered_to_horizon" in block["notes"]
    assert block["services"][0]["monte_carlo"]["unrecovered_share"] == "0.500000"
    # 105 мин = 1.75 ч: 2 625 000 + 5 000 000 + 2 000 000 = 9 625 000; среднее с нулём
    assert block["total"]["mean_kzt"] == "4812500.00"


def test_monte_carlo_no_calculated_services_gives_null_total():
    acc = fin.MonteCarloFinancialAccumulator({}, max_steps=10, step_duration_minutes=STEP)
    acc.add_iteration([sr()])
    block = acc.build(["s1"], None)
    assert block["total"]["loss_kzt"] is None
    assert block["services"][0]["status"] == "no_parameters"
    assert block["services"][0]["monte_carlo"]["mean_kzt"] is None
    assert "no_parameters_in_model" in block["notes"]


def test_effective_frequency():
    assert fin.effective_frequency(Decimal("0.5"), 4) == (Decimal("0.5"), "assessment")
    assert fin.effective_frequency(None, 4) == (Decimal("3"), "likelihood_scale")
    assert fin.effective_frequency(None, None) == (None, None)


def test_risk_ale_scale_and_residual():
    block = fin.risk_ale(
        single_loss_kzt=Decimal("1000000"),
        assessment={"annual_frequency": None, "likelihood": 4,
                    "residual_annual_frequency": None, "residual_likelihood": 2},
    )
    assert block["annual_frequency"] == "3"
    assert block["annual_frequency_source"] == "likelihood_scale"
    assert block["ale_kzt"] == "3000000.00"
    assert block["residual_annual_frequency"] == "0.3"
    assert block["residual_ale_kzt"] == "300000.00"
    assert block["ale_reduction_kzt"] == "2700000.00"
    assert block["notes"] == ["frequency_from_likelihood_scale", "residual_uses_inherent_loss"]


def test_risk_ale_explicit_frequency_no_residual():
    block = fin.risk_ale(
        single_loss_kzt="1000000.00",
        assessment={"annual_frequency": Decimal("0.50"), "likelihood": 5},
    )
    assert block["annual_frequency"] == "0.5"
    assert block["annual_frequency_source"] == "assessment"
    assert block["ale_kzt"] == "500000.00"
    assert block["residual_ale_kzt"] is None
    assert block["ale_reduction_kzt"] is None
    assert block["notes"] == []


def test_risk_ale_missing_data():
    assert fin.risk_ale(single_loss_kzt=None, assessment=None)["notes"] == ["no_assessment"]
    no_run = fin.risk_ale(single_loss_kzt=None, assessment={"likelihood": 3}, source="no_source_run")
    assert no_run["notes"] == ["no_source_run"]
    assert no_run["ale_kzt"] is None
    no_fin = fin.risk_ale(
        single_loss_kzt=None, assessment={"likelihood": 3}, source="source_run_without_financial"
    )
    assert no_fin["notes"] == ["source_run_without_financial"]


def financial_with_loss(loss, implementation=None, maintenance=None, control=True):
    snapshot_control = None
    if control:
        snapshot_control = {
            "implementation_cost_kzt": implementation,
            "annual_maintenance_kzt": maintenance,
        }
    return {"total": {"loss_kzt": loss}, "params_snapshot": {"control_set": snapshot_control}}


def compare(baseline, treated, frequency=Decimal("2"), source="request"):
    return fin.comparison_financial(
        baseline_financial=baseline,
        treated_financial=treated,
        annual_frequency=frequency,
        frequency_source=source,
        risk_id=None,
    )


def test_rosi_positive():
    block = compare(
        financial_with_loss("10000000.00", control=False),
        financial_with_loss("4000000.00", "6000000.00", "2000000.00"),
    )
    assert block["ale_reduction_kzt"] == "12000000.00"
    assert block["baseline_ale_kzt"] == "20000000.00"
    assert block["first_year_cost_kzt"] == "8000000.00"
    assert block["rosi"] == "0.5000"
    assert block["rosi_percent"] == "50.00"
    assert block["payback_years"] == "0.60"
    assert block["pays_back"] is True
    assert block["annual_frequency"] == "2"
    assert block["annual_frequency_source"] == "request"
    assert block["notes"] == []


def test_rosi_zero_costs():
    block = compare(
        financial_with_loss("10000000.00", control=False),
        financial_with_loss("4000000.00", "0", "0"),
    )
    assert block["rosi"] is None
    assert "control_costs_not_set" in block["notes"]
    no_set = compare(
        financial_with_loss("10000000.00", control=False),
        financial_with_loss("4000000.00", control=False),
    )
    assert no_set["rosi"] is None
    assert no_set["implementation_cost_kzt"] is None
    assert "control_costs_not_set" in no_set["notes"]


def test_rosi_not_paying_back():
    block = compare(
        financial_with_loss("3000000.00", control=False),
        financial_with_loss("2000000.00", "5000000.00", "2000000.00"),
        frequency=Decimal("1"),
    )
    assert block["ale_reduction_kzt"] == "1000000.00"
    assert block["pays_back"] is False
    assert block["payback_years"] is None
    assert block["rosi"] == "-0.8571"
    assert "not_paying_back" in block["notes"]


def test_rosi_partial_costs():
    block = compare(
        financial_with_loss("10000000.00", control=False),
        financial_with_loss("5000000.00", "5000000.00", None),
        frequency=Decimal("2"),
    )
    assert block["first_year_cost_kzt"] == "5000000.00"
    assert block["annual_maintenance_kzt"] is None
    assert block["rosi"] == "1.0000"
    assert block["payback_years"] == "0.50"
    assert "partial_control_costs" in block["notes"]


def test_comparison_default_frequency_one_per_year():
    block = compare(
        financial_with_loss("10000000.00", control=False),
        financial_with_loss("4000000.00", "1000000.00", "500000.00"),
        frequency=None,
        source="assumed_one_per_year",
    )
    assert block["annual_frequency"] == "1"
    assert block["annual_frequency_source"] == "assumed_one_per_year"
    assert block["ale_reduction_kzt"] == "6000000.00"
    assert "frequency_assumed_one_per_year" in block["notes"]


def test_comparison_none_when_no_financial_or_loss():
    ok = financial_with_loss("1.00")
    assert compare(None, ok) is None
    assert compare(ok, None) is None
    assert compare(financial_with_loss(None), ok) is None
    assert compare(ok, financial_with_loss(None)) is None
