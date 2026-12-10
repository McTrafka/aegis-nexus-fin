// Contract-тесты: каждый запрос клиента проверяется на точный метод, URL, payload и
// заголовки, а также автоматически валидируется против contract/openapi-0.23.0-working.json.

import { beforeEach, describe, expect, it, vi } from 'vitest';
import specJson from '../../contract/openapi-0.23.0-working.json';
import generatedTypes from './schema.d.ts?raw';
import { contractVersionModule, openapiToTs } from '../../scripts/openapi-to-ts.mjs';
import versionModule from './contractVersion.ts?raw';
import { api, pickFields, USED_OPERATIONS } from './client';
import { findOperation, formFields, validateRequest, type OpenApiDoc, type RecordedRequest } from './openapiValidator';
import type { RunCreate } from './types';

const spec = specJson as unknown as OpenApiDoc;

const M = '11111111-1111-4111-8111-111111111111'; // model
const C = '22222222-2222-4222-8222-222222222222'; // component
const C2 = '22222222-2222-4222-8222-222222222223';
const D = '33333333-3333-4333-8333-333333333333'; // dependency
const R = '44444444-4444-4444-8444-444444444444'; // run
const R2 = '44444444-4444-4444-8444-444444444445';
const SV = '55555555-5555-4555-8555-555555555555'; // scenario version
const PV = '66666666-6666-4666-8666-666666666666'; // parameter set version
const CS = '77777777-7777-4777-8777-777777777777'; // control set
const DS = '88888888-8888-4888-8888-888888888888'; // dataset
const ML = '99999999-9999-4999-8999-999999999999'; // ml model
const RK = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'; // risk
const RA = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'; // response action
const XA = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc'; // external dataset asset
const XJ = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd'; // validation job
const XV = 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee'; // external dataset version
const XF = 'ffffffff-ffff-4fff-8fff-ffffffffffff'; // finding

let recorded: RecordedRequest[] = [];
const exercised = new Set<string>();

beforeEach(() => {
  recorded = [];
  (globalThis as { document?: unknown }).document = { cookie: 'aegis_csrf=csrf-1' };
  (globalThis as { fetch: unknown }).fetch = vi.fn(async (url: string, init: RequestInit) => {
    const headers = new Headers(init.headers);
    const body = typeof init.body === 'string' ? JSON.parse(init.body) : undefined;
    const form = init.body instanceof FormData ? formFields(init.body) : undefined;
    recorded.push({ method: init.method ?? 'GET', url, headers, body, form });
    if (init.method === 'DELETE' || url.endsWith('/auth/login') || url.endsWith('/auth/logout')) return new Response(null, { status: 204 });
    if (url.includes('/export')) return new Response('a,b\r\n', { status: 200, headers: { 'Content-Type': 'text/csv', 'Content-Disposition': 'attachment; filename="x.csv"' } });
    return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json', ETag: '"e2"' } });
  });
});

/** Выполнить вызов и вернуть единственный записанный запрос, проверенный по OpenAPI. */
async function call(fn: () => Promise<unknown>): Promise<RecordedRequest & { template: string }> {
  await fn();
  expect(recorded.length).toBe(1);
  const req = recorded[0];
  const { match, errors } = validateRequest(spec, req);
  expect(errors).toEqual([]);
  exercised.add(`${match!.method} ${match!.template}`);
  if (req.method !== 'GET') expect(req.headers.get('X-CSRF-Token')).toBe('csrf-1');
  return { ...req, template: match!.template };
}

describe('сгенерированные типы актуальны', () => {
  it('src/api/schema.d.ts совпадает с выводом генератора', () => {
    expect(generatedTypes).toBe(openapiToTs(spec));
    expect(versionModule).toBe(contractVersionModule(spec));
  });
  it('версия контракта', () => {
    expect(spec.info.version).toBe('0.23.0-working');
  });
});

describe('auth / system', () => {
  it('login: только username и password', async () => {
    const r = await call(() => api.auth.login({ username: 'u', password: 'p' }));
    expect([r.method, r.url]).toEqual(['POST', '/api/v1/auth/login']);
    expect(r.body).toEqual({ username: 'u', password: 'p' });
  });
  it('me / logout', async () => {
    expect((await call(() => api.auth.me())).url).toBe('/api/v1/auth/me');
    recorded = [];
    const r = await call(() => api.auth.logout());
    expect([r.method, r.url, r.body]).toEqual(['POST', '/api/v1/auth/logout', undefined]);
  });
  it('health: только /api/v1/health/ready', async () => {
    const r = await call(() => api.system.ready());
    expect([r.method, r.url]).toEqual(['GET', '/api/v1/health/ready']);
  });
  it('live / api-contract / simulation-capabilities', async () => {
    expect((await call(() => api.system.live())).url).toBe('/api/v1/health/live');
    recorded = [];
    expect((await call(() => api.system.apiContract())).url).toBe('/api/v1/api-contract');
    recorded = [];
    expect((await call(() => api.system.simulationCapabilities())).url).toBe('/api/v1/simulation-capabilities');
  });
  it('version', async () => {
    expect((await call(() => api.system.version())).url).toBe('/api/v1/version');
  });
});

describe('infrastructure models', () => {
  it('list: /api/v1/models с limit/offset', async () => {
    const r = await call(() => api.models.list({ limit: 200, offset: 0 }));
    expect(r.url).toBe('/api/v1/models?limit=200&offset=0');
  });
  it('get', async () => {
    expect((await call(() => api.models.get(M))).url).toBe(`/api/v1/models/${M}`);
  });
  it('create: только метаданные, без components/dependencies', async () => {
    const extra = { name: 'Core', description: 'd', components: [], dependencies: [] } as unknown as { name: string; description: string };
    const r = await call(() => api.models.create(extra));
    expect([r.method, r.url]).toEqual(['POST', '/api/v1/models']);
    expect(r.body).toEqual({ name: 'Core', description: 'd' });
  });
  it('update: PATCH + If-Match', async () => {
    const r = await call(() => api.models.update(M, { name: 'N' }, '"e1"'));
    expect([r.method, r.url, r.body]).toEqual(['PATCH', `/api/v1/models/${M}`, { name: 'N' }]);
    expect(r.headers.get('If-Match')).toBe('"e1"');
  });
  it('validate без If-Match и без тела', async () => {
    const r = await call(() => api.models.validate(M));
    expect([r.method, r.url, r.body]).toEqual(['POST', `/api/v1/models/${M}/validate`, undefined]);
  });
  it.each([
    ['submit', (id: string, e: string) => api.models.submit(id, e)],
    ['publish', (id: string, e: string) => api.models.publish(id, e)],
    ['archive', (id: string, e: string) => api.models.archive(id, e)],
  ] as const)('%s: POST + If-Match без тела', async (name, fn) => {
    const r = await call(() => fn(M, 'e1'));
    expect([r.method, r.url, r.body]).toEqual(['POST', `/api/v1/models/${M}/${name}`, undefined]);
    expect(r.headers.get('If-Match')).toBe('"e1"');
  });
  it('versions: тело ModelVersionCreate (обязательно, может быть пустым)', async () => {
    const r = await call(() => api.models.createVersion(M, {}, 'e1'));
    expect([r.method, r.url, r.body]).toEqual(['POST', `/api/v1/models/${M}/versions`, {}]);
    expect(r.headers.get('If-Match')).toBe('"e1"');
  });
});

describe('components / dependencies', () => {
  it('list components / dependencies', async () => {
    expect((await call(() => api.components.list(M, { limit: 200 }))).url).toBe(`/api/v1/models/${M}/components?limit=200`);
    recorded = [];
    expect((await call(() => api.dependencies.list(M, { limit: 200 }))).url).toBe(`/api/v1/models/${M}/dependencies?limit=200`);
  });
  it('create component', async () => {
    const r = await call(() =>
      api.components.create(M, { external_key: 'core-db', name: 'Core DB', component_type: 'database', criticality: 'critical', capacity: 100 }, 'e1'),
    );
    expect([r.method, r.url]).toEqual(['POST', `/api/v1/models/${M}/components`]);
    expect(r.body).toEqual({ external_key: 'core-db', name: 'Core DB', component_type: 'database', criticality: 'critical', capacity: 100 });
    expect(r.headers.get('If-Match')).toBe('"e1"');
  });
  it('update / delete component', async () => {
    const r = await call(() => api.components.update(M, C, { criticality: 'high' }, 'e1'));
    expect([r.method, r.url, r.body]).toEqual(['PATCH', `/api/v1/models/${M}/components/${C}`, { criticality: 'high' }]);
    recorded = [];
    const d = await call(() => api.components.remove(M, C, 'e1'));
    expect([d.method, d.url, d.headers.get('If-Match')]).toEqual(['DELETE', `/api/v1/models/${M}/components/${C}`, '"e1"']);
  });
  it('create dependency', async () => {
    const r = await call(() =>
      api.dependencies.create(M, { provider_id: C, dependent_id: C2, dependency_type: 'hard', weight: 0.8, propagation_probability: 0.5, delay_steps: 1 }, 'e1'),
    );
    expect(r.body).toEqual({ provider_id: C, dependent_id: C2, dependency_type: 'hard', weight: 0.8, propagation_probability: 0.5, delay_steps: 1 });
  });
  it('update / delete dependency', async () => {
    const r = await call(() => api.dependencies.update(M, D, { weight: 0.3 }, 'e1'));
    expect([r.method, r.url, r.body]).toEqual(['PATCH', `/api/v1/models/${M}/dependencies/${D}`, { weight: 0.3 }]);
    recorded = [];
    const d = await call(() => api.dependencies.remove(M, D, 'e1'));
    expect([d.method, d.url]).toEqual(['DELETE', `/api/v1/models/${M}/dependencies/${D}`]);
  });
});

describe('scenarios / parameter sets / control sets', () => {
  it('GET-коллекции', async () => {
    expect((await call(() => api.scenarios.list({ limit: 200 }))).url).toBe('/api/v1/scenarios?limit=200');
    recorded = [];
    expect((await call(() => api.parameterSets.list({ limit: 200 }))).url).toBe('/api/v1/parameter-sets?limit=200');
    recorded = [];
    expect((await call(() => api.controlSets.list({ limit: 200 }))).url).toBe('/api/v1/control-sets?limit=200');
  });
});

describe('simulation runs', () => {
  it('create treated: точный payload + Idempotency-Key', async () => {
    const r = await call(() =>
      api.runs.create({ scenario_version_id: SV, parameter_set_version_id: PV, control_set_id: CS, master_seed: 9090, iterations: 200, include_trace: true }, 'idem-1'),
    );
    expect([r.method, r.url]).toEqual(['POST', '/api/v1/simulation-runs']);
    expect(r.body).toEqual({ scenario_version_id: SV, parameter_set_version_id: PV, control_set_id: CS, master_seed: 9090, iterations: 200, include_trace: true });
    expect(r.headers.get('Idempotency-Key')).toBe('idem-1');
  });
  it('create baseline: без control_set_id и без лишних полей', async () => {
    const input = { scenario_version_id: SV, parameter_set_version_id: PV, master_seed: 1, mode: 'monte_carlo', model_id: M } as unknown as RunCreate;
    const r = await call(() => api.runs.create(input, 'idem-2'));
    expect(r.body).toEqual({ scenario_version_id: SV, parameter_set_version_id: PV, master_seed: 1 });
  });
  it('iterations > 5000 отклоняется контрактом', () => {
    const { errors } = validateRequest(spec, {
      method: 'POST',
      url: '/api/v1/simulation-runs',
      headers: new Headers({ 'Idempotency-Key': 'k' }),
      body: { scenario_version_id: SV, parameter_set_version_id: PV, master_seed: 1, iterations: 5001 },
    });
    expect(errors.some((e) => e.includes('maximum 5000'))).toBe(true);
  });
  it('list / get / cancel / result / cascade-trace', async () => {
    expect((await call(() => api.runs.list({ limit: 200, offset: 0 }))).url).toBe('/api/v1/simulation-runs?limit=200&offset=0');
    recorded = [];
    expect((await call(() => api.runs.get(R))).url).toBe(`/api/v1/simulation-runs/${R}`);
    recorded = [];
    const c = await call(() => api.runs.cancel(R));
    expect([c.method, c.url, c.body]).toEqual(['POST', `/api/v1/simulation-runs/${R}/cancel`, undefined]);
    recorded = [];
    expect((await call(() => api.runs.result(R))).url).toBe(`/api/v1/simulation-runs/${R}/result`);
    recorded = [];
    expect((await call(() => api.runs.cascadeTrace(R))).url).toBe(`/api/v1/simulation-runs/${R}/cascade-trace`);
  });
  it('export json/csv через backend', async () => {
    const f = await (async () => {
      const res = await api.runs.export(R, 'csv');
      return res;
    })();
    expect(f.filename).toBe('x.csv');
    const { errors, match } = validateRequest(spec, recorded[0]);
    expect(errors).toEqual([]);
    exercised.add(`${match!.method} ${match!.template}`);
    expect(recorded[0].url).toBe(`/api/v1/simulation-runs/${R}/export?format=csv`);
  });
  it('publication approve', async () => {
    const r = await call(() => api.runs.approve(R, { decision_note: 'ok' }));
    expect([r.method, r.url, r.body]).toEqual(['POST', `/api/v1/simulation-runs/${R}/publication/approve`, { decision_note: 'ok' }]);
  });
});

describe('comparisons', () => {
  it('create', async () => {
    const r = await call(() => api.comparisons.create({ baseline_run_id: R, treated_run_id: R2 }));
    expect([r.method, r.url, r.body]).toEqual(['POST', '/api/v1/simulation-comparisons', { baseline_run_id: R, treated_run_id: R2 }]);
  });
  it('export', async () => {
    await api.comparisons.export({ baseline_run_id: R, treated_run_id: R2 }, 'json');
    const { errors, match } = validateRequest(spec, recorded[0]);
    expect(errors).toEqual([]);
    exercised.add(`${match!.method} ${match!.template}`);
    expect(recorded[0].url).toBe('/api/v1/simulation-comparisons/export?format=json');
  });
});

describe('synthetic ML', () => {
  it('capabilities / datasets / models', async () => {
    expect((await call(() => api.ml.capabilities())).url).toBe('/api/v1/ml-capabilities');
    recorded = [];
    expect((await call(() => api.ml.datasets(200))).url).toBe('/api/v1/ml/datasets?limit=200');
    recorded = [];
    expect((await call(() => api.ml.models(200))).url).toBe('/api/v1/ml/models?limit=200');
  });
  it('dataset: только name и max_runs', async () => {
    const extra = { name: 'Synthetic Dataset', max_runs: 100, simulation_run_ids: [R], feature_schema_version: 'x' } as unknown as { name: string; max_runs: number };
    const r = await call(() => api.ml.createDataset(extra));
    expect([r.method, r.url, r.body]).toEqual(['POST', '/api/v1/ml/datasets', { name: 'Synthetic Dataset', max_runs: 100 }]);
  });
  it('train: dataset_id, name, alpha', async () => {
    const extra = { dataset_id: DS, name: 'Local Risk Model', alpha: 1.0, algorithm: 'ridge' } as unknown as { dataset_id: string; name: string; alpha: number };
    const r = await call(() => api.ml.train(extra));
    expect([r.method, r.url, r.body]).toEqual(['POST', '/api/v1/ml/models/train', { dataset_id: DS, name: 'Local Risk Model', alpha: 1 }]);
  });
  it('publish', async () => {
    const r = await call(() => api.ml.publish(ML));
    expect([r.method, r.url, r.body]).toEqual(['POST', `/api/v1/ml/models/${ML}/publish`, undefined]);
  });
  it('predict: run_id', async () => {
    const r = await call(() => api.ml.predict(ML, { run_id: R }));
    expect([r.method, r.url, r.body]).toEqual(['POST', `/api/v1/ml/models/${ML}/predictions`, { run_id: R }]);
  });
});

describe('external datasets V14.5: реестр и рассмотрение', () => {
  it('list: без параметров — только путь; с фильтрами — ровно status/sort/limit/offset', async () => {
    const r0 = await call(() => api.externalDatasets.list());
    expect([r0.method, r0.url, r0.body]).toEqual(['GET', '/api/v1/ml/external-datasets/uploads', undefined]);
    recorded = [];
    const r = await call(() => api.externalDatasets.list({ status: 'review_required', sort: 'oldest', limit: 50, offset: 100 }));
    expect([r.method, r.url]).toEqual(['GET', '/api/v1/ml/external-datasets/uploads?status=review_required&sort=oldest&limit=50&offset=100']);
    recorded = [];
    const n = await call(() => api.externalDatasets.list({ status: null, limit: 20 }));
    expect(n.url).toBe('/api/v1/ml/external-datasets/uploads?limit=20');
  });
  it('submitReview: POST без тела', async () => {
    const r = await call(() => api.externalDatasets.submitReview(XV));
    expect([r.method, r.url, r.body]).toEqual(['POST', `/api/v1/ml/external-datasets/versions/${XV}/review-submission`, undefined]);
  });
  it('reviewHistory: GET', async () => {
    const r = await call(() => api.externalDatasets.reviewHistory(XV));
    expect([r.method, r.url, r.body]).toEqual(['GET', `/api/v1/ml/external-datasets/versions/${XV}/review-history`, undefined]);
  });
  it('decideReview: только decision и rationale', async () => {
    const extra = { decision: 'approved', rationale: 'Проверено двумя людьми', profile_checksum: 'x', decided_by: XF } as unknown as { decision: 'approved'; rationale: string };
    const r = await call(() => api.externalDatasets.decideReview(XV, extra));
    expect([r.method, r.url, r.body]).toEqual(['POST', `/api/v1/ml/external-datasets/versions/${XV}/review-decisions`, { decision: 'approved', rationale: 'Проверено двумя людьми' }]);
    recorded = [];
    const j = await call(() => api.externalDatasets.decideReview(XV, { decision: 'rejected', rationale: 'Нет согласия владельца' }));
    expect(j.body).toEqual({ decision: 'rejected', rationale: 'Нет согласия владельца' });
  });
});

describe('external datasets (V14.3.2)', () => {
  it('upload: multipart, единственное поле file', async () => {
    const f = new File(['a,b\n1,2\n'], 'customers.csv', { type: 'text/csv' });
    const r = await call(() => api.externalDatasets.upload(f));
    expect([r.method, r.url]).toEqual(['POST', '/api/v1/ml/external-datasets/uploads']);
    expect(r.form).toEqual({ file: 1 });
  });
  it('startValidation: только dataset_name и target_column', async () => {
    const extra = { dataset_name: 'customers', training: true, status: 'approved' } as unknown as { dataset_name: string };
    const r = await call(() => api.externalDatasets.startValidation(XA, extra));
    expect([r.method, r.url, r.body]).toEqual(['POST', `/api/v1/ml/external-datasets/uploads/${XA}/validation-jobs`, { dataset_name: 'customers' }]);
    recorded = [];
    const t = await call(() => api.externalDatasets.startValidation(XA, { dataset_name: 'customers', target_column: 'churn' }));
    expect(t.body).toEqual({ dataset_name: 'customers', target_column: 'churn' });
  });
  it('reprofile (V14.6a.1): POST на версию, только dataset_name и target_column', async () => {
    const extra = { dataset_name: 'scenario', target_column: 'impact_score', based_on_version_id: XA, copy_approvals: true } as unknown as { dataset_name: string; target_column: string };
    const r = await call(() => api.externalDatasets.reprofile(XA, extra));
    expect([r.method, r.url, r.body]).toEqual(['POST', `/api/v1/ml/external-datasets/versions/${XA}/reprofiling-jobs`, { dataset_name: 'scenario', target_column: 'impact_score' }]);
  });
  it('чтение актива, заданий, отчёта и версий', async () => {
    const cases: Array<[() => Promise<unknown>, string]> = [
      [() => api.externalDatasets.asset(XA), `/api/v1/ml/external-datasets/uploads/${XA}`],
      [() => api.externalDatasets.validationJobs(XA), `/api/v1/ml/external-datasets/uploads/${XA}/validation-jobs`],
      [() => api.externalDatasets.validationJob(XJ), `/api/v1/ml/external-datasets/validation-jobs/${XJ}`],
      [() => api.externalDatasets.profiles(XA), `/api/v1/ml/external-datasets/uploads/${XA}/profiles`],
      [() => api.externalDatasets.version(XV), `/api/v1/ml/external-datasets/versions/${XV}`],
    ];
    for (const [fn, url] of cases) {
      recorded = [];
      const r = await call(fn);
      expect([r.method, r.url, r.body]).toEqual(['GET', url, undefined]);
    }
  });
});

describe('external datasets governance (V14.4)', () => {
  it('resolveFinding: только decision и rationale', async () => {
    const extra = { decision: 'false_positive', rationale: 'Synthetic fixture token', status: 'resolved' } as unknown as { decision: 'false_positive'; rationale: string };
    const r = await call(() => api.externalDatasets.resolveFinding(XV, XF, extra));
    expect([r.method, r.url, r.body]).toEqual([
      'POST', `/api/v1/ml/external-datasets/versions/${XV}/findings/${XF}/resolution`, { decision: 'false_positive', rationale: 'Synthetic fixture token' },
    ]);
  });
  it('recordProvenance: только поля схемы', async () => {
    const body = {
      source_owner: 'Risk Office', source_uri: 'https://data.example/x', lawful_basis: 'consent',
      permitted_purposes: ['cyber_risk_modelling'], license_or_terms: 'internal', contains_personal_data: true,
      retention_until: '2030-12-31', recorded_by: XF,
    } as unknown as Parameters<typeof api.externalDatasets.recordProvenance>[1];
    const r = await call(() => api.externalDatasets.recordProvenance(XV, body));
    expect(r.method).toBe('POST');
    expect(r.url).toBe(`/api/v1/ml/external-datasets/versions/${XV}/provenance`);
    expect(r.body).not.toHaveProperty('recorded_by');
    expect(r.body).toHaveProperty('lawful_basis', 'consent');
  });
  it('чтение provenance и каталога правил', async () => {
    expect((await call(() => api.externalDatasets.provenance(XV))).url).toBe(`/api/v1/ml/external-datasets/versions/${XV}/provenance`);
    recorded = [];
    expect((await call(() => api.externalDatasets.detectorRules())).url).toBe('/api/v1/ml/external-datasets/detector-rules');
  });
});

describe('external training eligibility and feature mapping (V14.6a)', () => {
  const FM = '12121212-1212-4212-8212-121212121212';
  const CK = 'a'.repeat(64);
  const draft = {
    feature_schema_version: 'ext-fs-1',
    target: { column: 'impact_score', kind: 'continuous' as const, positive_label: null, note: 'x' },
    split: {
      strategy: 'group' as const, fractions_percent: { train: 70, validation: 15, test: 15, extra: 1 }, embargo_seconds: 0,
      min_rows: { train: 30, validation: 10, test: 10 }, min_positive: null, dedup: 'none' as const, justification: null,
    },
    columns: [
      { column: 'run_id', role: 'identifier' as const, feature_type: null, transform: null, reason: 'ui only' },
      { column: 'split_group_id', role: 'group' as const, feature_type: null, transform: null },
      { column: 'likelihood', role: 'feature' as const, feature_type: 'numeric' as const, transform: { kind: 'numeric' as const, missing: 'median' as const, scale: 'zscore' as const, outliers: 'clip' as const, label: 'x' } },
      { column: 'scenario_type', role: 'feature' as const, feature_type: 'categorical' as const, transform: { kind: 'categorical' as const, missing: 'category' as const, max_categories: 20, min_frequency: 5 } },
      { column: 'impact_score', role: 'target' as const, feature_type: null, transform: null },
      { column: 'scenario_type_ru', role: 'ignore' as const, feature_type: null, transform: null },
    ],
  } as unknown as Parameters<typeof api.externalTraining.create>[1];
  const clean = {
    feature_schema_version: 'ext-fs-1',
    target: { column: 'impact_score', kind: 'continuous', positive_label: null },
    split: {
      strategy: 'group', fractions_percent: { train: 70, validation: 15, test: 15 }, embargo_seconds: 0,
      min_rows: { train: 30, validation: 10, test: 10 }, min_positive: null, dedup: 'none', justification: null,
    },
    columns: [
      { column: 'run_id', role: 'identifier', feature_type: null, transform: null },
      { column: 'split_group_id', role: 'group', feature_type: null, transform: null },
      { column: 'likelihood', role: 'feature', feature_type: 'numeric', transform: { kind: 'numeric', missing: 'median', scale: 'zscore', outliers: 'clip' } },
      { column: 'scenario_type', role: 'feature', feature_type: 'categorical', transform: { kind: 'categorical', missing: 'category', max_categories: 20, min_frequency: 5 } },
      { column: 'impact_score', role: 'target', feature_type: null, transform: null },
      { column: 'scenario_type_ru', role: 'ignore', feature_type: null, transform: null },
    ],
  };
  it('eligibility и список mapping (только GET, без тела)', async () => {
    const e = await call(() => api.externalTraining.eligibility(XV));
    expect([e.method, e.url]).toEqual(['GET', `/api/v1/ml/external-training/dataset-versions/${XV}/training-eligibility`]);
    recorded = [];
    const l = await call(() => api.externalTraining.mappings(XV, { status: 'submitted', limit: 20, offset: 0 }));
    expect([l.method, l.url]).toEqual(['GET', `/api/v1/ml/external-training/dataset-versions/${XV}/mappings?status=submitted&limit=20&offset=0`]);
  });
  it('create: только поля схемы на каждом уровне, based_on_mapping_id только при создании', async () => {
    const r = await call(() => api.externalTraining.create(XV, { ...draft, based_on_mapping_id: FM }));
    expect([r.method, r.url]).toEqual(['POST', `/api/v1/ml/external-training/dataset-versions/${XV}/mappings`]);
    expect(r.body).toEqual({ ...clean, based_on_mapping_id: FM });
  });
  it('get mapping возвращает ETag', async () => {
    const res = await api.externalTraining.mapping(FM);
    expect(res.etag).toBe('"e2"');
    recorded = [];
    expect((await call(() => api.externalTraining.mapping(FM))).url).toBe(`/api/v1/ml/external-training/mappings/${FM}`);
  });
  it('update: PUT с If-Match, без based_on_mapping_id', async () => {
    const r = await call(() => api.externalTraining.update(FM, { ...draft, based_on_mapping_id: FM } as never, '"m1"'));
    expect([r.method, r.url, r.headers.get('If-Match')]).toEqual(['PUT', `/api/v1/ml/external-training/mappings/${FM}`, '"m1"']);
    expect(r.body).toEqual(clean);
  });
  it('submission: POST без тела с If-Match', async () => {
    const r = await call(() => api.externalTraining.submit(FM, 'm2'));
    expect([r.method, r.url, r.body, r.headers.get('If-Match')]).toEqual(['POST', `/api/v1/ml/external-training/mappings/${FM}/submission`, undefined, '"m2"']);
  });
  it('decision: decision, rationale и оба checksum', async () => {
    const body = { decision: 'approve', rationale: 'Проверено двумя рецензентами', mapping_checksum: CK, policy_snapshot_checksum: CK, voter_id: 'x' } as never;
    const r = await call(() => api.externalTraining.decide(FM, body));
    expect([r.method, r.url]).toEqual(['POST', `/api/v1/ml/external-training/mappings/${FM}/decisions`]);
    expect(r.body).toEqual({ decision: 'approve', rationale: 'Проверено двумя рецензентами', mapping_checksum: CK, policy_snapshot_checksum: CK });
  });
  it('preparations: список, статус, постановка только с mapping_id, отмена без тела', async () => {
    const l = await call(() => api.externalTraining.preparations(XV, { limit: 20, offset: 0 }));
    expect([l.method, l.url]).toEqual(['GET', `/api/v1/ml/external-training/dataset-versions/${XV}/preparations?limit=20&offset=0`]);
    recorded = [];
    const g = await call(() => api.externalTraining.preparation(FM));
    expect([g.method, g.url]).toEqual(['GET', `/api/v1/ml/external-training/preparations/${FM}`]);
    recorded = [];
    const p = await call(() => api.externalTraining.prepare(XV, { mapping_id: FM, train: true } as never));
    expect([p.method, p.url, p.body]).toEqual(['POST', `/api/v1/ml/external-training/dataset-versions/${XV}/preparations`, { mapping_id: FM }]);
    recorded = [];
    const c = await call(() => api.externalTraining.cancelPreparation(FM));
    expect([c.method, c.url, c.body]).toEqual(['POST', `/api/v1/ml/external-training/preparations/${FM}/cancel`, undefined]);
  });
  it('preparation: лишние поля отклоняются, kind только prepare, overlap только 0', () => {
    const url = `/api/v1/ml/external-training/dataset-versions/${XV}/preparations`;
    expect(validateRequest(spec, { method: 'POST', url, headers: new Headers(), body: { mapping_id: FM } }).errors).toEqual([]);
    expect(validateRequest(spec, { method: 'POST', url, headers: new Headers(), body: { mapping_id: FM, epochs: 3 } }).errors.length > 0).toBe(true);
    const schemas = (spec as unknown as { components: { schemas: Record<string, { properties: Record<string, { const?: unknown }> }> } }).components.schemas;
    expect(schemas.PrepJobRead.properties.kind.const).toBe('prepare');
    expect(schemas.PrepResult.properties.group_overlap.const).toBe(0);
  });
  it('binary target с меткой и неизвестная роль отклоняются контрактом', () => {
    const url = `/api/v1/ml/external-training/dataset-versions/${XV}/mappings`;
    const ok = validateRequest(spec, { method: 'POST', url, headers: new Headers(), body: { ...clean, target: { column: 'incident', kind: 'binary', positive_label: '1' } } });
    expect(ok.errors).toEqual([]);
    const bad = validateRequest(spec, { method: 'POST', url, headers: new Headers(), body: { ...clean, columns: [{ column: 'a', role: 'ignored' }] } });
    expect(bad.errors.length > 0).toBe(true);
  });
});

describe('risks and response', () => {
  it('list / dashboard / get', async () => {
    expect((await call(() => api.risks.list({ limit: 200, offset: 0 }))).url).toBe('/api/v1/risks?limit=200&offset=0');
    recorded = [];
    expect((await call(() => api.risks.dashboard())).url).toBe('/api/v1/risk-dashboard');
    recorded = [];
    expect((await call(() => api.risks.get(RK))).url).toBe(`/api/v1/risks/${RK}`);
  });
  it('create / update risk', async () => {
    const r = await call(() => api.risks.create({ code: 'RISK-001', title: 'Core outage', category: 'availability', asset_ids: [C] }));
    expect([r.method, r.url, r.body]).toEqual(['POST', '/api/v1/risks', { code: 'RISK-001', title: 'Core outage', category: 'availability', asset_ids: [C] }]);
    recorded = [];
    const u = await call(() => api.risks.update(RK, { status: 'assessed' }, 'e1'));
    expect([u.method, u.url, u.body, u.headers.get('If-Match')]).toEqual(['PATCH', `/api/v1/risks/${RK}`, { status: 'assessed' }, '"e1"']);
  });
  it('update risk: source_run_id передаётся (UUID и null), лишние поля отбрасываются', async () => {
    const RUN = '9d4c1b52-0000-4000-8000-000000000001';
    const u = await call(() => api.risks.update(RK, { source_run_id: RUN, junk: 1 } as never, 'e1'));
    expect([u.method, u.url, u.body, u.headers.get('If-Match')]).toEqual(['PATCH', `/api/v1/risks/${RK}`, { source_run_id: RUN }, '"e1"']);
    recorded = [];
    const d = await call(() => api.risks.update(RK, { source_run_id: null }, 'e2'));
    expect(d.body).toEqual({ source_run_id: null });
  });
  it('assessments list / create', async () => {
    expect((await call(() => api.risks.assessments(RK))).url).toBe(`/api/v1/risks/${RK}/assessments`);
    recorded = [];
    const r = await call(() => api.risks.assess(RK, { likelihood: 5, impact: 4, residual_likelihood: 2, residual_impact: 3 }));
    expect([r.method, r.body]).toEqual(['POST', { likelihood: 5, impact: 4, residual_likelihood: 2, residual_impact: 3 }]);
  });
  it('actions list / create / update', async () => {
    expect((await call(() => api.risks.actions(RK))).url).toBe(`/api/v1/risks/${RK}/actions`);
    recorded = [];
    const c = await call(() => api.risks.createAction(RK, { action_type: 'mitigate', title: 'Enable failover', due_date: '2026-12-01' }));
    expect([c.method, c.body]).toEqual(['POST', { action_type: 'mitigate', title: 'Enable failover', due_date: '2026-12-01' }]);
    recorded = [];
    const u = await call(() => api.risks.updateAction(RA, { status: 'completed', evidence: 'change-42' }, 'e1'));
    expect([u.method, u.url, u.body, u.headers.get('If-Match')]).toEqual(['PATCH', `/api/v1/risk-actions/${RA}`, { status: 'completed', evidence: 'change-42' }, '"e1"']);
  });
});

describe('pickFields', () => {
  it('отбрасывает неизвестные поля и undefined', () => {
    const src = { a: 1, b: undefined, c: 3 } as { a: number; b?: number; c: number };
    expect(pickFields(src, ['a', 'b'])).toEqual({ a: 1 });
  });
});

describe('валидатор контракта', () => {
  it('ловит лишние поля, отсутствующие обязательные и неверные маршруты', () => {
    const bad = validateRequest(spec, { method: 'POST', url: '/api/v1/ml/models/x/predictions', headers: new Headers(), body: { simulation_run_id: R } });
    expect(bad.errors.some((e) => e.includes('run_id: обязательное'))).toBe(true);
    expect(bad.errors.some((e) => e.includes('simulation_run_id: лишнее'))).toBe(true);
    expect(validateRequest(spec, { method: 'GET', url: '/api/v1/infrastructure-models', headers: new Headers(), body: undefined }).errors[0]).toContain('нет в OpenAPI');
    expect(validateRequest(spec, { method: 'PUT', url: `/api/v1/models/${M}`, headers: new Headers(), body: {} }).errors[0]).toContain('нет в OpenAPI');
    expect(validateRequest(spec, { method: 'GET', url: '/api/v1/health', headers: new Headers(), body: undefined }).errors[0]).toContain('нет в OpenAPI');
    expect(validateRequest(spec, { method: 'GET', url: '/api/v1/models?status=draft', headers: new Headers(), body: undefined }).errors[0]).toContain('не объявлен');
  });
});

describe('перечень операций', () => {
  it('каждая операция из USED_OPERATIONS есть в OpenAPI', () => {
    for (const op of USED_OPERATIONS) {
      const m = findOperation(spec, op.method, op.path.replace(/\{[^}]+\}/g, 'x'));
      expect(m ? `${m.method} ${m.template}` : `MISSING ${op.method} ${op.path}`).toBe(`${op.method} ${op.path}`);
    }
  });
});

describe('imports', () => {
  const IMP = 'abababab-abab-4bab-8bab-abababababab';
  it('upload: multipart, поле files (JSON)', async () => {
    const r = await call(() => api.imports.upload([new File(['{}'], 'infra.json', { type: 'application/json' })]));
    expect([r.method, r.url]).toEqual(['POST', '/api/v1/imports']);
    expect(r.form).toEqual({ files: 1 });
    expect(r.headers.get('Content-Type')).toBeNull(); // boundary выставляет браузер
  });
  it('upload: CSV-пакет — несколько файлов в одном поле', async () => {
    const files = ['manifest.json', 'business_services.csv', 'components.csv', 'dependencies.csv'].map((n) => new File(['x'], n));
    const r = await call(() => api.imports.upload(files));
    expect(r.form).toEqual({ files: 4 });
  });
  it('validate / preview / commit', async () => {
    const v = await call(() => api.imports.validate(IMP));
    expect([v.method, v.url, v.body]).toEqual(['POST', `/api/v1/imports/${IMP}/validate`, undefined]);
    recorded = [];
    expect((await call(() => api.imports.preview(IMP))).url).toBe(`/api/v1/imports/${IMP}/preview`);
    recorded = [];
    const c = await call(() => api.imports.commit(IMP));
    expect([c.method, c.url, c.body]).toEqual(['POST', `/api/v1/imports/${IMP}/commit`, undefined]);
  });
});

describe('dataset for the infrastructure model (issue #83)', () => {
  it('readiness: GET', async () => {
    const g = await call(() => api.externalDatasets.infrastructureReadiness(XV));
    expect([g.method, g.url, g.body]).toEqual(['GET', `/api/v1/ml/external-datasets/versions/${XV}/infrastructure-readiness`, undefined]);
  });
  it('import from dataset version: dataset_version_id and optional model_name', async () => {
    const a = await call(() => api.imports.fromDatasetVersion({ dataset_version_id: XV, model_name: 'Из набора' }));
    expect([a.method, a.url, a.body]).toEqual(['POST', '/api/v1/imports/from-dataset-version', { dataset_version_id: XV, model_name: 'Из набора' }]);
    recorded = [];
    const b = await call(() => api.imports.fromDatasetVersion({ dataset_version_id: XV, model_name: null }));
    expect(b.body).toEqual({ dataset_version_id: XV });
  });
  it('component provenance: GET', async () => {
    const r = await call(() => api.components.provenance(M, C));
    expect([r.method, r.url, r.body]).toEqual(['GET', `/api/v1/models/${M}/components/${C}/provenance`, undefined]);
  });
});

describe('experimental training of the holder of experimental_ml (issue #93)', () => {
  const RUNX = '93939393-9393-4393-8393-939393939393';
  const FM = '12121212-1212-4212-8212-121212121212';
  it('readiness: GET', async () => {
    const g = await call(() => api.externalTraining.experimentalReadiness(XV));
    expect([g.method, g.url, g.body]).toEqual(['GET', `/api/v1/ml/external-training/dataset-versions/${XV}/experimental-readiness`, undefined]);
  });
  it('mapping of the holder: POST with the mapping body', async () => {
    const body = {
      feature_schema_version: 'exp-fs-1',
      target: { column: 'incident', kind: 'binary', positive_label: '1' },
      split: { strategy: 'group', fractions_percent: { train: 70, validation: 15, test: 15 }, embargo_seconds: 0,
               min_rows: { train: 10, validation: 3, test: 3 }, min_positive: { train: 3, validation: 1, test: 1 }, dedup: 'none' },
      columns: [{ column: 'component_ref', role: 'group' }, { column: 'incident', role: 'target' }],
    };
    const r = await call(() => api.externalTraining.createExperimentalMapping(XV, body as never));
    expect([r.method, r.url]).toEqual(['POST', `/api/v1/ml/external-training/dataset-versions/${XV}/experimental-mappings`]);
  });
  it('training runs: list, start (mapping, preparation, seed, alpha) and read', async () => {
    const l = await call(() => api.externalTraining.trainingRuns(XV, { limit: 20, offset: 0 }));
    expect([l.method, l.url]).toEqual(['GET', `/api/v1/ml/external-training/dataset-versions/${XV}/training-runs?limit=20&offset=0`]);
    recorded = [];
    const s = await call(() => api.externalTraining.startTrainingRun(XV, { mapping_id: FM, preparation_id: RUNX, seed: 7, alpha: 1, extra: true } as never));
    expect([s.method, s.url, s.body]).toEqual(['POST', `/api/v1/ml/external-training/dataset-versions/${XV}/training-runs`,
      { mapping_id: FM, preparation_id: RUNX, seed: 7, alpha: 1 }]);
    recorded = [];
    const g = await call(() => api.externalTraining.trainingRun(RUNX));
    expect([g.method, g.url, g.body]).toEqual(['GET', `/api/v1/ml/external-training/training-runs/${RUNX}`, undefined]);
  });
});

describe('runs: LLM explanation (async job, issue #84)', () => {
  const RUN = '44444444-4444-4444-8444-444444444441';
  const JOB = 'efefefef-efef-4fef-8fef-efefefefefef';
  it('create: POST без тела', async () => {
    const r = await call(() => api.runs.explain(RUN));
    expect([r.method, r.url]).toEqual(['POST', `/api/v1/simulation-runs/${RUN}/explanations`]);
    expect(r.body ?? null).toBeNull();
  });
  it('job: GET по запуску и задаче', async () => {
    const r = await call(() => api.runs.explanation(RUN, JOB));
    expect([r.method, r.url]).toEqual(['GET', `/api/v1/simulation-runs/${RUN}/explanations/${JOB}`]);
  });
});

describe('imports: LLM draft (async job)', () => {
  const JOB = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcdcd';
  const IMP = 'abababab-abab-4bab-8bab-abababababab';
  it('create: JSON-тело только из полей схемы', async () => {
    const r = await call(() => api.imports.llmDraftCreate('Платёжный шлюз зависит от процессинга', 'Черновик'));
    expect([r.method, r.url]).toEqual(['POST', '/api/v1/imports/llm-draft']);
    expect(r.body).toEqual({ text: 'Платёжный шлюз зависит от процессинга', name: 'Черновик' });
    recorded = [];
    const bare = await call(() => api.imports.llmDraftCreate('Платёжный шлюз зависит от процессинга'));
    expect(bare.body).toEqual({ text: 'Платёжный шлюз зависит от процессинга' });
  });
  it('job: GET по идентификатору', async () => {
    const r = await call(() => api.imports.llmDraftJob(JOB));
    expect([r.method, r.url]).toEqual(['GET', `/api/v1/imports/llm-draft/${JOB}`]);
  });
  it('accept: отбрасывает лишние поля', async () => {
    const body = { import_id: IMP, components_kept: 3, dependencies_kept: 2, dependencies_removed: 1, dependencies_reversed: 1, extra: 1 };
    const r = await call(() => api.imports.llmDraftAccept(JOB, body as never));
    expect([r.method, r.url]).toEqual(['POST', `/api/v1/imports/llm-draft/${JOB}/accept`]);
    expect(r.body).toEqual({ import_id: IMP, components_kept: 3, dependencies_kept: 2, dependencies_removed: 1, dependencies_reversed: 1 });
  });
});

describe('scenario and parameter set editors', () => {
  const SID = '12341234-1234-4234-8234-123412341234';
  it('scenario create: seeds, recoveries, common-cause — только поля схемы', async () => {
    const r = await call(() =>
      api.scenarios.create({
        name: 'Ransomware',
        description: null,
        model_id: M,
        seeds: [{ component_id: C, initial_state: 'failed', start_step: 0, initial_failure_probability: 0.4, extra: 1 } as never],
        recoveries: [{ component_id: C, recovery_start_delay_steps: 1, recovery_time_steps: 3 }],
        common_cause_events: [{ external_key: 'power-outage', name: 'Power', start_step: 2, conditional_probability: null, shock_strength: 0.7, target_component_ids: [C, C2] }],
      }),
    );
    expect([r.method, r.url]).toEqual(['POST', '/api/v1/scenarios']);
    expect((r.body as { seeds: unknown[] }).seeds).toEqual([{ component_id: C, initial_state: 'failed', start_step: 0, initial_failure_probability: 0.4 }]);
  });
  it('scenario publish: If-Match', async () => {
    const r = await call(() => api.scenarios.publish(SID, SV, '"s1"'));
    expect([r.method, r.url, r.body]).toEqual(['POST', `/api/v1/scenarios/${SID}/versions/${SV}/publish`, undefined]);
    expect(r.headers.get('If-Match')).toBe('"s1"');
  });
  it('parameter set create (monte_carlo) / publish', async () => {
    const r = await call(() =>
      api.parameterSets.create({ model_id: M, name: 'MC 500', mode: 'monte_carlo', max_steps: 12, step_duration_minutes: 30, monte_carlo_iterations: 500, parameters: { load_limit: 0.8 } }),
    );
    expect(r.body).toEqual({ model_id: M, name: 'MC 500', mode: 'monte_carlo', max_steps: 12, step_duration_minutes: 30, monte_carlo_iterations: 500, parameters: { load_limit: 0.8 } });
    recorded = [];
    const p = await call(() => api.parameterSets.publish(PV, 'p1'));
    expect([p.method, p.url, p.headers.get('If-Match')]).toEqual(['POST', `/api/v1/parameter-sets/${PV}/publish`, '"p1"']);
  });
  it('iterations > 5000 отклоняются контрактом', () => {
    const { errors } = validateRequest(spec, { method: 'POST', url: '/api/v1/parameter-sets', headers: new Headers(), body: { model_id: M, name: 'x', monte_carlo_iterations: 6000 } });
    expect(errors.some((e) => e.includes('maximum 5000'))).toBe(true);
  });
});

describe('protective controls and control sets', () => {
  const PC = '13131313-1313-4313-8313-131313131313';
  it('protective control create / get / publish', async () => {
    const r = await call(() => api.protectiveControls.create({ name: 'EDR', control_type: 'endpoint', description: 'EDR на серверах', status: 'x' } as never));
    expect([r.method, r.url, r.body]).toEqual(['POST', '/api/v1/protective-controls', { name: 'EDR', control_type: 'endpoint', description: 'EDR на серверах' }]);
    recorded = [];
    expect((await call(() => api.protectiveControls.get(PC))).url).toBe(`/api/v1/protective-controls/${PC}`);
    recorded = [];
    const p = await call(() => api.protectiveControls.publish(PC, 'pc1'));
    expect([p.method, p.url, p.headers.get('If-Match')]).toEqual(['POST', `/api/v1/protective-controls/${PC}/publish`, '"pc1"']);
  });
  it('control set create: эффекты только с полями схемы', async () => {
    const r = await call(() =>
      api.controlSets.create({
        model_id: M,
        name: 'EDR + backup',
        effects: [
          { protective_control_id: PC, target_type: 'component', target_id: C, parameter_name: 'failure_probability_multiplier', multiplier: 0.4, note: 'x' } as never,
          { protective_control_id: PC, target_type: 'dependency', target_id: D, parameter_name: 'propagation_probability_multiplier', multiplier: 0.5 },
        ],
      }),
    );
    expect([r.method, r.url]).toEqual(['POST', '/api/v1/control-sets']);
    expect((r.body as { effects: unknown[] }).effects[0]).toEqual({ protective_control_id: PC, target_type: 'component', target_id: C, parameter_name: 'failure_probability_multiplier', multiplier: 0.4 });
  });
  it('control set get / publish', async () => {
    expect((await call(() => api.controlSets.get(CS))).url).toBe(`/api/v1/control-sets/${CS}`);
    recorded = [];
    const p = await call(() => api.controlSets.publish(CS, '"k1"'));
    expect([p.method, p.url, p.headers.get('If-Match')]).toEqual(['POST', `/api/v1/control-sets/${CS}/publish`, '"k1"']);
  });
  it('множитель > 10 отклоняется контрактом', () => {
    const { errors } = validateRequest(spec, {
      method: 'POST', url: '/api/v1/control-sets', headers: new Headers(),
      body: { model_id: M, name: 'x', effects: [{ protective_control_id: PC, target_type: 'component', target_id: C, parameter_name: 'recovery_time_multiplier', multiplier: 11 }] },
    });
    expect(errors.length > 0).toBe(true);
  });
});

describe('0.22.0: чтение для понятного и связанного интерфейса', () => {
  const SCN = '14141414-1414-4414-8414-141414141414';
  it('бизнес-сервисы модели', async () => {
    const r = await call(() => api.businessServices.list(M, { limit: 200 }));
    expect([r.method, r.url]).toEqual(['GET', `/api/v1/models/${M}/business-services?limit=200`]);
  });
  it('состав опубликованной версии сценария', async () => {
    const r = await call(() => api.scenarios.version(SCN, SV));
    expect([r.method, r.url]).toEqual(['GET', `/api/v1/scenarios/${SCN}/versions/${SV}`]);
  });
  it('эффекты набора мер', async () => {
    const r = await call(() => api.controlSets.effects(CS));
    expect([r.method, r.url]).toEqual(['GET', `/api/v1/control-sets/${CS}/effects`]);
  });
  it('список опубликованных мер защиты', async () => {
    const r = await call(() => api.protectiveControls.list({ limit: 200 }));
    expect([r.method, r.url]).toEqual(['GET', '/api/v1/protective-controls?limit=200']);
  });
});

// Должен оставаться последним в файле: выполняется после всех contract-тестов выше.
describe('покрытие', () => {
  it('для каждой используемой операции есть contract-тест', () => {
    const declared = USED_OPERATIONS.map((o) => `${o.method} ${o.path}`).sort();
    expect(declared.filter((d) => !exercised.has(d))).toEqual([]);
    expect([...exercised].filter((e) => !declared.includes(e))).toEqual([]);
  });
});
