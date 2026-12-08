// Доменные типы — ТОЛЬКО псевдонимы сгенерированных из OpenAPI схем (src/api/schema.d.ts).
// Своих полей здесь не добавлять: при изменении контракта выполните `npm run gen:api`.

import type { components } from './schema';

type S = components['schemas'];

// --- auth / system ---
export type LoginRequest = S['LoginRequest'];
export type UserSummary = S['UserSummary'];
export type RoleName = S['Role'];
export type ReadyResponse = S['ReadyResponse'];
export type LiveResponse = S['LiveResponse'];
export type VersionResponse = S['VersionResponse'];
export type ApiContractResponse = S['ApiContractResponse'];

// --- infrastructure models ---
export type ModelRead = S['aegis_nexus__routers__infrastructure__ModelRead'];
export type ModelPage = S['aegis_nexus__routers__infrastructure__ModelPage'];
export type ModelStatus = ModelRead['status'];
export type ModelCreate = S['ModelCreate'];
export type ModelUpdate = S['ModelUpdate'];
export type ModelVersionCreate = S['ModelVersionCreate'];
export type ModelValidationReport = S['ModelValidationReport'];

export type ComponentRead = S['ComponentRead'];
export type ComponentPage = S['ComponentPage'];
export type ComponentCreate = S['ComponentCreate'];
export type ComponentUpdate = S['ComponentUpdate'];
export type Criticality = ComponentRead['criticality'];

export type DependencyRead = S['DependencyRead'];
export type DependencyPage = S['DependencyPage'];
export type DependencyCreate = S['DependencyCreate'];
export type DependencyUpdate = S['DependencyUpdate'];
export type DependencyType = DependencyRead['dependency_type'];
export type BusinessServiceRead = S['BusinessServiceRead'];
export type BusinessServicePage = S['BusinessServicePage'];

// --- scenarios / parameters / controls ---
export type ScenarioVersionRead = S['ScenarioVersionRead'];
export type ScenarioCreate = S['ScenarioCreate'];
export type ScenarioSeedCreate = S['ScenarioSeedCreate'];
export type ScenarioRecoveryCreate = S['ScenarioRecoveryCreate'];
export type CommonCauseCreate = S['CommonCauseCreate'];
export type ScenarioVersionPage = S['ScenarioVersionPage'];
export type ScenarioVersionDetail = S['ScenarioVersionDetail'];
export type ParameterSetRead = S['ParameterSetRead'];
export type ParameterSetCreate = S['ParameterSetCreate'];
export type ParameterSetPage = S['ParameterSetPage'];
export type ControlSetRead = S['ControlSetRead'];
export type ControlSetCreate = S['ControlSetCreate'];
export type ControlEffectCreate = S['ControlEffectCreate'];
export type ProtectiveControlCreate = S['ProtectiveControlCreate'];
export type ProtectiveControlRead = S['ProtectiveControlRead'];
export type ControlSetPage = S['ControlSetPage'];
export type ProtectiveControlPage = S['ProtectiveControlPage'];
export type ControlEffectPage = S['ControlEffectPage'];
export type ControlEffectRead = S['ControlEffectRead'];

// --- runs ---
export type RunCreate = S['RunCreate'];
export type RunAccepted = S['RunAccepted'];
export type RunRead = S['RunRead'];
export type RunPage = S['RunPage'];
export type ComparisonCreate = S['ComparisonCreate'];
export type PublicationDecision = S['PublicationDecision'];

// --- synthetic ML ---
export type DatasetCreate = S['DatasetCreate'];
export type DatasetRead = S['DatasetRead'];
// --- imports ---
export type ImportUploaded = S['ImportUploaded'];
export type ImportValidationAccepted = S['ImportValidationAccepted'];
export type ImportPreview = S['ImportPreview'];
export type LlmDraftJobAccepted = S['LlmDraftJobAccepted'];
export type LlmDraftJobRead = S['LlmDraftJobRead'];
export type ExplanationJobAccepted = S['ExplanationJobAccepted'];
export type ExplanationJobRead = S['ExplanationJobRead'];
export type ExplanationResult = S['ExplanationResult'];
export type ExplanationFact = S['ExplanationFact'];
export type ExplanationStatement = S['ExplanationStatement'];
export type LlmDraftResult = S['LlmDraftResult'];
export type LlmDraftAccept = S['LlmDraftAccept'];
export type LlmDraftAccepted = S['LlmDraftAccepted'];
export type ImportCommitted = S['ImportCommitted'];

export type ExternalDatasetAssetRead = S['ExternalDatasetAssetRead'];
export type ExternalDatasetAssetPage = S['ExternalDatasetAssetPage'];
export type ExternalDatasetAssetStatus = ExternalDatasetAssetRead['status'];
export type ExternalDatasetReviewDecisionCreate = S['ExternalDatasetReviewDecisionCreate'];
export type ExternalDatasetReviewDecisionRead = S['ExternalDatasetReviewDecisionRead'];
export type ExternalDatasetReviewSubmissionRead = S['ExternalDatasetReviewSubmissionRead'];
export type ExternalDatasetReviewHistoryRead = S['ExternalDatasetReviewHistoryRead'];
// 0.20.0 (issue #83): набор для модели инфраструктуры — только учётная запись с отдельным правом.
export type InfrastructureReadinessRead = S['InfrastructureReadinessRead'];
export type InfrastructureReadinessCheck = S['InfrastructureReadinessCheck'];
export type ImportFromDatasetCreate = S['ImportFromDatasetCreate'];
export type ImportFromDatasetCreated = S['ImportFromDatasetCreated'];
export type ComponentProvenanceRead = S['ComponentProvenanceRead'];
export type ComponentProvenancePage = S['ComponentProvenancePage'];
export type ExternalDatasetValidationJobCreate = S['ExternalDatasetValidationJobCreate'];
export type ExternalDatasetReprofileCreate = S['ExternalDatasetReprofileCreate'];
export type ExternalDatasetValidationJobRead = S['ExternalDatasetValidationJobRead'];
export type ExternalDatasetValidationJobDetail = S['ExternalDatasetValidationJobDetail'];
export type ExternalDatasetVersionRead = S['ExternalDatasetVersionRead'];
export type ExternalDatasetFindingResolutionCreate = S['ExternalDatasetFindingResolutionCreate'];
export type ExternalDatasetProvenanceCreate = S['ExternalDatasetProvenanceCreate'];
export type ExternalDatasetProvenanceRead = S['ExternalDatasetProvenanceRead'];
export type ExternalDatasetDetectorRuleRead = S['ExternalDatasetDetectorRuleRead'];

// --- V14.6a: external training eligibility and feature mapping ---
export type ExternalDatasetColumnRead = S['ExternalDatasetColumnRead'];
export type ExternalDatasetFindingRead = S['ExternalDatasetFindingRead'];
export type ExternalTrainingEligibilityRead = S['ExternalTrainingEligibilityRead'];
export type FeatureMappingCreate = S['FeatureMappingCreate'];
export type FeatureMappingUpdate = S['FeatureMappingUpdate'];
export type FeatureMappingRead = S['FeatureMappingRead'];
export type FeatureMappingPage = S['FeatureMappingPage'];
export type FeatureMappingSummary = S['FeatureMappingSummary'];
export type FeatureMappingStatus = FeatureMappingRead['status'];
export type FeatureMappingColumn = S['FeatureMappingColumn'];
export type FeatureMappingSplit = S['FeatureMappingSplit'];
export type FeatureMappingTarget = S['FeatureMappingTarget'];
export type FeatureMappingDecisionCreate = S['FeatureMappingDecisionCreate'];
export type FeatureMappingDecisionRead = S['FeatureMappingDecisionRead'];
export type NumericTransform = S['NumericTransform'];
export type CategoricalTransform = S['CategoricalTransform'];
export type BooleanTransform = S['BooleanTransform'];
// --- V14.6b: dataset preparation jobs (prepare only, no model training) ---
export type PrepJobCreate = S['PrepJobCreate'];
export type PrepJobRead = S['PrepJobRead'];
export type PrepJobPage = S['PrepJobPage'];
export type PrepJobStatus = PrepJobRead['status'];
export type PrepResult = S['PrepResult'];
// --- 0.21.0 (issue #93): экспериментальное обучение держателя experimental_ml (результат experimental_external) ---
export type ExperimentalReadinessRead = S['ExperimentalReadinessRead'];
export type ExperimentalTrainingRunCreate = S['ExperimentalTrainingRunCreate'];
export type ExperimentalTrainingRunRead = S['ExperimentalTrainingRunRead'];
export type ExperimentalTrainingRunPage = S['ExperimentalTrainingRunPage'];
export type ExperimentalTrainingRunStatus = ExperimentalTrainingRunRead['status'];
export type DatasetPage = S['DatasetPage'];
export type TrainCreate = S['TrainCreate'];
export type MlModelRead = S['aegis_nexus__routers__ml__ModelRead'];
export type MlModelPage = S['aegis_nexus__routers__ml__ModelPage'];
export type PredictionCreate = S['PredictionCreate'];
export type PredictionRead = S['PredictionRead'];

// --- risks and response ---
export type RiskCreate = S['RiskCreate'];
export type RiskUpdate = S['RiskUpdate'];
export type RiskRead = S['RiskRead'];
export type RiskPage = S['RiskPage'];
export type RiskDashboard = S['RiskDashboard'];
export type AssessmentCreate = S['AssessmentCreate'];
export type AssessmentRead = S['AssessmentRead'];
export type AssessmentPage = S['AssessmentPage'];
export type ActionCreate = S['ActionCreate'];
export type ActionUpdate = S['ActionUpdate'];
export type ActionRead = S['ActionRead'];
export type ActionPage = S['ActionPage'];

/**
 * Ответы, которые в OpenAPI 0.23.0-working описаны как `object` без схемы:
 * cascade-trace, simulation-comparisons, ml-capabilities,
 * simulation-capabilities, publication/approve. Читаются через нормализаторы (src/lib).
 * Результат запуска с 0.18.0 описан схемой SimulationResultDocument (открытый объект: поля,
 * не названные в схеме, проходят как есть) и тоже читается нормализатором src/lib/result.ts.
 */
export type SimulationResultDocument = S['SimulationResultDocument'];
export type MonteCarloSummary = S['MonteCarloSummary'];
export type ExecutionSemantics = S['ExecutionSemantics'];

export type UntypedObject = { [key: string]: unknown };

/** Значения из ТЗ (п. 5.7). В контракте RunRead.status — string. */
export const RUN_STATUSES = ['queued', 'running', 'cancel_requested', 'completed', 'failed', 'cancelled'] as const;
export type KnownRunStatus = (typeof RUN_STATUSES)[number];

export interface PageQuery {
  limit?: number;
  offset?: number;
}
