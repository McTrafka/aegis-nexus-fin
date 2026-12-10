// Типизированный клиент API 0.13.0. Одна функция = одна операция OpenAPI.
//
// Правила:
//  - тела запросов собираются только из полей схемы (pickFields) — backend работает
//    с extra=forbid и отклоняет неизвестные поля;
//  - If-Match передаётся во все операции, где он объявлен в контракте;
//  - Idempotency-Key — в POST /simulation-runs;
//  - query-параметры — только объявленные (limit/offset/format).

import { endpoints as E } from './endpoints';
import type {
  ControlSetFinancialsRead,
  ControlSetFinancialsWrite,
  ServiceFinancialsPage,
  ServiceFinancialsRead,
  ServiceFinancialsWrite,
} from '../lib/finance';
import { apiRequest, type ApiResponse } from './http';
import type {
  ApiContractResponse,
  LiveResponse,
  ComparisonCreate,
  ComponentCreate,
  ComponentPage,
  ComponentRead,
  ComponentUpdate,
  ControlSetCreate,
  ControlSetPage,
  ControlSetRead,
  DatasetCreate,
  DatasetPage,
  DatasetRead,
  ExternalDatasetAssetPage,
  ExternalDatasetAssetRead,
  ExternalDatasetAssetStatus,
  ExternalDatasetReviewDecisionCreate,
  ExternalDatasetReviewHistoryRead,
  ImportCommitted,
  LlmDraftAccept,
  LlmDraftAccepted,
  LlmDraftJobAccepted,
  LlmDraftJobRead,
  ExplanationJobAccepted,
  ExplanationJobRead,
  ImportPreview,
  ImportUploaded,
  ImportValidationAccepted,
  ExternalDatasetDetectorRuleRead,
  ExternalDatasetFindingResolutionCreate,
  ExternalDatasetProvenanceCreate,
  ExternalDatasetProvenanceRead,
  ExternalDatasetReprofileCreate,
  ExternalDatasetValidationJobCreate,
  ExternalDatasetValidationJobDetail,
  ExternalDatasetValidationJobRead,
  ExternalDatasetVersionRead,
  DependencyCreate,
  DependencyPage,
  DependencyRead,
  DependencyUpdate,
  LoginRequest,
  MlModelPage,
  MlModelRead,
  ModelCreate,
  ModelPage,
  ModelRead,
  ModelUpdate,
  ModelValidationReport,
  ModelVersionCreate,
  PageQuery,
  ParameterSetCreate,
  ParameterSetPage,
  ParameterSetRead,
  PredictionCreate,
  ProtectiveControlCreate,
  ProtectiveControlRead,
  PredictionRead,
  PublicationDecision,
  ReadyResponse,
  RiskCreate,
  RiskDashboard,
  RiskPage,
  RiskRead,
  RiskUpdate,
  AssessmentCreate,
  AssessmentPage,
  AssessmentRead,
  ActionCreate,
  ActionPage,
  ActionRead,
  ActionUpdate,
  RunAccepted,
  RunCreate,
  RunPage,
  RunRead,
  ScenarioCreate,
  ScenarioVersionPage,
  ScenarioVersionDetail,
  BusinessServicePage,
  ProtectiveControlPage,
  ControlEffectPage,
  ScenarioVersionRead,
  TrainCreate,
  ExternalTrainingEligibilityRead,
  FeatureMappingColumn,
  FeatureMappingCreate,
  FeatureMappingDecisionCreate,
  FeatureMappingPage,
  PrepJobCreate,
  PrepJobPage,
  PrepJobRead,
  FeatureMappingRead,
  FeatureMappingStatus,
  FeatureMappingUpdate,
  UntypedObject,
  UserSummary,
  VersionResponse,
  ComponentProvenancePage,
  ImportFromDatasetCreate,
  ImportFromDatasetCreated,
  InfrastructureReadinessRead,
  ExperimentalReadinessRead,
  ExperimentalTrainingRunCreate,
  ExperimentalTrainingRunPage,
  ExperimentalTrainingRunRead,
} from './types';

/** Тело сравнения: базовые поля и необязательные risk_id / annual_frequency (0.23.0, взаимоисключающие). */
function pickComparison(body: ComparisonCreate): ComparisonCreate {
  const out: ComparisonCreate = { baseline_run_id: body.baseline_run_id, treated_run_id: body.treated_run_id };
  if (body.risk_id) out.risk_id = body.risk_id;
  else if (body.annual_frequency) out.annual_frequency = body.annual_frequency;
  return out;
}

/** Копирует только перечисленные поля схемы и отбрасывает undefined. */
export function pickFields<T extends object>(src: T, keys: readonly (keyof T)[]): T {
  const out = {} as T;
  for (const k of keys) {
    const v = src[k];
    if (v !== undefined) out[k] = v;
  }
  return out;
}

/** Параметры GET /ml/external-datasets/uploads ровно по OpenAPI. */
export interface ExternalDatasetListQuery {
  status?: ExternalDatasetAssetStatus | null;
  sort?: 'newest' | 'oldest';
  limit?: number;
  offset?: number;
}

/** Параметры GET .../dataset-versions/{id}/mappings ровно по OpenAPI. */
export interface FeatureMappingListQuery {
  status?: FeatureMappingStatus | null;
  limit?: number;
  offset?: number;
}

const TRANSFORM_FIELDS = {
  numeric: ['kind', 'missing', 'scale', 'outliers'],
  categorical: ['kind', 'missing', 'max_categories', 'min_frequency'],
  boolean: ['kind', 'missing'],
} as const;

/** Тело feature mapping только из полей схемы — на каждом уровне вложенности (extra=forbid). */
export function featureMappingBody<T extends FeatureMappingUpdate | FeatureMappingCreate>(src: T, create: boolean): T {
  const column = (c: FeatureMappingColumn): FeatureMappingColumn => {
    const out = pickFields(c, ['column', 'role', 'feature_type']);
    if (c.transform) {
      const keys = TRANSFORM_FIELDS[c.transform.kind] as readonly string[];
      out.transform = Object.fromEntries(Object.entries(c.transform).filter(([k, v]) => keys.includes(k) && v !== undefined)) as FeatureMappingColumn['transform'];
    } else if (c.transform === null) out.transform = null;
    return out;
  };
  const sp = src.split;
  const split = pickFields(sp, ['strategy', 'fractions_percent', 'embargo_seconds', 'min_rows', 'min_positive', 'dedup', 'justification']);
  split.fractions_percent = pickFields(sp.fractions_percent, ['train', 'validation', 'test']);
  split.min_rows = pickFields(sp.min_rows, ['train', 'validation', 'test']);
  if (sp.min_positive) split.min_positive = pickFields(sp.min_positive, ['train', 'validation', 'test']);
  const body = {
    feature_schema_version: src.feature_schema_version,
    target: pickFields(src.target, ['column', 'kind', 'positive_label']),
    split,
    columns: src.columns.map(column),
  } as T;
  const based = (src as FeatureMappingCreate).based_on_mapping_id;
  if (create && based !== undefined) (body as FeatureMappingCreate).based_on_mapping_id = based;
  return body;
}

const page = (q?: PageQuery) => ({ limit: q?.limit, offset: q?.offset });
const data = <T>(p: Promise<ApiResponse<T>>) => p.then((r) => r.data);

export type ExportFormat = 'json' | 'csv';

export interface DownloadedFile {
  blob: Blob;
  filename: string | null;
}

function filenameFrom(headers: Headers): string | null {
  const cd = headers.get('Content-Disposition');
  if (!cd) return null;
  const star = /filename\*=UTF-8''([^;]+)/i.exec(cd);
  if (star) {
    try {
      return decodeURIComponent(star[1]);
    } catch {
      return star[1];
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(cd);
  return plain ? plain[1] : null;
}

const toFile = (p: Promise<ApiResponse<Blob>>): Promise<DownloadedFile> =>
  p.then((r) => ({ blob: r.data, filename: filenameFrom(r.headers) }));

export const api = {
  auth: {
    login: (body: LoginRequest) =>
      apiRequest<null>(E.auth.login, { method: 'POST', json: pickFields(body, ['username', 'password']) }).then(() => undefined),
    me: (signal?: AbortSignal) => data(apiRequest<UserSummary>(E.auth.me, { signal })),
    logout: () => apiRequest<null>(E.auth.logout, { method: 'POST' }).then(() => undefined),
  },

  system: {
    ready: (signal?: AbortSignal) => data(apiRequest<ReadyResponse>(E.system.ready, { signal })),
    version: (signal?: AbortSignal) => data(apiRequest<VersionResponse>(E.system.version, { signal })),
    live: (signal?: AbortSignal) => data(apiRequest<LiveResponse>(E.system.live, { signal })),
    apiContract: (signal?: AbortSignal) => data(apiRequest<ApiContractResponse>(E.system.apiContract, { signal })),
    simulationCapabilities: (signal?: AbortSignal) => data(apiRequest<UntypedObject>(E.system.simulationCapabilities, { signal })),
  },

  models: {
    list: (q?: PageQuery, signal?: AbortSignal) => data(apiRequest<ModelPage>(E.models.list, { query: page(q), signal })),
    /** Возвращает и ETag — он нужен для PATCH / lifecycle / изменения состава. */
    get: (id: string, signal?: AbortSignal) => apiRequest<ModelRead>(E.models.one(id), { signal }),
    create: (body: ModelCreate) =>
      data(apiRequest<ModelRead>(E.models.list, { method: 'POST', json: pickFields(body, ['name', 'description']) })),
    update: (id: string, body: ModelUpdate, etag: string | null) =>
      apiRequest<ModelRead>(E.models.one(id), { method: 'PATCH', json: pickFields(body, ['name', 'description']), ifMatch: etag }),
    validate: (id: string) => data(apiRequest<ModelValidationReport>(E.models.validate(id), { method: 'POST' })),
    submit: (id: string, etag: string | null) => apiRequest<ModelRead>(E.models.submit(id), { method: 'POST', ifMatch: etag }),
    publish: (id: string, etag: string | null) => apiRequest<ModelRead>(E.models.publish(id), { method: 'POST', ifMatch: etag }),
    archive: (id: string, etag: string | null) => apiRequest<ModelRead>(E.models.archive(id), { method: 'POST', ifMatch: etag }),
    createVersion: (id: string, body: ModelVersionCreate, etag: string | null) =>
      apiRequest<ModelRead>(E.models.versions(id), { method: 'POST', json: pickFields(body, ['name', 'description']), ifMatch: etag }),
  },

  components: {
    list: (modelId: string, q?: PageQuery, signal?: AbortSignal) =>
      data(apiRequest<ComponentPage>(E.models.components(modelId), { query: page(q), signal })),
    create: (modelId: string, body: ComponentCreate, etag: string | null) =>
      data(
        apiRequest<ComponentRead>(E.models.components(modelId), {
          method: 'POST',
          json: pickFields(body, ['external_key', 'name', 'component_type', 'criticality', 'capacity']),
          ifMatch: etag,
        }),
      ),
    update: (modelId: string, componentId: string, body: ComponentUpdate, etag: string | null) =>
      data(
        apiRequest<ComponentRead>(E.models.component(modelId, componentId), {
          method: 'PATCH',
          json: pickFields(body, ['external_key', 'name', 'component_type', 'criticality', 'capacity']),
          ifMatch: etag,
        }),
      ),
    remove: (modelId: string, componentId: string, etag: string | null) =>
      apiRequest<null>(E.models.component(modelId, componentId), { method: 'DELETE', ifMatch: etag }).then(() => undefined),
    /** Источник данных актива (0.20.0): например, версия внешнего набора и sha256 его файла. */
    provenance: (modelId: string, componentId: string, signal?: AbortSignal) =>
      data(apiRequest<ComponentProvenancePage>(E.models.componentProvenance(modelId, componentId), { signal })),
  },

  /** Бизнес-сервисы модели и связанные с ними активы (0.22.0, только чтение). */
  businessServices: {
    list: (modelId: string, q?: PageQuery, signal?: AbortSignal) =>
      data(apiRequest<BusinessServicePage>(E.models.businessServices(modelId), { query: page(q), signal })),
    /** Финансовые параметры сервисов модели, ₸ (0.23.0). */
    financials: (modelId: string, signal?: AbortSignal) =>
      data(apiRequest<ServiceFinancialsPage>(E.models.businessServiceFinancials(modelId), { signal })),
    /** Сохранение параметров одного сервиса; expected_row_version: null — создать, число — обновить (409 при расхождении). */
    putFinancials: (modelId: string, serviceId: string, body: ServiceFinancialsWrite) =>
      data(apiRequest<ServiceFinancialsRead>(E.models.businessServiceFinancialsOne(modelId, serviceId), {
        method: 'PUT',
        json: pickFields(body, ['revenue_loss_per_hour_kzt', 'data_loss_cost_per_hour_kzt', 'incident_fixed_cost_kzt', 'rto_breach_penalty_kzt', 'is_synthetic', 'expected_row_version']),
      })),
  },

  dependencies: {
    list: (modelId: string, q?: PageQuery, signal?: AbortSignal) =>
      data(apiRequest<DependencyPage>(E.models.dependencies(modelId), { query: page(q), signal })),
    create: (modelId: string, body: DependencyCreate, etag: string | null) =>
      data(
        apiRequest<DependencyRead>(E.models.dependencies(modelId), {
          method: 'POST',
          json: pickFields(body, ['provider_id', 'dependent_id', 'dependency_type', 'weight', 'propagation_probability', 'delay_steps']),
          ifMatch: etag,
        }),
      ),
    update: (modelId: string, dependencyId: string, body: DependencyUpdate, etag: string | null) =>
      data(
        apiRequest<DependencyRead>(E.models.dependency(modelId, dependencyId), {
          method: 'PATCH',
          json: pickFields(body, ['provider_id', 'dependent_id', 'dependency_type', 'weight', 'propagation_probability', 'delay_steps']),
          ifMatch: etag,
        }),
      ),
    remove: (modelId: string, dependencyId: string, etag: string | null) =>
      apiRequest<null>(E.models.dependency(modelId, dependencyId), { method: 'DELETE', ifMatch: etag }).then(() => undefined),
  },

  scenarios: {
    list: (q?: PageQuery, signal?: AbortSignal) => data(apiRequest<ScenarioVersionPage>(E.scenarios.list, { query: page(q), signal })),
    /** Создаёт draft-версию. Возвращает и ETag — он нужен для публикации. */
    create: (body: ScenarioCreate) =>
      apiRequest<ScenarioVersionRead>(E.scenarios.list, {
        method: 'POST',
        json: {
          ...pickFields(body, ['name', 'description', 'model_id']),
          seeds: (body.seeds ?? []).map((x) => pickFields(x, ['component_id', 'initial_state', 'start_step', 'initial_failure_probability'])),
          recoveries: (body.recoveries ?? []).map((x) => pickFields(x, ['component_id', 'recovery_start_delay_steps', 'recovery_time_steps'])),
          common_cause_events: (body.common_cause_events ?? []).map((x) =>
            pickFields(x, ['external_key', 'name', 'start_step', 'conditional_probability', 'shock_strength', 'target_component_ids']),
          ),
        },
      }),
    publish: (scenarioId: string, versionId: string, etag: string | null) =>
      apiRequest<ScenarioVersionRead>(E.scenarios.publish(scenarioId, versionId), { method: 'POST', ifMatch: etag }),
    /** Опубликованная версия сценария: с каких активов начинается атака (0.22.0). */
    version: (scenarioId: string, versionId: string, signal?: AbortSignal) =>
      data(apiRequest<ScenarioVersionDetail>(E.scenarios.version(scenarioId, versionId), { signal })),
  },
  parameterSets: {
    list: (q?: PageQuery, signal?: AbortSignal) => data(apiRequest<ParameterSetPage>(E.parameterSets.list, { query: page(q), signal })),
    create: (body: ParameterSetCreate) =>
      apiRequest<ParameterSetRead>(E.parameterSets.list, {
        method: 'POST',
        json: pickFields(body, ['model_id', 'name', 'mode', 'max_steps', 'step_duration_minutes', 'monte_carlo_iterations', 'parameters']),
      }),
    publish: (id: string, etag: string | null) => apiRequest<ParameterSetRead>(E.parameterSets.publish(id), { method: 'POST', ifMatch: etag }),
  },
  controlSets: {
    list: (q?: PageQuery, signal?: AbortSignal) => data(apiRequest<ControlSetPage>(E.controlSets.list, { query: page(q), signal })),
    get: (id: string, signal?: AbortSignal) => data(apiRequest<ControlSetRead>(E.controlSets.one(id), { signal })),
    /** Эффекты набора: какая мера на какой актив действует (0.22.0). */
    effects: (id: string, signal?: AbortSignal) => data(apiRequest<ControlEffectPage>(E.controlSets.effects(id), { signal })),
    create: (body: ControlSetCreate) =>
      apiRequest<ControlSetRead>(E.controlSets.list, {
        method: 'POST',
        json: {
          ...pickFields(body, ['model_id', 'name']),
          effects: body.effects.map((e) => pickFields(e, ['protective_control_id', 'target_type', 'target_id', 'parameter_name', 'multiplier'])),
        },
      }),
    publish: (id: string, etag: string | null) => apiRequest<ControlSetRead>(E.controlSets.publish(id), { method: 'POST', ifMatch: etag }),
    /** Стоимость внедрения и обслуживания набора мер, ₸ (0.23.0). */
    financials: (id: string, signal?: AbortSignal) => data(apiRequest<ControlSetFinancialsRead>(E.controlSets.financials(id), { signal })),
    putFinancials: (id: string, body: ControlSetFinancialsWrite) =>
      data(apiRequest<ControlSetFinancialsRead>(E.controlSets.financials(id), {
        method: 'PUT',
        json: pickFields(body, ['implementation_cost_kzt', 'annual_maintenance_kzt', 'is_synthetic', 'expected_row_version']),
      })),
  },
  protectiveControls: {
    /** Опубликованные меры защиты организации (0.22.0). */
    list: (q?: PageQuery, signal?: AbortSignal) => data(apiRequest<ProtectiveControlPage>(E.protectiveControls.list, { query: page(q), signal })),
    get: (id: string, signal?: AbortSignal) => data(apiRequest<ProtectiveControlRead>(E.protectiveControls.one(id), { signal })),
    create: (body: ProtectiveControlCreate) =>
      apiRequest<ProtectiveControlRead>(E.protectiveControls.create, { method: 'POST', json: pickFields(body, ['name', 'control_type', 'description']) }),
    publish: (id: string, etag: string | null) => apiRequest<ProtectiveControlRead>(E.protectiveControls.publish(id), { method: 'POST', ifMatch: etag }),
  },

  runs: {
    list: (q?: PageQuery, signal?: AbortSignal) => data(apiRequest<RunPage>(E.runs.list, { query: page(q), signal })),
    get: (id: string, signal?: AbortSignal) => data(apiRequest<RunRead>(E.runs.one(id), { signal })),
    create: (body: RunCreate, idempotencyKey: string) =>
      data(
        apiRequest<RunAccepted>(E.runs.list, {
          method: 'POST',
          json: pickFields(body, ['scenario_version_id', 'parameter_set_version_id', 'control_set_id', 'master_seed', 'iterations', 'include_trace']),
          idempotencyKey,
        }),
      ),
    cancel: (id: string) => data(apiRequest<RunRead>(E.runs.cancel(id), { method: 'POST' })),
    result: (id: string, signal?: AbortSignal) => data(apiRequest<UntypedObject>(E.runs.result(id), { signal })),
    cascadeTrace: (id: string, signal?: AbortSignal) => data(apiRequest<UntypedObject>(E.runs.cascadeTrace(id), { signal })),
    export: (id: string, format: ExportFormat) =>
      toFile(apiRequest<Blob>(E.runs.export(id), { query: { format }, responseType: 'blob' })),
    approve: (id: string, body: PublicationDecision) =>
      data(apiRequest<UntypedObject>(E.runs.approve(id), { method: 'POST', json: pickFields(body, ['decision_note']) })),
    /** Экспериментальное AI-объяснение (локальная модель): фоновая задача (202), без тела запроса. */
    explain: (id: string) => data(apiRequest<ExplanationJobAccepted>(E.runs.explanations(id), { method: 'POST' })),
    explanation: (id: string, jobId: string, signal?: AbortSignal) =>
      data(apiRequest<ExplanationJobRead>(E.runs.explanation(id, jobId), { signal })),
  },

  comparisons: {
    create: (body: ComparisonCreate) =>
      data(apiRequest<UntypedObject>(E.comparisons.create, { method: 'POST', json: pickComparison(body) })),
    export: (body: ComparisonCreate, format: ExportFormat) =>
      toFile(
        apiRequest<Blob>(E.comparisons.export, {
          method: 'POST',
          query: { format },
          json: pickComparison(body),
          responseType: 'blob',
        }),
      ),
  },

  ml: {
    capabilities: (signal?: AbortSignal) => data(apiRequest<UntypedObject>(E.ml.capabilities, { signal })),
    datasets: (limit?: number, signal?: AbortSignal) => data(apiRequest<DatasetPage>(E.ml.datasets, { query: { limit }, signal })),
    createDataset: (body: DatasetCreate) =>
      data(apiRequest<DatasetRead>(E.ml.datasets, { method: 'POST', json: pickFields(body, ['name', 'max_runs']) })),
    models: (limit?: number, signal?: AbortSignal) => data(apiRequest<MlModelPage>(E.ml.models, { query: { limit }, signal })),
    train: (body: TrainCreate) =>
      data(apiRequest<MlModelRead>(E.ml.train, { method: 'POST', json: pickFields(body, ['dataset_id', 'name', 'alpha']) })),
    publish: (id: string) => data(apiRequest<MlModelRead>(E.ml.publish(id), { method: 'POST' })),
    predict: (modelId: string, body: PredictionCreate) =>
      data(apiRequest<PredictionRead>(E.ml.predictions(modelId), { method: 'POST', json: pickFields(body, ['run_id']) })),
  },

  imports: {
    /** Один JSON-файл или CSV-пакет с manifest.json (поле `files`, multipart). */
    upload: (files: File[]) => {
      const form = new FormData();
      for (const f of files) form.append('files', f, f.name);
      return data(apiRequest<ImportUploaded>(E.imports.upload, { method: 'POST', form }));
    },
    validate: (id: string) => data(apiRequest<ImportValidationAccepted>(E.imports.validate(id), { method: 'POST' })),
    preview: (id: string, signal?: AbortSignal) => data(apiRequest<ImportPreview>(E.imports.preview(id), { signal })),
    commit: (id: string) => data(apiRequest<ImportCommitted>(E.imports.commit(id), { method: 'POST' })),
    /** Обычный импорт (validate → preview → commit) из версии внешнего набора. Только учётная запись с правом
     *  на infrastructure_model: 403 infrastructure_dataset.not_granted иначе; 409 not_ready / 422 schema_invalid. */
    fromDatasetVersion: (body: ImportFromDatasetCreate) =>
      data(apiRequest<ImportFromDatasetCreated>(E.imports.fromDatasetVersion, {
        method: 'POST',
        json: body.model_name ? pickFields(body, ['dataset_version_id', 'model_name']) : pickFields(body, ['dataset_version_id']),
      })),
    /** Экспериментальный AI-черновик: ставит фоновую задачу (202), результат — через llmDraftJob. */
    llmDraftCreate: (text: string, name?: string) =>
      data(apiRequest<LlmDraftJobAccepted>(E.imports.llmDraft, { method: 'POST', json: name ? { text, name } : { text } })),
    llmDraftJob: (id: string, signal?: AbortSignal) => data(apiRequest<LlmDraftJobRead>(E.imports.llmDraftJob(id), { signal })),
    /** Связывает проверенный человеком импорт с черновиком в журнале аудита. */
    llmDraftAccept: (id: string, body: LlmDraftAccept) =>
      data(apiRequest<LlmDraftAccepted>(E.imports.llmDraftAccept(id), {
        method: 'POST',
        json: pickFields(body, ['import_id', 'components_kept', 'dependencies_kept', 'dependencies_removed', 'dependencies_reversed']),
      })),
  },

  externalDatasets: {
    /** Один файл (поле `file`, multipart): csv, json, ndjson, parquet, xlsx. Актив попадает в карантин. */
    upload: (file: File) => {
      const form = new FormData();
      form.append('file', file, file.name);
      return data(apiRequest<ExternalDatasetAssetRead>(E.externalDatasets.uploads, { method: 'POST', form }));
    },
    /** Реестр загрузок организации: фильтр по статусу, порядок по времени, limit 1..200, offset ≥ 0. */
    list: (q: ExternalDatasetListQuery = {}, signal?: AbortSignal) =>
      data(apiRequest<ExternalDatasetAssetPage>(E.externalDatasets.uploads, {
        query: { status: q.status ?? undefined, sort: q.sort, limit: q.limit, offset: q.offset },
        signal,
      })),
    asset: (id: string, signal?: AbortSignal) =>
      data(apiRequest<ExternalDatasetAssetRead>(E.externalDatasets.asset(id), { signal })),
    // 202 — новое задание, 200 — повтор возвращает существующее (идемпотентно).
    startValidation: (assetId: string, body: ExternalDatasetValidationJobCreate) =>
      data(apiRequest<ExternalDatasetValidationJobRead>(E.externalDatasets.validationJobs(assetId), { method: 'POST', json: pickFields(body, ['dataset_name', 'target_column']) })),
    /** V14.6a.1: новая версия того же файла с явной target-колонкой (без повторной загрузки). */
    reprofile: (versionId: string, body: ExternalDatasetReprofileCreate) =>
      data(apiRequest<ExternalDatasetValidationJobRead>(E.externalDatasets.reprofilingJobs(versionId), { method: 'POST', json: pickFields(body, ['dataset_name', 'target_column']) })),
    validationJobs: (assetId: string, signal?: AbortSignal) =>
      data(apiRequest<ExternalDatasetValidationJobRead[]>(E.externalDatasets.validationJobs(assetId), { signal })),
    validationJob: (id: string, signal?: AbortSignal) =>
      data(apiRequest<ExternalDatasetValidationJobDetail>(E.externalDatasets.validationJob(id), { signal })),
    profiles: (assetId: string, signal?: AbortSignal) =>
      data(apiRequest<ExternalDatasetVersionRead[]>(E.externalDatasets.profiles(assetId), { signal })),
    version: (id: string, signal?: AbortSignal) =>
      data(apiRequest<ExternalDatasetVersionRead>(E.externalDatasets.version(id), { signal })),
    // Только Admin; секреты и номера карт можно отметить лишь как false_positive.
    resolveFinding: (versionId: string, findingId: string, body: ExternalDatasetFindingResolutionCreate) =>
      data(apiRequest<ExternalDatasetVersionRead>(E.externalDatasets.findingResolution(versionId, findingId), { method: 'POST', json: pickFields(body, ['decision', 'rationale']) })),
    // Provenance записывается один раз и далее неизменяем.
    recordProvenance: (versionId: string, body: ExternalDatasetProvenanceCreate) =>
      data(apiRequest<ExternalDatasetProvenanceRead>(E.externalDatasets.provenance(versionId), {
        method: 'POST',
        json: pickFields(body, ['source_owner', 'source_uri', 'lawful_basis', 'permitted_purposes', 'license_or_terms', 'contains_personal_data', 'retention_until']),
      })),
    provenance: (versionId: string, signal?: AbortSignal) =>
      data(apiRequest<ExternalDatasetProvenanceRead>(E.externalDatasets.provenance(versionId), { signal })),
    detectorRules: (signal?: AbortSignal) =>
      data(apiRequest<ExternalDatasetDetectorRuleRead[]>(E.externalDatasets.detectorRules, { signal })),
    // V14.5: рассмотрение версии. Отправляет только создатель версии; тела у запроса нет.
    submitReview: (versionId: string) =>
      data(apiRequest<ExternalDatasetReviewHistoryRead>(E.externalDatasets.reviewSubmission(versionId), { method: 'POST' })),
    // Ответ не содержит rationale и значений датасета — только метаданные решений.
    reviewHistory: (versionId: string, signal?: AbortSignal) =>
      data(apiRequest<ExternalDatasetReviewHistoryRead>(E.externalDatasets.reviewHistory(versionId), { signal })),
    // Admin; два независимых approve утверждают версию, один reject отклоняет сразу.
    decideReview: (versionId: string, body: ExternalDatasetReviewDecisionCreate) =>
      data(apiRequest<ExternalDatasetReviewHistoryRead>(E.externalDatasets.reviewDecisions(versionId), { method: 'POST', json: pickFields(body, ['decision', 'rationale']) })),
    // 0.20.0 (issue #83): серверные проверки версии для модели инфраструктуры и право текущей учётной записи.
    infrastructureReadiness: (versionId: string, signal?: AbortSignal) =>
      data(apiRequest<InfrastructureReadinessRead>(E.externalDatasets.infrastructureReadiness(versionId), { signal })),
  },
  // V14.6a: допуск к внешнему обучению и feature mapping. Обучение на внешних данных отключено —
  // эндпоинтов обучения, моделей, inference и публикации нет.
  externalTraining: {
    eligibility: (versionId: string, signal?: AbortSignal) =>
      data(apiRequest<ExternalTrainingEligibilityRead>(E.externalTraining.eligibility(versionId), { signal })),
    mappings: (versionId: string, q: FeatureMappingListQuery = {}, signal?: AbortSignal) =>
      data(apiRequest<FeatureMappingPage>(E.externalTraining.mappings(versionId), {
        query: { status: q.status ?? undefined, limit: q.limit, offset: q.offset },
        signal,
      })),
    /** С ETag — нужен для PUT и submission (If-Match). */
    mapping: (id: string, signal?: AbortSignal) => apiRequest<FeatureMappingRead>(E.externalTraining.mapping(id), { signal }),
    create: (versionId: string, body: FeatureMappingCreate) =>
      apiRequest<FeatureMappingRead>(E.externalTraining.mappings(versionId), { method: 'POST', json: featureMappingBody(body, true) }),
    /** Только черновик и только автор; 428 без If-Match, 412 при устаревшем ETag. */
    update: (id: string, body: FeatureMappingUpdate, etag: string | null) =>
      apiRequest<FeatureMappingRead>(E.externalTraining.mapping(id), { method: 'PUT', json: featureMappingBody(body, false), ifMatch: etag }),
    submit: (id: string, etag: string | null) =>
      apiRequest<FeatureMappingRead>(E.externalTraining.submission(id), { method: 'POST', ifMatch: etag }),
    /** Admin; два независимых approve утверждают mapping, первый reject отклоняет сразу. */
    decide: (id: string, body: FeatureMappingDecisionCreate) =>
      apiRequest<FeatureMappingRead>(E.externalTraining.decisions(id), {
        method: 'POST',
        json: pickFields(body, ['decision', 'rationale', 'mapping_checksum', 'policy_snapshot_checksum']),
      }),
    /** V14.6b: задачи подготовки данных (split + preprocessing), не обучение модели. */
    preparations: (versionId: string, q: PageQuery = {}, signal?: AbortSignal) =>
      data(apiRequest<PrepJobPage>(E.externalTraining.preparations(versionId), { query: page(q), signal })),
    preparation: (id: string, signal?: AbortSignal) =>
      data(apiRequest<PrepJobRead>(E.externalTraining.preparation(id), { signal })),
    /** Только Admin; 403 ml.worker.disabled, пока AEGIS_ML_WORKER_ENABLED=false. */
    prepare: (versionId: string, body: PrepJobCreate) =>
      data(apiRequest<PrepJobRead>(E.externalTraining.preparations(versionId), {
        method: 'POST',
        json: pickFields(body, ['mapping_id']),
      })),
    /** Только Admin; отменить можно только задачу в очереди (queued). */
    cancelPreparation: (id: string) =>
      data(apiRequest<PrepJobRead>(E.externalTraining.cancelPreparation(id), { method: 'POST' })),
    // 0.21.0 (issue #93): только учётная запись с отдельным правом experimental_ml (aegisadmin); остальные — 403.
    experimentalReadiness: (versionId: string, signal?: AbortSignal) =>
      data(apiRequest<ExperimentalReadinessRead>(E.externalTraining.experimentalReadiness(versionId), { signal })),
    /** Держатель права оформляет и утверждает mapping один (sole_holder), без второго одобряющего. */
    createExperimentalMapping: (versionId: string, body: FeatureMappingCreate) =>
      apiRequest<FeatureMappingRead>(E.externalTraining.experimentalMappings(versionId), { method: 'POST', json: featureMappingBody(body, true) }),
    trainingRuns: (versionId: string, q: PageQuery = {}, signal?: AbortSignal) =>
      data(apiRequest<ExperimentalTrainingRunPage>(E.externalTraining.trainingRuns(versionId), { query: page(q), signal })),
    trainingRun: (id: string, signal?: AbortSignal) =>
      data(apiRequest<ExperimentalTrainingRunRead>(E.externalTraining.trainingRun(id), { signal })),
    /** 503 ml.experimental_training.disabled, пока флаг сервера или переключатель БД выключен. */
    startTrainingRun: (versionId: string, body: ExperimentalTrainingRunCreate) =>
      data(apiRequest<ExperimentalTrainingRunRead>(E.externalTraining.trainingRuns(versionId), {
        method: 'POST',
        json: pickFields(body, ['mapping_id', 'preparation_id', 'seed', 'alpha']),
      })),
  },
  risks: {
    list: (q?: PageQuery, signal?: AbortSignal) => data(apiRequest<RiskPage>(E.risks.list, { query: page(q), signal })),
    dashboard: (signal?: AbortSignal) => data(apiRequest<RiskDashboard>(E.risks.dashboard, { signal })),
    get: (id: string, signal?: AbortSignal) => apiRequest<RiskRead>(E.risks.one(id), { signal }),
    create: (body: RiskCreate) => data(apiRequest<RiskRead>(E.risks.list, {
      method: 'POST',
      json: pickFields(body, ['code', 'title', 'description', 'category', 'owner_user_id', 'model_id', 'source_run_id', 'asset_ids']),
    })),
    update: (id: string, body: RiskUpdate, etag: string | null) => apiRequest<RiskRead>(E.risks.one(id), {
      method: 'PATCH',
      json: pickFields(body, ['title', 'description', 'category', 'status', 'owner_user_id', 'source_run_id']),
      ifMatch: etag,
    }),
    assessments: (id: string, signal?: AbortSignal) => data(apiRequest<AssessmentPage>(E.risks.assessments(id), { signal })),
    assess: (id: string, body: AssessmentCreate) => data(apiRequest<AssessmentRead>(E.risks.assessments(id), {
      method: 'POST',
      json: pickFields(body, ['likelihood', 'impact', 'residual_likelihood', 'residual_impact', 'rationale', 'annual_frequency', 'residual_annual_frequency']),
    })),
    actions: (id: string, signal?: AbortSignal) => data(apiRequest<ActionPage>(E.risks.actions(id), { signal })),
    createAction: (id: string, body: ActionCreate) => data(apiRequest<ActionRead>(E.risks.actions(id), {
      method: 'POST',
      json: pickFields(body, ['action_type', 'title', 'description', 'owner_user_id', 'due_date']),
    })),
    updateAction: (id: string, body: ActionUpdate, etag: string | null) => apiRequest<ActionRead>(E.risks.action(id), {
      method: 'PATCH',
      json: pickFields(body, ['title', 'description', 'owner_user_id', 'due_date', 'status', 'evidence']),
      ifMatch: etag,
    }),
  },
};

/**
 * Перечень используемых операций (для docs/API_ENDPOINTS.md и contract-теста).
 * Contract-тест проверяет, что каждая операция есть в OpenAPI и реально вызывается клиентом.
 */
export const USED_OPERATIONS: ReadonlyArray<{ method: string; path: string; purpose: string; headers?: string[] }> = [
  { method: 'POST', path: '/api/v1/auth/login', purpose: 'Вход' },
  { method: 'GET', path: '/api/v1/auth/me', purpose: 'Текущий пользователь и роли' },
  { method: 'POST', path: '/api/v1/auth/logout', purpose: 'Выход' },
  { method: 'GET', path: '/api/v1/health/ready', purpose: 'Состояние API (единственный источник)' },
  { method: 'GET', path: '/api/v1/version', purpose: 'Версия backend в подвале меню' },
  { method: 'GET', path: '/api/v1/health/live', purpose: 'Liveness процесса API (Настройки → Система)' },
  { method: 'GET', path: '/api/v1/api-contract', purpose: 'Версия и статус контракта backend' },
  { method: 'GET', path: '/api/v1/simulation-capabilities', purpose: 'Возможности симулятора' },
  { method: 'GET', path: '/api/v1/models', purpose: 'Список моделей' },
  { method: 'POST', path: '/api/v1/models', purpose: 'Создание draft (только метаданные)' },
  { method: 'GET', path: '/api/v1/models/{model_id}', purpose: 'Модель + ETag' },
  { method: 'PATCH', path: '/api/v1/models/{model_id}', purpose: 'Изменение метаданных draft', headers: ['If-Match'] },
  { method: 'POST', path: '/api/v1/models/{model_id}/validate', purpose: 'Валидация' },
  { method: 'POST', path: '/api/v1/models/{model_id}/submit', purpose: 'Submit', headers: ['If-Match'] },
  { method: 'POST', path: '/api/v1/models/{model_id}/publish', purpose: 'Publish', headers: ['If-Match'] },
  { method: 'POST', path: '/api/v1/models/{model_id}/archive', purpose: 'Archive', headers: ['If-Match'] },
  { method: 'POST', path: '/api/v1/models/{model_id}/versions', purpose: 'Следующая версия', headers: ['If-Match'] },
  { method: 'GET', path: '/api/v1/models/{model_id}/components', purpose: 'Компоненты модели' },
  { method: 'POST', path: '/api/v1/models/{model_id}/components', purpose: 'Добавление компонента', headers: ['If-Match'] },
  { method: 'PATCH', path: '/api/v1/models/{model_id}/components/{component_id}', purpose: 'Изменение компонента', headers: ['If-Match'] },
  { method: 'DELETE', path: '/api/v1/models/{model_id}/components/{component_id}', purpose: 'Удаление компонента', headers: ['If-Match'] },
  { method: 'GET', path: '/api/v1/models/{model_id}/dependencies', purpose: 'Зависимости модели' },
  { method: 'GET', path: '/api/v1/models/{model_id}/business-services', purpose: 'Бизнес-сервисы модели и их активы (0.22.0)' },
  { method: 'POST', path: '/api/v1/models/{model_id}/dependencies', purpose: 'Добавление зависимости', headers: ['If-Match'] },
  { method: 'PATCH', path: '/api/v1/models/{model_id}/dependencies/{dependency_id}', purpose: 'Изменение зависимости', headers: ['If-Match'] },
  { method: 'DELETE', path: '/api/v1/models/{model_id}/dependencies/{dependency_id}', purpose: 'Удаление зависимости', headers: ['If-Match'] },
  { method: 'GET', path: '/api/v1/scenarios', purpose: 'Версии сценариев' },
  { method: 'POST', path: '/api/v1/scenarios', purpose: 'Создание сценария (draft)' },
  { method: 'POST', path: '/api/v1/scenarios/{scenario_id}/versions/{version_id}/publish', purpose: 'Публикация сценария', headers: ['If-Match'] },
  { method: 'GET', path: '/api/v1/scenarios/{scenario_id}/versions/{version_id}', purpose: 'Состав сценария: начальные отказы и восстановление (0.22.0)' },
  { method: 'GET', path: '/api/v1/parameter-sets', purpose: 'Parameter sets' },
  { method: 'POST', path: '/api/v1/parameter-sets', purpose: 'Создание parameter set (draft)' },
  { method: 'POST', path: '/api/v1/parameter-sets/{parameter_id}/publish', purpose: 'Публикация parameter set', headers: ['If-Match'] },
  { method: 'GET', path: '/api/v1/control-sets', purpose: 'Control Sets' },
  { method: 'POST', path: '/api/v1/control-sets', purpose: 'Создание Control Set с эффектами (draft)' },
  { method: 'GET', path: '/api/v1/control-sets/{control_set_id}', purpose: 'Control Set по ID' },
  { method: 'GET', path: '/api/v1/control-sets/{control_set_id}/effects', purpose: 'Эффекты набора мер (0.22.0)' },
  { method: 'POST', path: '/api/v1/control-sets/{control_set_id}/publish', purpose: 'Публикация Control Set', headers: ['If-Match'] },
  { method: 'POST', path: '/api/v1/protective-controls', purpose: 'Создание защитного контроля (draft)' },
  { method: 'GET', path: '/api/v1/protective-controls', purpose: 'Опубликованные меры защиты (0.22.0)' },
  { method: 'GET', path: '/api/v1/protective-controls/{control_id}', purpose: 'Защитный контроль по ID' },
  { method: 'POST', path: '/api/v1/protective-controls/{control_id}/publish', purpose: 'Публикация защитного контроля', headers: ['If-Match'] },
  { method: 'GET', path: '/api/v1/simulation-runs', purpose: 'Список запусков' },
  { method: 'POST', path: '/api/v1/simulation-runs', purpose: 'Создание запуска', headers: ['Idempotency-Key'] },
  { method: 'GET', path: '/api/v1/simulation-runs/{run_id}', purpose: 'Статус и прогресс запуска' },
  { method: 'POST', path: '/api/v1/simulation-runs/{run_id}/cancel', purpose: 'Отмена запуска' },
  { method: 'GET', path: '/api/v1/simulation-runs/{run_id}/result', purpose: 'Результат' },
  { method: 'GET', path: '/api/v1/simulation-runs/{run_id}/cascade-trace', purpose: 'Каскад событий' },
  { method: 'GET', path: '/api/v1/simulation-runs/{run_id}/export', purpose: 'Экспорт JSON/CSV' },
  { method: 'POST', path: '/api/v1/simulation-runs/{run_id}/publication/approve', purpose: 'Утверждение публикации результата' },
  { method: 'POST', path: '/api/v1/simulation-runs/{run_id}/explanations', purpose: 'AI-объяснение результата (фоновая задача, экспериментально)' },
  { method: 'GET', path: '/api/v1/simulation-runs/{run_id}/explanations/{job_id}', purpose: 'Статус и результат AI-объяснения' },
  { method: 'POST', path: '/api/v1/simulation-comparisons', purpose: 'Сравнение Baseline/Treated' },
  { method: 'POST', path: '/api/v1/simulation-comparisons/export', purpose: 'Экспорт сравнения JSON/CSV' },
  { method: 'GET', path: '/api/v1/ml-capabilities', purpose: 'ML capabilities' },
  { method: 'GET', path: '/api/v1/ml/datasets', purpose: 'ML-датасеты' },
  { method: 'POST', path: '/api/v1/ml/datasets', purpose: 'Создание датасета' },
  { method: 'GET', path: '/api/v1/ml/models', purpose: 'ML-модели' },
  { method: 'POST', path: '/api/v1/ml/models/train', purpose: 'Локальное обучение' },
  { method: 'POST', path: '/api/v1/ml/models/{model_id}/publish', purpose: 'Публикация ML-модели' },
  { method: 'POST', path: '/api/v1/ml/models/{model_id}/predictions', purpose: 'Inference' },
  { method: 'POST', path: '/api/v1/imports', purpose: 'Загрузка JSON / CSV-пакета инфраструктуры' },
  { method: 'POST', path: '/api/v1/imports/{import_id}/validate', purpose: 'Проверка импорта' },
  { method: 'GET', path: '/api/v1/imports/{import_id}/preview', purpose: 'Предпросмотр и отчёт проверки' },
  { method: 'POST', path: '/api/v1/imports/{import_id}/commit', purpose: 'Создание draft-модели из импорта' },
  { method: 'POST', path: '/api/v1/imports/from-dataset-version', purpose: 'Импорт из версии внешнего набора, только учётная запись с правом (0.20.0)' },
  { method: 'GET', path: '/api/v1/models/{model_id}/components/{component_id}/provenance', purpose: 'Источник данных актива (0.20.0)' },
  { method: 'GET', path: '/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-readiness', purpose: 'Проверки набора для модели инфраструктуры (0.20.0)' },
  { method: 'POST', path: '/api/v1/imports/llm-draft', purpose: 'AI-черновик графа из текста (фоновая задача, экспериментально)' },
  { method: 'GET', path: '/api/v1/imports/llm-draft/{job_id}', purpose: 'Статус и результат AI-черновика' },
  { method: 'POST', path: '/api/v1/imports/llm-draft/{job_id}/accept', purpose: 'Аудит принятия проверенного AI-черновика' },
  { method: 'POST', path: '/api/v1/ml/external-datasets/uploads', purpose: 'Загрузка внешнего датасета в карантин' },
  { method: 'GET', path: '/api/v1/ml/external-datasets/uploads', purpose: 'Реестр загрузок организации (V14.5)' },
  { method: 'POST', path: '/api/v1/ml/external-datasets/versions/{version_id}/review-submission', purpose: 'Отправка версии на рассмотрение (V14.5)' },
  { method: 'GET', path: '/api/v1/ml/external-datasets/versions/{version_id}/review-history', purpose: 'История рассмотрения (V14.5)' },
  { method: 'POST', path: '/api/v1/ml/external-datasets/versions/{version_id}/review-decisions', purpose: 'Approve / reject версии (V14.5)' },
  { method: 'GET', path: '/api/v1/ml/external-datasets/uploads/{asset_id}', purpose: 'Внешний датасет в карантине' },
  { method: 'POST', path: '/api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs', purpose: 'Запуск проверки и профилирования' },
  { method: 'POST', path: '/api/v1/ml/external-datasets/versions/{version_id}/reprofiling-jobs', purpose: 'Новая версия того же файла с другой target-колонкой' },
  { method: 'GET', path: '/api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs', purpose: 'Задания проверки датасета' },
  { method: 'GET', path: '/api/v1/ml/external-datasets/validation-jobs/{job_id}', purpose: 'Статус и отчёт проверки' },
  { method: 'GET', path: '/api/v1/ml/external-datasets/uploads/{asset_id}/profiles', purpose: 'Версии профиля датасета' },
  { method: 'GET', path: '/api/v1/ml/external-datasets/versions/{version_id}', purpose: 'Отчёт версии датасета' },
  { method: 'POST', path: '/api/v1/ml/external-datasets/versions/{version_id}/findings/{finding_id}/resolution', purpose: 'Решение по находке' },
  { method: 'POST', path: '/api/v1/ml/external-datasets/versions/{version_id}/provenance', purpose: 'Запись provenance' },
  { method: 'GET', path: '/api/v1/ml/external-datasets/versions/{version_id}/provenance', purpose: 'Provenance версии' },
  { method: 'GET', path: '/api/v1/ml/external-datasets/detector-rules', purpose: 'Каталог правил детекторов' },
  { method: 'GET', path: '/api/v1/ml/external-training/dataset-versions/{version_id}/training-eligibility', purpose: 'Допуск версии к внешнему обучению (V14.6a)' },
  { method: 'GET', path: '/api/v1/ml/external-training/dataset-versions/{version_id}/mappings', purpose: 'Версии feature mapping (V14.6a)' },
  { method: 'POST', path: '/api/v1/ml/external-training/dataset-versions/{version_id}/mappings', purpose: 'Создание черновика feature mapping (V14.6a)' },
  { method: 'GET', path: '/api/v1/ml/external-training/mappings/{mapping_id}', purpose: 'Feature mapping с ETag (V14.6a)' },
  { method: 'PUT', path: '/api/v1/ml/external-training/mappings/{mapping_id}', purpose: 'Редактирование черновика mapping (V14.6a)', headers: ['If-Match'] },
  { method: 'POST', path: '/api/v1/ml/external-training/mappings/{mapping_id}/submission', purpose: 'Отправка mapping на рассмотрение (V14.6a)', headers: ['If-Match'] },
  { method: 'POST', path: '/api/v1/ml/external-training/mappings/{mapping_id}/decisions', purpose: 'Approve / reject mapping (V14.6a)' },
  { method: 'GET', path: '/api/v1/ml/external-training/dataset-versions/{version_id}/preparations', purpose: 'Задачи подготовки данных версии (V14.6b, не обучение)' },
  { method: 'POST', path: '/api/v1/ml/external-training/dataset-versions/{version_id}/preparations', purpose: 'Постановка задачи подготовки данных, только Admin (V14.6b)' },
  { method: 'GET', path: '/api/v1/ml/external-training/preparations/{job_id}', purpose: 'Статус задачи подготовки данных (V14.6b)' },
  { method: 'POST', path: '/api/v1/ml/external-training/preparations/{job_id}/cancel', purpose: 'Отмена задачи подготовки данных, только Admin (V14.6b)' },
  { method: 'GET', path: '/api/v1/ml/external-training/dataset-versions/{version_id}/experimental-readiness', purpose: 'Готовность экспериментального пути держателя experimental_ml (0.21.0)' },
  { method: 'POST', path: '/api/v1/ml/external-training/dataset-versions/{version_id}/experimental-mappings', purpose: 'Mapping держателя права, утверждается им одним (0.21.0)' },
  { method: 'GET', path: '/api/v1/ml/external-training/dataset-versions/{version_id}/training-runs', purpose: 'Экспериментальные прогоны обучения версии (0.21.0)' },
  { method: 'POST', path: '/api/v1/ml/external-training/dataset-versions/{version_id}/training-runs', purpose: 'Запуск экспериментального обучения, только держатель права (0.21.0)' },
  { method: 'GET', path: '/api/v1/ml/external-training/training-runs/{run_id}', purpose: 'Результат experimental_external: метрики и checksum (0.21.0)' },
  { method: 'GET', path: '/api/v1/risks', purpose: 'Реестр рисков' },
  { method: 'POST', path: '/api/v1/risks', purpose: 'Создание риска' },
  { method: 'GET', path: '/api/v1/risks/{risk_id}', purpose: 'Карточка риска' },
  { method: 'PATCH', path: '/api/v1/risks/{risk_id}', purpose: 'Изменение риска', headers: ['If-Match'] },
  { method: 'GET', path: '/api/v1/risks/{risk_id}/assessments', purpose: 'История оценок риска' },
  { method: 'POST', path: '/api/v1/risks/{risk_id}/assessments', purpose: 'Оценка 5x5' },
  { method: 'GET', path: '/api/v1/risks/{risk_id}/actions', purpose: 'План реагирования' },
  { method: 'POST', path: '/api/v1/risks/{risk_id}/actions', purpose: 'Создание меры' },
  { method: 'PATCH', path: '/api/v1/risk-actions/{action_id}', purpose: 'Исполнение меры', headers: ['If-Match'] },
  { method: 'GET', path: '/api/v1/risk-dashboard', purpose: 'KPI рисков и мер' },
];
