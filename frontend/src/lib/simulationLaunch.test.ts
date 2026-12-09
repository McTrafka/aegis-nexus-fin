import { describe, expect, it } from 'vitest';
import type { ControlSetRead, ModelRead, ParameterSetRead, RunCreate, RunRead, ScenarioVersionRead } from '../api/types';
import { validateRequest, type OpenApiDoc } from '../api/openapiValidator';
import { can } from '../auth/rbac';
import spec from '../../contract/openapi-0.23.0-working.json';
import {
  bodyFingerprint,
  buildRunCreate,
  buildRunPair,
  controlSetsFor,
  DEFAULT_SEED,
  draftFromParams,
  draftParamsFromRun,
  emptyDraft,
  hasPrefill,
  initialDraft,
  isLaunchableScenario,
  iterationLimit,
  iterationsError,
  launchErrorInfo,
  modelBlocker,
  parameterSetsFor,
  scenariosFor,
  seedError,
  validateDraft,
  type LaunchCatalog,
  type LaunchDraft,
} from './simulationLaunch';

const T0 = '2026-11-01T00:00:00Z';
const ID = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const M1 = ID(1);
const M2 = ID(2);

const model = (id: string, status: ModelRead['status']): ModelRead => ({
  id, organization_id: ID(0), version_no: 1, status, name: `Модель ${id.slice(-1)}`, description: null, checksum: null,
  created_by: ID(0), created_at: T0, updated_at: T0, published_at: null, archived_at: null,
});
const scenario = (n: number, p: Partial<ScenarioVersionRead> = {}): ScenarioVersionRead => ({
  scenario_id: ID(40 + n), version_id: ID(50 + n), organization_id: ID(0), model_id: M1, name: `Сценарий ${n}`, description: null,
  version_no: 1, status: 'published', validation_status: 'valid', checksum: null, created_at: T0, published_at: T0, ...p,
});
const pset = (n: number, p: Partial<ParameterSetRead> = {}): ParameterSetRead => ({
  id: ID(60 + n), organization_id: ID(0), model_id: M1, name: `Параметры ${n}`, version_no: 1, mode: 'monte_carlo', max_steps: 10,
  step_duration_minutes: '60', monte_carlo_iterations: 200, parameters: {}, checksum: null, status: 'published', created_at: T0, published_at: T0, ...p,
});
const cset = (n: number, p: Partial<ControlSetRead> = {}): ControlSetRead => ({
  id: ID(70 + n), organization_id: ID(0), model_id: M1, name: `Меры ${n}`, version_no: 1, status: 'published', checksum: null,
  effect_count: 2, created_at: T0, published_at: T0, ...p,
});

const catalog: LaunchCatalog = {
  models: [model(M1, 'published'), model(M2, 'validating')],
  scenarios: [
    scenario(1),
    scenario(2, { status: 'draft' }),
    scenario(3, { validation_status: 'unvalidated' }),
    scenario(4, { validation_status: 'rejected' }),
    scenario(5, { model_id: M2 }),
  ],
  parameterSets: [
    pset(1),
    pset(2, { mode: 'deterministic', monte_carlo_iterations: null }),
    pset(3, { status: 'draft' }),
    pset(4, { model_id: M2 }),
    pset(5, { mode: 'agent_based' }),
  ],
  controlSets: [cset(1), cset(2, { status: 'draft' }), cset(3, { model_id: M2 })],
};

const good = (p: Partial<LaunchDraft> = {}): LaunchDraft => ({
  ...emptyDraft(),
  modelId: M1,
  scenarioVersionId: ID(51),
  parameterSetId: ID(61),
  ...p,
});

describe('совместимость входов — как backend create_run', () => {
  it('сценарий: опубликован, проверен, его модель опубликована', () => {
    expect(isLaunchableScenario(scenario(1), catalog.models)).toBe(true);
    expect(isLaunchableScenario(scenario(2, { status: 'draft' }), catalog.models)).toBe(false);
    expect(isLaunchableScenario(scenario(3, { validation_status: 'unvalidated' }), catalog.models)).toBe(false);
    expect(isLaunchableScenario(scenario(4, { validation_status: 'rejected' }), catalog.models)).toBe(false);
    expect(isLaunchableScenario(scenario(5, { model_id: M2 }), catalog.models)).toBe(false); // модель не опубликована
    expect(isLaunchableScenario(scenario(6, { model_id: ID(9) }), catalog.models)).toBe(false); // модели нет в списке
    expect(isLaunchableScenario(scenario(6, { model_id: ID(9) }))).toBe(true); // без списка — только сам сценарий
  });

  it('сценарии модели: только запускаемые', () => {
    expect(scenariosFor(M1, catalog.scenarios, catalog.models).map((s) => s.version_id)).toEqual([ID(51)]);
    expect(scenariosFor(M2, catalog.scenarios, catalog.models)).toEqual([]);
    expect(scenariosFor(undefined, catalog.scenarios)).toEqual([]);
  });

  it('модель: неопубликованная и без сценариев недоступны, с понятной причиной', () => {
    expect(modelBlocker(catalog.models[0], catalog.scenarios, catalog.models)).toBeNull();
    expect(modelBlocker(catalog.models[1], catalog.scenarios, catalog.models)).toMatch(/не опубликована/);
    expect(modelBlocker(model(ID(3), 'published'), catalog.scenarios, [...catalog.models, model(ID(3), 'published')])).toMatch(/нет опубликованных/);
  });

  it('parameter set: опубликован, та же модель, исполняемый режим', () => {
    expect(parameterSetsFor(scenario(1), catalog.parameterSets).map((p) => p.id)).toEqual([ID(61), ID(62)]);
    expect(parameterSetsFor(undefined, catalog.parameterSets)).toEqual([]);
  });

  it('control set: опубликован и для модели сценария', () => {
    expect(controlSetsFor(scenario(1), catalog.controlSets).map((c) => c.id)).toEqual([ID(71)]);
    expect(controlSetsFor(scenario(5, { model_id: M2 }), catalog.controlSets).map((c) => c.id)).toEqual([ID(73)]);
    expect(controlSetsFor(undefined, catalog.controlSets)).toEqual([]);
  });
});

describe('seed и итерации', () => {
  it('master seed: целое ≥ 0 без потери точности', () => {
    expect(seedError('0')).toBeNull();
    expect(seedError(DEFAULT_SEED)).toBeNull();
    expect(seedError(String(Number.MAX_SAFE_INTEGER))).toBeNull();
    for (const bad of ['', ' ', '-1', '1.5', '1e3', 'abc', '9007199254740993']) expect(seedError(bad), bad).not.toBeNull();
  });

  it('iterations: только Monte Carlo, 1…лимит набора и ≤ 5000', () => {
    const mc = pset(1);
    expect(iterationLimit(mc)).toBe(200);
    expect(iterationLimit(pset(9, { monte_carlo_iterations: 9000 }))).toBe(5000);
    expect(iterationLimit(pset(9, { monte_carlo_iterations: null }))).toBe(5000);
    expect(iterationLimit(pset(2, { mode: 'deterministic' }))).toBeNull();
    expect(iterationsError('', mc)).toBeNull();
    expect(iterationsError('1', mc)).toBeNull();
    expect(iterationsError('200', mc)).toBeNull();
    expect(iterationsError('201', mc)).toMatch(/1 до 200/);
    expect(iterationsError('0', mc)).not.toBeNull();
    expect(iterationsError('2.5', mc)).not.toBeNull();
    expect(iterationsError('6000', pset(9, { monte_carlo_iterations: 9000 }))).toMatch(/1 до 5000/);
    expect(iterationsError('10', pset(2, { mode: 'deterministic' }))).toMatch(/детерминированного/);
  });
});

describe('проверка черновика', () => {
  it('корректный baseline — без замечаний', () => {
    expect(validateDraft(good(), catalog)).toEqual({});
  });

  it('недоступные и неопубликованные сущности отклоняются', () => {
    expect(validateDraft(good({ modelId: M2 }), catalog).model).toMatch(/не опубликована/);
    expect(validateDraft(good({ scenarioVersionId: ID(52) }), catalog).scenario).toBeDefined(); // черновик сценария
    expect(validateDraft(good({ scenarioVersionId: ID(53) }), catalog).scenario).toBeDefined(); // unvalidated
    expect(validateDraft(good({ scenarioVersionId: ID(55) }), catalog).scenario).toMatch(/другой модели/);
    expect(validateDraft(good({ parameterSetId: ID(63) }), catalog).parameterSet).toBeDefined(); // черновик
    expect(validateDraft(good({ parameterSetId: ID(64) }), catalog).parameterSet).toBeDefined(); // другая модель
    expect(validateDraft(good({ parameterSetId: ID(65) }), catalog).parameterSet).toBeDefined(); // режим не исполняется
    expect(validateDraft(good({ parameterSetId: ID(99) }), catalog).parameterSet).toBeDefined(); // нет в каталоге
    expect(validateDraft(good({ scenarioVersionId: '' }), catalog).scenario).toBeDefined();
  });

  it('treated требует опубликованный набор мер той же модели', () => {
    expect(validateDraft(good({ kind: 'treated' }), catalog).controlSet).toMatch(/Выберите/);
    expect(validateDraft(good({ kind: 'treated', controlSetId: ID(71) }), catalog)).toEqual({});
    expect(validateDraft(good({ kind: 'treated', controlSetId: ID(72) }), catalog).controlSet).toBeDefined(); // черновик
    expect(validateDraft(good({ kind: 'treated', controlSetId: ID(73) }), catalog).controlSet).toBeDefined(); // другая модель
    // для baseline набор мер игнорируется
    expect(validateDraft(good({ kind: 'baseline', controlSetId: ID(72) }), catalog)).toEqual({});
  });
});

describe('тело POST /simulation-runs', () => {
  const doc = spec as unknown as OpenApiDoc;
  const post = (body: RunCreate) =>
    validateRequest(doc, { method: 'POST', url: '/api/v1/simulation-runs', headers: new Headers({ 'Content-Type': 'application/json', 'Idempotency-Key': 'k'.repeat(16) }), body });

  it('baseline: только обязательные поля и trace, без control_set_id и iterations', () => {
    const body = buildRunCreate(good(), catalog)!;
    expect(body).toEqual({ scenario_version_id: ID(51), parameter_set_version_id: ID(61), master_seed: 9090, include_trace: true });
    expect(post(body).errors).toEqual([]);
  });

  it('treated: control_set_id; Monte Carlo: iterations только если задано', () => {
    const body = buildRunCreate(good({ kind: 'treated', controlSetId: ID(71), iterations: '150', seed: ' 42 ' }), catalog)!;
    expect(body).toEqual({ scenario_version_id: ID(51), parameter_set_version_id: ID(61), master_seed: 42, include_trace: true, control_set_id: ID(71), iterations: 150 });
    expect(post(body).errors).toEqual([]);
    const allowed = (spec as unknown as { components: { schemas: { RunCreate: { properties: Record<string, unknown> } } } }).components.schemas.RunCreate.properties;
    expect(Object.keys(body).every((k) => k in allowed)).toBe(true);
  });

  it('both: два тела отличаются только набором мер; оба проходят контракт', () => {
    const pair = buildRunPair(good({ kind: 'both', controlSetId: ID(71), iterations: '150', seed: '42' }), catalog)!;
    expect(pair.baseline).toEqual({ scenario_version_id: ID(51), parameter_set_version_id: ID(61), master_seed: 42, include_trace: true, iterations: 150 });
    expect(pair.treated).toEqual({ ...pair.baseline, control_set_id: ID(71) });
    expect(post(pair.baseline).errors).toEqual([]);
    expect(post(pair.treated).errors).toEqual([]);
    // без набора мер парный запуск невозможен
    expect(validateDraft(good({ kind: 'both' }), catalog).controlSet).toBeTruthy();
    expect(buildRunPair(good({ kind: 'both' }), catalog)).toBeNull();
    // для одиночных режимов пары нет
    expect(buildRunPair(good({ kind: 'treated', controlSetId: ID(71) }), catalog)).toBeNull();
  });

  it('deterministic: iterations не отправляется (backend отвечает 422)', () => {
    expect(buildRunCreate(good({ parameterSetId: ID(62), iterations: '10' }), catalog)).toBeNull();
    const body = buildRunCreate(good({ parameterSetId: ID(62) }), catalog)!;
    expect(body.iterations).toBeUndefined();
  });

  it('некорректный черновик — тела нет', () => {
    expect(buildRunCreate(good({ seed: '-1' }), catalog)).toBeNull();
    expect(buildRunCreate(good({ iterations: '201' }), catalog)).toBeNull();
    expect(buildRunCreate(good({ modelId: M2 }), catalog)).toBeNull();
  });

  it('отпечаток тела не зависит от порядка полей', () => {
    const a = buildRunCreate(good({ kind: 'treated', controlSetId: ID(71) }), catalog)!;
    const b = { control_set_id: a.control_set_id, include_trace: true, master_seed: a.master_seed, parameter_set_version_id: a.parameter_set_version_id, scenario_version_id: a.scenario_version_id } as RunCreate;
    expect(bodyFingerprint(a)).toBe(bodyFingerprint(b));
    expect(bodyFingerprint(a)).not.toBe(bodyFingerprint(buildRunCreate(good(), catalog)!));
  });
});

describe('повтор и сопоставимый запуск', () => {
  const r = (p: Partial<RunRead>): RunRead => ({
    id: ID(100), model_id: M1, scenario_version_id: ID(51), parameter_set_version_id: ID(61), mode: 'monte_carlo', control_set_id: null,
    status: 'completed', phase: 'finished', progress_percent: 100, current_step: 1, iterations_completed: 150, iteration_count: 150,
    simulator_version: '1', impact_method_version: '1', master_seed: 7, validation_status: 'valid', error: null,
    created_at: T0, updated_at: T0, started_at: T0, finished_at: T0, ...p,
  });

  it('baseline → сопоставимый treated: те же модель, сценарий, параметры, seed и итерации', () => {
    const params = draftParamsFromRun(r({}), 'treated');
    expect(hasPrefill(params)).toBe(true);
    const d = draftFromParams(params);
    expect(d).toEqual({ modelId: M1, scenarioVersionId: ID(51), parameterSetId: ID(61), kind: 'treated', controlSetId: '', seed: '7', iterations: '150' });
    // набор мер выбирает пользователь
    expect(validateDraft(d, catalog).controlSet).toBeDefined();
    const body = buildRunCreate({ ...d, controlSetId: ID(71) }, catalog)!;
    expect(body).toMatchObject({ master_seed: 7, iterations: 150, control_set_id: ID(71) });
  });

  it('treated → повтор с тем же набором мер; treated → baseline без набора', () => {
    expect(draftParamsFromRun(r({ control_set_id: ID(71) }), 'treated').get('controls')).toBe(ID(71));
    expect(draftParamsFromRun(r({ control_set_id: ID(71) }), 'baseline').has('controls')).toBe(false);
  });

  it('deterministic: итерации не переносятся', () => {
    expect(draftParamsFromRun(r({ mode: 'deterministic', iteration_count: null, parameter_set_version_id: ID(62) }), 'baseline').has('iterations')).toBe(false);
  });

  it('без предзаполнения — пустой черновик с seed по умолчанию', () => {
    expect(hasPrefill(new URLSearchParams('kind=treated'))).toBe(false);
    expect(draftFromParams(new URLSearchParams()).seed).toBe(DEFAULT_SEED);
    expect(draftFromParams(new URLSearchParams('kind=evil')).kind).toBe('baseline');
  });

  it('переход с карты инфраструктуры: выбрана только модель, остальное по умолчанию', () => {
    const d = initialDraft(new URLSearchParams('model=m-1'));
    expect(d).toMatchObject({ modelId: 'm-1', scenarioVersionId: '', parameterSetId: '', kind: 'baseline', seed: DEFAULT_SEED });
    expect(initialDraft(new URLSearchParams()).modelId).toBe('');
    expect(initialDraft(new URLSearchParams('model=m&scenario=s&parameters=p&seed=7'))).toMatchObject({ modelId: 'm', scenarioVersionId: 's', parameterSetId: 'p', seed: '7' });
  });
});

describe('ошибки создания запуска', () => {
  it('каждый класс ошибок — понятное сообщение', () => {
    expect(launchErrorInfo(401).title).toMatch(/Сессия/);
    expect(launchErrorInfo(403).advice).toMatch(/Администратор и Аналитик/);
    expect(launchErrorInfo(404, 'simulation.input_not_found').advice).toMatch(/не найден/);
    expect(launchErrorInfo(409, 'simulation.input_not_published').advice).toMatch(/опубликованы/);
    expect(launchErrorInfo(409, 'idempotency.conflict').advice).toMatch(/ещё раз/);
    expect(launchErrorInfo(422, 'simulation.workload_limit_exceeded').advice).toMatch(/уменьшите/);
    expect(launchErrorInfo(422, 'simulation.iteration_limit_exceeded').advice).toMatch(/лимит/);
    expect(launchErrorInfo(500)).toMatchObject({ title: 'Ошибка сервера', retryable: true });
    expect(launchErrorInfo(503).retryable).toBe(true);
    expect(launchErrorInfo(0)).toMatchObject({ title: 'Нет связи с сервером', retryable: true });
    expect(launchErrorInfo(409).retryable).toBe(false);
  });
});

describe('RBAC запуска (матрица backend через can)', () => {
  const user = (role: 'Admin' | 'Analyst' | 'Modeler' | 'Viewer') => ({ id: ID(0), username: role, roles: [role] });
  it('запуск — Администратор и Аналитик; просмотр — также Наблюдатель; роль моделирования — без доступа', () => {
    for (const role of ['Admin', 'Analyst'] as const) {
      expect(can(user(role), 'POST /api/v1/simulation-runs'), role).toBe(true);
      expect(can(user(role), 'GET /api/v1/scenarios'), role).toBe(true);
      expect(can(user(role), 'GET /api/v1/parameter-sets'), role).toBe(true);
      expect(can(user(role), 'GET /api/v1/control-sets'), role).toBe(true);
      expect(can(user(role), 'POST /api/v1/simulation-comparisons'), role).toBe(true);
    }
    expect(can(user('Viewer'), 'POST /api/v1/simulation-runs')).toBe(false);
    expect(can(user('Viewer'), 'GET /api/v1/simulation-runs/{run_id}')).toBe(true);
    expect(can(user('Viewer'), 'GET /api/v1/simulation-runs/{run_id}/result')).toBe(true);
    expect(can(user('Viewer'), 'POST /api/v1/simulation-comparisons')).toBe(false);
    expect(can(user('Modeler'), 'POST /api/v1/simulation-runs')).toBe(false);
    expect(can(user('Modeler'), 'GET /api/v1/simulation-runs/{run_id}')).toBe(false);
  });
});
