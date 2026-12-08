from __future__ import annotations

from hashlib import sha256
import json
from uuid import UUID

from sqlalchemy import text

from aegis_nexus.control_effects import apply_control_effects
from aegis_nexus.database import get_engine
from aegis_nexus.financial import (
    MonteCarloFinancialAccumulator,
    build_deterministic_financial,
)
from aegis_nexus.monte_carlo import MonteCarloCancelled, run_monte_carlo
from aegis_nexus.simulation_engine import (
    IMPACT_METHOD_VERSION,
    SIMULATOR_NAME,
    SIMULATOR_VERSION,
    run_deterministic,
)
from aegis_nexus.simulation_foundation import build_synthetic_ml_features


def canonical_hash(value: object) -> str:
    encoded = json.dumps(
        value,
        default=str,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _load_inputs(connection, run_id: UUID) -> dict[str, object]:
    run = connection.execute(
        text(
            """
            SELECT sr.*, im.checksum AS model_checksum,
                   sv.scenario_id, sv.version_no AS scenario_version,
                   sv.checksum AS scenario_checksum,
                   sps.name AS parameter_name,
                   sps.version_no AS parameter_version,
                   sps.mode AS parameter_mode,
                   sps.max_steps, sps.step_duration_minutes,
                   sps.parameters, sps.checksum AS parameter_checksum,
                   cs.name AS control_set_name,
                   cs.version_no AS control_set_version,
                   cs.checksum AS control_set_checksum
            FROM simulation_run sr
            JOIN infrastructure_model im ON im.id = sr.model_id
            JOIN scenario_version sv ON sv.id = sr.scenario_version_id
            JOIN simulation_parameter_set sps ON sps.id = sr.parameter_set_version_id
            LEFT JOIN control_set cs ON cs.id = sr.control_set_id
            WHERE sr.id = :run_id
            """
        ),
        {"run_id": run_id},
    ).mappings().one()
    model_id = run["model_id"]
    scenario_version_id = run["scenario_version_id"]

    def rows(statement: str, parameters: dict[str, object]):
        return [dict(item) for item in connection.execute(text(statement), parameters).mappings()]

    return {
        "run": dict(run),
        "components": rows(
            """
            SELECT id, external_key, name, criticality
            FROM technical_component WHERE model_id = :model_id ORDER BY id
            """,
            {"model_id": model_id},
        ),
        "dependencies": rows(
            """
            SELECT id, provider_id, dependent_id, dependency_type,
                   weight, propagation_probability, delay_steps
            FROM dependency WHERE model_id = :model_id ORDER BY id
            """,
            {"model_id": model_id},
        ),
        "seeds": rows(
            """
            SELECT component_id, initial_state::text AS initial_state,
                   start_step, initial_failure_probability
            FROM scenario_seed
            WHERE scenario_version_id = :scenario_version_id
            ORDER BY start_step, component_id
            """,
            {"scenario_version_id": scenario_version_id},
        ),
        "recoveries": rows(
            """
            SELECT component_id, recovery_start_delay_steps, recovery_time_steps
            FROM scenario_recovery
            WHERE scenario_version_id = :scenario_version_id
            ORDER BY component_id
            """,
            {"scenario_version_id": scenario_version_id},
        ),
        "common_causes": rows(
            """
            SELECT id, external_key, name, start_step,
                   conditional_probability, shock_strength
            FROM common_cause_event
            WHERE scenario_version_id = :scenario_version_id
            ORDER BY start_step, external_key
            """,
            {"scenario_version_id": scenario_version_id},
        ),
        "common_cause_targets": rows(
            """
            SELECT cct.common_cause_event_id, cct.component_id
            FROM common_cause_target cct
            JOIN common_cause_event cce ON cce.id = cct.common_cause_event_id
            WHERE cce.scenario_version_id = :scenario_version_id
            ORDER BY cct.common_cause_event_id, cct.component_id
            """,
            {"scenario_version_id": scenario_version_id},
        ),
        "services": rows(
            """
            SELECT id, external_key, name, rto_target_minutes, rpo_target_minutes
            FROM business_service WHERE model_id = :model_id ORDER BY id
            """,
            {"model_id": model_id},
        ),
        "service_components": rows(
            """
            SELECT service_id, component_id, mandatory, weight, redundancy_group_id
            FROM service_component WHERE model_id = :model_id
            ORDER BY service_id, component_id
            """,
            {"model_id": model_id},
        ),
        "redundancy_groups": rows(
            """
            SELECT id, external_key, mode, min_required, failover_delay_steps
            FROM redundancy_group WHERE model_id = :model_id ORDER BY id
            """,
            {"model_id": model_id},
        ),
        "redundancy_members": rows(
            """
            SELECT redundancy_group_id, component_id, member_role, priority
            FROM redundancy_group_member WHERE model_id = :model_id
            ORDER BY redundancy_group_id, priority NULLS LAST, component_id
            """,
            {"model_id": model_id},
        ),
        "service_financials": rows(
            """
            SELECT service_id, revenue_loss_per_hour_kzt, data_loss_cost_per_hour_kzt,
                   incident_fixed_cost_kzt, rto_breach_penalty_kzt,
                   is_synthetic, row_version
            FROM business_service_financials WHERE model_id = :model_id
            """,
            {"model_id": model_id},
        ),
        "control_set_financials": (
            rows(
                """
                SELECT control_set_id, implementation_cost_kzt, annual_maintenance_kzt,
                       is_synthetic, row_version
                FROM control_set_financials WHERE control_set_id = :control_set_id
                """,
                {"control_set_id": run["control_set_id"]},
            )
            if run["control_set_id"] is not None
            else []
        ),
        "control_effects": rows(
            """
            SELECT csi.protective_control_id,
                   CASE
                     WHEN ct.component_id IS NOT NULL THEN 'component'
                     WHEN ct.dependency_id IS NOT NULL THEN 'dependency'
                     ELSE 'redundancy_group'
                   END AS target_type,
                   coalesce(ct.component_id, ct.dependency_id, ct.redundancy_group_id)
                     AS target_id,
                   csi.parameter_name, csi.override_value,
                   pc.name AS protective_control_name,
                   pc.version_no AS protective_control_version
            FROM control_set_item csi
            JOIN control_target ct ON ct.id = csi.control_target_id
            JOIN protective_control pc ON pc.id = csi.protective_control_id
            WHERE csi.control_set_id = :control_set_id
            ORDER BY csi.id
            """,
            {"control_set_id": run["control_set_id"]},
        ),
    }


def execute_run(run_id: UUID) -> None:
    try:
        with get_engine().begin() as connection:
            current = connection.execute(
                text(
                    """
                    SELECT sr.status::text AS status, sps.mode
                    FROM simulation_run sr
                    JOIN simulation_parameter_set sps ON sps.id = sr.parameter_set_version_id
                    WHERE sr.id = :id FOR UPDATE OF sr
                    """
                ),
                {"id": run_id},
            ).mappings().one_or_none()
            if current is None or current["status"] != "queued":
                return
            phase = "monte_carlo" if current["mode"] == "monte_carlo" else "cascade"
            connection.execute(
                text(
                    """
                    UPDATE simulation_run
                    SET status = 'running', phase = CAST(:phase AS run_phase),
                        progress_percent = 10, current_step = 0,
                        started_at = clock_timestamp()
                    WHERE id = :id
                    """
                ),
                {"id": run_id, "phase": phase},
            )

        with get_engine().connect() as connection:
            inputs = _load_inputs(connection, run_id)
        run = inputs["run"]
        parameters = run["parameters"] or {}
        control_provenance: list[dict[str, object]] = []
        if run["control_set_id"] is not None:
            controlled = apply_control_effects(
                seeds=inputs["seeds"],
                dependencies=inputs["dependencies"],
                recoveries=inputs["recoveries"],
                redundancy_groups=inputs["redundancy_groups"],
                effects=inputs["control_effects"],
            )
            inputs["seeds"] = controlled["seeds"]
            inputs["dependencies"] = controlled["dependencies"]
            inputs["recoveries"] = controlled["recoveries"]
            inputs["redundancy_groups"] = controlled["redundancy_groups"]
            control_provenance = controlled["provenance"]
        engine_inputs = {
            "components": inputs["components"],
            "dependencies": inputs["dependencies"],
            "seeds": inputs["seeds"],
            "recoveries": inputs["recoveries"],
            "services": inputs["services"],
            "service_components": inputs["service_components"],
            "common_causes": inputs["common_causes"],
            "common_cause_targets": inputs["common_cause_targets"],
            "redundancy_groups": inputs["redundancy_groups"],
            "redundancy_members": inputs["redundancy_members"],
            "max_steps": int(run["max_steps"]),
            "step_duration_minutes": run["step_duration_minutes"],
        }

        financial_params = {
            str(item["service_id"]): item for item in inputs["service_financials"]
        }
        control_set_financial_params = (
            inputs["control_set_financials"][0] if inputs["control_set_financials"] else None
        )

        if run["parameter_mode"] == "monte_carlo":
            last_reported = 0
            financial_accumulator = MonteCarloFinancialAccumulator(
                financial_params,
                max_steps=int(run["max_steps"]),
                step_duration_minutes=run["step_duration_minutes"],
            )

            def report_progress(completed: int, total: int) -> bool:
                nonlocal last_reported
                progress = 10 + int(80 * completed / total)
                if completed != total and progress < last_reported + 4:
                    return True
                with get_engine().begin() as connection:
                    status = connection.execute(
                        text(
                            "SELECT status::text FROM simulation_run "
                            "WHERE id = :id FOR UPDATE"
                        ),
                        {"id": run_id},
                    ).scalar_one()
                    if status == "cancel_requested":
                        return False
                    if status != "running":
                        return False
                    connection.execute(
                        text(
                            """
                            UPDATE simulation_run
                            SET progress_percent = :progress,
                                iterations_completed = :completed
                            WHERE id = :id
                            """
                        ),
                        {"id": run_id, "progress": progress, "completed": completed},
                    )
                last_reported = progress
                return True

            result = run_monte_carlo(
                master_seed=int(run["master_seed"]),
                iterations=int(run["iteration_count"]),
                progress_callback=report_progress,
                iteration_observer=lambda iteration: financial_accumulator.add_iteration(
                    iteration["service_results"]
                ),
                **engine_inputs,
            )
            financial = financial_accumulator.build(
                [item["service_id"] for item in result["service_results"]],
                control_set_financial_params,
            )
        else:
            result = run_deterministic(
                propagation_threshold=parameters.get("propagation_threshold", "0.5"),
                **engine_inputs,
            )
            financial = build_deterministic_financial(
                result["service_results"],
                financial_params,
                control_set_financial_params,
                max_steps=int(run["max_steps"]),
                step_duration_minutes=run["step_duration_minutes"],
            )

        if control_provenance:
            result["assumptions"].append("published control-set multipliers applied")
            unmatched = [item for item in control_provenance if not item["matched"]]
            if unmatched:
                result["warnings"].append(
                    f"{len(unmatched)} control effect(s) matched no scenario parameter"
                )

        include_trace = bool(run["input_snapshot"].get("request", {}).get("include_trace", True))
        stored_trace = result["trace"] if include_trace else []
        trace_document = [
            {
                **item,
                "component_id": str(item["component_id"]),
                "provider_id": str(item["provider_id"]) if item["provider_id"] else None,
            }
            for item in stored_trace
        ]
        trace_checksum = canonical_hash(trace_document) if trace_document else None
        ml_features = build_synthetic_ml_features(
            impact_score=result["impact_score"],
            aggregates=result["aggregates"],
            component_results=result["component_results"],
            service_results=result["service_results"],
        )
        result_document = {
            "schema_version": "1.1",
            "run_id": str(run_id),
            "status": "completed",
            "infrastructure_model": {
                "id": str(run["model_id"]),
                "version": run["model_version"],
                "checksum": run["model_checksum"],
            },
            "scenario": {
                "id": str(run["scenario_id"]),
                "version_id": str(run["scenario_version_id"]),
                "version": run["scenario_version"],
                "checksum": run["scenario_checksum"],
            },
            "simulator": {"name": SIMULATOR_NAME, "version": SIMULATOR_VERSION},
            "impact_method_version": IMPACT_METHOD_VERSION,
            "parameter_set": {
                "id": str(run["parameter_set_version_id"]),
                "name": run["parameter_name"],
                "version": run["parameter_version"],
                "checksum": run["parameter_checksum"],
                "mode": run["parameter_mode"],
            },
            "control_set": (
                {
                    "id": str(run["control_set_id"]),
                    "name": run["control_set_name"],
                    "version": run["control_set_version"],
                    "checksum": run["control_set_checksum"],
                }
                if run["control_set_id"] is not None
                else None
            ),
            "seed": int(run["master_seed"]),
            "cascade_trace": {
                "event_count": len(trace_document),
                "checksum": trace_checksum,
            },
            "component_results": [
                {key: str(value) if key == "component_id" else value for key, value in item.items()}
                for item in result["component_results"]
            ],
            "service_results": [
                {key: str(value) if key == "service_id" else value for key, value in item.items()}
                for item in result["service_results"]
            ],
            "impact_score": result["impact_score"],
            "publication": {"status": "not_approved"},
            "monte_carlo": result.get("monte_carlo"),
            "ml_features": ml_features,
            "warnings": result["warnings"],
            "assumptions": result["assumptions"],
            "validation_status": "synthetic_only",
            "parameter_provenance": control_provenance,
            "aggregates": result["aggregates"],
            "financial": financial,
        }
        result_checksum = canonical_hash(result_document)

        with get_engine().begin() as connection:
            current_status = connection.execute(
                text("SELECT status::text FROM simulation_run WHERE id = :id FOR UPDATE"),
                {"id": run_id},
            ).scalar_one()
            if current_status == "cancel_requested":
                connection.execute(
                    text(
                        """
                        UPDATE simulation_run
                        SET status = 'cancelled', phase = 'terminal',
                            finished_at = clock_timestamp()
                        WHERE id = :id
                        """
                    ),
                    {"id": run_id},
                )
                return
            if current_status != "running":
                return

            for event in stored_trace:
                connection.execute(
                    text(
                        """
                        INSERT INTO cascade_trace_event (
                            run_id, sequence_no, model_id, phase, step,
                            component_id, from_state, to_state, cause,
                            provider_id, details
                        ) VALUES (
                            :run_id, :sequence_no, :model_id, :phase, :step,
                            :component_id, CAST(:from_state AS component_state),
                            CAST(:to_state AS component_state), :cause,
                            :provider_id, CAST(:details AS jsonb)
                        )
                        """
                    ),
                    {
                        "run_id": run_id,
                        "model_id": run["model_id"],
                        **event,
                        "details": json.dumps(event["details"], default=str, sort_keys=True),
                    },
                )

            for item in result["component_results"]:
                connection.execute(
                    text(
                        """
                        INSERT INTO component_result (
                            run_id, model_id, component_id, final_state,
                            failure_frequency, first_impact_step,
                            first_recovery_step, recovered_step, contribution
                        ) VALUES (
                            :run_id, :model_id, :component_id,
                            CAST(:final_state AS component_state),
                            :failure_frequency, :first_impact_step,
                            :first_recovery_step, :recovered_step, :contribution
                        )
                        """
                    ),
                    {"run_id": run_id, "model_id": run["model_id"], **item},
                )

            for item in result["service_results"]:
                connection.execute(
                    text(
                        """
                        INSERT INTO service_result (
                            run_id, model_id, service_id, availability,
                            simulated_recovery_minutes, simulated_data_loss_minutes,
                            first_recovery_step, rto_target_minutes,
                            rpo_target_minutes, service_impact
                        ) VALUES (
                            :run_id, :model_id, :service_id, :availability,
                            :simulated_recovery_minutes, :simulated_data_loss_minutes,
                            :first_recovery_step, :rto_target_minutes,
                            :rpo_target_minutes, :service_impact
                        )
                        """
                    ),
                    {"run_id": run_id, "model_id": run["model_id"], **item},
                )

            connection.execute(
                text(
                    """
                    INSERT INTO simulation_result (
                        run_id, schema_version, impact_method_version,
                        validation_status, impact_score, aggregates,
                        quantiles, confidence_intervals,
                        warnings, assumptions, parameter_provenance_snapshot,
                        result_document, result_checksum, trace_checksum,
                        trace_event_count
                    ) VALUES (
                        :run_id, '1.1', 'IMPACT-1.0', 'synthetic_only',
                        :impact_score, CAST(:aggregates AS jsonb),
                        CAST(:quantiles AS jsonb), CAST(:confidence_intervals AS jsonb),
                        CAST(:warnings AS jsonb), CAST(:assumptions AS jsonb),
                        CAST(:parameter_provenance AS jsonb), CAST(:result_document AS jsonb),
                        :result_checksum, :trace_checksum, :trace_event_count
                    )
                    """
                ),
                {
                    "run_id": run_id,
                    "impact_score": result["impact_score"],
                    "aggregates": json.dumps(result["aggregates"], default=str, sort_keys=True),
                    "quantiles": json.dumps(result.get("quantiles"), default=str, sort_keys=True),
                    "confidence_intervals": json.dumps(
                        result.get("confidence_intervals"), default=str, sort_keys=True
                    ),
                    "warnings": json.dumps(result["warnings"], sort_keys=True),
                    "assumptions": json.dumps(result["assumptions"], sort_keys=True),
                    "parameter_provenance": json.dumps(
                        control_provenance, default=str, sort_keys=True
                    ),
                    "result_document": json.dumps(result_document, default=str, sort_keys=True),
                    "result_checksum": result_checksum,
                    "trace_checksum": trace_checksum,
                    "trace_event_count": len(stored_trace),
                },
            )
            connection.execute(
                text(
                    "INSERT INTO result_publication (run_id) VALUES (:run_id)"
                ),
                {"run_id": run_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE simulation_run
                    SET status = 'completed', phase = 'terminal',
                        progress_percent = 100, current_step = :current_step,
                        iterations_completed = iteration_count,
                        finished_at = clock_timestamp()
                    WHERE id = :id
                    """
                ),
                {"id": run_id, "current_step": run["max_steps"]},
            )
    except MonteCarloCancelled:
        with get_engine().begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE simulation_run
                    SET status = 'cancelled', phase = 'terminal',
                        finished_at = clock_timestamp()
                    WHERE id = :id AND status IN ('running', 'cancel_requested')
                    """
                ),
                {"id": run_id},
            )
    except Exception as exc:
        with get_engine().begin() as connection:
            status = connection.execute(
                text("SELECT status::text FROM simulation_run WHERE id = :id FOR UPDATE"),
                {"id": run_id},
            ).scalar_one_or_none()
            if status in {"queued", "running", "cancel_requested"}:
                connection.execute(
                    text(
                        """
                        UPDATE simulation_run
                        SET status = 'failed', phase = 'terminal',
                            error = CAST(:error AS jsonb),
                            finished_at = clock_timestamp()
                        WHERE id = :id
                        """
                    ),
                    {
                        "id": run_id,
                        "error": json.dumps(
                            {
                                "code": "simulation.failed",
                                "detail": "Simulation execution failed",
                                "exception_type": type(exc).__name__,
                            }
                        ),
                    },
                )
