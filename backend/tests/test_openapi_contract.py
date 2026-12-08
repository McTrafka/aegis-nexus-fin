import json
from pathlib import Path

import aegis_nexus
from aegis_nexus.main import app


def test_frozen_v1_paths_remain_available_in_extended_runtime() -> None:
    snapshot = Path(aegis_nexus.__file__).with_name("openapi-v1.0.json")
    expected = json.loads(snapshot.read_text(encoding="utf-8"))
    current = app.openapi()
    for path, operations in expected["paths"].items():
        assert path in current["paths"]
        for method in operations:
            if method in {"get", "post", "put", "patch", "delete"}:
                assert method in current["paths"][path]


def test_runtime_snapshot_matches_application() -> None:
    snapshot = Path(aegis_nexus.__file__).with_name("openapi-v1.14.json")
    expected = json.loads(snapshot.read_text(encoding="utf-8"))
    assert expected == app.openapi()
    assert expected["info"]["version"] == "0.23.0-working"
    assert "/api/v1/risks" in expected["paths"]
    assert "/api/v1/risk-dashboard" in expected["paths"]


def test_v14_quarantine_upload_contract_is_additive() -> None:
    current = app.openapi()
    upload = current["paths"]["/api/v1/ml/external-datasets/uploads"]["post"]
    detail = current["paths"][
        "/api/v1/ml/external-datasets/uploads/{asset_id}"
    ]["get"]
    assert upload["responses"]["201"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ExternalDatasetAssetRead"
    }
    assert upload["requestBody"]["content"]["multipart/form-data"]
    assert detail["parameters"][0]["schema"]["format"] == "uuid"


def test_v14_validation_job_contract_is_privacy_safe() -> None:
    current = app.openapi()
    paths = current["paths"]
    jobs = paths["/api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs"]
    assert set(jobs) >= {"post", "get"}
    create = jobs["post"]
    assert create["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ExternalDatasetValidationJobCreate"
    }
    assert {"200", "202"} <= set(create["responses"])
    assert "get" in paths["/api/v1/ml/external-datasets/validation-jobs/{job_id}"]
    assert "get" in paths["/api/v1/ml/external-datasets/versions/{version_id}"]
    # Profiling only through validation jobs; the direct V14.3.2 draft endpoint is gone.
    assert set(paths["/api/v1/ml/external-datasets/uploads/{asset_id}/profiles"]) == {"get"}

    schemas = current["components"]["schemas"]
    body = schemas["ExternalDatasetValidationJobCreate"]
    assert body["additionalProperties"] is False
    assert set(body["properties"]) == {"dataset_name", "target_column"}
    assert body["required"] == ["dataset_name"]
    for name in (
        "ExternalDatasetValidationJobRead",
        "ExternalDatasetValidationJobDetail",
    ):
        assert schemas[name]["properties"]["training_eligible"]["const"] is False
    assert schemas["ExternalDatasetVersionRead"]["properties"]["training_eligible"]["type"] == "boolean"
    for name in (
        "ExternalDatasetFindingRead",
        "ExternalDatasetColumnRead",
        "ExternalDatasetVersionRead",
        "ExternalDatasetValidationJobDetail",
    ):
        properties = schemas[name]["properties"]
        assert "value_fingerprint" not in properties
        assert "raw_value" not in properties
        assert "summary" not in properties
    assert {"approved", "rejected"} <= set(
        schemas["ExternalDatasetAssetRead"]["properties"]["status"]["enum"]
    )


def test_v14_4_governance_contract() -> None:
    current = app.openapi()
    paths = current["paths"]
    prefix = "/api/v1/ml/external-datasets"
    assert "post" in paths[f"{prefix}/versions/{{version_id}}/findings/{{finding_id}}/resolution"]
    assert {"post", "get"} <= set(paths[f"{prefix}/versions/{{version_id}}/provenance"])
    assert "get" in paths[f"{prefix}/detector-rules"]
    schemas = current["components"]["schemas"]
    resolution = schemas["ExternalDatasetFindingResolutionCreate"]
    assert set(resolution["properties"]) == {"decision", "rationale"}
    assert resolution["properties"]["decision"]["enum"] == ["accepted", "false_positive"]
    provenance = schemas["ExternalDatasetProvenanceCreate"]
    assert provenance["additionalProperties"] is False
    assert "recorded_by" not in provenance["properties"]
    finding = schemas["ExternalDatasetFindingRead"]["properties"]
    assert {"code", "blocking", "acceptable", "resolution"} <= set(finding)
    assert "value_fingerprint" not in finding
    version = schemas["ExternalDatasetVersionRead"]["properties"]
    assert {"policy", "report_format", "detector_ruleset", "target_column"} <= set(version)


def test_v14_5_approval_contract() -> None:
    current = app.openapi()
    paths = current["paths"]
    prefix = "/api/v1/ml/external-datasets"
    assert "get" in paths[f"{prefix}/uploads"]
    assert "post" in paths[f"{prefix}/versions/{{version_id}}/review-submission"]
    assert "get" in paths[f"{prefix}/versions/{{version_id}}/review-history"]
    assert "post" in paths[f"{prefix}/versions/{{version_id}}/review-decisions"]
    schemas = current["components"]["schemas"]
    decision = schemas["ExternalDatasetReviewDecisionCreate"]
    assert decision["additionalProperties"] is False
    assert decision["properties"]["decision"]["enum"] == ["approved", "rejected"]
    history = schemas["ExternalDatasetReviewHistoryRead"]
    assert "rationale" not in str(history)



V14_6A_OPERATIONS = {
    ("get", "/api/v1/ml/external-training/dataset-versions/{version_id}/training-eligibility"):
        "get_external_training_eligibility_api_v1_ml_external_training_dataset_versions__version_id__training_eligibility_get",
    ("post", "/api/v1/ml/external-training/dataset-versions/{version_id}/mappings"):
        "create_feature_mapping_api_v1_ml_external_training_dataset_versions__version_id__mappings_post",
    ("get", "/api/v1/ml/external-training/dataset-versions/{version_id}/mappings"):
        "list_feature_mappings_api_v1_ml_external_training_dataset_versions__version_id__mappings_get",
    ("get", "/api/v1/ml/external-training/mappings/{mapping_id}"):
        "get_feature_mapping_api_v1_ml_external_training_mappings__mapping_id__get",
    ("put", "/api/v1/ml/external-training/mappings/{mapping_id}"):
        "update_feature_mapping_api_v1_ml_external_training_mappings__mapping_id__put",
    ("post", "/api/v1/ml/external-training/mappings/{mapping_id}/submission"):
        "submit_feature_mapping_api_v1_ml_external_training_mappings__mapping_id__submission_post",
    ("post", "/api/v1/ml/external-training/mappings/{mapping_id}/decisions"):
        "decide_feature_mapping_api_v1_ml_external_training_mappings__mapping_id__decisions_post",
}

V14_6B_OPERATIONS = {
    ("post", "/api/v1/ml/external-training/dataset-versions/{version_id}/preparations"):
        "create_preparation_api_v1_ml_external_training_dataset_versions__version_id__preparations_post",
    ("get", "/api/v1/ml/external-training/dataset-versions/{version_id}/preparations"):
        "list_preparations_api_v1_ml_external_training_dataset_versions__version_id__preparations_get",
    ("get", "/api/v1/ml/external-training/preparations/{job_id}"):
        "get_preparation_api_v1_ml_external_training_preparations__job_id__get",
    ("post", "/api/v1/ml/external-training/preparations/{job_id}/cancel"):
        "cancel_preparation_api_v1_ml_external_training_preparations__job_id__cancel_post",
}


def test_v14_6a_external_training_contract_is_exact_and_additive() -> None:
    current = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.11.json").read_text(encoding="utf-8"))  # 0.20.0 snapshot
    paths = current["paths"]
    found = {
        (method, path): operation["operationId"]
        for path, operations in paths.items()
        if path.startswith("/api/v1/ml/external-training")
        for method, operation in operations.items()
        if method in {"get", "post", "put", "patch", "delete"}
    }
    assert found == V14_6A_OPERATIONS | V14_6B_OPERATIONS
    # No training-job, model, inference or publication route on external data.
    for path in paths:
        if path.startswith("/api/v1/ml/external"):
            for word in ("training-job", "/models", "predict", "inference", "publication", "publish"):
                assert word not in path
    put = paths["/api/v1/ml/external-training/mappings/{mapping_id}"]["put"]
    assert {"412", "428"} <= set(put["responses"])
    assert any(p["name"] == "If-Match" and p["in"] == "header" for p in put["parameters"])
    schemas = current["components"]["schemas"]
    for name in (
        "FeatureMappingCreate", "FeatureMappingUpdate", "FeatureMappingDecisionCreate", "FeatureMappingColumn",
        "FeatureMappingSplit", "FeatureMappingTarget", "NumericTransform", "CategoricalTransform",
        "BooleanTransform", "SplitFractions", "SplitMinimums",
    ):
        assert schemas[name]["additionalProperties"] is False, name
    decision = schemas["FeatureMappingDecisionCreate"]["properties"]
    assert decision["decision"]["enum"] == ["approve", "reject"]
    assert schemas["ExternalTrainingEligibilityRead"]["properties"]["training_enabled"]["const"] is False
    assert "rationale" not in schemas["FeatureMappingDecisionRead"]["properties"]


def test_v14_6a1_reprofiling_contract_is_additive_and_strict() -> None:
    current = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.11.json").read_text(encoding="utf-8"))  # 0.20.0 snapshot
    operation = current["paths"]["/api/v1/ml/external-datasets/versions/{version_id}/reprofiling-jobs"]
    assert set(operation) == {"post"}
    post = operation["post"]
    assert post["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ExternalDatasetReprofileCreate"
    }
    assert {"200", "202"} <= set(post["responses"])
    schemas = current["components"]["schemas"]
    body = schemas["ExternalDatasetReprofileCreate"]
    assert body["additionalProperties"] is False
    assert set(body["properties"]) == {"dataset_name", "target_column"}
    assert sorted(body["required"]) == ["dataset_name", "target_column"]
    job = schemas["ExternalDatasetValidationJobRead"]
    assert "based_on_version_id" in job["properties"] and job["properties"]["training_eligible"]["const"] is False
    # No training, inference or publication operation for external datasets was added.
    external = [path for path in current["paths"] if path.startswith("/api/v1/ml/external-training/")]
    assert len(external) == 8


def test_v14_6b_contract_is_additive_over_v1_6() -> None:
    """0.16.0 only adds: every v1.6 operation and schema is present and unchanged."""
    previous = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.6.json").read_text(encoding="utf-8"))
    current = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.8.json").read_text(encoding="utf-8"))  # 0.17.0 snapshot
    for path, operations in previous["paths"].items():
        for method, operation in operations.items():
            assert current["paths"][path][method] == operation, (method, path)
    for name, schema in previous["components"]["schemas"].items():
        assert current["components"]["schemas"][name] == schema, name
    # The LLM draft operations were added later, in 0.17.0 (see test_0_17_0_contract_is_additive_over_v1_7).
    added_paths = {path for path in set(current["paths"]) - set(previous["paths"]) if "/imports/llm-draft" not in path}
    assert added_paths == {path for _, path in V14_6B_OPERATIONS}
    added_schemas = {
        name for name in set(current["components"]["schemas"]) - set(previous["components"]["schemas"])
        if not name.startswith("LlmDraft")
    }
    assert added_schemas == {
        "PrepJobCreate", "PrepJobPage", "PrepJobRead", "PrepResult", "PrepSplitGroups", "PrepSplitRows",
    }


def test_v14_6b_preparation_contract_is_prepare_only() -> None:
    current = app.openapi()
    schemas = current["components"]["schemas"]
    create = schemas["PrepJobCreate"]
    assert create["additionalProperties"] is False
    assert set(create["properties"]) == {"mapping_id"}
    job = schemas["PrepJobRead"]["properties"]
    assert job["kind"]["const"] == "prepare"
    for word in ("model", "artifact", "prediction", "metrics", "rows_sample", "group_values"):
        assert word not in job
    result = schemas["PrepResult"]["properties"]
    assert result["group_overlap"]["const"] == 0
    post = current["paths"]["/api/v1/ml/external-training/dataset-versions/{version_id}/preparations"]["post"]
    assert {"201", "403", "409"} <= set(post["responses"])


LLM_DRAFT_PATHS = {
    "/api/v1/imports/llm-draft",
    "/api/v1/imports/llm-draft/{job_id}",
    "/api/v1/imports/llm-draft/{job_id}/accept",
}


def test_0_17_0_contract_is_additive_over_v1_7() -> None:
    """0.17.0 only adds the three LLM draft operations; every v1.7 operation and schema is unchanged."""
    previous = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.7.json").read_text(encoding="utf-8"))
    current = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.8.json").read_text(encoding="utf-8"))  # 0.17.0 snapshot
    for path, operations in previous["paths"].items():
        for method, operation in operations.items():
            assert current["paths"][path][method] == operation, (method, path)
    for name, schema in previous["components"]["schemas"].items():
        assert current["components"]["schemas"][name] == schema, name
    assert set(current["paths"]) - set(previous["paths"]) == LLM_DRAFT_PATHS
    assert set(current["components"]["schemas"]) - set(previous["components"]["schemas"]) == {
        "LlmDraftAccept", "LlmDraftAccepted", "LlmDraftJobAccepted", "LlmDraftJobError",
        "LlmDraftJobRead", "LlmDraftRequest", "LlmDraftResult",
    }


def test_llm_draft_contract_labels_ai_output_and_is_async() -> None:
    current = app.openapi()
    post = current["paths"]["/api/v1/imports/llm-draft"]["post"]
    assert "202" in post["responses"] and "200" not in post["responses"]
    schemas = current["components"]["schemas"]
    assert schemas["LlmDraftResult"]["properties"]["ai_generated"]["const"] is True
    assert schemas["LlmDraftJobRead"]["properties"]["ai_generated"]["const"] is True
    assert schemas["LlmDraftAccept"]["additionalProperties"] is False


def test_contract_version_and_copies_are_in_sync() -> None:
    """The runtime reports 0.16.2 (database hardening), the published contract is 0.23.0-working."""
    from aegis_nexus.settings import Settings, get_settings

    assert get_settings().app_version == "0.16.2-working"
    assert Settings.api_contract_version == "0.23.0-working"
    current = app.openapi()
    assert current["info"]["version"] == "0.23.0-working"
    snapshot = Path(aegis_nexus.__file__).with_name("openapi-v1.14.json")
    frontend = Path(aegis_nexus.__file__).resolve().parents[3] / "frontend" / "contract" / "openapi-0.23.0-working.json"
    assert json.loads(snapshot.read_text(encoding="utf-8")) == current
    if frontend.exists():  # not present inside the server test image
        assert json.loads(frontend.read_text(encoding="utf-8")) == current


RESULT_SCHEMAS = {"SimulationResultDocument", "MonteCarloSummary", "MonteCarloQuantiles", "ExecutionSemantics"}


def test_0_18_0_contract_is_additive_over_v1_8() -> None:
    """0.18.0 (issue #81) only documents the result document: GET /simulation-runs/{run_id}/result now
    references SimulationResultDocument (still an open object); every other operation and schema of
    v1.8 is unchanged and no operation is added."""
    previous = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.8.json").read_text(encoding="utf-8"))
    current = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.9.json").read_text(encoding="utf-8"))  # 0.18.0 snapshot
    result_path = "/api/v1/simulation-runs/{run_id}/result"
    assert set(current["paths"]) == set(previous["paths"])
    for path, operations in previous["paths"].items():
        assert set(current["paths"][path]) == set(operations), path
        for method, operation in operations.items():
            if (path, method) == (result_path, "get"):
                continue
            assert current["paths"][path][method] == operation, (method, path)
    before, after = previous["paths"][result_path]["get"], current["paths"][result_path]["get"]
    assert {k: v for k, v in after.items() if k != "responses"} == {k: v for k, v in before.items() if k != "responses"}
    assert {k: v for k, v in after["responses"].items() if k != "200"} == {k: v for k, v in before["responses"].items() if k != "200"}
    assert before["responses"]["200"]["content"]["application/json"]["schema"]["additionalProperties"] is True
    assert after["responses"]["200"]["content"]["application/json"]["schema"] == {"$ref": "#/components/schemas/SimulationResultDocument"}
    for name, schema in previous["components"]["schemas"].items():
        assert current["components"]["schemas"][name] == schema, name
    schemas = current["components"]["schemas"]
    assert set(schemas) - set(previous["components"]["schemas"]) == RESULT_SCHEMAS
    for name in RESULT_SCHEMAS:  # documents stored JSON: unknown fields still pass
        assert schemas[name]["additionalProperties"] is True, name
    mc = schemas["MonteCarloSummary"]
    assert "zero_impact_share" in mc["properties"] and "zero_impact_share" not in mc.get("required", [])
    assert {"p05", "p10"}.isdisjoint(schemas["MonteCarloQuantiles"].get("required", []))
    assert set(schemas["ExecutionSemantics"]["properties"]["kind"]["enum"]) == {"conditional_on_initial_failures", "sampled_iterations"}


EXPLANATION_PATHS = {
    "/api/v1/simulation-runs/{run_id}/explanations": {"post"},
    "/api/v1/simulation-runs/{run_id}/explanations/{job_id}": {"get"},
}
EXPLANATION_SCHEMAS = {
    "ExplanationFact", "ExplanationJobAccepted", "ExplanationJobError", "ExplanationJobRead",
    "ExplanationResult", "ExplanationStatement",
}


def test_0_19_0_contract_is_additive_over_v1_9() -> None:
    """0.19.0 (issue #84) only adds the two LLM explanation operations and their schemas."""
    previous = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.9.json").read_text(encoding="utf-8"))
    current = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.10.json").read_text(encoding="utf-8"))  # 0.19.0 snapshot
    for path, operations in previous["paths"].items():
        assert set(current["paths"][path]) == set(operations), path
        for method, operation in operations.items():
            assert current["paths"][path][method] == operation, (method, path)
    for name, schema in previous["components"]["schemas"].items():
        assert current["components"]["schemas"][name] == schema, name
    added = {path: set(ops) for path, ops in current["paths"].items() if path not in previous["paths"]}
    assert added == EXPLANATION_PATHS
    assert set(current["components"]["schemas"]) - set(previous["components"]["schemas"]) == EXPLANATION_SCHEMAS


def test_explanation_contract_is_async_labelled_and_closed() -> None:
    current = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.10.json").read_text(encoding="utf-8"))  # 0.19.0 snapshot
    post = current["paths"]["/api/v1/simulation-runs/{run_id}/explanations"]["post"]
    assert "202" in post["responses"] and "200" not in post["responses"]
    assert "requestBody" not in post  # nothing the user types reaches the model
    schemas = current["components"]["schemas"]
    result = schemas["ExplanationResult"]["properties"]
    assert result["ai_generated"]["const"] is True and result["verified"]["const"] is False
    assert schemas["ExplanationJobRead"]["properties"]["ai_generated"]["const"] is True
    templates = set(schemas["ExplanationStatement"]["properties"]["template"]["enum"])
    assert templates == {"mode_meaning", "overall_impact", "typical_and_tail", "low_tail", "no_impact_share",
                         "asset_affected", "service_affected"}
    assert schemas["ExplanationFact"]["additionalProperties"] is False


INFRASTRUCTURE_DATASET_PATHS = {
    "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-readiness": {"get"},
    "/api/v1/imports/from-dataset-version": {"post"},
    "/api/v1/models/{model_id}/components/{component_id}/provenance": {"get"},
}
INFRASTRUCTURE_DATASET_SCHEMAS = {
    "InfrastructureReadinessRead", "InfrastructureReadinessCheck", "InfrastructureRecordCounts",
    "ImportFromDatasetCreate", "ImportFromDatasetCreated", "ComponentProvenancePage", "ComponentProvenanceRead",
}


def test_0_20_0_contract_is_additive_over_v1_10() -> None:
    """0.20.0 (issue #83) only adds the readiness read for infrastructure_model, the import from a dataset
    version (granted account only) and the component provenance read; every 0.19.0 operation is unchanged."""
    previous = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.10.json").read_text(encoding="utf-8"))
    current = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.11.json").read_text(encoding="utf-8"))  # 0.20.0 snapshot
    for path, operations in previous["paths"].items():
        assert set(current["paths"][path]) == set(operations), path
        for method, operation in operations.items():
            assert current["paths"][path][method] == operation, (method, path)
    for name, schema in previous["components"]["schemas"].items():
        assert current["components"]["schemas"][name] == schema, name
    added = {path: set(ops) for path, ops in current["paths"].items() if path not in previous["paths"]}
    assert added == INFRASTRUCTURE_DATASET_PATHS
    assert set(current["components"]["schemas"]) - set(previous["components"]["schemas"]) == INFRASTRUCTURE_DATASET_SCHEMAS
    readiness = current["components"]["schemas"]["InfrastructureReadinessRead"]["properties"]
    assert readiness["purpose"]["const"] == "infrastructure_model"
    assert readiness["records_schema"]["const"] == "infrastructure-records-1.0"


EXPERIMENTAL_TRAINING_PATHS = {
    "/api/v1/ml/external-training/dataset-versions/{version_id}/experimental-readiness": {"get"},
    "/api/v1/ml/external-training/dataset-versions/{version_id}/experimental-mappings": {"post"},
    "/api/v1/ml/external-training/dataset-versions/{version_id}/training-runs": {"get", "post"},
    "/api/v1/ml/external-training/training-runs/{run_id}": {"get"},
}
EXPERIMENTAL_TRAINING_SCHEMAS = {
    "ExperimentalReadinessRead", "ExperimentalTrainingRunCreate", "ExperimentalTrainingRunRead",
    "ExperimentalTrainingRunPage", "ExperimentalSplitRows",
}
# Response schemas of 0.20.0 that gain fields in 0.21.0 (every 0.20.0 field is unchanged).
EXTENDED_SCHEMAS = {
    "ExternalTrainingEligibilityRead": {"experimental_training_enabled"},
    "FeatureMappingRead": {"approval_mode", "holder_approved_by"},
    "FeatureMappingSummary": {"approval_mode"},
}


def test_0_21_0_contract_is_additive_over_v1_11() -> None:
    """0.21.0 (issue #93) adds the experimental path of the holder of experimental_ml and three response fields;
    every 0.20.0 operation is unchanged and every 0.20.0 field keeps its schema."""
    previous = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.11.json").read_text(encoding="utf-8"))
    current = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.12.json").read_text(encoding="utf-8"))  # 0.21.0 snapshot
    for path, operations in previous["paths"].items():
        assert set(current["paths"][path]) == set(operations), path
        for method, operation in operations.items():
            assert current["paths"][path][method] == operation, (method, path)
    schemas = current["components"]["schemas"]
    for name, schema in previous["components"]["schemas"].items():
        if name not in EXTENDED_SCHEMAS:
            assert schemas[name] == schema, name
            continue
        added = set(schemas[name]["properties"]) - set(schema["properties"])
        assert added == EXTENDED_SCHEMAS[name], name
        for field, definition in schema["properties"].items():
            assert schemas[name]["properties"][field] == definition, (name, field)
        assert set(schema.get("required", [])) <= set(schemas[name].get("required", [])), name
    added_paths = {path: set(ops) for path, ops in current["paths"].items() if path not in previous["paths"]}
    assert added_paths == EXPERIMENTAL_TRAINING_PATHS
    assert set(schemas) - set(previous["components"]["schemas"]) == EXPERIMENTAL_TRAINING_SCHEMAS


def test_0_21_0_experimental_result_is_labelled_and_never_synthetic_only() -> None:
    schemas = app.openapi()["components"]["schemas"]
    run = schemas["ExperimentalTrainingRunRead"]["properties"]
    assert run["validation_status"]["const"] == "experimental_external"
    assert run["label"]["const"] == "Эксперимент · внешние данные · не проверено"
    for word in ("weights", "coefficients", "prediction", "rows_sample", "group_values", "model_id"):
        assert word not in run
    readiness = schemas["ExperimentalReadinessRead"]["properties"]
    assert readiness["purpose"]["const"] == "experimental_ml"
    assert schemas["ExperimentalTrainingRunCreate"]["additionalProperties"] is False
    # the two-person eligibility still reports no training
    assert schemas["ExternalTrainingEligibilityRead"]["properties"]["training_enabled"]["const"] is False
    # no inference, publication or model route on external data
    for path in app.openapi()["paths"]:
        if path.startswith("/api/v1/ml/external"):
            for word in ("/models", "predict", "inference", "publication", "publish"):
                assert word not in path, path


READABLE_UI_PATHS = {
    "/api/v1/models/{model_id}/business-services": {"get"},
    "/api/v1/protective-controls": {"get", "post"},
    "/api/v1/control-sets/{control_set_id}/effects": {"get"},
    "/api/v1/scenarios/{scenario_id}/versions/{version_id}": {"get"},
}
READABLE_UI_SCHEMAS = {
    "BusinessServiceRead", "BusinessServicePage", "ServiceComponentRead",
    "ProtectiveControlPage", "ControlEffectRead", "ControlEffectPage",
    "ScenarioSeedRead", "ScenarioRecoveryRead", "CommonCauseRead", "ScenarioVersionDetail",
}


def test_0_22_0_contract_adds_only_read_routes_over_v1_12() -> None:
    """0.22.0 adds four GET routes (business services, protective controls, control-set effects, scenario
    version); every 0.21.0 operation and schema is unchanged and no write operation is added."""
    previous = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.12.json").read_text(encoding="utf-8"))
    current = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.13.json").read_text(encoding="utf-8"))  # 0.22.0 snapshot
    for path, operations in previous["paths"].items():
        for method, operation in operations.items():
            assert current["paths"][path][method] == operation, (method, path)
    changed = {
        path: set(ops) for path, ops in current["paths"].items()
        if path not in previous["paths"] or set(ops) != set(previous["paths"][path])
    }
    assert changed == READABLE_UI_PATHS
    for path, ops in changed.items():
        added = ops - set(previous["paths"].get(path, {}))
        assert added == {"get"}, path
    schemas = current["components"]["schemas"]
    for name, schema in previous["components"]["schemas"].items():
        assert schemas[name] == schema, name
    assert set(schemas) - set(previous["components"]["schemas"]) == READABLE_UI_SCHEMAS


FIN_PATHS = {
    "/api/v1/models/{model_id}/business-services/financials": {"get"},
    "/api/v1/models/{model_id}/business-services/{service_id}/financials": {"put"},
    "/api/v1/control-sets/{control_set_id}/financials": {"get", "put"},
}
FIN_SCHEMAS = {
    "BusinessServiceFinancialsRead", "BusinessServiceFinancialsPage", "BusinessServiceFinancialsWrite",
    "ControlSetFinancialsRead", "ControlSetFinancialsWrite", "RiskFinancial",
    "SimulationFinancial", "FinancialParamsSnapshot", "FinancialServiceParams", "FinancialControlSetParams",
    "FinancialServiceResult", "FinancialServiceMonteCarlo", "FinancialTotal",
    "ComparisonDocument", "ComparisonFinancial", "ComparisonImpactScore", "ComparisonServiceDelta",
    "ComparisonComponentDelta",
}
# existing schemas that gain only optional (never required) properties in 0.23.0
FIN_EXTENDED = {
    "AssessmentCreate": {"annual_frequency", "residual_annual_frequency"},
    "AssessmentRead": {"annual_frequency", "residual_annual_frequency"},
    "RiskRead": {"financial"},
    "SimulationResultDocument": {"financial"},
    "RiskUpdate": {"source_run_id"},  # 0.23.0: relink a risk to a run with a financial result
    "ComparisonCreate": {"annual_frequency", "risk_id"},
}


# FIN-5: the LLM explanation facts and templates are widened (enum values and optional fields only)
EXPLANATION_WIDENED = {"ExplanationFact", "ExplanationStatement"}
EXPLANATION_NEW_FACT_FIELDS = {"mode", "loss_kzt", "complete", "is_synthetic", "downtime_hours", "rto_breached",
                               "unrecovered_to_horizon", "code"}


def _enum_of(prop: dict) -> list:
    return prop.get("enum") or next(item["enum"] for item in prop["anyOf"] if "enum" in item)


def _assert_explanation_widened(old: dict, new: dict, name: str) -> None:
    assert set(new.get("required", [])) == set(old.get("required", [])), name
    added = set(new["properties"]) - set(old["properties"])
    assert added == (EXPLANATION_NEW_FACT_FIELDS if name == "ExplanationFact" else set()), name
    for prop, old_prop in old["properties"].items():
        new_prop = new["properties"][prop]
        if new_prop == old_prop:
            continue
        assert (name, prop) in {("ExplanationFact", "fact_id"), ("ExplanationFact", "kind"), ("ExplanationFact", "quantile"),
                                ("ExplanationStatement", "template")}, (name, prop)
        if prop == "fact_id":
            assert new_prop["pattern"].startswith(old_prop["pattern"][:-2]) and "FIN-" in new_prop["pattern"]
        else:  # every old enum value is still allowed; new ones were only added
            assert set(_enum_of(old_prop)) < set(_enum_of(new_prop)), (name, prop)


def test_0_23_0_contract_is_additive_over_0_22_0() -> None:
    """0.23.0 (FIN-1.0 phase A) adds the financial parameter routes and schemas; existing operations keep their
    shape (only the comparison reply is now described by a schema) and existing schemas only gain optional fields."""
    previous = json.loads(Path(aegis_nexus.__file__).with_name("openapi-v1.13.json").read_text(encoding="utf-8"))
    current = app.openapi()
    assert current["info"]["version"] == "0.23.0-working"
    for path, operations in previous["paths"].items():
        for method, operation in operations.items():
            if (method, path) == ("post", "/api/v1/simulation-comparisons"):
                assert current["paths"][path][method]["requestBody"] == operation["requestBody"]
                reply = current["paths"][path][method]["responses"]["200"]["content"]["application/json"]["schema"]
                assert reply == {"$ref": "#/components/schemas/ComparisonDocument"}
                continue
            assert current["paths"][path][method] == operation, (method, path)
    changed = {
        path: set(ops) - set(previous["paths"].get(path, {})) for path, ops in current["paths"].items()
        if path not in previous["paths"] or set(ops) != set(previous["paths"][path])
    }
    assert changed == FIN_PATHS
    schemas = current["components"]["schemas"]
    assert set(schemas) - set(previous["components"]["schemas"]) == FIN_SCHEMAS
    for name, old in previous["components"]["schemas"].items():
        if name in EXPLANATION_WIDENED:
            _assert_explanation_widened(old, schemas[name], name)
            continue
        if name not in FIN_EXTENDED:
            assert schemas[name] == old, name
            continue
        new = schemas[name]
        assert set(new["properties"]) - set(old["properties"]) == FIN_EXTENDED[name], name
        assert {k: v for k, v in new["properties"].items() if k in old["properties"]} == old["properties"], name
        assert set(new.get("required", [])) == set(old.get("required", [])), name  # nothing becomes required


def test_0_23_0_financial_amounts_are_decimal_strings_and_nullable() -> None:
    schemas = app.openapi()["components"]["schemas"]
    write = schemas["BusinessServiceFinancialsWrite"]
    assert write["additionalProperties"] is False
    for field in ("revenue_loss_per_hour_kzt", "data_loss_cost_per_hour_kzt", "incident_fixed_cost_kzt", "rto_breach_penalty_kzt"):
        variants = write["properties"][field]["anyOf"]
        assert {"type": "null"} in variants
        assert [v["pattern"] for v in variants if v.get("type") == "string"] == [r"^[0-9]{1,15}(\.[0-9]{1,2})?$"]
    assert write["properties"]["is_synthetic"]["default"] is False
    assert schemas["ControlSetFinancialsWrite"]["additionalProperties"] is False
    read = schemas["BusinessServiceFinancialsRead"]
    assert read["properties"]["currency"]["const"] == "KZT" or read["properties"]["currency"]["enum"] == ["KZT"]
    assert {"service_id", "external_key", "name", "rto_target_minutes", "row_version", "updated_by", "updated_at"} <= set(read["required"])
    assert schemas["SimulationResultDocument"]["properties"]["financial"]["anyOf"][0] == {"$ref": "#/components/schemas/SimulationFinancial"}
    assert schemas["RiskFinancial"]["properties"]["annual_frequency_source"]["anyOf"][0]["enum"] == ["assessment", "likelihood_scale"]
    assert r"^[0-9]{1,4}(\.[0-9]{1,4})?$" in json.dumps(schemas["AssessmentCreate"]["properties"]["annual_frequency"]).replace("\\\\", "\\")
    assert "financial" not in schemas["SimulationResultDocument"].get("required", [])
