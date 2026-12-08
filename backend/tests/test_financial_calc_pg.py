"""FIN-1.0 phase B on a real PostgreSQL: the calculation is wired into runs, risks, comparisons and exports
(synthetic data only). Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection.

The tests of the module build on each other (one model, parameters written step by step) and run in file order.
"""

from __future__ import annotations

import csv
import io
import json
import os
import secrets
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

import pytest

# the database fixture and the API helpers of phase A are reused
from test_financials_pg import _client, _publish_pilot_model, env  # noqa: F401

PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

STEP_MINUTES = 30
MAX_STEPS = 16
CENT = Decimal("0.01")
RATE, FIXED, PENALTY = Decimal("1500000"), Decimal("2000000"), Decimal("5000000")
IMPLEMENTATION, MAINTENANCE = Decimal("12000000"), Decimal("3000000")
DERIVED = ("publication", "result_checksum", "execution_semantics")


def _money(value: Decimal) -> str:
    return format(value.quantize(CENT, rounding=ROUND_HALF_UP), "f")


def _expected_service_loss(service_result: dict, *, rate=RATE, fixed=FIXED, penalty=PENALTY, rto=60) -> dict:
    """An independent restatement of FIN-1.0 section 2 for one service of a deterministic result."""
    first = service_result["first_impact_step"]
    recovery = service_result["simulated_recovery_minutes"]
    if first is None:
        minutes = Decimal(0)
    elif recovery is not None:
        minutes = Decimal(recovery)
    else:
        minutes = Decimal(MAX_STEPS + 1 - first) * STEP_MINUTES
    hours = minutes / 60
    breached = minutes > rto
    revenue = (hours * rate).quantize(CENT, rounding=ROUND_HALF_UP)
    penalty_amount = penalty if breached else Decimal(0)
    fixed_amount = fixed if first is not None else Decimal(0)
    return {
        "minutes": minutes, "hours": hours, "breached": breached, "revenue": revenue,
        "penalty": penalty_amount, "fixed": fixed_amount, "loss": revenue + penalty_amount + fixed_amount,
    }


@pytest.fixture(scope="module")
def chain(env):  # noqa: F811
    clients = {name: _client(name) for name in ("admin", "analyst", "modeler", "viewer")}
    model = _publish_pilot_model(clients)
    analyst, admin = clients["analyst"], clients["admin"]
    control = analyst.post("/api/v1/protective-controls", json={"name": "FIN calc recovery control", "control_type": "corrective"})
    assert control.status_code == 201, control.text
    published = admin.post(f"/api/v1/protective-controls/{control.json()['id']}/publish", json={}, headers={"If-Match": control.headers["ETag"]})
    assert published.status_code == 200, published.text
    created_set = analyst.post("/api/v1/control-sets", json={
        "model_id": model["model_id"], "name": "FIN calc set",
        "effects": [{"protective_control_id": control.json()["id"], "target_type": "component", "target_id": model["by_key"][key],
                     "parameter_name": "recovery_time_multiplier", "multiplier": "0.25"} for key in ("pilot-api", "pilot-gateway")]})
    assert created_set.status_code == 201, created_set.text
    set_id = created_set.json()["id"]
    published = admin.post(f"/api/v1/control-sets/{set_id}/publish", json={}, headers={"If-Match": created_set.headers["ETag"]})
    assert published.status_code == 200, published.text

    def scenario(name: str, probability: str, *, gateway_recovers: bool = True) -> str:
        recoveries = [{"component_id": model["by_key"]["pilot-api"], "recovery_start_delay_steps": 1, "recovery_time_steps": 4}]
        if gateway_recovers:
            recoveries.append({"component_id": model["by_key"]["pilot-gateway"], "recovery_start_delay_steps": 1, "recovery_time_steps": 4})
        created = analyst.post("/api/v1/scenarios", json={
            "name": name, "model_id": model["model_id"],
            "seeds": [{"component_id": model["by_key"]["pilot-api"], "initial_state": "failed", "start_step": 0,
                       "initial_failure_probability": probability}],
            "recoveries": recoveries})
        assert created.status_code == 201, created.text
        done = admin.post(f"/api/v1/scenarios/{created.json()['scenario_id']}/versions/{created.json()['version_id']}/publish",
                          json={}, headers={"If-Match": created.headers["ETag"]})
        assert done.status_code == 200, done.text
        return created.json()["version_id"]

    def parameter_set(name: str, **extra) -> str:
        created = analyst.post("/api/v1/parameter-sets", json={
            "model_id": model["model_id"], "name": name, "max_steps": MAX_STEPS,
            "step_duration_minutes": STEP_MINUTES, "parameters": {}, **extra})
        assert created.status_code == 201, created.text
        done = admin.post(f"/api/v1/parameter-sets/{created.json()['id']}/publish", json={}, headers={"If-Match": created.headers["ETag"]})
        assert done.status_code == 200, done.text
        return created.json()["id"]

    return {
        "clients": clients, "model": model, "control_set_id": set_id, "env": env,
        "scenario_det": scenario("FIN calc deterministic", "1"),
        "scenario_mc": scenario("FIN calc monte carlo", "0.5"),
        "scenario_unrecovered": scenario("FIN calc unrecovered", "1", gateway_recovers=False),
        "pset_det": parameter_set("FIN calc deterministic", mode="deterministic"),
        "pset_mc": parameter_set("FIN calc monte carlo", mode="monte_carlo", monte_carlo_iterations=40),
        "state": {},
    }


def _run(chain, *, mode="det", control_set_id=None, seed=7) -> tuple[str, dict]:
    analyst = chain["clients"]["analyst"]
    accepted = analyst.post("/api/v1/simulation-runs", json={
        "scenario_version_id": chain["scenario_" + mode], "parameter_set_version_id": chain["pset_" + ("det" if mode == "unrecovered" else mode)],
        "control_set_id": control_set_id, "master_seed": seed, "include_trace": False},
        headers={"Idempotency-Key": "fin-" + secrets.token_hex(6)})
    assert accepted.status_code == 202, accepted.text
    run_id = accepted.json()["run_id"]
    result = analyst.get(f"/api/v1/simulation-runs/{run_id}/result")
    assert result.status_code == 200, result.text
    return run_id, result.json()


def _without_derived(body: dict) -> dict:
    """The reply minus the fields it derives when read; a document stored before FIN-1.0 has no financial key."""
    return {key: value for key, value in body.items() if key not in DERIVED and not (key == "financial" and value is None)}


def _stored(chain, run_id: str) -> tuple[dict, str]:
    import psycopg

    with psycopg.connect(chain["env"]["db_dsn"]) as connection:
        document, checksum = connection.execute(
            "SELECT result_document, result_checksum FROM simulation_result WHERE run_id = %s", (run_id,)).fetchone()
    return document, checksum


def _put_service_params(chain, **amounts) -> dict:
    model = chain["model"]
    url = f"/api/v1/models/{model['model_id']}/business-services/{model['service_id']}/financials"
    current = chain["clients"]["modeler"].get(f"/api/v1/models/{model['model_id']}/business-services/financials").json()["items"][0]
    response = chain["clients"]["modeler"].put(url, json={**amounts, "is_synthetic": True, "expected_row_version": current["row_version"]})
    assert response.status_code == 200, response.text
    return response.json()


def _put_set_params(chain, **amounts) -> dict:
    url = f"/api/v1/control-sets/{chain['control_set_id']}/financials"
    current = chain["clients"]["analyst"].get(url).json()
    response = chain["clients"]["analyst"].put(url, json={**amounts, "is_synthetic": True, "expected_row_version": current["row_version"]})
    assert response.status_code == 200, response.text
    return response.json()


# ------------------------------------------------------------------------------------------ runs

def test_a_run_without_parameters_carries_the_no_parameters_block(chain) -> None:
    run_id, result = _run(chain)
    block = result["financial"]
    service_id = chain["model"]["service_id"]
    assert block["method_version"] == "FIN-1.0" and block["currency"] == "KZT" and block["mode"] == "deterministic"
    assert block["is_synthetic"] is False
    assert block["params_snapshot"] == {"services": [{
        "service_id": service_id, "revenue_loss_per_hour_kzt": None, "data_loss_cost_per_hour_kzt": None,
        "incident_fixed_cost_kzt": None, "rto_breach_penalty_kzt": None, "is_synthetic": None, "row_version": None}],
        "control_set": None}
    service = block["services"][0]
    assert service["service_id"] == service_id and service["status"] == "no_parameters"
    assert service["loss_kzt"] is None and service["revenue_loss_kzt"] is None and service["data_loss"] == "not_calculated"
    assert block["total"]["loss_kzt"] is None and block["total"]["complete"] is False
    assert block["total"]["services_without_parameters"] == 1 and block["total"]["services_calculated"] == 0
    assert block["notes"] == [
        "data_loss_not_calculated", "deterministic_conditional", "no_parameters_in_model", "service_without_parameters"]
    chain["state"]["no_params_run"] = run_id


def test_deterministic_run_calculates_the_exact_amounts(chain) -> None:
    _put_service_params(chain, revenue_loss_per_hour_kzt="1500000", incident_fixed_cost_kzt="2000000",
                        rto_breach_penalty_kzt="5000000", data_loss_cost_per_hour_kzt="777")
    set_row = _put_set_params(chain, implementation_cost_kzt="12000000", annual_maintenance_kzt="3000000")
    run_id, result = _run(chain)
    block = result["financial"]
    service_result = result["service_results"][0]
    assert service_result["first_impact_step"] is not None  # the scenario hits the service
    expected = _expected_service_loss(service_result)
    service = block["services"][0]
    assert service["status"] == "calculated" and service["affected"] is True and service["missing_parameters"] == []
    assert service["downtime_minutes"] == str(expected["minutes"]) and service["rto_target_minutes"] == 60
    assert service["downtime_hours"] == format(expected["hours"].quantize(Decimal("0.0001")), "f")
    assert service["rto_breached"] is expected["breached"] is True  # 30-minute steps: the outage is longer than the RTO
    assert service["revenue_loss_kzt"] == _money(expected["revenue"])
    assert service["rto_breach_penalty_kzt"] == "5000000.00" and service["incident_fixed_cost_kzt"] == "2000000.00"
    assert service["loss_kzt"] == _money(expected["loss"]) and service["monte_carlo"] is None
    assert block["total"] == {
        "loss_kzt": _money(expected["loss"]), "mean_kzt": None, "p50_kzt": None, "p90_kzt": None, "p95_kzt": None,
        "services_calculated": 1, "services_without_parameters": 0, "complete": True}
    # literal amounts of this scenario: 180 minutes of outage, 3 h x 1 500 000 + penalty + fixed cost
    assert (service["downtime_minutes"], service["downtime_hours"], service["revenue_loss_kzt"], service["loss_kzt"]) == (
        "180", "3.0000", "4500000.00", "11500000.00")
    assert block["is_synthetic"] is True
    assert block["notes"] == ["data_loss_not_calculated", "deterministic_conditional", "synthetic_parameters"]
    # the snapshot carries the parameters of the moment, including the stored-but-unused data loss cost
    snapshot_service = block["params_snapshot"]["services"][0]
    assert snapshot_service["revenue_loss_per_hour_kzt"] == "1500000.00" and snapshot_service["data_loss_cost_per_hour_kzt"] == "777.00"
    assert snapshot_service["is_synthetic"] is True and snapshot_service["row_version"] >= 1
    assert block["params_snapshot"]["control_set"] is None  # a run without measures
    chain["state"].update(baseline_run=run_id, baseline_loss=expected["loss"], baseline_result=result,
                          set_row_version=set_row["row_version"])


def test_the_financial_block_is_part_of_the_checksum(chain) -> None:
    from aegis_nexus.simulation_service import canonical_hash

    run_id = chain["state"]["baseline_run"]
    document, checksum = _stored(chain, run_id)
    assert "financial" in document
    assert canonical_hash(document) == checksum  # the block entered the document before the checksum
    stripped = {key: value for key, value in document.items() if key != "financial"}
    assert canonical_hash(stripped) != checksum
    api = chain["clients"]["analyst"].get(f"/api/v1/simulation-runs/{run_id}/result").json()
    assert api["result_checksum"] == checksum
    # the reply adds publication / result_checksum / execution_semantics; the hashed document has the stored publication
    assert canonical_hash({**_without_derived(api), "publication": document["publication"]}) == checksum
    assert isinstance(api["financial"]["total"]["loss_kzt"], str)  # amounts are decimal strings


def test_changing_the_parameters_does_not_change_an_old_result(chain) -> None:
    state = chain["state"]
    before = chain["clients"]["analyst"].get(f"/api/v1/simulation-runs/{state['baseline_run']}/result").json()
    _put_service_params(chain, revenue_loss_per_hour_kzt="1", incident_fixed_cost_kzt="1", rto_breach_penalty_kzt="1")
    after = chain["clients"]["analyst"].get(f"/api/v1/simulation-runs/{state['baseline_run']}/result").json()
    assert after == before and after["result_checksum"] == before["result_checksum"]
    _, changed = _run(chain, seed=8)
    assert changed["financial"]["total"]["loss_kzt"] != before["financial"]["total"]["loss_kzt"]
    assert changed["financial"]["params_snapshot"]["services"][0]["row_version"] > before["financial"]["params_snapshot"]["services"][0]["row_version"]
    # back to the amounts of the scenario
    _put_service_params(chain, revenue_loss_per_hour_kzt="1500000", incident_fixed_cost_kzt="2000000",
                        rto_breach_penalty_kzt="5000000", data_loss_cost_per_hour_kzt="777")


def test_partial_parameters_leave_the_missing_ones_out(chain) -> None:
    _put_service_params(chain, revenue_loss_per_hour_kzt="1500000")
    _, result = _run(chain, seed=9)
    block = result["financial"]
    service = block["services"][0]
    assert service["status"] == "calculated"
    assert service["missing_parameters"] == ["incident_fixed_cost_kzt", "rto_breach_penalty_kzt"]
    assert service["rto_breach_penalty_kzt"] is None and service["incident_fixed_cost_kzt"] is None
    assert service["loss_kzt"] == service["revenue_loss_kzt"] and block["total"]["complete"] is False
    assert "partial_parameters" in block["notes"]
    _put_service_params(chain, revenue_loss_per_hour_kzt="1500000", incident_fixed_cost_kzt="2000000",
                        rto_breach_penalty_kzt="5000000", data_loss_cost_per_hour_kzt="777")


def test_a_run_with_measures_snapshots_the_control_set_costs(chain) -> None:
    state = chain["state"]
    run_id, result = _run(chain, control_set_id=chain["control_set_id"])
    block = result["financial"]
    expected = _expected_service_loss(result["service_results"][0])
    assert block["total"]["loss_kzt"] == _money(expected["loss"])
    assert block["params_snapshot"]["control_set"] == {
        "control_set_id": chain["control_set_id"], "implementation_cost_kzt": "12000000.00",
        "annual_maintenance_kzt": "3000000.00", "is_synthetic": True, "row_version": state["set_row_version"]}
    state.update(treated_run=run_id, treated_loss=expected["loss"])
    assert (state["baseline_loss"], state["treated_loss"]) == (Decimal("11500000.00"), Decimal("9250000.00"))  # 180 -> 90 minutes


def test_an_unrecovered_service_is_counted_to_the_horizon(chain) -> None:
    _, result = _run(chain, mode="unrecovered")
    service_result = result["service_results"][0]
    assert service_result["first_impact_step"] == 0 and service_result["simulated_recovery_minutes"] is None
    service = result["financial"]["services"][0]
    # (16 + 1 - 0) steps x 30 minutes = 510 minutes = 8.5 h: 8.5 x 1 500 000 + 5 000 000 + 2 000 000
    assert (service["downtime_minutes"], service["downtime_hours"]) == ("510", "8.5000")
    assert service["unrecovered_to_horizon"] is True and service["rto_breached"] is True
    assert service["loss_kzt"] == "19750000.00" and result["financial"]["total"]["loss_kzt"] == "19750000.00"
    assert "unrecovered_to_horizon" in result["financial"]["notes"]


def test_a_monte_carlo_run_keeps_only_aggregates(chain) -> None:
    run_id, result = _run(chain, mode="mc", seed=11)
    block = result["financial"]
    assert block["mode"] == "monte_carlo" and block["method_version"] == "FIN-1.0"
    service = block["services"][0]
    monte_carlo = service["monte_carlo"]
    assert service["status"] == "calculated"
    assert all(service[name] is None for name in (
        "affected", "downtime_minutes", "downtime_hours", "unrecovered_to_horizon", "rto_breached",
        "revenue_loss_kzt", "rto_breach_penalty_kzt", "incident_fixed_cost_kzt"))
    assert service["loss_kzt"] == monte_carlo["mean_kzt"] == block["total"]["loss_kzt"] == block["total"]["mean_kzt"]
    amounts = [Decimal(monte_carlo[key]) for key in ("p50_kzt", "p90_kzt", "p95_kzt")]
    assert amounts == sorted(amounts) and Decimal(monte_carlo["mean_kzt"]) > 0
    affected = Decimal(monte_carlo["affected_share"])
    assert 0 < affected < 1  # seed probability 0.5 over 40 iterations
    assert (affected * 40) == (affected * 40).to_integral_value()  # a share of whole iterations
    assert Decimal(monte_carlo["rto_breach_share"]) <= affected
    # the ceiling of one iteration is its full loss (every component of the loss applies)
    assert Decimal(monte_carlo["p95_kzt"]) <= Decimal("1500000") * 8 * STEP_MINUTES / 60 + 5_000_000 + 2_000_000 + 1
    # no iterations are stored: the block has only aggregate fields
    assert set(block) == {"method_version", "currency", "mode", "is_synthetic", "params_snapshot", "services", "total", "notes"}
    assert set(block["total"]) == {"loss_kzt", "mean_kzt", "p50_kzt", "p90_kzt", "p95_kzt",
                                   "services_calculated", "services_without_parameters", "complete"}
    document, checksum = _stored(chain, run_id)
    assert len(json.dumps(document["financial"])) < 4000
    from aegis_nexus.simulation_service import canonical_hash

    assert canonical_hash(document) == checksum
    assert "deterministic_conditional" not in block["notes"]


def test_an_old_result_without_the_block_reads_as_null_and_keeps_its_checksum(chain) -> None:
    import psycopg

    from aegis_nexus.simulation_service import canonical_hash

    run_id = chain["state"]["no_params_run"]
    document, _ = _stored(chain, run_id)
    old_document = {key: value for key, value in document.items() if key != "financial"}
    old_checksum = canonical_hash(old_document)
    with psycopg.connect(chain["env"]["db_dsn"], autocommit=True) as connection:
        # make the stored result look like one written before FIN-1.0 (the table is immutable for the application role)
        connection.execute("ALTER TABLE simulation_result DISABLE TRIGGER USER")
        try:
            connection.execute("UPDATE simulation_result SET result_document = %s::jsonb, result_checksum = %s WHERE run_id = %s",
                               (json.dumps(old_document), old_checksum, run_id))
        finally:
            connection.execute("ALTER TABLE simulation_result ENABLE TRIGGER USER")
    stored, checksum = _stored(chain, run_id)
    assert "financial" not in stored
    api = chain["clients"]["analyst"].get(f"/api/v1/simulation-runs/{run_id}/result")
    assert api.status_code == 200
    body = api.json()
    assert body["financial"] is None and body["result_checksum"] == old_checksum == checksum
    assert canonical_hash({**_without_derived(body), "publication": stored["publication"]}) == old_checksum
    stored_again, _ = _stored(chain, run_id)
    assert stored_again == stored  # reading does not write the derived null back
    chain["state"]["old_run"] = run_id


# ------------------------------------------------------------------------------------------ risks

def _create_risk(chain, code: str, source_run_id: str | None) -> str:
    created = chain["clients"]["analyst"].post("/api/v1/risks", json={
        "code": code, "title": f"FIN risk {code}", "category": "availability",
        "model_id": chain["model"]["model_id"] if source_run_id else None, "source_run_id": source_run_id})
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _assess(chain, risk_id: str, **fields) -> None:
    response = chain["clients"]["analyst"].post(f"/api/v1/risks/{risk_id}/assessments", json={"likelihood": 3, "impact": 4, **fields})
    assert response.status_code == 201, response.text


def test_risk_ale_by_scale_and_by_explicit_frequency(chain) -> None:
    analyst = chain["clients"]["analyst"]
    loss = chain["state"]["baseline_loss"]
    run_id = chain["state"]["baseline_run"]

    by_scale = _create_risk(chain, "FINC-1", run_id)
    assert analyst.get(f"/api/v1/risks/{by_scale}").json()["financial"]["notes"] == ["no_assessment"]  # no assessment yet
    _assess(chain, by_scale, likelihood=4, residual_likelihood=2, residual_impact=2)
    block = analyst.get(f"/api/v1/risks/{by_scale}").json()["financial"]
    assert block["single_loss_kzt"] == _money(loss) and block["currency"] == "KZT" and block["method_version"] == "FIN-1.0"
    assert (block["annual_frequency"], block["annual_frequency_source"]) == ("3", "likelihood_scale")  # 4 -> 3 a year
    assert block["ale_kzt"] == _money(loss * 3)
    assert (block["residual_annual_frequency"], block["residual_annual_frequency_source"]) == ("0.3", "likelihood_scale")
    assert block["residual_ale_kzt"] == _money(loss * Decimal("0.3"))
    assert block["ale_reduction_kzt"] == _money(loss * 3 - (loss * Decimal("0.3")).quantize(CENT, rounding=ROUND_HALF_UP))
    assert block["notes"] == ["frequency_from_likelihood_scale", "residual_uses_inherent_loss"]

    explicit = _create_risk(chain, "FINC-2", run_id)
    _assess(chain, explicit, annual_frequency="2.5", residual_likelihood=1, residual_impact=1, residual_annual_frequency="0.1234")
    block = analyst.get(f"/api/v1/risks/{explicit}").json()["financial"]
    assert (block["annual_frequency"], block["annual_frequency_source"]) == ("2.5", "assessment")
    assert block["ale_kzt"] == _money(loss * Decimal("2.5"))
    assert (block["residual_annual_frequency"], block["residual_annual_frequency_source"]) == ("0.1234", "assessment")
    assert block["residual_ale_kzt"] == _money(loss * Decimal("0.1234"))
    assert block["notes"] == ["residual_uses_inherent_loss"]
    # the latest assessment wins
    _assess(chain, explicit, likelihood=5)
    latest = analyst.get(f"/api/v1/risks/{explicit}").json()["financial"]
    assert (latest["annual_frequency"], latest["annual_frequency_source"]) == ("10", "likelihood_scale")
    assert latest["residual_ale_kzt"] is None and latest["ale_kzt"] == _money(loss * 10)
    chain["state"].update(risk_scale=by_scale, risk_explicit=explicit)


def test_risk_without_run_assessment_or_financial_block_has_marked_blocks(chain) -> None:
    analyst = chain["clients"]["analyst"]
    no_run = _create_risk(chain, "FINC-3", None)
    _assess(chain, no_run)
    block = analyst.get(f"/api/v1/risks/{no_run}").json()["financial"]
    assert block is not None and block["ale_kzt"] is None and block["single_loss_kzt"] is None
    assert block["notes"] == ["no_source_run"]

    nothing = _create_risk(chain, "FINC-4", None)
    assert analyst.get(f"/api/v1/risks/{nothing}").json()["financial"]["notes"] == ["no_assessment", "no_source_run"]

    old_run = _create_risk(chain, "FINC-5", chain["state"]["old_run"])  # its stored result has no block
    _assess(chain, old_run)
    block = analyst.get(f"/api/v1/risks/{old_run}").json()["financial"]
    assert block["ale_kzt"] is None and block["notes"] == ["source_run_without_financial"]

    no_params = _create_risk(chain, "FINC-6", chain["state"]["no_params_run"])  # no_params_run was rewritten as old
    _assess(chain, no_params)
    assert analyst.get(f"/api/v1/risks/{no_params}").json()["financial"]["notes"] == ["source_run_without_financial"]


def test_the_risk_list_carries_the_blocks_and_does_not_query_per_risk(chain) -> None:
    from sqlalchemy import event

    from aegis_nexus.database import get_engine

    analyst = chain["clients"]["analyst"]
    statements: list[str] = []

    def count(conn, cursor, statement, parameters, context, executemany):  # noqa: ARG001
        statements.append(statement)

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", count)
    try:
        listed = analyst.get("/api/v1/risks?limit=200")
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert listed.status_code == 200, listed.text
    items = {item["code"]: item for item in listed.json()["items"]}
    assert items["FINC-1"]["financial"]["ale_kzt"] == _money(chain["state"]["baseline_loss"] * 3)
    assert items["FINC-2"]["financial"]["annual_frequency"] == "10"
    assert items["FINC-3"]["financial"]["notes"] == ["no_source_run"]
    assert len([s for s in statements if "risk_assessment" in s and "simulation_result" in s]) == 1  # one joined query, not N+1
    single = analyst.get(f"/api/v1/risks/{items['FINC-1']['id']}")
    assert single.json()["financial"] == items["FINC-1"]["financial"]
    patched = analyst.patch(f"/api/v1/risks/{items['FINC-1']['id']}", json={"title": "FIN renamed"}, headers={"If-Match": single.headers["ETag"]})
    assert patched.status_code == 200 and patched.json()["financial"] == items["FINC-1"]["financial"]


def test_relinking_a_risk_to_a_fresh_run_gives_it_an_ale(chain) -> None:
    """0.23.0: PATCH /risks/{id} takes source_run_id, so a risk assessed on a pre-FIN-1.0 run gets an ALE."""
    import uuid

    analyst = chain["clients"]["analyst"]
    risk_id = _create_risk(chain, "FINC-R1", chain["state"]["old_run"])  # stored result has no block
    _assess(chain, risk_id, likelihood=3)
    current = analyst.get(f"/api/v1/risks/{risk_id}")
    assert current.json()["financial"]["notes"] == ["source_run_without_financial"]

    foreign = analyst.patch(f"/api/v1/risks/{risk_id}", json={"source_run_id": str(uuid.uuid4())},
                            headers={"If-Match": current.headers["ETag"]})
    assert foreign.status_code == 422 and foreign.json()["code"] == "risk.run_invalid"

    relinked = analyst.patch(f"/api/v1/risks/{risk_id}", json={"source_run_id": chain["state"]["baseline_run"]},
                             headers={"If-Match": current.headers["ETag"]})
    assert relinked.status_code == 200, relinked.text
    body = relinked.json()
    assert body["source_run_id"] == chain["state"]["baseline_run"] and body["version_no"] == current.json()["version_no"] + 1
    assert body["financial"]["ale_kzt"] == _money(chain["state"]["baseline_loss"])  # likelihood 3 -> 1 a year
    assert body["financial"]["notes"] == ["frequency_from_likelihood_scale"]

    from sqlalchemy import text

    from aegis_nexus.database import get_engine

    with get_engine().connect() as connection:
        details = connection.execute(
            text("SELECT details FROM audit_event WHERE action = 'risks.update' AND object_id = :id "
                 "ORDER BY occurred_at DESC LIMIT 1"), {"id": risk_id}).scalar_one()
    assert details["fields"] == ["source_run_id"]
    assert details["source_run_id_before"] == chain["state"]["old_run"]
    assert details["source_run_id_after"] == chain["state"]["baseline_run"]


def _foreign_objects(chain) -> dict:
    """Real objects of a second organization: a published model, a completed run and a risk (built once)."""
    cached = chain["state"].get("foreign")
    if cached:
        return cached
    import psycopg

    from aegis_nexus.security import hash_password
    from test_financials_pg import PASSWORD

    env_ = chain["env"]

    def switch(active, inactive):
        with psycopg.connect(env_["db_dsn"], autocommit=True) as connection:
            connection.execute("UPDATE organization SET status = 'inactive' WHERE id = %s", (inactive,))
            connection.execute("UPDATE organization SET status = 'active' WHERE id = %s", (active,))

    with psycopg.connect(env_["db_dsn"], autocommit=True) as connection:
        for username, role in (("foreign_admin", "Admin"), ("foreign_analyst", "Analyst"), ("foreign_modeler", "Modeler"),
                               ("foreign_viewer", "Viewer")):
            user_id = uuid4()
            connection.execute("INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                               "VALUES (%s, %s, %s, %s, 'active')", (user_id, env_["org_b"], username, hash_password(PASSWORD)))
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (user_id, role))
    switch(env_["org_b"], env_["org_a"])
    try:
        clients = {"admin": _client("foreign_admin"), "analyst": _client("foreign_analyst"),
                   "modeler": _client("foreign_modeler"), "viewer": _client("foreign_viewer")}
        model = _publish_pilot_model(clients)
        analyst, admin = clients["analyst"], clients["admin"]
        scenario = analyst.post("/api/v1/scenarios", json={
            "name": "FIN foreign scenario", "model_id": model["model_id"],
            "seeds": [{"component_id": model["by_key"]["pilot-api"], "initial_state": "failed", "start_step": 0,
                       "initial_failure_probability": "1"}],
            "recoveries": [{"component_id": model["by_key"]["pilot-api"], "recovery_start_delay_steps": 1, "recovery_time_steps": 4}]})
        assert scenario.status_code == 201, scenario.text
        done = admin.post(f"/api/v1/scenarios/{scenario.json()['scenario_id']}/versions/{scenario.json()['version_id']}/publish",
                          json={}, headers={"If-Match": scenario.headers["ETag"]})
        assert done.status_code == 200, done.text
        pset = analyst.post("/api/v1/parameter-sets", json={
            "model_id": model["model_id"], "name": "FIN foreign deterministic", "max_steps": MAX_STEPS,
            "step_duration_minutes": STEP_MINUTES, "parameters": {}, "mode": "deterministic"})
        assert pset.status_code == 201, pset.text
        done = admin.post(f"/api/v1/parameter-sets/{pset.json()['id']}/publish", json={}, headers={"If-Match": pset.headers["ETag"]})
        assert done.status_code == 200, done.text
        accepted = analyst.post("/api/v1/simulation-runs", json={
            "scenario_version_id": scenario.json()["version_id"], "parameter_set_version_id": pset.json()["id"],
            "control_set_id": None, "master_seed": 7, "include_trace": False},
            headers={"Idempotency-Key": "fin-" + secrets.token_hex(6)})
        assert accepted.status_code == 202, accepted.text
        run_id = accepted.json()["run_id"]
        risk = analyst.post("/api/v1/risks", json={
            "code": "FINC-FOREIGN", "title": "FIN foreign risk", "category": "availability",
            "model_id": model["model_id"], "source_run_id": run_id})
        assert risk.status_code == 201, risk.text
        found = {"run_id": run_id, "risk_id": risk.json()["id"], "model_id": model["model_id"]}
    finally:
        switch(env_["org_a"], env_["org_b"])
    chain["state"]["foreign"] = found
    return found


def test_a_run_of_another_organization_cannot_be_linked_to_a_risk(chain) -> None:
    analyst = chain["clients"]["analyst"]
    foreign = _foreign_objects(chain)
    risk_id = _create_risk(chain, "FINC-R2", chain["state"]["baseline_run"])
    current = analyst.get(f"/api/v1/risks/{risk_id}")
    assert current.status_code == 200

    patched = analyst.patch(f"/api/v1/risks/{risk_id}", json={"source_run_id": foreign["run_id"]},
                            headers={"If-Match": current.headers["ETag"]})
    assert patched.status_code == 422 and patched.json()["code"] == "risk.run_invalid"
    after = analyst.get(f"/api/v1/risks/{risk_id}")
    assert after.json()["source_run_id"] == chain["state"]["baseline_run"]
    assert after.json()["version_no"] == current.json()["version_no"]
    assert after.json()["financial"] == current.json()["financial"]

    created = analyst.post("/api/v1/risks", json={
        "code": "FINC-R3", "title": "FIN foreign run", "category": "availability",
        "model_id": chain["model"]["model_id"], "source_run_id": foreign["run_id"]})
    assert created.status_code == 422 and created.json()["code"] == "risk.run_invalid"
    codes = [item["code"] for item in analyst.get("/api/v1/risks?limit=200").json()["items"]]
    assert "FINC-R3" not in codes


def test_a_comparison_cannot_use_a_risk_of_another_organization(chain) -> None:
    foreign = _foreign_objects(chain)
    response = _compare(chain, risk_id=foreign["risk_id"])
    assert response.status_code == 404 and response.json()["code"] == "comparison.risk_not_found"


def test_unlinking_a_risk_from_its_run_clears_the_ale_and_is_audited(chain) -> None:
    analyst = chain["clients"]["analyst"]
    baseline_run = chain["state"]["baseline_run"]
    risk_id = _create_risk(chain, "FINC-R4", baseline_run)
    _assess(chain, risk_id, likelihood=3)
    current = analyst.get(f"/api/v1/risks/{risk_id}")
    assert current.json()["financial"]["ale_kzt"] == _money(chain["state"]["baseline_loss"])

    unlinked = analyst.patch(f"/api/v1/risks/{risk_id}", json={"source_run_id": None}, headers={"If-Match": current.headers["ETag"]})
    assert unlinked.status_code == 200, unlinked.text
    body = unlinked.json()
    assert body["source_run_id"] is None and body["version_no"] == current.json()["version_no"] + 1
    assert body["financial"]["ale_kzt"] is None and body["financial"]["notes"] == ["no_source_run"]
    assert analyst.get(f"/api/v1/risks/{risk_id}").json()["financial"] == body["financial"]

    from sqlalchemy import text

    from aegis_nexus.database import get_engine

    with get_engine().connect() as connection:
        details = connection.execute(
            text("SELECT details FROM audit_event WHERE action = 'risks.update' AND object_id = :id "
                 "ORDER BY occurred_at DESC LIMIT 1"), {"id": risk_id}).scalar_one()
    assert details["fields"] == ["source_run_id"]
    assert details["source_run_id_before"] == baseline_run and details["source_run_id_after"] is None


# ------------------------------------------------------------------------------------------ comparisons

def _compare(chain, **extra):
    state = chain["state"]
    return chain["clients"]["analyst"].post("/api/v1/simulation-comparisons", json={
        "baseline_run_id": state["baseline_run"], "treated_run_id": state["treated_run"], **extra})


def _expected_rosi(frequency: Decimal, baseline: Decimal, treated: Decimal) -> dict:
    delta = frequency * (baseline - treated)
    cost = IMPLEMENTATION + MAINTENANCE
    net = delta - MAINTENANCE
    return {
        "delta": delta, "rosi": ((delta - cost) / cost).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
        "payback": (IMPLEMENTATION / net).quantize(CENT, rounding=ROUND_HALF_UP) if net > 0 else None, "pays_back": net > 0}


def test_comparison_without_a_frequency_assumes_one_event_per_year(chain) -> None:
    state = chain["state"]
    response = _compare(chain)
    assert response.status_code == 200, response.text
    block = response.json()["financial"]
    expected = _expected_rosi(Decimal(1), state["baseline_loss"], state["treated_loss"])
    assert (block["annual_frequency"], block["annual_frequency_source"], block["risk_id"]) == ("1", "assumed_one_per_year", None)
    assert block["baseline_loss_kzt"] == _money(state["baseline_loss"]) and block["treated_loss_kzt"] == _money(state["treated_loss"])
    assert block["loss_reduction_kzt"] == _money(state["baseline_loss"] - state["treated_loss"])
    assert block["ale_reduction_kzt"] == _money(expected["delta"])
    assert (block["implementation_cost_kzt"], block["annual_maintenance_kzt"], block["first_year_cost_kzt"]) == (
        "12000000.00", "3000000.00", "15000000.00")  # from the params_snapshot of the run with measures
    assert block["rosi"] == format(expected["rosi"], "f") and block["rosi_percent"] == _money(expected["rosi"] * 100)
    assert block["pays_back"] is expected["pays_back"]
    assert block["payback_years"] == (None if expected["payback"] is None else format(expected["payback"], "f"))
    assert "frequency_assumed_one_per_year" in block["notes"]


def test_comparison_with_an_explicit_frequency(chain) -> None:
    state = chain["state"]
    block = _compare(chain, annual_frequency="3.5").json()["financial"]
    expected = _expected_rosi(Decimal("3.5"), state["baseline_loss"], state["treated_loss"])
    assert (block["annual_frequency"], block["annual_frequency_source"]) == ("3.5", "request")
    assert block["baseline_ale_kzt"] == _money(Decimal("3.5") * state["baseline_loss"])
    assert block["ale_reduction_kzt"] == _money(expected["delta"])
    assert block["rosi"] == format(expected["rosi"], "f") and "frequency_assumed_one_per_year" not in block["notes"]
    assert block["payback_years"] == (None if expected["payback"] is None else format(expected["payback"], "f"))
    assert block["pays_back"] is expected["pays_back"]


def test_comparison_roi_literals_and_not_paying_back(chain) -> None:
    profitable = _compare(chain, annual_frequency="10").json()["financial"]
    assert (profitable["baseline_loss_kzt"], profitable["treated_loss_kzt"], profitable["loss_reduction_kzt"]) == (
        "11500000.00", "9250000.00", "2250000.00")
    assert (profitable["baseline_ale_kzt"], profitable["treated_ale_kzt"], profitable["ale_reduction_kzt"]) == (
        "115000000.00", "92500000.00", "22500000.00")
    # (22.5 - 15) / 15 = 0.5; payback 12 / (22.5 - 3) = 0.615... years
    assert (profitable["rosi"], profitable["rosi_percent"], profitable["payback_years"], profitable["pays_back"]) == (
        "0.5000", "50.00", "0.62", True)
    losing = _compare(chain).json()["financial"]  # one event a year: 2.25 - 3 < 0
    assert (losing["rosi"], losing["rosi_percent"], losing["payback_years"], losing["pays_back"]) == ("-0.8500", "-85.00", None, False)
    assert "not_paying_back" in losing["notes"]
    # without costs there is no ROSI
    _put_set_params(chain)
    uncosted = _compare(chain, annual_frequency="10")
    assert uncosted.status_code == 200
    assert uncosted.json()["financial"] is not None  # the run snapshots still carry the old costs
    # a new pair of runs would snapshot the empty costs; the stored snapshot decides, so this comparison is unchanged
    assert uncosted.json()["financial"]["rosi"] == "0.5000"
    _put_set_params(chain, implementation_cost_kzt="12000000", annual_maintenance_kzt="3000000")


def test_comparison_with_a_risk_takes_its_latest_assessment_frequency(chain) -> None:
    state = chain["state"]
    by_scale = _compare(chain, risk_id=state["risk_scale"]).json()["financial"]
    assert (by_scale["annual_frequency"], by_scale["annual_frequency_source"], by_scale["risk_id"]) == (
        "3", "risk_likelihood_scale", state["risk_scale"])
    assert by_scale["rosi"] == format(_expected_rosi(Decimal(3), state["baseline_loss"], state["treated_loss"])["rosi"], "f")
    assert "frequency_assumed_one_per_year" not in by_scale["notes"]
    explicit_risk = _create_risk(chain, "FINC-7", None)
    _assess(chain, explicit_risk, annual_frequency="0.5")
    by_assessment = _compare(chain, risk_id=explicit_risk).json()["financial"]
    assert (by_assessment["annual_frequency"], by_assessment["annual_frequency_source"]) == ("0.5", "risk_assessment")
    expected = _expected_rosi(Decimal("0.5"), state["baseline_loss"], state["treated_loss"])
    assert by_assessment["ale_reduction_kzt"] == _money(expected["delta"])
    assert by_assessment["pays_back"] is expected["pays_back"]


def test_comparison_selector_errors(chain) -> None:
    state = chain["state"]
    both = _compare(chain, annual_frequency="2", risk_id=state["risk_scale"])
    assert both.status_code == 422
    missing = _compare(chain, risk_id=str(uuid4()))
    assert missing.status_code == 404 and missing.json()["code"] == "comparison.risk_not_found"
    unassessed = _create_risk(chain, "FINC-8", None)
    refused = _compare(chain, risk_id=unassessed)
    assert refused.status_code == 409 and refused.json()["code"] == "comparison.risk_not_assessed"


def test_comparison_exports_carry_the_block_and_append_csv_rows(chain) -> None:
    state = chain["state"]
    analyst = chain["clients"]["analyst"]
    pair = {"baseline_run_id": state["baseline_run"], "treated_run_id": state["treated_run"], "annual_frequency": "2"}
    document = analyst.post("/api/v1/simulation-comparisons", json=pair).json()
    exported = analyst.post("/api/v1/simulation-comparisons/export?format=json", json=pair)
    assert exported.status_code == 200 and exported.json()["document"]["financial"] == document["financial"]
    csv_export = analyst.post("/api/v1/simulation-comparisons/export?format=csv", json=pair)
    assert csv_export.status_code == 200
    rows = list(csv.DictReader(io.StringIO(csv_export.text)))
    financial_rows = [row for row in rows if row["record_type"] == "financial"]
    assert rows[-len(financial_rows):] == financial_rows  # appended after every existing row
    by_metric = {row["metric"]: row["value"] for row in financial_rows}
    assert by_metric["rosi"] == document["financial"]["rosi"] and by_metric["annual_frequency_source"] == "request"
    assert by_metric["ale_reduction_kzt"] == document["financial"]["ale_reduction_kzt"]
    assert any(row["record_type"] == "impact" for row in rows) and rows[0]["record_type"] == "metadata"


def test_result_exports_carry_the_block_and_old_results_add_no_rows(chain) -> None:
    state = chain["state"]
    analyst = chain["clients"]["analyst"]
    new = analyst.get(f"/api/v1/simulation-runs/{state['baseline_run']}/export?format=json")
    assert new.status_code == 200 and new.json()["document"]["financial"]["total"]["loss_kzt"] == _money(state["baseline_loss"])
    exported = analyst.get(f"/api/v1/simulation-runs/{state['baseline_run']}/export?format=csv")
    rows = list(csv.DictReader(io.StringIO(exported.text)))
    financial_rows = [row for row in rows if row["record_type"] in ("financial", "financial_service")]
    assert financial_rows and rows[-len(financial_rows):] == financial_rows
    by_key = {(row["record_type"], row["metric"]): row["value"] for row in financial_rows}
    assert by_key[("financial", "total_loss_kzt")] == _money(state["baseline_loss"])
    assert by_key[("financial_service", "loss_kzt")] == _money(state["baseline_loss"])
    assert by_key[("financial", "mode")] == "deterministic" and by_key[("financial", "method_version")] == "FIN-1.0"
    assert "data_loss_not_calculated" in by_key[("financial", "notes")]
    assert any(row["record_type"] == "service" for row in rows)  # the existing rows are still there

    old = analyst.get(f"/api/v1/simulation-runs/{state['old_run']}/export?format=csv")
    assert old.status_code == 200
    old_rows = list(csv.DictReader(io.StringIO(old.text)))
    assert not [row for row in old_rows if row["record_type"].startswith("financial")]
    old_json = analyst.get(f"/api/v1/simulation-runs/{state['old_run']}/export?format=json").json()
    assert old_json["document"]["financial"] is None


def test_a_comparison_with_a_result_without_the_block_has_a_null_financial(chain) -> None:
    state = chain["state"]
    # the old run is a run without measures on the same inputs and seed, so it pairs with the treated run
    response = chain["clients"]["analyst"].post("/api/v1/simulation-comparisons", json={
        "baseline_run_id": state["old_run"], "treated_run_id": state["treated_run"], "annual_frequency": "2"})
    assert response.status_code == 200, response.text
    assert response.json()["financial"] is None
    assert chain["clients"]["viewer"].post("/api/v1/simulation-comparisons", json={
        "baseline_run_id": state["baseline_run"], "treated_run_id": state["treated_run"]}).status_code == 403
