"""The real outputs of financial.py validate against the typed contract models (no database)."""

from decimal import Decimal
from uuid import uuid4

from aegis_nexus import financial as fin
from aegis_nexus.financials import ComparisonFinancial, RiskFinancial, SimulationFinancial

STEP = Decimal("30")
SID = str(uuid4())
PARAMS = {
    SID: {
        "revenue_loss_per_hour_kzt": Decimal("1500000.00"),
        "data_loss_cost_per_hour_kzt": None,
        "incident_fixed_cost_kzt": Decimal("2000000.00"),
        "rto_breach_penalty_kzt": Decimal("5000000.00"),
        "is_synthetic": True,
        "row_version": 2,
    }
}
CONTROL = {"control_set_id": uuid4(), "implementation_cost_kzt": Decimal("12000000.00"),
           "annual_maintenance_kzt": Decimal("3000000.00"), "is_synthetic": False, "row_version": 1}


def _result(impact, recovery, service_id=SID):
    return {"service_id": service_id, "first_impact_step": impact, "simulated_recovery_minutes": recovery,
            "rto_target_minutes": 60}


def _det(results, params=PARAMS, control=CONTROL):
    return fin.build_deterministic_financial(results, params, control, max_steps=16, step_duration_minutes=STEP)


def test_simulation_financial_accepts_every_shape_of_output() -> None:
    mc = fin.MonteCarloFinancialAccumulator(PARAMS, max_steps=16, step_duration_minutes=STEP)
    for impact, recovery in ((0, 90), (None, None), (2, None), (1, 180)):
        mc.add_iteration([_result(impact, recovery)])
    blocks = [
        _det([_result(0, 90)]),
        _det([_result(None, None)]),
        _det([_result(3, None)], control=None),
        _det([_result(0, 90)], params={}),
        _det([_result(0, 90), _result(0, 30, str(uuid4()))]),
        mc.build([SID, str(uuid4())], CONTROL),
        fin.MonteCarloFinancialAccumulator({}, max_steps=16, step_duration_minutes=STEP).build([SID], None),
    ]
    for block in blocks:
        parsed = SimulationFinancial.model_validate(block)
        assert parsed.model_dump(mode="json")["method_version"] == "FIN-1.0"


def test_risk_financial_accepts_every_shape_of_output() -> None:
    assessments = [
        {"annual_frequency": Decimal("2.5"), "likelihood": 3, "residual_annual_frequency": Decimal("0.1234"), "residual_likelihood": 2},
        {"annual_frequency": None, "likelihood": 4, "residual_annual_frequency": None, "residual_likelihood": 2},
        {"annual_frequency": None, "likelihood": 5, "residual_annual_frequency": None, "residual_likelihood": None},
    ]
    blocks = [fin.risk_ale(single_loss_kzt="11500000.00", assessment=item) for item in assessments]
    blocks += [
        fin.risk_ale(single_loss_kzt=None, assessment=None, source=fin.NOTE_NO_SOURCE_RUN),
        fin.risk_ale(single_loss_kzt=None, assessment=assessments[0]),
        fin.risk_ale(single_loss_kzt="1", assessment=None),
    ]
    for block in blocks:
        RiskFinancial.model_validate(block)


def test_comparison_financial_accepts_every_shape_of_output() -> None:
    baseline = _det([_result(0, 180)])
    treated = _det([_result(0, 90)])
    no_costs = _det([_result(0, 90)], control={"control_set_id": uuid4(), "implementation_cost_kzt": None,
                                               "annual_maintenance_kzt": None, "is_synthetic": None, "row_version": 1})
    cases = [
        (Decimal("10"), "request", treated), (Decimal("1"), "request", treated), (None, "assumed_one_per_year", treated),
        (Decimal("3"), "risk_likelihood_scale", treated), (Decimal("0.5"), "risk_assessment", treated),
        (Decimal("10"), "request", no_costs),
    ]
    for frequency, source, treated_block in cases:
        block = fin.comparison_financial(baseline_financial=baseline, treated_financial=treated_block, annual_frequency=frequency,
                                         frequency_source=source, risk_id=str(uuid4()) if source.startswith("risk") else None)
        parsed = ComparisonFinancial.model_validate(block)
        assert parsed.annual_frequency_source == source
    assert ComparisonFinancial.model_validate(fin.comparison_financial(
        baseline_financial=baseline, treated_financial=no_costs, annual_frequency=Decimal(1), frequency_source="request",
        risk_id=None)).pays_back is None
