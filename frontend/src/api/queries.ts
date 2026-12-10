// TanStack Query поверх типизированного клиента (src/api/client.ts).

import { keepPreviousData, useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { config } from '../config';
import { pollInterval } from '../lib/runOutcome';
import { shouldPoll } from '../lib/explanation';
import { api, type ExportFormat, type ExternalDatasetListQuery, type FeatureMappingListQuery } from './client';
import type {
  ScenarioVersionDetail,
  ComparisonCreate,
  ControlSetCreate,
  ProtectiveControlCreate,
  ComponentCreate,
  ComponentUpdate,
  DatasetCreate,
  ExternalDatasetFindingResolutionCreate,
  ExternalDatasetReviewDecisionCreate,
  ExternalDatasetProvenanceCreate,
  ExternalDatasetReprofileCreate,
  ExternalDatasetValidationJobCreate,
  FeatureMappingCreate,
  FeatureMappingDecisionCreate,
  FeatureMappingUpdate,
  DependencyCreate,
  DependencyUpdate,
  ModelCreate,
  ModelUpdate,
  ModelVersionCreate,
  ParameterSetCreate,
  ScenarioCreate,
  PublicationDecision,
  RunCreate,
  RunRead,
  TrainCreate,
  LlmDraftAccept,
  AssessmentCreate,
} from './types';
import type { ControlSetFinancialsWrite, ServiceFinancialsWrite } from '../lib/finance';

/** Максимальный limit для коллекций по контракту (limit ≤ 200). */
export const PAGE_MAX = 200;

export const qk = {
  ready: ['system', 'ready'] as const,
  version: ['system', 'version'] as const,
  models: (offset: number) => ['models', { offset }] as const,
  model: (id: string) => ['model', id] as const,
  components: (id: string) => ['model', id, 'components'] as const,
  dependencies: (id: string) => ['model', id, 'dependencies'] as const,
  businessServices: (id: string) => ['model', id, 'business-services'] as const,
  scenarioVersion: (sid: string, vid: string) => ['scenario', sid, vid] as const,
  controlSetEffects: (id: string) => ['control-set', id, 'effects'] as const,
  protectiveControls: ['protective-controls'] as const,
  scenarios: ['scenarios'] as const,
  parameterSets: ['parameter-sets'] as const,
  controlSets: ['control-sets'] as const,
  runs: (offset: number) => ['runs', { offset }] as const,
  run: (id: string) => ['run', id] as const,
  result: (id: string) => ['run', id, 'result'] as const,
  cascade: (id: string) => ['run', id, 'cascade'] as const,
  comparison: (b: string, t: string, risk = '', freq = '') => ['comparison', b, t, risk, freq] as const,
  serviceFinancials: (id: string) => ['model', id, 'service-financials'] as const,
  controlSetFinancials: (id: string) => ['control-set', id, 'financials'] as const,
  mlCaps: ['ml', 'capabilities'] as const,
  mlDatasets: ['ml', 'datasets'] as const,
  mlModels: ['ml', 'models'] as const,
  risks: ['risks'] as const,
  riskDashboard: ['risks', 'dashboard'] as const,
  risk: (id: string) => ['risk', id] as const,
  riskAssessments: (id: string) => ['risk', id, 'assessments'] as const,
  riskActions: (id: string) => ['risk', id, 'actions'] as const,
  allComponents: (id: string) => ['model', id, 'components', 'all'] as const,
};

const ACTIVE = new Set(['queued', 'running', 'cancel_requested']);
export const isRunActive = (s?: string | null) => !!s && ACTIVE.has(s);

// ---------- system ----------
/** Единственный источник статуса API — /api/v1/health/ready. */
export function useReady() {
  return useQuery({
    queryKey: qk.ready,
    queryFn: ({ signal }) => api.system.ready(signal),
    refetchInterval: 30_000,
    retry: 0,
  });
}

export function useVersion() {
  return useQuery({ queryKey: qk.version, queryFn: ({ signal }) => api.system.version(signal), staleTime: 10 * 60_000, retry: 0 });
}

// ---------- models ----------
export function useModels(offset = 0) {
  return useQuery({
    queryKey: qk.models(offset),
    queryFn: ({ signal }) => api.models.list({ limit: PAGE_MAX, offset }, signal),
  });
}

export function useModel(id: string) {
  return useQuery({ queryKey: qk.model(id), queryFn: ({ signal }) => api.models.get(id, signal), enabled: !!id });
}

export function useComponents(modelId: string) {
  return useQuery({ queryKey: qk.components(modelId), queryFn: ({ signal }) => api.components.list(modelId, { limit: PAGE_MAX }, signal), enabled: !!modelId });
}

export function useDependencies(modelId: string) {
  return useQuery({ queryKey: qk.dependencies(modelId), queryFn: ({ signal }) => api.dependencies.list(modelId, { limit: PAGE_MAX }, signal), enabled: !!modelId });
}

function useInvalidateModel(id: string) {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ['model', id] });
    qc.invalidateQueries({ queryKey: ['models'] });
  };
}

export function useCreateModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ModelCreate) => api.models.create(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['models'] }),
  });
}

export function useUpdateModel(id: string) {
  const inv = useInvalidateModel(id);
  return useMutation({
    mutationFn: ({ body, etag }: { body: ModelUpdate; etag: string | null }) => api.models.update(id, body, etag),
    onSuccess: inv,
  });
}

export type ModelAction = 'submit' | 'publish' | 'archive' | 'version';

export function useModelAction(id: string) {
  const inv = useInvalidateModel(id);
  return useMutation({
    mutationFn: ({ action, etag, version }: { action: ModelAction; etag: string | null; version?: ModelVersionCreate }) => {
      switch (action) {
        case 'submit':
          return api.models.submit(id, etag);
        case 'publish':
          return api.models.publish(id, etag);
        case 'archive':
          return api.models.archive(id, etag);
        case 'version':
          return api.models.createVersion(id, version ?? {}, etag);
      }
    },
    onSuccess: inv,
  });
}

export function useValidateModel(id: string) {
  return useMutation({ mutationFn: () => api.models.validate(id) });
}

// Состав модели. If-Match = ETag модели (optimistic lock draft-модели) — см. README «Открытые вопросы».
export function useComponentMutations(modelId: string) {
  const inv = useInvalidateModel(modelId);
  return {
    create: useMutation({ mutationFn: ({ body, etag }: { body: ComponentCreate; etag: string | null }) => api.components.create(modelId, body, etag), onSuccess: inv }),
    update: useMutation({
      mutationFn: ({ id, body, etag }: { id: string; body: ComponentUpdate; etag: string | null }) => api.components.update(modelId, id, body, etag),
      onSuccess: inv,
    }),
    remove: useMutation({ mutationFn: ({ id, etag }: { id: string; etag: string | null }) => api.components.remove(modelId, id, etag), onSuccess: inv }),
  };
}

export function useDependencyMutations(modelId: string) {
  const inv = useInvalidateModel(modelId);
  return {
    create: useMutation({ mutationFn: ({ body, etag }: { body: DependencyCreate; etag: string | null }) => api.dependencies.create(modelId, body, etag), onSuccess: inv }),
    update: useMutation({
      mutationFn: ({ id, body, etag }: { id: string; body: DependencyUpdate; etag: string | null }) => api.dependencies.update(modelId, id, body, etag),
      onSuccess: inv,
    }),
    remove: useMutation({ mutationFn: ({ id, etag }: { id: string; etag: string | null }) => api.dependencies.remove(modelId, id, etag), onSuccess: inv }),
  };
}

// ---------- catalogs ----------
/** `enabled: false` — роль не может читать данные (обзор не делает заведомо запрещённых запросов). */
export const useScenarios = (enabled = true) =>
  useQuery({ queryKey: qk.scenarios, queryFn: ({ signal }) => api.scenarios.list({ limit: PAGE_MAX }, signal), enabled });
export const useParameterSets = (enabled = true) =>
  useQuery({ queryKey: qk.parameterSets, queryFn: ({ signal }) => api.parameterSets.list({ limit: PAGE_MAX }, signal), enabled });
export const useControlSets = (enabled = true) =>
  useQuery({ queryKey: qk.controlSets, queryFn: ({ signal }) => api.controlSets.list({ limit: PAGE_MAX }, signal), enabled });

/** Бизнес-сервисы модели с активами (0.22.0). Нет права на состав модели — enabled: false. */
export const useBusinessServices = (modelId: string | null | undefined, enabled = true) =>
  useQuery({
    queryKey: qk.businessServices(modelId ?? ''),
    queryFn: ({ signal }) => api.businessServices.list(modelId ?? '', { limit: PAGE_MAX }, signal),
    enabled: enabled && !!modelId,
    staleTime: 60_000,
  });
/** Состав опубликованной версии сценария: начальные отказы, восстановление, общие причины (0.22.0). */
export const useScenarioVersion = (scenarioId: string | null | undefined, versionId: string | null | undefined, enabled = true) =>
  useQuery({
    queryKey: qk.scenarioVersion(scenarioId ?? '', versionId ?? ''),
    queryFn: ({ signal }) => api.scenarios.version(scenarioId ?? '', versionId ?? '', signal),
    enabled: enabled && !!scenarioId && !!versionId,
    staleTime: 5 * 60_000,
  });
/**
 * Состав всех опубликованных сценариев модели (0.22.0) — чтобы найти сценарии, начинающиеся с актива.
 * Ответы кэшируются по тому же ключу, что и useScenarioVersion.
 */
export function useModelScenarioDetails(modelId: string | null | undefined, enabled = true) {
  const scenarios = useScenarios(enabled && !!modelId);
  const own = (scenarios.data?.items ?? []).filter((s) => s.model_id === modelId);
  const details = useQueries({
    queries: own.map((s) => ({
      queryKey: qk.scenarioVersion(s.scenario_id, s.version_id),
      queryFn: ({ signal }: { signal: AbortSignal }) => api.scenarios.version(s.scenario_id, s.version_id, signal),
      enabled: enabled && !!modelId,
      staleTime: 5 * 60_000,
    })),
  });
  return {
    isLoading: scenarios.isLoading || details.some((d) => d.isLoading),
    items: details.flatMap((d) => (d.data ? [d.data as ScenarioVersionDetail] : [])),
  };
}

/** Эффекты набора мер: какая мера на какой актив действует (0.22.0). */
export const useControlSetEffects = (controlSetId: string | null | undefined, enabled = true) =>
  useQuery({
    queryKey: qk.controlSetEffects(controlSetId ?? ''),
    queryFn: ({ signal }) => api.controlSets.effects(controlSetId ?? '', signal),
    enabled: enabled && !!controlSetId,
    staleTime: 5 * 60_000,
  });
/** Опубликованные меры защиты (0.22.0). */
export const useProtectiveControls = (enabled = true) =>
  useQuery({ queryKey: qk.protectiveControls, queryFn: ({ signal }) => api.protectiveControls.list({ limit: PAGE_MAX }, signal), enabled });

// ---------- runs ----------
export function useRuns(offset = 0, enabled = true) {
  return useQuery({
    queryKey: qk.runs(offset),
    queryFn: ({ signal }) => api.runs.list({ limit: PAGE_MAX, offset }, signal),
    enabled,
    refetchInterval: (q) => (q.state.data?.items.some((r: RunRead) => isRunActive(r.status)) ? config.runPollIntervalMs * 2 : false),
  });
}

/**
 * Состояние запуска. Пока запуск активен — опрос; `backoff` (Рабочая панель) — опрос реже по мере
 * ожидания (src/lib/runOutcome.ts, pollInterval), без опроса в фоне и после завершения.
 */
export function useRun(id: string, opts: { enabled?: boolean; backoff?: boolean } = {}) {
  const { enabled = true, backoff = false } = opts;
  return useQuery({
    queryKey: qk.run(id),
    queryFn: ({ signal }) => api.runs.get(id, signal),
    enabled: !!id && enabled,
    refetchInterval: (q) =>
      backoff
        ? pollInterval(isRunActive(q.state.data?.status), q.state.dataUpdateCount, config.runPollIntervalMs)
        : isRunActive(q.state.data?.status)
          ? config.runPollIntervalMs
          : false,
  });
}

export function useRunResult(id: string | null | undefined, enabled = true) {
  return useQuery({
    queryKey: qk.result(id ?? ''),
    queryFn: ({ signal }) => api.runs.result(id!, signal),
    enabled: !!id && enabled,
    staleTime: 60_000,
  });
}

export function useCascadeTrace(id: string, enabled: boolean) {
  return useQuery({
    queryKey: qk.cascade(id),
    queryFn: ({ signal }) => api.runs.cascadeTrace(id, signal),
    enabled,
    staleTime: Infinity,
    retry: 0,
  });
}

export function useCreateRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ body, idempotencyKey }: { body: RunCreate; idempotencyKey: string }) => api.runs.create(body, idempotencyKey),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['runs'] }),
  });
}

export function useCancelRun(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.runs.cancel(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.run(id) });
      qc.invalidateQueries({ queryKey: ['runs'] });
    },
  });
}

export function useApproveRun(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PublicationDecision) => api.runs.approve(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['run', id] }),
  });
}

export function useExportRun(id: string) {
  return useMutation({ mutationFn: (format: ExportFormat) => api.runs.export(id, format) });
}

// ---------- comparison ----------
/** Сравнение; risk_id и annual_frequency (0.23.0) взаимоисключающие и необязательные. */
export function useComparison(baselineId: string, treatedId: string, extra: { risk_id?: string | null; annual_frequency?: string | null } = {}) {
  const risk = extra.risk_id ?? '';
  const freq = risk ? '' : extra.annual_frequency ?? '';
  return useQuery({
    queryKey: qk.comparison(baselineId, treatedId, risk, freq),
    queryFn: () =>
      api.comparisons.create({
        baseline_run_id: baselineId,
        treated_run_id: treatedId,
        ...(risk ? { risk_id: risk } : freq ? { annual_frequency: freq } : {}),
      }),
    enabled: !!baselineId && !!treatedId && baselineId !== treatedId,
    retry: 0,
    staleTime: 60_000,
    // при смене только частоты прежний ответ остаётся на экране (без спиннера); для другой пары запусков — нет
    placeholderData: (prev, prevQuery) => (prevQuery && prevQuery.queryKey[1] === baselineId && prevQuery.queryKey[2] === treatedId ? prev : undefined),
  });
}

export function useExportComparison(body: ComparisonCreate) {
  return useMutation({ mutationFn: (format: ExportFormat) => api.comparisons.export(body, format) });
}

// ---------- ML ----------
export const useMlCapabilities = () =>
  useQuery({ queryKey: qk.mlCaps, queryFn: ({ signal }) => api.ml.capabilities(signal), staleTime: 5 * 60_000 });

export const useMlDatasets = () => useQuery({ queryKey: qk.mlDatasets, queryFn: ({ signal }) => api.ml.datasets(PAGE_MAX, signal) });

export const useMlModels = () => useQuery({ queryKey: qk.mlModels, queryFn: ({ signal }) => api.ml.models(PAGE_MAX, signal) });

// ---------- risks and response ----------
export const useRisks = (enabled = true) => useQuery({
  queryKey: qk.risks,
  queryFn: ({ signal }) => api.risks.list({ limit: PAGE_MAX }, signal),
  enabled,
});

export const useRiskDashboard = (enabled = true) => useQuery({
  queryKey: qk.riskDashboard,
  queryFn: ({ signal }) => api.risks.dashboard(signal),
  enabled,
});

// Карточка риска (Рабочая панель): только GET; независимые запросы — ошибка одного не скрывает другие.
export const useRisk = (id: string, enabled = true) => useQuery({
  queryKey: qk.risk(id),
  queryFn: ({ signal }) => api.risks.get(id, signal).then((r) => r.data),
  enabled: enabled && !!id,
});

export const useRiskAssessments = (id: string, enabled = true) => useQuery({
  queryKey: qk.riskAssessments(id),
  queryFn: ({ signal }) => api.risks.assessments(id, signal),
  enabled: enabled && !!id,
});

export const useRiskActions = (id: string, enabled = true) => useQuery({
  queryKey: qk.riskActions(id),
  queryFn: ({ signal }) => api.risks.actions(id, signal),
  enabled: enabled && !!id,
});

/** Модель без ETag — только для названия (GET /models/{id}). */
export const useModelInfo = (id: string | null | undefined, enabled = true) => useQuery({
  queryKey: [...qk.model(id ?? ''), 'info'] as const,
  queryFn: ({ signal }) => api.models.get(id ?? '', signal).then((r) => r.data),
  enabled: enabled && !!id,
});

/** Предел страниц компонентов для расшифровки asset_ids: 5 × 200 = 1000 компонентов. */
export const COMPONENT_PAGES_MAX = 5;

/**
 * Компоненты модели постранично (limit ≤ 200 по контракту), пока не загружены все или не
 * достигнут предел страниц. `total` — сколько компонентов в модели по данным сервера.
 */
export const useAllComponents = (modelId: string | null | undefined, enabled = true) => useQuery({
  queryKey: qk.allComponents(modelId ?? ''),
  queryFn: async ({ signal }) => {
    const first = await api.components.list(modelId ?? '', { limit: PAGE_MAX, offset: 0 }, signal);
    const items = [...first.items];
    let pages = 1;
    while (items.length < first.total && pages < COMPONENT_PAGES_MAX) {
      const next = await api.components.list(modelId ?? '', { limit: PAGE_MAX, offset: items.length }, signal);
      if (!next.items.length) break;
      items.push(...next.items);
      pages++;
    }
    return { items, total: first.total };
  },
  enabled: enabled && !!modelId,
});

export function useCreateDataset() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (body: DatasetCreate) => api.ml.createDataset(body), onSuccess: () => qc.invalidateQueries({ queryKey: qk.mlDatasets }) });
}

export function useTrainModel() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (body: TrainCreate) => api.ml.train(body), onSuccess: () => qc.invalidateQueries({ queryKey: qk.mlModels }) });
}

export function usePublishMlModel() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (id: string) => api.ml.publish(id), onSuccess: () => qc.invalidateQueries({ queryKey: qk.mlModels }) });
}

export function usePredict() {
  return useMutation({ mutationFn: ({ modelId, runId }: { modelId: string; runId: string }) => api.ml.predict(modelId, { run_id: runId }) });
}

// ---------- imports ----------
export function useImportPreview(id: string) {
  return useQuery({
    queryKey: ['import', id] as const,
    queryFn: ({ signal }) => api.imports.preview(id, signal),
    enabled: !!id,
    retry: 0,
  });
}

export function useImportUpload() {
  return useMutation({ mutationFn: (files: File[]) => api.imports.upload(files) });
}

export function useImportValidate(id: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: () => api.imports.validate(id), onSuccess: () => qc.invalidateQueries({ queryKey: ['import', id] }) });
}

export function useImportCommit(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.imports.commit(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['import', id] });
      qc.invalidateQueries({ queryKey: ['models'] });
    },
  });
}

// ---------- LLM draft (experimental, async job) ----------
export function useLlmDraftCreate() {
  return useMutation({ mutationFn: (v: { text: string; name?: string }) => api.imports.llmDraftCreate(v.text, v.name) });
}

/** AI-объяснение результата (issue #84): постановка задачи. */
export function useExplainCreate(runId: string) {
  return useMutation({ mutationFn: () => api.runs.explain(runId) });
}

/**
 * Опрос задачи объяснения раз в 2 с, пока она в очереди или выполняется. Задачи живут в памяти API:
 * после перезапуска статус отвечает 404 — опрос останавливается (lib/explanation.shouldPoll), как и
 * после предела ожидания на клиенте.
 */
export function useExplanationJob(runId: string, jobId: string, startedAt: number | null) {
  return useQuery({
    queryKey: ['explanation-job', runId, jobId] as const,
    queryFn: ({ signal }) => api.runs.explanation(runId, jobId, signal),
    enabled: !!runId && !!jobId,
    retry: 0,
    refetchInterval: (query) =>
      shouldPoll(query.state.data?.status, query.state.status === 'error', startedAt, Date.now()) ? 2000 : false,
  });
}

/** Опрос задачи раз в 2 с, пока она в очереди или выполняется (≈77 с на случай). */
export function useLlmDraftJob(jobId: string) {
  return useQuery({
    queryKey: ['llm-draft-job', jobId] as const,
    queryFn: ({ signal }) => api.imports.llmDraftJob(jobId, signal),
    enabled: !!jobId,
    retry: 0,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === 'succeeded' || status === 'failed' ? false : 2000;
    },
  });
}

export function useLlmDraftAccept(jobId: string) {
  return useMutation({ mutationFn: (body: LlmDraftAccept) => api.imports.llmDraftAccept(jobId, body) });
}

// ---------- scenario / parameter set editors ----------
export function useCreateScenario() {
  return useMutation({ mutationFn: (body: ScenarioCreate) => api.scenarios.create(body) });
}
export function usePublishScenario() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ scenarioId, versionId, etag }: { scenarioId: string; versionId: string; etag: string | null }) => api.scenarios.publish(scenarioId, versionId, etag),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.scenarios }),
  });
}
export function useCreateParameterSet() {
  return useMutation({ mutationFn: (body: ParameterSetCreate) => api.parameterSets.create(body) });
}
export function usePublishParameterSet() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, etag }: { id: string; etag: string | null }) => api.parameterSets.publish(id, etag),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.parameterSets }),
  });
}

// ---------- protective controls / control sets ----------
export function useProtectiveControl(id: string) {
  return useQuery({ queryKey: ['protective-control', id] as const, queryFn: ({ signal }) => api.protectiveControls.get(id, signal), enabled: !!id, retry: 0 });
}
export function useControlSet(id: string) {
  return useQuery({ queryKey: ['control-set', id] as const, queryFn: ({ signal }) => api.controlSets.get(id, signal), enabled: !!id, retry: 0 });
}
export function useCreateProtectiveControl() {
  return useMutation({ mutationFn: (body: ProtectiveControlCreate) => api.protectiveControls.create(body) });
}
export function usePublishProtectiveControl() {
  return useMutation({ mutationFn: ({ id, etag }: { id: string; etag: string | null }) => api.protectiveControls.publish(id, etag) });
}
export function useCreateControlSet() {
  return useMutation({ mutationFn: (body: ControlSetCreate) => api.controlSets.create(body) });
}
export function usePublishControlSet() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, etag }: { id: string; etag: string | null }) => api.controlSets.publish(id, etag),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.controlSets }),
  });
}

// ---------- system status ----------
export const useLive = () => useQuery({ queryKey: ['system', 'live'] as const, queryFn: ({ signal }) => api.system.live(signal), refetchInterval: 30_000, retry: 0 });
export const useApiContract = () => useQuery({ queryKey: ['system', 'contract'] as const, queryFn: ({ signal }) => api.system.apiContract(signal), staleTime: 10 * 60_000, retry: 0 });
export const useSimulationCapabilities = () =>
  useQuery({ queryKey: ['system', 'simulation-capabilities'] as const, queryFn: ({ signal }) => api.system.simulationCapabilities(signal), staleTime: 10 * 60_000, retry: 0 });

// ---------- external datasets (V14) ----------
const extActive = (s: string | null | undefined) => s === 'queued' || s === 'running';

export function useExternalAsset(id: string) {
  return useQuery({ queryKey: ['ext-asset', id], queryFn: ({ signal }) => api.externalDatasets.asset(id, signal), enabled: !!id, retry: false });
}
export function useExternalJobs(assetId: string) {
  return useQuery({
    queryKey: ['ext-jobs', assetId],
    queryFn: ({ signal }) => api.externalDatasets.validationJobs(assetId, signal),
    enabled: !!assetId,
    refetchInterval: (q) => (q.state.data?.some((j) => extActive(j.status)) ? config.runPollIntervalMs : false),
  });
}
/** doneJobs входит в ключ: когда очередное задание завершается, список версий перечитывается. */
export function useExternalProfiles(assetId: string, doneJobs: number) {
  return useQuery({ queryKey: ['ext-profiles', assetId, doneJobs], queryFn: ({ signal }) => api.externalDatasets.profiles(assetId, signal), enabled: !!assetId });
}
export function useExternalVersion(id: string) {
  return useQuery({ queryKey: ['ext-version', id], queryFn: ({ signal }) => api.externalDatasets.version(id, signal), enabled: !!id });
}
export function useExternalProvenance(versionId: string) {
  return useQuery({ queryKey: ['ext-provenance', versionId], queryFn: ({ signal }) => api.externalDatasets.provenance(versionId, signal), enabled: !!versionId, retry: false });
}
export function useDetectorRules() {
  return useQuery({ queryKey: ['ext-rules'], queryFn: ({ signal }) => api.externalDatasets.detectorRules(signal), staleTime: 10 * 60_000 });
}
export function useExternalUpload() {
  return useMutation({ mutationFn: (file: File) => api.externalDatasets.upload(file) });
}
/** V14.6a.1: перепрофилирование версии в новую версию с target; исходная версия не меняется. */
export function useReprofileExternalVersion(versionId: string, assetId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ExternalDatasetReprofileCreate) => api.externalDatasets.reprofile(versionId, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['ext-jobs', assetId] });
      qc.invalidateQueries({ queryKey: ['ext-asset', assetId] });
    },
  });
}
export function useStartExternalValidation(assetId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ExternalDatasetValidationJobCreate) => api.externalDatasets.startValidation(assetId, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['ext-jobs', assetId] });
      qc.invalidateQueries({ queryKey: ['ext-asset', assetId] });
    },
  });
}
export function useResolveFinding(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ findingId, body }: { findingId: string; body: ExternalDatasetFindingResolutionCreate }) => api.externalDatasets.resolveFinding(versionId, findingId, body),
    onSuccess: (v) => {
      qc.setQueryData(['ext-version', versionId], v);
      qc.invalidateQueries({ queryKey: ['ext-profiles'] });
    },
  });
}
export function useRecordProvenance(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ExternalDatasetProvenanceCreate) => api.externalDatasets.recordProvenance(versionId, body),
    onSuccess: (p) => {
      qc.setQueryData(['ext-provenance', versionId], p);
      qc.invalidateQueries({ queryKey: ['ext-version', versionId] });
      qc.invalidateQueries({ queryKey: ['ext-profiles'] });
    },
  });
}

// ---------- external datasets V14.5: реестр и рассмотрение ----------
export function useExternalUploads(q: ExternalDatasetListQuery) {
  return useQuery({
    queryKey: ['ext-uploads', q.status ?? null, q.sort ?? 'newest', q.limit ?? 50, q.offset ?? 0],
    queryFn: ({ signal }) => api.externalDatasets.list(q, signal),
    placeholderData: keepPreviousData,
  });
}
/** История рассмотрения; 404 не повторяется — версия не найдена в организации. */
export function useReviewHistory(versionId: string | null | undefined) {
  return useQuery({
    queryKey: ['ext-review', versionId],
    queryFn: ({ signal }) => api.externalDatasets.reviewHistory(versionId as string, signal),
    enabled: !!versionId,
    retry: false,
  });
}
function refreshAfterReview(qc: ReturnType<typeof useQueryClient>, versionId: string) {
  qc.invalidateQueries({ queryKey: ['ext-version', versionId] });
  qc.invalidateQueries({ queryKey: ['ext-profiles'] });
  qc.invalidateQueries({ queryKey: ['ext-uploads'] });
  qc.invalidateQueries({ queryKey: ['ext-asset'] });
}
export function useSubmitReview(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.externalDatasets.submitReview(versionId),
    onSuccess: (h) => {
      qc.setQueryData(['ext-review', versionId], h);
      refreshAfterReview(qc, versionId);
    },
  });
}
export function useDecideReview(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ExternalDatasetReviewDecisionCreate) => api.externalDatasets.decideReview(versionId, body),
    onSuccess: (h) => {
      qc.setQueryData(['ext-review', versionId], h);
      refreshAfterReview(qc, versionId);
    },
    // 409 (повторный голос, смена состояния): перечитать историю, чтобы показать актуальное
    onError: () => qc.invalidateQueries({ queryKey: ['ext-review', versionId] }),
  });
}

// ---------- V14.6a: допуск к внешнему обучению и feature mapping ----------
export function useTrainingEligibility(versionId: string | null | undefined) {
  return useQuery({
    queryKey: ['ext-eligibility', versionId],
    queryFn: ({ signal }) => api.externalTraining.eligibility(versionId as string, signal),
    enabled: !!versionId,
    retry: false,
  });
}
export function useFeatureMappings(versionId: string | null | undefined, q: FeatureMappingListQuery = {}) {
  return useQuery({
    queryKey: ['ext-mappings', versionId, q.status ?? null, q.limit ?? 50, q.offset ?? 0],
    queryFn: ({ signal }) => api.externalTraining.mappings(versionId as string, q, signal),
    enabled: !!versionId,
    retry: false,
  });
}
/** Mapping вместе с ETag (data.data — объект, data.etag — для If-Match). */
export function useFeatureMapping(id: string | null | undefined) {
  return useQuery({
    queryKey: ['ext-mapping', id],
    queryFn: ({ signal }) => api.externalTraining.mapping(id as string, signal),
    enabled: !!id,
    retry: false,
  });
}
function refreshMappings(qc: ReturnType<typeof useQueryClient>, versionId: string) {
  qc.invalidateQueries({ queryKey: ['ext-mappings', versionId] });
  qc.invalidateQueries({ queryKey: ['ext-eligibility', versionId] });
}
export function useCreateFeatureMapping(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: FeatureMappingCreate) => api.externalTraining.create(versionId, body),
    onSuccess: (r) => {
      qc.setQueryData(['ext-mapping', r.data.id], r);
      refreshMappings(qc, versionId);
    },
  });
}
export function useUpdateFeatureMapping(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body, etag }: { id: string; body: FeatureMappingUpdate; etag: string | null }) => api.externalTraining.update(id, body, etag),
    onSuccess: (r) => {
      qc.setQueryData(['ext-mapping', r.data.id], r);
      refreshMappings(qc, versionId);
    },
    // 412/409: перечитать актуальную версию
    onError: (_e, v) => qc.invalidateQueries({ queryKey: ['ext-mapping', v.id] }),
  });
}
export function useSubmitFeatureMapping(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, etag }: { id: string; etag: string | null }) => api.externalTraining.submit(id, etag),
    onSuccess: (r) => {
      qc.setQueryData(['ext-mapping', r.data.id], r);
      refreshMappings(qc, versionId);
    },
    onError: (_e, v) => qc.invalidateQueries({ queryKey: ['ext-mapping', v.id] }),
  });
}
export function useDecideFeatureMapping(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: FeatureMappingDecisionCreate }) => api.externalTraining.decide(id, body),
    onSuccess: (r) => {
      qc.setQueryData(['ext-mapping', r.data.id], r);
      // утверждение может перевести прежний mapping этой версии в superseded
      qc.invalidateQueries({ queryKey: ['ext-mapping'], predicate: (q) => q.queryKey[1] !== r.data.id });
      refreshMappings(qc, versionId);
    },
    onError: (_e, v) => qc.invalidateQueries({ queryKey: ['ext-mapping', v.id] }),
  });
}

// ---------- V14.6b: задачи подготовки данных (prepare, не обучение) ----------
/** Список задач версии; пока есть queued/running — опрос раз в 5 секунд. */
export function usePreparations(versionId: string | null | undefined, enabled = true) {
  return useQuery({
    queryKey: ['ext-preparations', versionId],
    queryFn: ({ signal }) => api.externalTraining.preparations(versionId as string, { limit: 50, offset: 0 }, signal),
    enabled: !!versionId && enabled,
    retry: false,
    refetchInterval: (q) => (q.state.data?.items.some((j) => j.status === 'queued' || j.status === 'running') ? 5_000 : false),
  });
}
export function usePrepare(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (mappingId: string) => api.externalTraining.prepare(versionId, { mapping_id: mappingId }),
    onSettled: () => qc.invalidateQueries({ queryKey: ['ext-preparations', versionId] }),
  });
}
export function useCancelPreparation(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) => api.externalTraining.cancelPreparation(jobId),
    onSettled: () => qc.invalidateQueries({ queryKey: ['ext-preparations', versionId] }),
  });
}

// ---- 0.21.0 (issue #93): экспериментальное обучение держателя права experimental_ml
export function useExperimentalReadiness(versionId: string | null | undefined, enabled = true) {
  return useQuery({
    queryKey: ['ext-experimental-readiness', versionId],
    queryFn: ({ signal }) => api.externalTraining.experimentalReadiness(versionId as string, signal),
    enabled: !!versionId && enabled,
    retry: false,
  });
}
/** Пока есть queued/running — опрос раз в 5 секунд. */
export function useTrainingRuns(versionId: string | null | undefined, enabled = true) {
  return useQuery({
    queryKey: ['ext-training-runs', versionId],
    queryFn: ({ signal }) => api.externalTraining.trainingRuns(versionId as string, { limit: 20, offset: 0 }, signal),
    enabled: !!versionId && enabled,
    retry: false,
    refetchInterval: (q) => (q.state.data?.items.some((r) => r.status === 'queued' || r.status === 'running') ? 5_000 : false),
  });
}
export function useCreateExperimentalMapping(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: FeatureMappingCreate) => api.externalTraining.createExperimentalMapping(versionId, body),
    onSuccess: (r) => {
      qc.setQueryData(['ext-mapping', r.data.id], r);
      refreshMappings(qc, versionId);
      qc.invalidateQueries({ queryKey: ['ext-experimental-readiness', versionId] });
    },
  });
}
export function useStartTrainingRun(versionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { mapping_id: string; preparation_id: string; seed?: number; alpha?: number }) =>
      api.externalTraining.startTrainingRun(versionId, body as never),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ['ext-training-runs', versionId] });
      qc.invalidateQueries({ queryKey: ['ext-experimental-readiness', versionId] });
    },
  });
}

// ---- 0.20.0 (issue #83): набор для модели инфраструктуры (только учётная запись с правом), источник актива
export function useInfrastructureReadiness(versionId: string | null | undefined) {
  return useQuery({
    queryKey: ['ext-infra-readiness', versionId],
    queryFn: ({ signal }) => api.externalDatasets.infrastructureReadiness(versionId as string, signal),
    enabled: !!versionId,
    retry: false,
  });
}
export function useImportFromDataset() {
  return useMutation({ mutationFn: (body: { dataset_version_id: string; model_name?: string | null }) => api.imports.fromDatasetVersion(body) });
}
export function useComponentProvenance(modelId: string | null | undefined, componentId: string | null | undefined, enabled = true) {
  return useQuery({
    queryKey: ['component-provenance', modelId, componentId],
    queryFn: ({ signal }) => api.components.provenance(modelId as string, componentId as string, signal),
    enabled: enabled && !!modelId && !!componentId,
    retry: false,
  });
}

// ---------- финансовые параметры (FIN-1.0, 0.23.0) ----------
export const useServiceFinancials = (modelId: string | null | undefined, enabled = true) =>
  useQuery({
    queryKey: qk.serviceFinancials(modelId ?? ''),
    queryFn: ({ signal }) => api.businessServices.financials(modelId ?? '', signal),
    enabled: enabled && !!modelId,
    retry: 0,
  });

export function useSaveServiceFinancials(modelId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ serviceId, body }: { serviceId: string; body: ServiceFinancialsWrite }) => api.businessServices.putFinancials(modelId, serviceId, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.serviceFinancials(modelId) }),
  });
}

export const useControlSetFinancials = (controlSetId: string, enabled = true) =>
  useQuery({
    queryKey: qk.controlSetFinancials(controlSetId),
    queryFn: ({ signal }) => api.controlSets.financials(controlSetId, signal),
    enabled: enabled && !!controlSetId,
    retry: 0,
  });

export function useSaveControlSetFinancials(controlSetId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ControlSetFinancialsWrite) => api.controlSets.putFinancials(controlSetId, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.controlSetFinancials(controlSetId) }),
  });
}

/**
 * Связать риск с запуском (PATCH source_run_id; null — снять связь). PATCH меняет только source_run_id,
 * поэтому ETag берётся свежим GET прямо перед записью: правки других полей риска не теряются, а при
 * одновременной смене связи побеждает последняя запись. После записи риск и реестр перечитываются,
 * чтобы ALE обновился.
 */
export function useLinkRiskRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ riskId, runId }: { riskId: string; runId: string | null }) => {
      const cur = await api.risks.get(riskId);
      return api.risks.update(riskId, { source_run_id: runId }, cur.etag ?? null);
    },
    onSuccess: (_d, { riskId }) => {
      qc.invalidateQueries({ queryKey: qk.risks });
      qc.invalidateQueries({ queryKey: qk.risk(riskId) });
    },
  });
}

/** Новая оценка риска (5×5 и необязательные годовые частоты). */
export function useAssessRisk(riskId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: AssessmentCreate) => api.risks.assess(riskId, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.risks });
      qc.invalidateQueries({ queryKey: qk.risk(riskId) });
    },
  });
}
