// АВТОГЕНЕРИРУЕМЫЙ ФАЙЛ — не редактировать вручную.
// Источник: AEGIS NEXUS API 0.23.0-working (OpenAPI 3.1.0)
// Обновление: npm run gen:api

export interface components {
  schemas: {
    ActionCreate: {
      action_type: "mitigate" | "transfer" | "accept" | "avoid";
      title: string;
      description?: string | null;
      owner_user_id?: string | null;
      due_date?: string | null;
    };
    ActionPage: {
      items: (components["schemas"]["ActionRead"])[];
      total: number;
    };
    ActionRead: {
      id: string;
      risk_id: string;
      action_type: string;
      title: string;
      description: string | null;
      owner_user_id: string | null;
      due_date: string | null;
      status: string;
      evidence: string | null;
      version_no: number;
      created_by: string;
      created_at: string;
      updated_at: string;
      completed_at: string | null;
    };
    ActionUpdate: {
      title?: string | null;
      description?: string | null;
      owner_user_id?: string | null;
      due_date?: string | null;
      status?: "planned" | "in_progress" | "completed" | "cancelled" | null;
      evidence?: string | null;
    };
    ApiContractResponse: {
      version: string;
      status: string;
      openapi_url: string;
    };
    ApprovedMappingSummary: {
      id: string;
      version_no: number;
      mapping_checksum: string;
      policy_snapshot_checksum: string;
      snapshot_valid: boolean;
    };
    AssessmentCreate: {
      likelihood: number;
      impact: number;
      residual_likelihood?: number | null;
      residual_impact?: number | null;
      rationale?: string | null;
      annual_frequency?: string | null;
      residual_annual_frequency?: string | null;
    };
    AssessmentPage: {
      items: (components["schemas"]["AssessmentRead"])[];
      total: number;
    };
    AssessmentRead: {
      id: string;
      risk_id: string;
      method_version: string;
      likelihood: number;
      impact: number;
      inherent_score: number;
      inherent_band: string;
      residual_likelihood: number | null;
      residual_impact: number | null;
      residual_score: number | null;
      residual_band: string | null;
      rationale: string | null;
      annual_frequency?: string | null;
      residual_annual_frequency?: string | null;
      checksum: string;
      assessed_by: string;
      assessed_at: string;
    };
    Body_upload_external_dataset_api_v1_ml_external_datasets_uploads_post: {
      file: string;
    };
    Body_upload_import_api_v1_imports_post: {
      files: (string)[];
    };
    BooleanTransform: {
      kind: "boolean";
      missing: "false" | "true" | "category";
    };
    BusinessServiceFinancialsPage: {
      items: (components["schemas"]["BusinessServiceFinancialsRead"])[];
      total: number;
    };
    /** Financial parameters of one business service (0.23.0). A service without a row has all amounts null. */
    BusinessServiceFinancialsRead: {
      service_id: string;
      external_key: string;
      name: string;
      rto_target_minutes: number | null;
      currency: "KZT";
      revenue_loss_per_hour_kzt: string | null;
      data_loss_cost_per_hour_kzt: string | null;
      incident_fixed_cost_kzt: string | null;
      rto_breach_penalty_kzt: string | null;
      is_synthetic: boolean;
      row_version: number | null;
      updated_by: string | null;
      updated_at: string | null;
    };
    BusinessServiceFinancialsWrite: {
      revenue_loss_per_hour_kzt?: string | null;
      data_loss_cost_per_hour_kzt?: string | null;
      incident_fixed_cost_kzt?: string | null;
      rto_breach_penalty_kzt?: string | null;
      is_synthetic?: boolean;
      expected_row_version?: number | null;
    };
    BusinessServicePage: {
      items: (components["schemas"]["BusinessServiceRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    /** 0.22.0: a business service of the model and the components it relies on (read only). */
    BusinessServiceRead: {
      id: string;
      model_id: string;
      external_key: string;
      name: string;
      criticality: "low" | "medium" | "high" | "critical";
      rto_target_minutes: number | null;
      rpo_target_minutes: number | null;
      components: (components["schemas"]["ServiceComponentRead"])[];
    };
    CategoricalTransform: {
      kind: "categorical";
      missing: "category" | "mode";
      max_categories: number;
      min_frequency: number;
    };
    CommonCauseCreate: {
      external_key: string;
      name: string;
      start_step?: number;
      conditional_probability?: number | string | null;
      shock_strength: number | string;
      target_component_ids: (string)[];
    };
    CommonCauseRead: {
      external_key: string;
      name: string;
      start_step: number;
      conditional_probability: string | null;
      shock_strength: string;
      target_component_ids: (string)[];
    };
    ComparisonComponentDelta: {
      component_id: string;
      failure_frequency_reduction: string;
      [key: string]: unknown;
    };
    ComparisonCreate: {
      baseline_run_id: string;
      treated_run_id: string;
      annual_frequency?: string | null;
      risk_id?: string | null;
    };
    /** POST /simulation-comparisons: the paired comparison document (PAIRED-SEED-1.0) plus the financial block. */
    ComparisonDocument: {
      schema_version: string;
      method_version: string;
      paired: boolean;
      synthetic_only: boolean;
      baseline_run_id: string;
      treated_run_id: string;
      control_set?: {
        [key: string]: unknown;
      } | null;
      impact_score: components["schemas"]["ComparisonImpactScore"];
      quantile_reduction: {
        [key: string]: string;
      };
      service_deltas: (components["schemas"]["ComparisonServiceDelta"])[];
      component_deltas: (components["schemas"]["ComparisonComponentDelta"])[];
      assumptions: (string)[];
      financial?: components["schemas"]["ComparisonFinancial"] | null;
      [key: string]: unknown;
    };
    /** ALE reduction, ROSI and payback of a baseline/treated comparison (FIN-1.0 section 5). Since 0.23.0-working. */
    ComparisonFinancial: {
      method_version: string;
      currency: "KZT";
      annual_frequency: string;
      annual_frequency_source: "request" | "risk_assessment" | "risk_likelihood_scale" | "assumed_one_per_year";
      risk_id?: string | null;
      baseline_loss_kzt?: string | null;
      treated_loss_kzt?: string | null;
      loss_reduction_kzt?: string | null;
      baseline_ale_kzt?: string | null;
      treated_ale_kzt?: string | null;
      ale_reduction_kzt?: string | null;
      implementation_cost_kzt?: string | null;
      annual_maintenance_kzt?: string | null;
      first_year_cost_kzt?: string | null;
      rosi?: string | null;
      rosi_percent?: string | null;
      payback_years?: string | null;
      pays_back?: boolean | null;
      notes?: (string)[];
      [key: string]: unknown;
    };
    ComparisonImpactScore: {
      baseline: string;
      treated: string;
      absolute_reduction: string;
      relative_reduction_percent: string;
      improved: boolean;
      [key: string]: unknown;
    };
    ComparisonServiceDelta: {
      service_id: string;
      availability_change: string;
      impact_reduction: string;
      [key: string]: unknown;
    };
    ComponentCreate: {
      external_key: string;
      name: string;
      component_type: string;
      criticality: "low" | "medium" | "high" | "critical";
      capacity?: number | string | null;
    };
    ComponentPage: {
      items: (components["schemas"]["ComponentRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    ComponentProvenancePage: {
      items: (components["schemas"]["ComponentProvenanceRead"])[];
    };
    ComponentProvenanceRead: {
      source_type: "manual" | "csv" | "json" | "synthetic" | "document" | "derived";
      source_ref: string | null;
      observed_at: string;
      confidence: string;
      verification_status: "unverified" | "reviewed" | "approved" | "rejected";
      verified_by_role: "Admin" | "Modeler" | "Analyst" | "Viewer" | null;
      field_name: string | null;
      note: string | null;
      source_dataset_version_id: string | null;
      source_sha256: string | null;
    };
    ComponentRead: {
      id: string;
      model_id: string;
      external_key: string;
      name: string;
      component_type: string;
      criticality: "low" | "medium" | "high" | "critical";
      capacity: string | null;
      created_at: string;
      updated_at: string;
    };
    ComponentUpdate: {
      external_key?: string | null;
      name?: string | null;
      component_type?: string | null;
      criticality?: "low" | "medium" | "high" | "critical" | null;
      capacity?: number | string | null;
    };
    ControlEffectCreate: {
      protective_control_id: string;
      target_type: "component" | "dependency" | "redundancy_group";
      target_id: string;
      parameter_name: "failure_probability_multiplier" | "propagation_probability_multiplier" | "recovery_time_multiplier";
      multiplier: number | string;
    };
    ControlEffectPage: {
      items: (components["schemas"]["ControlEffectRead"])[];
      total: number;
    };
    /** 0.22.0: one effect of a control set (which control, which target, which multiplier). */
    ControlEffectRead: {
      protective_control_id: string;
      target_type: "component" | "dependency" | "redundancy_group";
      target_id: string;
      parameter_name: string;
      multiplier: string;
    };
    ControlSetCreate: {
      model_id: string;
      name: string;
      effects: (components["schemas"]["ControlEffectCreate"])[];
    };
    /** Financial parameters of a control set (0.23.0). A set without a row has both amounts null. */
    ControlSetFinancialsRead: {
      control_set_id: string;
      model_id: string;
      currency: "KZT";
      implementation_cost_kzt: string | null;
      annual_maintenance_kzt: string | null;
      is_synthetic: boolean;
      row_version: number | null;
      updated_by: string | null;
      updated_at: string | null;
    };
    ControlSetFinancialsWrite: {
      implementation_cost_kzt?: string | null;
      annual_maintenance_kzt?: string | null;
      is_synthetic?: boolean;
      expected_row_version?: number | null;
    };
    ControlSetPage: {
      items: (components["schemas"]["ControlSetRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    ControlSetRead: {
      id: string;
      organization_id: string;
      model_id: string;
      name: string;
      version_no: number;
      status: string;
      checksum: string | null;
      effect_count: number;
      created_at: string;
      published_at: string | null;
    };
    DatasetCreate: {
      name: string;
      max_runs?: number;
    };
    DatasetPage: {
      items: (components["schemas"]["DatasetRead"])[];
      total: number;
    };
    DatasetRead: {
      id: string;
      name: string;
      version_no: number;
      feature_schema_version: string;
      row_count: number;
      checksum: string;
      validation_status: string;
      created_at: string;
    };
    DependencyCreate: {
      provider_id: string;
      dependent_id: string;
      dependency_type: "hard" | "soft" | "capacity" | "data" | "control";
      weight: number | string;
      propagation_probability?: number | string | null;
      delay_steps?: number;
    };
    DependencyPage: {
      items: (components["schemas"]["DependencyRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    DependencyRead: {
      id: string;
      model_id: string;
      provider_id: string;
      dependent_id: string;
      dependency_type: "hard" | "soft" | "capacity" | "data" | "control";
      weight: string;
      propagation_probability: string | null;
      delay_steps: number;
      created_at: string;
      updated_at: string;
    };
    DependencyUpdate: {
      provider_id?: string | null;
      dependent_id?: string | null;
      dependency_type?: "hard" | "soft" | "capacity" | "data" | "control" | null;
      weight?: number | string | null;
      propagation_probability?: number | string | null;
      delay_steps?: number | null;
    };
    ExecutionSemantics: {
      mode: "deterministic" | "monte_carlo";
      kind: "conditional_on_initial_failures" | "sampled_iterations";
      description: string;
      [key: string]: unknown;
    };
    ExperimentalReadinessRead: {
      dataset_version_id: string;
      purpose: "experimental_ml";
      label: "Эксперимент · внешние данные · не проверено";
      granted: boolean;
      experimental_training_enabled: boolean;
      eligible: boolean;
      blockers: (components["schemas"]["TrainingBlockerRead"])[];
      approved_mapping_id: string | null;
      preparation_id: string | null;
      preparation_status: "queued" | "running" | "succeeded" | "failed" | "cancelled" | null;
      can_create_mapping: boolean;
      can_prepare: boolean;
      can_train: boolean;
    };
    ExperimentalSplitRows: {
      train: number;
      validation: number;
      test: number;
    };
    ExperimentalTrainingRunCreate: {
      mapping_id: string;
      preparation_id: string;
      seed?: number;
      alpha?: number | string;
    };
    ExperimentalTrainingRunPage: {
      items: (components["schemas"]["ExperimentalTrainingRunRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    ExperimentalTrainingRunRead: {
      id: string;
      dataset_version_id: string;
      mapping_id: string;
      preparation_id: string;
      status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
      validation_status: "experimental_external";
      label: "Эксперимент · внешние данные · не проверено";
      algorithm: string;
      seed: number;
      hyperparameters: {
        [key: string]: unknown;
      };
      metrics: {
        [key: string]: unknown;
      } | null;
      rows: components["schemas"]["ExperimentalSplitRows"] | null;
      design_width: number | null;
      artifact_checksum: string | null;
      result_checksum: string | null;
      config_checksum: string;
      mapping_checksum: string;
      policy_snapshot_checksum: string;
      asset_sha256: string;
      preparation_result_checksum: string;
      attempt: number;
      max_attempts: number;
      failure_code: "checksum_drift.mapping" | "checksum_drift.profile" | "checksum_drift.policy_snapshot" | "checksum_drift.asset" | "checksum_drift.config" | "policy.blocked" | "mapping.not_approved" | "mapping.unsupported" | "accounting.row_count_mismatch" | "accounting.sum_mismatch" | "schema.header_mismatch" | "schema.type_mismatch" | "split.group_overlap" | "split.min_rows" | "limits.rows_exceeded" | "limits.timeout" | "limits.memory" | "lease_expired" | "internal_error" | "train.prep_mismatch" | "train.degenerate" | null;
      created_by: string;
      created_at: string;
      updated_at: string;
      started_at: string | null;
      completed_at: string | null;
    };
    /** A fact the server extracted from the result. ``label`` is an untrusted name: it is never sent */
    ExplanationFact: {
      fact_id: string;
      kind: "execution_mode" | "impact_score" | "quantile" | "zero_impact_share" | "iterations" | "asset_impact" | "service_impact" | "financial_total" | "financial_quantile" | "service_loss" | "financial_note";
      value?: string | number | null;
      quantile?: "p05" | "p10" | "p50" | "p90" | "p95" | "mean" | null;
      final_state?: string | null;
      criticality?: string | null;
      first_impact_step?: number | null;
      contribution?: string | null;
      failure_frequency?: string | null;
      service_impact?: string | null;
      availability?: string | null;
      mode?: string | null;
      loss_kzt?: string | null;
      complete?: boolean | null;
      is_synthetic?: boolean | null;
      downtime_hours?: string | null;
      rto_breached?: boolean | null;
      unrecovered_to_horizon?: boolean | null;
      code?: string | null;
      label?: string | null;
    };
    ExplanationJobAccepted: {
      job_id: string;
      status?: "queued";
      status_url: string;
    };
    ExplanationJobError: {
      code: string;
      detail: string;
    };
    ExplanationJobRead: {
      job_id: string;
      run_id: string;
      status: "queued" | "running" | "succeeded" | "failed";
      ai_generated?: true;
      created_at: string;
      started_at?: string | null;
      finished_at?: string | null;
      result?: components["schemas"]["ExplanationResult"] | null;
      error?: components["schemas"]["ExplanationJobError"] | null;
    };
    ExplanationResult: {
      ai_generated?: true;
      verified?: false;
      llm_model: string;
      prompt_version: string;
      facts_sha256: string;
      facts: (components["schemas"]["ExplanationFact"])[];
      statements: (components["schemas"]["ExplanationStatement"])[];
    };
    ExplanationStatement: {
      template: "mode_meaning" | "overall_impact" | "typical_and_tail" | "low_tail" | "no_impact_share" | "asset_affected" | "service_affected" | "financial_total" | "financial_mean" | "financial_typical_and_tail" | "service_loss" | "financial_note";
      fact_ids: (string)[];
      text: string;
    };
    ExternalDatasetAssetPage: {
      items: (components["schemas"]["ExternalDatasetAssetRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    ExternalDatasetAssetRead: {
      id: string;
      original_filename: string;
      asset_format: "csv" | "json" | "ndjson" | "parquet" | "xlsx";
      declared_media_type: string | null;
      detected_media_type: string;
      byte_size: number;
      sha256: string;
      status: "quarantined" | "validating" | "profiled" | "review_required" | "approved" | "rejected" | "failed";
      created_at: string;
    };
    ExternalDatasetColumnRead: {
      ordinal_no: number;
      source_name: string;
      normalized_name: string;
      inferred_type: "string" | "integer" | "number" | "boolean" | "date" | "datetime";
      column_role: "feature" | "target" | "identifier" | "group" | "ignored";
      nullable: boolean;
      sensitivity: "none" | "personal" | "secret" | "restricted";
      missing_count: number;
      missing_ratio: number;
      distinct_count_lower_bound: number;
      distinct_count_capped: boolean;
      type_counts: {
        [key: string]: number;
      };
      expected_min: number | null;
      expected_max: number | null;
      out_of_range_count: number;
    };
    ExternalDatasetDetectorRuleRead: {
      code: string;
      finding_type: string;
      severity: "info" | "warning" | "critical";
      title: string;
      acceptable: boolean;
    };
    ExternalDatasetFindingRead: {
      id: string;
      finding_type: "personal_data" | "secret" | "duplicate" | "missing_value" | "schema" | "quality" | "target_leakage";
      severity: "info" | "warning" | "critical";
      column_name: string | null;
      occurrence_count: number;
      status: "open" | "accepted" | "resolved" | "false_positive";
      code: string | null;
      title: string | null;
      acceptable: boolean;
      blocking: boolean;
      resolution: components["schemas"]["ExternalDatasetFindingResolutionRead"] | null;
    };
    ExternalDatasetFindingResolutionCreate: {
      decision: "accepted" | "false_positive";
      rationale: string;
    };
    ExternalDatasetFindingResolutionRead: {
      decision: "accepted" | "false_positive";
      rationale: string;
      decided_by: string;
      decided_at: string;
    };
    ExternalDatasetPolicyBlockerRead: {
      reason: "policy.version_not_reviewable" | "policy.profile_missing" | "policy.provenance_missing" | "policy.retention_expired" | "policy.finding_unresolved" | "policy.finding_not_acceptable" | "policy.personal_data_undeclared";
      finding_id: string | null;
    };
    ExternalDatasetPolicyRead: {
      approvable: boolean;
      blockers: (components["schemas"]["ExternalDatasetPolicyBlockerRead"])[];
    };
    ExternalDatasetProvenanceCreate: {
      source_owner: string;
      source_uri?: string | null;
      lawful_basis: "consent" | "contract" | "legal_obligation" | "vital_interests" | "public_task" | "legitimate_interests" | "no_personal_data";
      permitted_purposes: ("cyber_risk_modelling" | "model_training" | "model_validation" | "reporting" | "research")[];
      license_or_terms: string;
      contains_personal_data: boolean;
      retention_until?: string | null;
    };
    ExternalDatasetProvenanceRead: {
      source_owner: string;
      source_uri: string | null;
      lawful_basis: "consent" | "contract" | "legal_obligation" | "vital_interests" | "public_task" | "legitimate_interests" | "no_personal_data";
      permitted_purposes: (string)[];
      license_or_terms: string;
      contains_personal_data: boolean;
      retention_until: string | null;
      recorded_by: string;
      recorded_at: string;
    };
    /** New version of an existing dataset file with an explicit target column (V14.6a.1). */
    ExternalDatasetReprofileCreate: {
      dataset_name: string;
      target_column: string;
    };
    ExternalDatasetReviewDecisionCreate: {
      decision: "approved" | "rejected";
      rationale: string;
    };
    ExternalDatasetReviewDecisionRead: {
      id: string;
      decision: "approved" | "rejected";
      decided_by: string;
      decided_at: string;
      profile_checksum: string;
    };
    ExternalDatasetReviewHistoryRead: {
      submission: components["schemas"]["ExternalDatasetReviewSubmissionRead"] | null;
      decisions: (components["schemas"]["ExternalDatasetReviewDecisionRead"])[];
    };
    ExternalDatasetReviewSubmissionRead: {
      id: string;
      dataset_version_id: string;
      submitted_by: string;
      profile_checksum: string;
      status: "pending" | "approved" | "rejected" | "superseded";
      submitted_at: string;
      decided_at: string | null;
    };
    ExternalDatasetValidationJobCreate: {
      dataset_name: string;
      target_column?: string | null;
    };
    ExternalDatasetValidationJobDetail: {
      id: string;
      asset_id: string;
      dataset_name: string;
      target_column: string | null;
      status: "queued" | "running" | "completed" | "error";
      profiler_version: string;
      max_rows: number;
      outcome: "profiled" | "review_required" | "failed" | null;
      failure_code: string | null;
      dataset_version_id: string | null;
      based_on_version_id: string | null;
      training_eligible: false;
      created_at: string;
      started_at: string | null;
      completed_at: string | null;
      report: components["schemas"]["ExternalDatasetVersionRead"] | null;
    };
    ExternalDatasetValidationJobRead: {
      id: string;
      asset_id: string;
      dataset_name: string;
      target_column: string | null;
      status: "queued" | "running" | "completed" | "error";
      profiler_version: string;
      max_rows: number;
      outcome: "profiled" | "review_required" | "failed" | null;
      failure_code: string | null;
      dataset_version_id: string | null;
      based_on_version_id: string | null;
      training_eligible: false;
      created_at: string;
      started_at: string | null;
      completed_at: string | null;
    };
    ExternalDatasetVersionRead: {
      id: string;
      asset_id: string;
      name: string;
      version_no: number;
      dataset_mode: "external";
      status: "profiled" | "review_required" | "failed" | "approved" | "rejected";
      training_eligible: boolean;
      target_column: string | null;
      row_count: number | null;
      column_count: number | null;
      missing_cell_count: number | null;
      duplicate_row_count: number | null;
      profiler_version: string | null;
      report_format: string | null;
      detector_ruleset: string | null;
      profile_checksum: string | null;
      failure_code: string | null;
      created_at: string;
      profiled_at: string | null;
      policy: components["schemas"]["ExternalDatasetPolicyRead"];
      columns: (components["schemas"]["ExternalDatasetColumnRead"])[];
      findings: (components["schemas"]["ExternalDatasetFindingRead"])[];
    };
    ExternalTrainingEligibilityRead: {
      dataset_version_id: string;
      evaluated_at: string;
      rule_version: string;
      eligible: boolean;
      blockers: (components["schemas"]["TrainingBlockerRead"])[];
      approved_mapping: components["schemas"]["ApprovedMappingSummary"] | null;
      training_enabled: false;
      experimental_training_enabled: boolean;
    };
    FeatureMappingColumn: {
      column: string;
      role: "feature" | "target" | "identifier" | "group" | "time" | "ignore";
      feature_type?: "numeric" | "categorical" | "boolean" | "datetime" | null;
      transform?: components["schemas"]["NumericTransform"] | components["schemas"]["CategoricalTransform"] | components["schemas"]["BooleanTransform"] | null;
    };
    FeatureMappingCreate: {
      feature_schema_version: string;
      target: components["schemas"]["FeatureMappingTarget"];
      split: components["schemas"]["FeatureMappingSplit"];
      columns: (components["schemas"]["FeatureMappingColumn"])[];
      based_on_mapping_id?: string | null;
    };
    FeatureMappingDecisionCreate: {
      decision: "approve" | "reject";
      rationale: string;
      mapping_checksum: string;
      policy_snapshot_checksum: string;
    };
    FeatureMappingDecisionRead: {
      id: string;
      voter_id: string;
      decision: "approve" | "reject";
      decided_at: string;
    };
    FeatureMappingPage: {
      items: (components["schemas"]["FeatureMappingSummary"])[];
      total: number;
      limit: number;
      offset: number;
    };
    FeatureMappingRead: {
      id: string;
      dataset_version_id: string;
      version_no: number;
      based_on_mapping_id: string | null;
      status: "draft" | "submitted" | "approved" | "rejected" | "superseded" | "revoked";
      row_version: number;
      feature_schema_version: string;
      split_strategy: "group_time" | "group" | "time" | "random_stratified";
      target_column: string;
      target_kind: "binary" | "continuous";
      positive_label: "1" | "true" | null;
      mapping_document: {
        [key: string]: unknown;
      };
      mapping_checksum: string;
      profile_checksum: string;
      provenance_checksum: string | null;
      policy_snapshot: {
        [key: string]: unknown;
      } | null;
      policy_snapshot_checksum: string | null;
      created_by: string;
      created_at: string;
      updated_at: string;
      submitted_by: string | null;
      submitted_at: string | null;
      decided_at: string | null;
      superseded_by: string | null;
      superseded_at: string | null;
      revoked_at: string | null;
      revoked_by: string | null;
      approval_mode: "two_person" | "sole_holder";
      holder_approved_by: string | null;
      approvals_required: number;
      approvals_count: number;
      decisions: (components["schemas"]["FeatureMappingDecisionRead"])[];
    };
    FeatureMappingSplit: {
      strategy: "group_time" | "group" | "time" | "random_stratified";
      fractions_percent: components["schemas"]["SplitFractions"];
      embargo_seconds?: number;
      min_rows: components["schemas"]["SplitMinimums"];
      min_positive?: components["schemas"]["SplitMinimums"] | null;
      dedup?: "exact" | "none";
      justification?: string | null;
    };
    FeatureMappingSummary: {
      id: string;
      version_no: number;
      status: "draft" | "submitted" | "approved" | "rejected" | "superseded" | "revoked";
      row_version: number;
      mapping_checksum: string;
      split_strategy: string;
      created_by: string;
      created_at: string;
      submitted_at: string | null;
      decided_at: string | null;
      approval_mode: "two_person" | "sole_holder";
    };
    FeatureMappingTarget: {
      column: string;
      kind: "binary" | "continuous";
      positive_label?: "1" | "true" | null;
    };
    FeatureMappingUpdate: {
      feature_schema_version: string;
      target: components["schemas"]["FeatureMappingTarget"];
      split: components["schemas"]["FeatureMappingSplit"];
      columns: (components["schemas"]["FeatureMappingColumn"])[];
    };
    FinancialControlSetParams: {
      control_set_id: string;
      implementation_cost_kzt?: string | null;
      annual_maintenance_kzt?: string | null;
      is_synthetic?: boolean | null;
      row_version?: number | null;
      [key: string]: unknown;
    };
    /** Parameters copied into the result at launch: the result stays immutable with its parameters. */
    FinancialParamsSnapshot: {
      services: (components["schemas"]["FinancialServiceParams"])[];
      control_set?: components["schemas"]["FinancialControlSetParams"] | null;
      [key: string]: unknown;
    };
    FinancialServiceMonteCarlo: {
      mean_kzt?: string | null;
      p50_kzt?: string | null;
      p90_kzt?: string | null;
      p95_kzt?: string | null;
      affected_share?: string | null;
      unrecovered_share?: string | null;
      rto_breach_share?: string | null;
      [key: string]: unknown;
    };
    FinancialServiceParams: {
      service_id: string;
      revenue_loss_per_hour_kzt?: string | null;
      data_loss_cost_per_hour_kzt?: string | null;
      incident_fixed_cost_kzt?: string | null;
      rto_breach_penalty_kzt?: string | null;
      is_synthetic?: boolean | null;
      row_version?: number | null;
      [key: string]: unknown;
    };
    FinancialServiceResult: {
      service_id: string;
      status: "calculated" | "no_parameters";
      affected?: boolean | null;
      downtime_minutes?: string | null;
      downtime_hours?: string | null;
      unrecovered_to_horizon?: boolean | null;
      rto_target_minutes?: number | null;
      rto_breached?: boolean | null;
      revenue_loss_kzt?: string | null;
      rto_breach_penalty_kzt?: string | null;
      incident_fixed_cost_kzt?: string | null;
      loss_kzt?: string | null;
      missing_parameters?: (string)[];
      data_loss?: "not_calculated";
      monte_carlo?: components["schemas"]["FinancialServiceMonteCarlo"] | null;
      [key: string]: unknown;
    };
    FinancialTotal: {
      loss_kzt?: string | null;
      mean_kzt?: string | null;
      p50_kzt?: string | null;
      p90_kzt?: string | null;
      p95_kzt?: string | null;
      services_calculated: number;
      services_without_parameters: number;
      complete: boolean;
      [key: string]: unknown;
    };
    HTTPValidationError: {
      detail?: (components["schemas"]["ValidationError"])[];
    };
    ImportCommitted: {
      import_id: string;
      model_id: string;
      model_status: string;
      model_url: string;
    };
    ImportFromDatasetCreate: {
      dataset_version_id: string;
      model_name?: string | null;
    };
    ImportFromDatasetCreated: {
      import_id: string;
      format: "json";
      status: "uploaded";
      size_bytes: number;
      content_sha256: string;
      source_dataset_version_id: string;
      source_sha256: string;
      validate_url: string;
      preview_url: string;
    };
    ImportPreview: {
      import_id: string;
      status: string;
      format: string;
      original_filename: string;
      size_bytes: number;
      content_sha256: string;
      validation_report: {
        [key: string]: unknown;
      } | null;
      committed_model_id: string | null;
    };
    ImportUploaded: {
      import_id: string;
      format: string;
      status: string;
      size_bytes: number;
      content_sha256: string;
      validate_url: string;
      preview_url: string;
    };
    ImportValidationAccepted: {
      import_id: string;
      status: string;
      validation_status: string;
      preview_url: string;
      issue_count: number;
    };
    InfrastructureReadinessCheck: {
      code: "schema" | "file_sha256" | "provenance" | "usage_rights" | "privacy_findings" | "organization";
      passed: boolean;
      reasons: (string)[];
    };
    /** Server checks of one dataset version for the purpose infrastructure_model. */
    InfrastructureReadinessRead: {
      purpose: "infrastructure_model";
      records_schema: "infrastructure-records-1.0";
      dataset_version_id: string;
      source_sha256: string;
      records: components["schemas"]["InfrastructureRecordCounts"] | null;
      checks: (components["schemas"]["InfrastructureReadinessCheck"])[];
      ready: boolean;
      granted: boolean;
      can_import: boolean;
    };
    InfrastructureRecordCounts: {
      component?: number;
      dependency?: number;
      business_service?: number;
      service_component?: number;
    };
    LiveResponse: {
      status: string;
    };
    /** What the reviewer kept after editing the draft, and the import that carries it. */
    LlmDraftAccept: {
      import_id: string;
      components_kept: number;
      dependencies_kept: number;
      dependencies_removed: number;
      dependencies_reversed: number;
    };
    LlmDraftAccepted: {
      job_id: string;
      import_id: string;
      accepted?: true;
    };
    LlmDraftJobAccepted: {
      job_id: string;
      status?: "queued";
      status_url: string;
    };
    LlmDraftJobError: {
      code: string;
      detail: string;
    };
    LlmDraftJobRead: {
      job_id: string;
      status: "queued" | "running" | "succeeded" | "failed";
      ai_generated?: true;
      created_at: string;
      started_at?: string | null;
      finished_at?: string | null;
      result?: components["schemas"]["LlmDraftResult"] | null;
      error?: components["schemas"]["LlmDraftJobError"] | null;
    };
    LlmDraftRequest: {
      text: string;
      name?: string | null;
    };
    LlmDraftResult: {
      ai_generated?: true;
      llm_model: string;
      input_sha256: string;
      counts: {
        [key: string]: number;
      };
      warnings: (string)[];
      defaults_applied: (string)[];
      validation: {
        [key: string]: unknown;
      };
      draft: {
        [key: string]: unknown;
      };
    };
    LoginRequest: {
      username: string;
      password: string;
    };
    ModelCreate: {
      name: string;
      description?: string | null;
    };
    ModelUpdate: {
      name?: string | null;
      description?: string | null;
    };
    ModelValidationReport: {
      status: "valid" | "invalid";
      model_id: string;
      counts: {
        [key: string]: number;
      };
      issues: ({
        [key: string]: unknown;
      })[];
    };
    ModelVersionCreate: {
      name?: string | null;
      description?: string | null;
    };
    MonteCarloQuantiles: {
      p05?: string | null;
      p10?: string | null;
      p50: string;
      p90: string;
      p95: string;
      [key: string]: unknown;
    };
    MonteCarloSummary: {
      iterations: number;
      master_seed: number;
      quantiles: components["schemas"]["MonteCarloQuantiles"];
      confidence_interval_95?: {
        [key: string]: string;
      } | null;
      representative_trace?: string | null;
      zero_impact_iterations?: number | null;
      zero_impact_share?: string | null;
      [key: string]: unknown;
    };
    NumericTransform: {
      kind: "numeric";
      missing: "median" | "mean" | "zero";
      scale: "zscore" | "minmax" | "none";
      outliers: "none" | "clip" | "winsorize";
    };
    ParameterSetCreate: {
      model_id: string;
      name: string;
      mode?: "deterministic" | "monte_carlo";
      max_steps?: number;
      step_duration_minutes?: number | string;
      monte_carlo_iterations?: number | null;
      parameters?: {
        [key: string]: unknown;
      };
    };
    ParameterSetPage: {
      items: (components["schemas"]["ParameterSetRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    ParameterSetRead: {
      id: string;
      organization_id: string;
      model_id: string;
      name: string;
      version_no: number;
      mode: string;
      max_steps: number;
      step_duration_minutes: string;
      monte_carlo_iterations: number | null;
      parameters: {
        [key: string]: unknown;
      };
      checksum: string | null;
      status: string;
      created_at: string;
      published_at: string | null;
    };
    PredictionCreate: {
      run_id: string;
    };
    PredictionRead: {
      id: string;
      model_id: string;
      run_id: string;
      predicted_impact_score: number;
      risk_band: string;
      validation_status: string;
      feature_checksum: string;
      prediction_checksum: string;
      created_at: string;
    };
    PrepJobCreate: {
      mapping_id: string;
    };
    PrepJobPage: {
      items: (components["schemas"]["PrepJobRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    PrepJobRead: {
      id: string;
      kind: "prepare";
      dataset_version_id: string;
      mapping_id: string;
      status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
      attempt: number;
      max_attempts: number;
      mapping_checksum: string;
      profile_checksum: string;
      policy_snapshot_checksum: string;
      asset_sha256: string;
      config_checksum: string;
      result: components["schemas"]["PrepResult"] | null;
      result_checksum: string | null;
      failure_code: "checksum_drift.mapping" | "checksum_drift.profile" | "checksum_drift.policy_snapshot" | "checksum_drift.asset" | "checksum_drift.config" | "policy.blocked" | "mapping.not_approved" | "mapping.unsupported" | "accounting.row_count_mismatch" | "accounting.sum_mismatch" | "schema.header_mismatch" | "schema.type_mismatch" | "split.group_overlap" | "split.min_rows" | "limits.rows_exceeded" | "limits.timeout" | "limits.memory" | "lease_expired" | "internal_error" | null;
      requested_by: string;
      created_at: string;
      updated_at: string;
      started_at: string | null;
      finished_at: string | null;
    };
    /** Aggregates and checksums only: no dataset values, identifiers or group values. */
    PrepResult: {
      rows_read: number;
      rows: components["schemas"]["PrepSplitRows"];
      excluded: {
        [key: string]: number;
      };
      groups: components["schemas"]["PrepSplitGroups"];
      group_overlap: 0;
      design_width: number;
      levels_per_categorical: {
        [key: string]: number;
      };
      split_checksum: string;
      preprocessing_checksum: string;
      config_checksum: string;
      result_checksum: string;
    };
    PrepSplitGroups: {
      total: number;
      train: number;
      validation: number;
      test: number;
    };
    PrepSplitRows: {
      train: number;
      validation: number;
      test: number;
    };
    ProtectiveControlCreate: {
      name: string;
      control_type: string;
      description?: string | null;
    };
    ProtectiveControlPage: {
      items: (components["schemas"]["ProtectiveControlRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    ProtectiveControlRead: {
      id: string;
      organization_id: string;
      name: string;
      control_type: string;
      version_no: number;
      status: string;
      description: string | null;
      checksum: string | null;
      created_at: string;
      published_at: string | null;
    };
    PublicationDecision: {
      decision_note?: string | null;
    };
    ReadyResponse: {
      status: string;
      database: string;
    };
    RiskCreate: {
      code: string;
      title: string;
      description?: string | null;
      category: "cyber" | "availability" | "confidentiality" | "integrity" | "third_party" | "compliance" | "operational";
      owner_user_id?: string | null;
      model_id?: string | null;
      source_run_id?: string | null;
      asset_ids?: (string)[];
    };
    RiskDashboard: {
      total: number;
      by_status: {
        [key: string]: number;
      };
      by_band: {
        [key: string]: number;
      };
      overdue_actions: number;
      open_actions: number;
    };
    /** ALE of a risk (FIN-1.0 section 4). Calculated when the risk is read, not stored. Since 0.23.0-working. */
    RiskFinancial: {
      method_version: string;
      currency: "KZT";
      single_loss_kzt?: string | null;
      annual_frequency?: string | null;
      annual_frequency_source?: "assessment" | "likelihood_scale" | null;
      ale_kzt?: string | null;
      residual_annual_frequency?: string | null;
      residual_annual_frequency_source?: "assessment" | "likelihood_scale" | null;
      residual_ale_kzt?: string | null;
      ale_reduction_kzt?: string | null;
      notes?: (string)[];
      [key: string]: unknown;
    };
    RiskPage: {
      items: (components["schemas"]["RiskRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    RiskRead: {
      id: string;
      organization_id: string;
      code: string;
      title: string;
      description: string | null;
      category: string;
      status: string;
      owner_user_id: string | null;
      model_id: string | null;
      source_run_id: string | null;
      version_no: number;
      asset_ids: (string)[];
      financial?: components["schemas"]["RiskFinancial"] | null;
      latest_inherent_score: number | null;
      latest_inherent_band: string | null;
      latest_residual_score: number | null;
      latest_residual_band: string | null;
      assessment_count: number;
      action_count: number;
      open_action_count: number;
      created_by: string;
      created_at: string;
      updated_at: string;
    };
    RiskUpdate: {
      title?: string | null;
      description?: string | null;
      category?: "cyber" | "availability" | "confidentiality" | "integrity" | "third_party" | "compliance" | "operational" | null;
      status?: "identified" | "assessed" | "treatment_planned" | "accepted" | "closed" | null;
      owner_user_id?: string | null;
      source_run_id?: string | null;
    };
    Role: "Admin" | "Modeler" | "Analyst" | "Viewer";
    RunAccepted: {
      run_id: string;
      status: string;
      status_url: string;
      result_url: string;
      correlation_id: string;
    };
    RunCreate: {
      scenario_version_id: string;
      parameter_set_version_id: string;
      control_set_id?: string | null;
      master_seed: number;
      iterations?: number | null;
      include_trace?: boolean;
    };
    RunPage: {
      items: (components["schemas"]["RunRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    RunRead: {
      id: string;
      model_id: string;
      scenario_version_id: string;
      parameter_set_version_id: string;
      mode: string;
      control_set_id: string | null;
      status: string;
      phase: string;
      progress_percent: number;
      current_step: number | null;
      iterations_completed: number | null;
      iteration_count: number | null;
      simulator_version: string;
      impact_method_version: string;
      master_seed: number;
      validation_status: string;
      error: {
        [key: string]: unknown;
      } | null;
      created_at: string;
      updated_at: string;
      started_at: string | null;
      finished_at: string | null;
    };
    ScenarioCreate: {
      name: string;
      description?: string | null;
      model_id: string;
      seeds?: (components["schemas"]["ScenarioSeedCreate"])[];
      recoveries?: (components["schemas"]["ScenarioRecoveryCreate"])[];
      common_cause_events?: (components["schemas"]["CommonCauseCreate"])[];
    };
    ScenarioRecoveryCreate: {
      component_id: string;
      recovery_start_delay_steps?: number;
      recovery_time_steps?: number;
    };
    ScenarioRecoveryRead: {
      component_id: string;
      recovery_start_delay_steps: number;
      recovery_time_steps: number;
    };
    ScenarioSeedCreate: {
      component_id: string;
      initial_state: "degraded" | "failed";
      start_step?: number;
      initial_failure_probability?: number | string | null;
    };
    ScenarioSeedRead: {
      component_id: string;
      initial_state: string;
      start_step: number;
      initial_failure_probability: string | null;
    };
    /** 0.22.0: a published scenario version with where the attack starts and how assets recover. */
    ScenarioVersionDetail: {
      scenario_id: string;
      version_id: string;
      organization_id: string;
      model_id: string;
      name: string;
      description: string | null;
      version_no: number;
      status: string;
      validation_status: string;
      checksum: string | null;
      created_at: string;
      published_at: string | null;
      seeds: (components["schemas"]["ScenarioSeedRead"])[];
      recoveries: (components["schemas"]["ScenarioRecoveryRead"])[];
      common_cause_events: (components["schemas"]["CommonCauseRead"])[];
    };
    ScenarioVersionPage: {
      items: (components["schemas"]["ScenarioVersionRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    ScenarioVersionRead: {
      scenario_id: string;
      version_id: string;
      organization_id: string;
      model_id: string;
      name: string;
      description: string | null;
      version_no: number;
      status: string;
      validation_status: string;
      checksum: string | null;
      created_at: string;
      published_at: string | null;
    };
    ServiceComponentRead: {
      component_id: string;
      mandatory: boolean;
      weight: string;
    };
    /** Financial block of a result document (FIN-1.0 section 3). Since 0.23.0-working. */
    SimulationFinancial: {
      method_version: string;
      currency: "KZT";
      mode: "deterministic" | "monte_carlo";
      is_synthetic: boolean;
      params_snapshot: components["schemas"]["FinancialParamsSnapshot"];
      services: (components["schemas"]["FinancialServiceResult"])[];
      total: components["schemas"]["FinancialTotal"];
      notes?: (string)[];
      [key: string]: unknown;
    };
    /** GET /simulation-runs/{run_id}/result: the stored result document plus fields added when read. */
    SimulationResultDocument: {
      run_id: string;
      impact_score: string;
      validation_status: string;
      execution_semantics?: components["schemas"]["ExecutionSemantics"] | null;
      monte_carlo?: components["schemas"]["MonteCarloSummary"] | null;
      financial?: components["schemas"]["SimulationFinancial"] | null;
      [key: string]: unknown;
    };
    SplitFractions: {
      train: number;
      validation: number;
      test: number;
    };
    SplitMinimums: {
      train: number;
      validation: number;
      test: number;
    };
    TrainCreate: {
      dataset_id: string;
      name: string;
      alpha?: number;
    };
    TrainingBlockerRead: {
      code: string;
    };
    UserSummary: {
      id: string;
      username: string;
      roles: (components["schemas"]["Role"])[];
    };
    ValidationError: {
      loc: (string | number)[];
      msg: string;
      type: string;
      input?: {
        [key: string]: unknown;
      };
      ctx?: {
        [key: string]: unknown;
      };
    };
    VersionResponse: {
      name: string;
      version: string;
      document_status: string;
      environment: string;
      checked_at: string;
    };
    aegis_nexus__routers__infrastructure__ModelPage: {
      items: (components["schemas"]["aegis_nexus__routers__infrastructure__ModelRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    aegis_nexus__routers__infrastructure__ModelRead: {
      id: string;
      organization_id: string;
      version_no: number;
      status: "draft" | "validating" | "published" | "archived";
      name: string;
      description: string | null;
      checksum: string | null;
      created_by: string;
      created_at: string;
      updated_at: string;
      published_at: string | null;
      archived_at: string | null;
    };
    aegis_nexus__routers__ml__ModelPage: {
      items: (components["schemas"]["aegis_nexus__routers__ml__ModelRead"])[];
      total: number;
    };
    aegis_nexus__routers__ml__ModelRead: {
      id: string;
      dataset_id: string;
      name: string;
      version_no: number;
      status: "draft" | "published" | "archived";
      algorithm: string;
      feature_schema_version: string;
      metrics: {
        [key: string]: unknown;
      };
      checksum: string;
      created_at: string;
      published_at?: string | null;
    };
  };
}
