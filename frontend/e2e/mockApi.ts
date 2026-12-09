// Подмена API для Playwright (в production-сборку не попадает).
// Каждый запрос UI проверяется против OpenAPI 0.23.0-working, каждая фикстура — против схемы ответа.

import type { Page, Route } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { validateRequest, validateValue, type OpenApiDoc } from '../src/api/openapiValidator';

// Playwright загружает e2e как ESM: импорт JSON без import attributes в Node 22 запрещён,
// поэтому контракт читается из файла.
const spec = JSON.parse(readFileSync(new URL('../contract/openapi-0.23.0-working.json', import.meta.url), 'utf8')) as OpenApiDoc;
const T0 = '2026-11-04T08:00:00Z';
const ORG = '00000000-0000-4000-8000-000000000000';
const U = '00000000-0000-4000-8000-0000000000aa';
export const M = '11111111-1111-4111-8111-111111111111';
export const M2 = '11111111-1111-4111-8111-111111111112';
const cid = (n: number) => `22222222-2222-4222-8222-2222222222${String(n).padStart(2, '0')}`;
const did = (n: number) => `33333333-3333-4333-8333-3333333333${String(n).padStart(2, '0')}`;
export const B = '44444444-4444-4444-8444-444444444441';
export const T = '44444444-4444-4444-8444-444444444442';
export const F = '44444444-4444-4444-8444-444444444444';
export const NEW_RUN = '44444444-4444-4444-8444-444444444443';
export const UNKNOWN_RUN_ASSET = '3570d0ad-8564-48e6-bceb-88bc3f4f87c5';
const svid = (n: number) => `55555555-5555-4555-8555-5555555555${String(n).padStart(2, '0')}`;
export const SV = svid(1);
export const PV = '66666666-6666-4666-8666-666666666666';
export const CS = '77777777-7777-4777-8777-777777777777';
const DS = '88888888-8888-4888-8888-888888888888';
export const ML = '99999999-9999-4999-8999-999999999999';
export const PCID = '13131313-1313-4313-8313-131313131313';
export const CS_NEW = '77777777-7777-4777-8777-777777777799';
export const IMP = 'abababab-abab-4bab-8bab-abababababab';
export const LLM_JOB = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcdcd';
export const XA = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcdcd';
const XJ = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcd01';
const XV = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcd02';
const XF1 = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcd03';
const XF2 = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcd04';
const XB = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcd10';
const XBV = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcd11';
const xreg = (n: number) => `cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcc${String(n).padStart(2, '0')}`;
export const IMPORTED_MODEL = '11111111-1111-4111-8111-1111111111aa';
// V14.6a: утверждённая версия синтетического датасета сценариев (только имена и типы колонок).
export const XS = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcd50';
export const XSV = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcd51';
const FMID = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcd52';

/** Фикстура, проверенная по схеме ответа из OpenAPI. */
export function fx<T>(schema: string, value: T): T {
  const errors = validateValue(spec, { $ref: `#/components/schemas/${schema}` }, value);
  if (errors.length) throw new Error(`Фикстура ${schema} не соответствует контракту: ${errors.join('; ')}`);
  return value;
}

const U2 = '00000000-0000-4000-8000-0000000000bb';
const U3 = '00000000-0000-4000-8000-0000000000cc';
/** Пользователи мока: a.kim загружает и отправляет датасет, b.lee и c.ng — независимые рецензенты (Admin). */
export const USERS = {
  'a.kim': fx('UserSummary', { id: U, username: 'a.kim', roles: ['Admin'] }),
  'b.lee': fx('UserSummary', { id: U2, username: 'b.lee', roles: ['Admin'] }),
  'c.ng': fx('UserSummary', { id: U3, username: 'c.ng', roles: ['Admin'] }),
  // роли без административных прав — для проверок навигации и обзора по ролям
  'viewer-only': fx('UserSummary', { id: '00000000-0000-4000-8000-0000000000dd', username: 'viewer-only', roles: ['Viewer'] }),
  'modeler-only': fx('UserSummary', { id: '00000000-0000-4000-8000-0000000000ee', username: 'modeler-only', roles: ['Modeler'] }),
  'analyst-only': fx('UserSummary', { id: '00000000-0000-4000-8000-0000000000ab', username: 'analyst-only', roles: ['Analyst'] }),
  // пользователь без ролей (нет ни одного разрешения) — проверка, что его не запирает в консоли
  'roleless-user': fx('UserSummary', { id: '00000000-0000-4000-8000-0000000000ff', username: 'roleless-user', roles: [] }),
} as const;
export type MockUser = keyof typeof USERS;
const mk = (id: string, name: string, status: 'published' | 'validating', v: number) =>
  fx('aegis_nexus__routers__infrastructure__ModelRead', {
    id, organization_id: ORG, version_no: v, status, name, description: null, checksum: 'sha256:' + 'a'.repeat(64),
    created_by: U, created_at: T0, updated_at: T0, published_at: status === 'published' ? T0 : null, archived_at: null,
  });
const model = mk(M, 'Core Banking', 'published', 3);
const model2 = mk(M2, 'Филиальная сеть', 'validating', 1);

const ASSETS: Array<[string, string, string, 'low' | 'medium' | 'high' | 'critical']> = [
  ['fw', 'Межсетевой экран', 'firewall', 'critical'],
  ['vpn', 'VPN-шлюз', 'network', 'high'],
  ['mail', 'Почтовый шлюз', 'mail gateway', 'high'],
  ['ad', 'Active Directory', 'identity', 'critical'],
  ['erp', 'ERP', 'application', 'critical'],
  ['db', 'База данных', 'database', 'critical'],
  ['bkp', 'Резервные копии', 'backup storage', 'high'],
  ['branch', 'Рабочие места филиалов', 'endpoint', 'medium'],
];
const components = ASSETS.map(([key, name, type, crit], i) =>
  fx('ComponentRead', { id: cid(i + 1), model_id: M, external_key: key, name, component_type: type, criticality: crit, capacity: null, created_at: T0, updated_at: T0 }),
);
const byKey = (k: string) => components[ASSETS.findIndex((a) => a[0] === k)].id;
const LINKS: Array<[string, string, 'hard' | 'soft' | 'data' | 'control' | 'capacity']> = [
  ['fw', 'vpn', 'hard'], ['fw', 'mail', 'hard'], ['fw', 'ad', 'control'], ['vpn', 'branch', 'hard'],
  ['ad', 'erp', 'control'], ['db', 'erp', 'data'], ['db', 'bkp', 'data'], ['ad', 'mail', 'soft'],
];
const dependencies = LINKS.map(([p, d, t], i) =>
  fx('DependencyRead', { id: did(i + 1), model_id: M, provider_id: byKey(p), dependent_id: byKey(d), dependency_type: t, weight: '0.8', propagation_probability: '0.5', delay_steps: 1, created_at: T0, updated_at: T0 }),
);
export const COMPONENT_KEY = 'fw';
export const DATASET_SOURCE_VERSION = 'cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcd60';
export const DATASET_SOURCE_SHA = '3c12b546d15ee50e0089e84dc8d7fe554be697ac3215a14a9c4733bc19a6b072';

const SCEN = [
  ['Фишинг и компрометация', 'Целевой фишинг и первичный доступ'],
  ['Ransomware', 'Шифрование данных и отказ сервисов'],
  ['Латеральное перемещение', 'Распространение по сети через избыточные права'],
  ['DDoS', 'Нагрузка на критические сервисы'],
];
const scenarios = SCEN.map(([name, description], i) =>
  fx('ScenarioVersionRead', { scenario_id: svid(50 + i), version_id: svid(i + 1), organization_id: ORG, model_id: M, name, description, version_no: 2, status: 'published', validation_status: 'valid', checksum: 'c1', created_at: T0, published_at: T0 }),
);
const pset = fx('ParameterSetRead', { id: PV, organization_id: ORG, model_id: M, name: 'MC 200', version_no: 1, mode: 'monte_carlo', max_steps: 10, step_duration_minutes: '60', monte_carlo_iterations: 200, parameters: {}, checksum: 'p1', status: 'published', created_at: T0, published_at: T0 });
const cset = fx('ControlSetRead', { id: CS, organization_id: ORG, model_id: M, name: 'EDR + резервирование', version_no: 1, status: 'published', checksum: 'k1', effect_count: 3, created_at: T0, published_at: T0 });
const run = (id: string, control: string | null, status = 'completed', sv = SV, created = T0) =>
  fx('RunRead', {
    id, model_id: M, scenario_version_id: sv, parameter_set_version_id: PV, mode: 'monte_carlo', control_set_id: control, status, phase: status === 'completed' ? 'finished' : status,
    progress_percent: status === 'completed' ? 100 : status === 'failed' ? 35 : 40, current_step: 10, iterations_completed: 200, iteration_count: 200, simulator_version: '1.0', impact_method_version: '1.0',
    master_seed: 9090, validation_status: 'valid', error: status === 'failed' ? { detail: 'Worker timeout' } : null, created_at: created, updated_at: created, started_at: created, finished_at: status === 'completed' ? created : null,
  });
const runs = [
  run(B, null, 'completed', SV, '2026-11-05T09:20:00Z'),
  run(T, CS, 'completed', SV, '2026-11-05T11:05:00Z'),
  run(F, null, 'failed', svid(2), '2026-11-06T16:40:00Z'),
];
const result = (impact: number, includeRecovering = false) => ({
  impact_score: impact,
  quantiles: { p50: impact - 5, p90: impact + 10, p95: impact + 15 },
  confidence_interval: { level: 0.95, lower: impact - 1, upper: impact + 1 },
  components: [
    ...components.slice(0, 4).map((c, i) => ({
      id: c.id,
      name: c.id,
      ...(includeRecovering
        ? { final_state: ['failed', 'recovered', 'degraded', 'recovering'][i] }
        : { state: ['failed', 'recovered', 'degraded', 'degraded'][i] }),
      risk_contribution: (impact / 100) * (1 - i * 0.15),
    })),
    { id: UNKNOWN_RUN_ASSET, name: UNKNOWN_RUN_ASSET, state: 'failed', risk_contribution: impact / 500 },
  ],
  business_services: [{ id: 'pay', name: 'Платежи', availability: 0.991, impact: impact / 2 }, { id: 'cards', name: 'Карты', availability: 0.997, impact: impact / 3 }],
  samples: Array.from({ length: 200 }, (_, i) => impact - 20 + ((i * 7) % 40)),
  trace_event_count: 321,
  warnings: ['1 control effect(s) matched no scenario parameter'],
  checksum: 'sha256:' + 'f'.repeat(64),
  synthetic: true,
});
const trace = {
  events: [0, 1, 1, 2, 2, 2, 3, 3, 4].map((step, i) => ({ step, type: i % 3 === 0 ? 'propagation' : 'failure' })),
};
// Реестр рисков: критический без мер, высокий с мерами (одна просрочена), неоценённый, средний→низкий и принятый.
// Владельцы: RSK-001 — a.kim (для него «Вы»), RSK-002 — другой пользователь, остальные — без владельца.
// Активы: RSK-001 — ERP и один ID, которого нет в модели; RSK-002 — AD и почта; RSK-004 — модель на проверке.
const RID = (n: number) => `e1e1e1e1-e1e1-4e1e-8e1e-e1e1e1e1e1${String(n).padStart(2, '0')}`;
export const RISK = { critical: RID(1), high: RID(2), unassessed: RID(3), lowered: RID(4), accepted: RID(5) } as const;
export const UNKNOWN_ASSET = 'f0f0f0f0-f0f0-4f0f-8f0f-f0f0f0f0f0f0';
interface RiskExtra { owner?: string; assets?: string[]; model?: string | null; sourceRun?: string | null; description?: string | null; updated?: string }
const risk = (n: number, code: string, title: string, category: string, status: string, inh: [number, string] | null, res: [number, string] | null, actions: [number, number], x: RiskExtra = {}) =>
  fx('RiskRead', {
    id: RID(n), organization_id: ORG, code, title, description: x.description ?? null, category, status, owner_user_id: x.owner ?? null,
    model_id: x.model === undefined ? M : x.model, source_run_id: x.sourceRun ?? null, version_no: 1, asset_ids: x.assets ?? [],
    latest_inherent_score: inh ? inh[0] : null, latest_inherent_band: inh ? inh[1] : null, latest_residual_score: res ? res[0] : null, latest_residual_band: res ? res[1] : null,
    assessment_count: inh ? 1 : 0, action_count: actions[0], open_action_count: actions[1], created_by: U, created_at: T0, updated_at: x.updated ?? T0,
  });
const risks = [
  risk(1, 'RSK-001', 'Остановка платежей при шифровании ERP', 'availability', 'assessed', [20, 'critical'], null, [0, 0], {
    owner: U, assets: [byKey('erp'), UNKNOWN_ASSET], sourceRun: B,
    description: 'Шифрование ERP и связанных баз данных останавливает приём и обработку платежей на время восстановления.',
  }),
  risk(2, 'RSK-002', 'Компрометация учётных записей AD', 'cyber', 'treatment_planned', [16, 'high'], [12, 'high'], [4, 2], {
    owner: '00000000-0000-4000-8000-0000000000bb', assets: [byKey('ad'), byKey('mail')],
  }),
  risk(3, 'RSK-003', 'Утечка клиентских данных через почту', 'confidentiality', 'identified', null, null, [0, 0]),
  risk(4, 'RSK-004', 'Отказ резервного копирования', 'availability', 'treatment_planned', [9, 'medium'], [4, 'low'], [2, 1], {
    model: M2, assets: ['22222222-2222-4222-8222-2222222222f1', '22222222-2222-4222-8222-2222222222f2'],
  }),
  risk(5, 'RSK-005', 'Задержка отчётности регулятору при сбое шлюза', 'compliance', 'accepted', [4, 'low'], null, [0, 0], { model: null }),
];
// Оценки (у RSK-002 — история из двух, у RSK-001 — без остаточной, у RSK-003 — нет оценок).
const AID = (n: number) => `e2e2e2e2-e2e2-4e2e-8e2e-e2e2e2e2e2${String(n).padStart(2, '0')}`;
const assess = (n: number, riskN: number, at: string, l: number, i: number, band: string, res: [number, number, string] | null, rationale: string | null) =>
  fx('AssessmentRead', {
    id: AID(n), risk_id: RID(riskN), likelihood: l, impact: i, inherent_score: l * i, inherent_band: band,
    residual_likelihood: res ? res[0] : null, residual_impact: res ? res[1] : null, residual_score: res ? res[0] * res[1] : null, residual_band: res ? res[2] : null,
    rationale, method_version: 'risk-5x5-1.0', checksum: 'sha256:' + String(n).repeat(64).slice(0, 64), assessed_by: U, assessed_at: at,
  });
const assessments: Record<string, unknown[]> = {
  [RID(1)]: [assess(1, 1, '2026-11-05T09:00:00Z', 4, 5, 'critical', null, 'По результату моделирования ransomware: остановка ERP на 3 шага')],
  [RID(2)]: [
    assess(2, 2, '2026-10-01T09:00:00Z', 4, 5, 'critical', [4, 4, 'high'], 'Первичная оценка до внедрения MFA'),
    assess(3, 2, '2026-11-03T09:00:00Z', 4, 4, 'high', [3, 4, 'high'], 'Переоценка после частичного внедрения MFA'),
  ],
  [RID(3)]: [],
  [RID(4)]: [assess(4, 4, '2026-11-02T09:00:00Z', 3, 3, 'medium', [2, 2, 'low'], null)],
  [RID(5)]: [assess(5, 5, '2026-10-20T09:00:00Z', 2, 2, 'low', null, 'Риск принят: альтернативный канал отчётности')],
};
// Меры реагирования: открытая, просроченная, завершённая с доказательством и без, отменённая.
const XID = (n: number) => `e3e3e3e3-e3e3-4e3e-8e3e-e3e3e3e3e3${String(n).padStart(2, '0')}`;
const act = (n: number, riskN: number, type: string, title: string, status: string, due: string | null, x: { owner?: string; evidence?: string; done?: string } = {}) =>
  fx('ActionRead', {
    id: XID(n), risk_id: RID(riskN), action_type: type, title, description: null, owner_user_id: x.owner ?? null, due_date: due, status,
    evidence: x.evidence ?? null, version_no: 1, created_by: U, created_at: T0, updated_at: x.done ?? T0, completed_at: x.done ?? null,
  });
const actions: Record<string, unknown[]> = {
  [RID(1)]: [],
  [RID(2)]: [
    act(1, 2, 'mitigate', 'Включить MFA для администраторов домена', 'in_progress', '2099-12-31', { owner: U }),
    act(2, 2, 'mitigate', 'Отключить устаревшие протоколы NTLMv1', 'planned', '2020-01-15'),
    act(3, 2, 'transfer', 'Расширить договор киберстрахования', 'completed', '2026-10-01', { evidence: 'Договор № КС-2026/14 от 28.09.2026', done: '2026-09-28T12:00:00Z' }),
    act(4, 2, 'avoid', 'Вывести из эксплуатации старый контроллер домена', 'cancelled', '2026-09-01'),
  ],
  [RID(3)]: [],
  [RID(4)]: [
    act(5, 4, 'mitigate', 'Проверять восстановление из резервной копии ежемесячно', 'planned', '2099-06-30'),
    act(6, 4, 'mitigate', 'Настроить копирование в отдельный контур', 'completed', '2026-10-15', { done: '2026-10-14T12:00:00Z' }),
  ],
  [RID(5)]: [],
};
const riskDashboard = fx('RiskDashboard', {
  total: 5, by_status: { assessed: 1, treatment_planned: 2, identified: 1, accepted: 1 }, by_band: { critical: 1, high: 1, low: 2 }, open_actions: 3, overdue_actions: 1,
});

const page = <T,>(schema: string, items: T[]) => fx(schema, { items, total: items.length, limit: 200, offset: 0 });
const dataset = fx('DatasetRead', { id: DS, name: 'Synthetic Dataset', version_no: 1, feature_schema_version: 'fs-1', row_count: 400, checksum: 'd1', validation_status: 'valid', created_at: T0 });
const mlModel = (status: 'draft' | 'published') =>
  fx('aegis_nexus__routers__ml__ModelRead', { id: ML, dataset_id: DS, name: 'Local Risk Model', version_no: 1, status, algorithm: 'ridge-regression-local-1.0', feature_schema_version: 'fs-1', metrics: { mae: 1.2, rmse: 1.8, r2: 0.91 }, checksum: 'm1', created_at: T0 });

const json = (route: Route, body: unknown, status = 200, headers: Record<string, string> = {}) =>
  route.fulfill({ status, contentType: status >= 400 ? 'application/problem+json' : 'application/json', body: JSON.stringify(body), headers });

/**
 * Новый запуск (POST /simulation-runs → NEW_RUN): `complete` — два ответа «выполняется», затем «завершён»;
 * `running` — остаётся выполняющимся; `fail` — после первого ответа завершается ошибкой.
 * `launchError` — POST /simulation-runs отвечает problem+json с этим статусом и кодом.
 */
export interface MockOptions {
  loggedIn?: boolean;
  as?: MockUser;
  dataset?: 'fresh' | 'ready';
  scenarioTarget?: string | null;
  newRun?: 'complete' | 'running' | 'fail';
  launchError?: { status: number; code: string; detail: string };
  /** Журнал запусков неполный: total больше числа возвращённых записей (как при > 200 запусках). */
  runsTotal?: number;
  /** Реестр рисков неполный: total больше числа возвращённых записей (как при > 200 рисках). */
  risksTotal?: number;
  /** Показывать в журнале запусков только эти запуски (например, без пары). */
  runIdsOnly?: string[];
  /** Реестр рисков пуст. */
  risksEmpty?: boolean;
  /** Длинное название риска RSK-002 и его мер — проверка переносов. */
  longTitles?: string;
  /** Модель существующих запусков — для проверки объектных прав чтения состава модели. */
  runModelId?: typeof M | typeof M2;
  /** Результат baseline с четырьмя значениями final_state для проверки подписей. */
  runResultWithRecovering?: boolean;
  /** FIN-1.0 (0.23.0): финансовый блок в результатах, ALE у рисков, экономика сравнения. */
  financial?: boolean;
  /** PUT финансовых параметров отвечает 409 (параллельная правка). */
  finConflict?: boolean;
  /** Модель M в статусе archived. */
  modelArchived?: boolean;
  /** Сравнение с risk_id отвечает 409 comparison.risk_not_assessed (у риска нет оценки). */
  riskNotAssessed?: boolean;
}

// ---------- FIN-1.0 фикстуры (проверены по схемам OpenAPI 0.23.0) ----------
const FIN_S1 = '45454545-4545-4545-8545-454545454501';
const FIN_S2 = '45454545-4545-4545-8545-454545454502';
/** Тело PUT как ответ сервера: без expected_row_version, суммы нормализованы до 2 знаков. */
const finBody = (b: Record<string, unknown>) =>
  Object.fromEntries(Object.entries(b).filter(([k]) => k !== 'expected_row_version').map(([k, v]) => [k, typeof v === 'string' && k.endsWith('_kzt') ? Number(v).toFixed(2) : v]));
const finParams = (id: string, filled: boolean) => ({
  service_id: id, revenue_loss_per_hour_kzt: filled ? '1500000.00' : null, data_loss_cost_per_hour_kzt: null,
  incident_fixed_cost_kzt: filled ? '2000000.00' : null, rto_breach_penalty_kzt: filled ? '5000000.00' : null, is_synthetic: filled, row_version: filled ? 3 : null,
});
const finNoParamsService = (id: string) => ({
  service_id: id, status: 'no_parameters', affected: true, downtime_minutes: '120', downtime_hours: '2.0000', unrecovered_to_horizon: false, rto_target_minutes: 240, rto_breached: false,
  revenue_loss_kzt: null, rto_breach_penalty_kzt: null, incident_fixed_cost_kzt: null, loss_kzt: null,
  missing_parameters: ['revenue_loss_per_hour_kzt', 'incident_fixed_cost_kzt', 'rto_breach_penalty_kzt'], data_loss: 'not_calculated', monte_carlo: null,
});
const finDeterministic = () => fx('SimulationFinancial', {
  method_version: 'FIN-1.0', currency: 'KZT', mode: 'deterministic', is_synthetic: true,
  params_snapshot: { services: [finParams(FIN_S1, true), finParams(FIN_S2, false)], control_set: null },
  services: [
    { service_id: FIN_S1, status: 'calculated', affected: true, downtime_minutes: '90', downtime_hours: '1.5000', unrecovered_to_horizon: true, rto_target_minutes: 60, rto_breached: true,
      revenue_loss_kzt: '2250000.00', rto_breach_penalty_kzt: '5000000.00', incident_fixed_cost_kzt: '2000000.00', loss_kzt: '9250000.00', missing_parameters: [], data_loss: 'not_calculated', monte_carlo: null },
    finNoParamsService(FIN_S2),
  ],
  total: { loss_kzt: '9250000.00', mean_kzt: null, p50_kzt: null, p90_kzt: null, p95_kzt: null, services_calculated: 1, services_without_parameters: 1, complete: false },
  notes: ['data_loss_not_calculated', 'deterministic_conditional', 'service_without_parameters', 'synthetic_parameters', 'unrecovered_to_horizon'],
});
const finMonteCarlo = () => fx('SimulationFinancial', {
  method_version: 'FIN-1.0', currency: 'KZT', mode: 'monte_carlo', is_synthetic: true,
  params_snapshot: { services: [finParams(FIN_S1, true), finParams(FIN_S2, false)], control_set: { control_set_id: CS, implementation_cost_kzt: '12000000.00', annual_maintenance_kzt: '3000000.00', is_synthetic: true, row_version: 1 } },
  services: [
    { service_id: FIN_S1, status: 'calculated', affected: null, downtime_minutes: null, downtime_hours: null, unrecovered_to_horizon: null, rto_target_minutes: 60, rto_breached: null,
      revenue_loss_kzt: null, rto_breach_penalty_kzt: null, incident_fixed_cost_kzt: null, loss_kzt: '4000000.00', missing_parameters: [], data_loss: 'not_calculated',
      monte_carlo: { mean_kzt: '4000000.00', p50_kzt: '3500000.00', p90_kzt: '7000000.00', p95_kzt: '8000000.00', affected_share: '0.400000', unrecovered_share: '0.050000', rto_breach_share: '0.250000' } },
    { ...finNoParamsService(FIN_S2), affected: null, downtime_minutes: null, downtime_hours: null, rto_breached: null, monte_carlo: { mean_kzt: null, p50_kzt: null, p90_kzt: null, p95_kzt: null, affected_share: '0.400000', unrecovered_share: '0.000000', rto_breach_share: '0.000000' } },
  ],
  total: { loss_kzt: '4000000.00', mean_kzt: '4000000.00', p50_kzt: '3500000.00', p90_kzt: '7000000.00', p95_kzt: '8000000.00', services_calculated: 1, services_without_parameters: 1, complete: false },
  notes: ['data_loss_not_calculated', 'service_without_parameters', 'synthetic_parameters', 'unrecovered_to_horizon'],
});
const riskFinancial = (n: number) => fx('RiskFinancial', n === 1
  ? { method_version: 'FIN-1.0', currency: 'KZT', single_loss_kzt: '9250000.00', annual_frequency: '1', annual_frequency_source: 'likelihood_scale', ale_kzt: '9250000.00',
      residual_annual_frequency: null, residual_annual_frequency_source: null, residual_ale_kzt: null, ale_reduction_kzt: null, notes: ['frequency_from_likelihood_scale', 'residual_uses_inherent_loss'] }
  : { method_version: 'FIN-1.0', currency: 'KZT', single_loss_kzt: '9250000.00', annual_frequency: '0.3', annual_frequency_source: 'assessment', ale_kzt: '2775000.00',
      residual_annual_frequency: '0.1', residual_annual_frequency_source: 'assessment', residual_ale_kzt: '925000.00', ale_reduction_kzt: '1850000.00', notes: ['residual_uses_inherent_loss'] });
const comparisonFinancial = (b: { risk_id?: string; annual_frequency?: string }) => {
  const f = b.annual_frequency ? Number(b.annual_frequency) : b.risk_id ? 3 : 1;
  const source = b.annual_frequency ? 'request' : b.risk_id ? 'risk_likelihood_scale' : 'assumed_one_per_year';
  const reduction = f * 5250000;
  const cost = 15000000;
  const net = reduction - 3000000;
  const pays = net > 0;
  const m = (v: number) => v.toFixed(2);
  return fx('ComparisonFinancial', {
    method_version: 'FIN-1.0', currency: 'KZT', annual_frequency: String(f), annual_frequency_source: source, risk_id: b.risk_id ?? null,
    baseline_loss_kzt: '9250000.00', treated_loss_kzt: '4000000.00', loss_reduction_kzt: '5250000.00',
    baseline_ale_kzt: m(f * 9250000), treated_ale_kzt: m(f * 4000000), ale_reduction_kzt: m(reduction),
    implementation_cost_kzt: '12000000.00', annual_maintenance_kzt: '3000000.00', first_year_cost_kzt: '15000000.00',
    rosi: ((reduction - cost) / cost).toFixed(4), rosi_percent: (((reduction - cost) / cost) * 100).toFixed(2),
    payback_years: pays ? (12000000 / net).toFixed(2) : null, pays_back: pays,
    notes: [...(b.risk_id || b.annual_frequency ? [] : ['frequency_assumed_one_per_year']), ...(pays ? [] : ['not_paying_back'])],
  });
};

export async function mockApi(pg: Page, opts: MockOptions = {}) {
  // V14.6a.1: версия датасета сценариев, утверждённая без target (как на сервере до перепрофилирования).
  const scenarioTarget = opts.scenarioTarget === undefined ? 'impact_score' : opts.scenarioTarget;
  let reprofileJob: Record<string, unknown> | null = null;
  let loggedIn = !!opts.loggedIn;
  let me: MockUser = opts.as ?? 'a.kim';
  let mlStatus: 'draft' | 'published' = 'draft';
  const finPuts: Array<{ service: string; body: Record<string, unknown> }> = [];
  const assessBodies: Array<Record<string, unknown>> = [];
  const comparisonBodies: Array<Record<string, unknown>> = [];
  // внешний датасет (V14): состояние меняется по мере действий пользователя
  const ready = opts.dataset === 'ready';
  let extJob: 'none' | 'running' | 'completed' = ready ? 'completed' : 'none';
  let extJobPolls = 0;
  let extProvenance: Record<string, unknown> | null = ready
    ? { source_owner: 'Risk Office', source_uri: null, lawful_basis: 'no_personal_data', permitted_purposes: ['cyber_risk_modelling'], license_or_terms: 'internal use', contains_personal_data: false, retention_until: null, recorded_by: U, recorded_at: T0 }
    : null;
  let extSecretResolved = ready;
  // V14.5: заявка и голоса по версии XV (правила повторяют триггеры migration 0008)
  let extSubmission: { id: string; dataset_version_id: string; submitted_by: string; profile_checksum: string; status: 'pending' | 'approved' | 'rejected' | 'superseded'; submitted_at: string; decided_at: string | null } | null = null;
  const extVotes: Array<{ id: string; decision: 'approved' | 'rejected'; decided_by: string; decided_at: string; profile_checksum: string }> = [];
  const extReviewStatus = () => (extSubmission?.status === 'approved' ? 'approved' : extSubmission?.status === 'rejected' ? 'rejected' : null);
  const extHistory = () => fx('ExternalDatasetReviewHistoryRead', { submission: extSubmission, decisions: extVotes });
  // реестр: 24 исторические загрузки + XA (если загружен или подготовлен)
  const REG_STATUS = ['quarantined', 'validating', 'profiled', 'failed', 'rejected', 'approved'] as const;
  const regAsset = (n: number) => fx('ExternalDatasetAssetRead', {
    id: n === 0 ? XB : xreg(n), original_filename: n === 0 ? 'incidents_2025.parquet' : `vendor_feed_${String(n).padStart(2, '0')}.ndjson`,
    asset_format: n === 0 ? 'parquet' : 'ndjson', declared_media_type: null, detected_media_type: n === 0 ? 'application/vnd.apache.parquet' : 'application/x-ndjson',
    byte_size: 10_000 + n * 1024, sha256: String(n % 10).repeat(64), status: n === 0 ? 'approved' : REG_STATUS[n % REG_STATUS.length],
    created_at: `2026-10-${String(1 + n).padStart(2, '0')}T09:00:00Z`,
  });
  const registry = Array.from({ length: 24 }, (_, n) => regAsset(n)).reverse(); // новые сверху
  let extUploaded = ready;
  const xbVersion = () => fx('ExternalDatasetVersionRead', {
    id: XBV, asset_id: XB, name: 'incidents_2025', version_no: 2, dataset_mode: 'external', status: 'approved', training_eligible: true,
    target_column: null, row_count: 5000, column_count: 2, missing_cell_count: 0, duplicate_row_count: 0, profiler_version: 'profiler-1.0',
    report_format: 'aegis-profile-1', detector_ruleset: 'detectors-1.0', profile_checksum: 'd'.repeat(64), failure_code: null, created_at: T0, profiled_at: T0,
    policy: { approvable: true, blockers: [] }, columns: [], findings: [],
  });
  // --- V14.6a: допуск к обучению и feature mapping (без обучения) ---
  const scol = (ordinal_no: number, name: string, inferred_type: 'string' | 'integer' | 'number', distinct: number) => ({
    ordinal_no, source_name: name, normalized_name: name, inferred_type, column_role: 'feature' as const, nullable: false, sensitivity: 'none' as const,
    missing_count: 0, missing_ratio: 0, distinct_count_lower_bound: distinct, distinct_count_capped: false, type_counts: { [inferred_type]: 1200 },
    expected_min: null, expected_max: null, out_of_range_count: 0,
  });
  const scenarioVersion = () => fx('ExternalDatasetVersionRead', {
    id: XSV, asset_id: XS, name: 'scenario_dataset', version_no: 1, dataset_mode: 'external', status: 'approved', training_eligible: scenarioTarget !== null,
    target_column: scenarioTarget, row_count: 1200, column_count: 7, missing_cell_count: 0, duplicate_row_count: 0, profiler_version: 'external-profiler-2.0',
    report_format: 'aegis-dataset-report/2', detector_ruleset: 'aegis-detectors-2026.11', profile_checksum: 'f'.repeat(64), failure_code: null, created_at: T0, profiled_at: T0,
    policy: { approvable: true, blockers: [] },
    columns: [
      scol(0, 'run_id', 'string', 1200), scol(1, 'split_group_id', 'string', 60), scol(2, 'scenario_type', 'string', 6),
      scol(3, 'scenario_type_ru', 'string', 6), scol(4, 'likelihood', 'number', 400), scol(5, 'created_at', 'string', 1200),
      scol(6, 'impact_score', 'number', 800),
    ],
    findings: [],
  });
  let fmMapping: Record<string, unknown> | null = null;
  const fmRead = () => fx('FeatureMappingRead', fmMapping);
  const fmSummary = () => {
    const m = fmMapping as Record<string, unknown>;
    return fx('FeatureMappingSummary', { id: m.id, version_no: m.version_no, status: m.status, row_version: m.row_version, mapping_checksum: m.mapping_checksum, split_strategy: m.split_strategy, created_by: m.created_by, created_at: m.created_at, submitted_at: m.submitted_at, decided_at: m.decided_at, approval_mode: m.approval_mode });
  };
  const extAsset = () => fx('ExternalDatasetAssetRead', {
    id: XA, original_filename: 'customers.csv', asset_format: 'csv', declared_media_type: 'text/csv', detected_media_type: 'text/csv',
    byte_size: 2048, sha256: 'a'.repeat(64), status: extReviewStatus() ?? (extJob === 'completed' ? 'review_required' : extJob === 'running' ? 'validating' : 'quarantined'), created_at: '2026-11-04T08:00:00Z',
  });
  const extJobRead = () => fx('ExternalDatasetValidationJobRead', {
    id: XJ, asset_id: XA, dataset_name: 'customers', target_column: null, status: extJob === 'completed' ? 'completed' : 'running',
    profiler_version: 'profiler-1.0', max_rows: 100000, outcome: extJob === 'completed' ? 'review_required' : null, failure_code: null,
    dataset_version_id: extJob === 'completed' ? XV : null, based_on_version_id: null, training_eligible: false, created_at: T0, started_at: T0, completed_at: extJob === 'completed' ? T0 : null,
  });
  const extVersion = () => {
    const blockers = [
      ...(extProvenance ? [] : [{ reason: 'policy.provenance_missing', finding_id: null }]),
      ...(extSecretResolved ? [] : [{ reason: 'policy.finding_unresolved', finding_id: XF1 }]),
    ];
    return fx('ExternalDatasetVersionRead', {
      id: XV, asset_id: XA, name: 'customers', version_no: 1, dataset_mode: 'external', status: extReviewStatus() ?? 'review_required', training_eligible: extReviewStatus() === 'approved',
      target_column: null, row_count: 1200, column_count: 3, missing_cell_count: 14, duplicate_row_count: 2, profiler_version: 'profiler-1.0',
      report_format: 'aegis-profile-1', detector_ruleset: 'detectors-1.0', profile_checksum: 'b'.repeat(64), failure_code: null, created_at: T0, profiled_at: T0,
      policy: { approvable: blockers.length === 0, blockers },
      columns: [
        { ordinal_no: 1, source_name: 'customer_id', normalized_name: 'customer_id', inferred_type: 'integer', column_role: 'identifier', nullable: false, sensitivity: 'none', missing_count: 0, missing_ratio: 0, distinct_count_lower_bound: 1200, distinct_count_capped: false, type_counts: { integer: 1200 }, expected_min: null, expected_max: null, out_of_range_count: 0 },
        { ordinal_no: 2, source_name: 'email', normalized_name: 'email', inferred_type: 'string', column_role: 'feature', nullable: true, sensitivity: 'personal', missing_count: 14, missing_ratio: 0.0117, distinct_count_lower_bound: 1000, distinct_count_capped: true, type_counts: { string: 1186 }, expected_min: null, expected_max: null, out_of_range_count: 0 },
        { ordinal_no: 3, source_name: 'api_key', normalized_name: 'api_key', inferred_type: 'string', column_role: 'feature', nullable: false, sensitivity: 'secret', missing_count: 0, missing_ratio: 0, distinct_count_lower_bound: 3, distinct_count_capped: false, type_counts: { string: 1200 }, expected_min: null, expected_max: null, out_of_range_count: 0 },
      ],
      findings: [
        { id: XF1, finding_type: 'secret', severity: 'critical', column_name: 'api_key', occurrence_count: 3, status: extSecretResolved ? 'false_positive' : 'open', code: 'secret.api_key', title: 'Похожие на API-ключи значения', acceptable: false, blocking: !extSecretResolved,
          resolution: extSecretResolved ? { decision: 'false_positive', rationale: 'Синтетические тестовые токены', decided_by: U, decided_at: T0 } : null },
        { id: XF2, finding_type: 'duplicate', severity: 'warning', column_name: null, occurrence_count: 2, status: 'open', code: 'quality.duplicate_rows', title: 'Дублирующиеся строки', acceptable: true, blocking: false, resolution: null },
      ],
    });
  };
  let importState: 'uploaded' | 'validated' | 'committed' = 'uploaded';
  let llmPolls = 0;
  const llmAccepted: unknown[] = [];
  const importReport = {
    status: 'valid',
    schema_version: '1.0',
    summary: { business_services: 2, components: 8, dependencies: 8, service_components: 0, redundancy_groups: 0, provenance: 0, errors: 0, warnings: 1 },
    issues: [{ code: 'component.capacity_missing', severity: 'warning', message: 'Capacity is not set', entity_type: 'component', entity_key: 'erp', field_name: 'capacity' }],
  };
  const violations: string[] = [];
  const seen: string[] = [];
  // новый запуск: тело POST и число опросов GET /simulation-runs/{NEW_RUN}
  let created: { scenario_version_id: string; control_set_id?: string | null; master_seed: number; iterations?: number | null } | null = null;
  let newRunPolls = 0;
  const runBodies: unknown[] = [];
  const runResponse = (value: ReturnType<typeof run>) => opts.runModelId ? { ...value, model_id: opts.runModelId } : value;
  const newRunState = () => {
    const mode = opts.newRun ?? 'complete';
    const status = mode === 'running' ? 'running' : mode === 'fail' ? (newRunPolls > 1 ? 'failed' : 'running') : newRunPolls > 2 ? 'completed' : 'running';
    // без POST (консольный smoke открывает запуск напрямую) — запуск с мерами; после POST — как в теле запроса
    const base = run(NEW_RUN, created ? (created.control_set_id ?? null) : CS, status, created?.scenario_version_id ?? SV, '2026-11-07T10:00:00Z');
    const iterations = created?.iterations ?? 200;
    return fx('RunRead', {
      ...base,
      master_seed: created?.master_seed ?? 9090,
      iteration_count: iterations,
      iterations_completed: status === 'completed' ? iterations : Math.round(iterations * 0.4),
      phase: status === 'running' ? 'simulating' : base.phase,
      error: status === 'failed' ? { code: 'simulation.worker_failed', detail: 'Расчёт прерван: превышено время выполнения' } : null,
    });
  };
  if (loggedIn) await pg.context().addCookies([{ name: 'aegis_csrf', value: 'csrf-1', url: 'http://localhost:4173' }]);

  await pg.route('**/api/v1/**', async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const m = req.method();
    const p = url.pathname.replace('/api/v1', '');
    const raw = req.postData();
    const ctype = req.headers()['content-type'] ?? '';
    const body = raw && ctype.includes('json') ? JSON.parse(raw) : undefined;
    let form: Record<string, number> | undefined;
    if (ctype.includes('multipart/form-data')) {
      form = {};
      const text = req.postDataBuffer()?.toString('latin1') ?? '';
      for (const mm of text.matchAll(/Content-Disposition: form-data; name="([^"]+)"/g)) form[mm[1]] = (form[mm[1]] ?? 0) + 1;
    }
    const check = validateRequest(spec, { method: m, url: url.pathname + url.search, headers: new Headers(req.headers()), body, form });
    violations.push(...check.errors.map((e) => `${m} ${url.pathname}: ${e}`));
    if (check.match) seen.push(`${check.match.method} ${check.match.template}`);
    if (m !== 'GET' && p !== '/auth/login' && req.headers()['x-csrf-token'] !== 'csrf-1') violations.push(`${m} ${p}: нет X-CSRF-Token`);

    if (p === '/auth/me') return loggedIn ? json(route, USERS[me]) : json(route, { status: 401, title: 'Unauthorized' }, 401);
    if (p === '/auth/login') {
      if (body.password !== 'secret') return json(route, { status: 401, title: 'Unauthorized', code: 'auth.invalid' }, 401);
      loggedIn = true;
      await pg.context().addCookies([{ name: 'aegis_csrf', value: 'csrf-1', url: url.origin }]);
      return route.fulfill({ status: 204 });
    }
    if (p === '/auth/logout') { loggedIn = false; return route.fulfill({ status: 204 }); }
    // Системные ответы — как у реального backend (routers/operations.py, api_contract.py): ready + available,
    // замороженный контракт 1.0 · frozen, API 0.16.2-working. Не подменять на «удобные» значения.
    if (p === '/health/ready') return json(route, fx('ReadyResponse', { status: 'ready', database: 'available' }));
    if (p === '/health/live') return json(route, fx('LiveResponse', { status: 'alive' }));
    if (p === '/api-contract') return json(route, fx('ApiContractResponse', { version: '1.0', status: 'frozen', openapi_url: '/api/openapi.json' }));
    if (p === '/simulation-capabilities') return json(route, { modes: ['deterministic', 'monte_carlo'], max_iterations: 5000, max_steps: 100 });
    if (p === '/version') return json(route, fx('VersionResponse', { name: 'aegis', version: '0.16.2-working', document_status: 'working', environment: 'test', checked_at: T0 }));
    const riskItems = (opts.risksEmpty ? [] : risks)
    .map((r) => (opts.longTitles && r.id === RID(2) ? { ...r, title: opts.longTitles } : r))
    .map((r) => (opts.financial && (r.id === RID(1) || r.id === RID(2)) ? { ...r, financial: riskFinancial(r.id === RID(1) ? 1 : 2) } : r));
  // --- FIN-1.0 (0.23.0): параметры сервисов и наборов мер, оценка риска ---
  const finRows = [FIN_S1, FIN_S2].map((id, i) => fx('BusinessServiceFinancialsRead', {
    service_id: id, external_key: i ? 'svc-mail' : 'svc-erp', name: i ? 'Корпоративная почта' : 'Учёт и расчёты (ERP)', rto_target_minutes: i ? 240 : 60, currency: 'KZT',
    revenue_loss_per_hour_kzt: i ? null : '1500000.00', data_loss_cost_per_hour_kzt: null, incident_fixed_cost_kzt: i ? null : '2000000.00', rto_breach_penalty_kzt: i ? null : '5000000.00',
    is_synthetic: !i, row_version: i ? null : 3, updated_by: i ? null : U, updated_at: i ? null : T0,
  }));
  if (p === `/models/${M}/business-services/financials` && m === 'GET') return json(route, fx('BusinessServiceFinancialsPage', { items: finRows, total: finRows.length }));
  const finPut = new RegExp(`^/models/${M}/business-services/([0-9a-f-]+)/financials$`).exec(p);
  if (finPut && m === 'PUT') {
    finPuts.push({ service: finPut[1], body });
    if (opts.finConflict) return json(route, { status: 409, title: 'Conflict', code: 'financials.row_version_conflict', detail: 'row_version mismatch', correlation_id: 'corr-fin-409' }, 409);
    const base = finRows.find((x) => x.service_id === finPut[1]);
    if (!base) return json(route, { status: 404, title: 'Not Found' }, 404);
    return json(route, fx('BusinessServiceFinancialsRead', { ...base, ...finBody(body), row_version: (body.expected_row_version ?? 0) + 1, updated_by: U, updated_at: T0 }));
  }
  const csFin = { control_set_id: CS, model_id: M, currency: 'KZT', implementation_cost_kzt: '12000000.00', annual_maintenance_kzt: '3000000.00', is_synthetic: true, row_version: 1, updated_by: U, updated_at: T0 };
  if (p === `/control-sets/${CS}/financials` && m === 'GET') return json(route, fx('ControlSetFinancialsRead', csFin));
  if (p === `/control-sets/${CS}/financials` && m === 'PUT') {
    finPuts.push({ service: `control-set:${CS}`, body });
    if (opts.finConflict) return json(route, { status: 409, title: 'Conflict', code: 'financials.row_version_conflict', detail: 'row_version mismatch' }, 409);
    return json(route, fx('ControlSetFinancialsRead', { ...csFin, ...finBody(body), row_version: (body.expected_row_version ?? 0) + 1 }));
  }
  const assessPost = /^\/risks\/([0-9a-f-]+)\/assessments$/.exec(p);
  if (assessPost && m === 'POST') {
    assessBodies.push(body);
    return json(route, fx('AssessmentRead', {
      id: AID(90), risk_id: assessPost[1], method_version: '1.0', likelihood: body.likelihood, impact: body.impact, inherent_score: body.likelihood * body.impact, inherent_band: 'high',
      residual_likelihood: body.residual_likelihood ?? null, residual_impact: body.residual_impact ?? null, residual_score: null, residual_band: null, rationale: body.rationale ?? null,
      annual_frequency: body.annual_frequency ?? null, residual_annual_frequency: body.residual_annual_frequency ?? null, checksum: 'a'.repeat(8), assessed_by: U, assessed_at: T0,
    }), 201);
  }
    if (p === '/risks' && m === 'GET') return json(route, fx('RiskPage', { ...page('RiskPage', riskItems), total: opts.risksTotal ?? riskItems.length }));
    const riskPath = /^\/risks\/([0-9a-f-]+)(\/assessments|\/actions)?$/.exec(p);
    if (riskPath && m === 'GET') {
      const [, id, sub] = riskPath;
      const r = riskItems.find((x) => x.id === id);
      if (!r) return json(route, { status: 404, title: 'Risk not found', code: 'risk.not_found', detail: 'Risk does not exist' }, 404);
      if (sub === '/assessments') return json(route, fx('AssessmentPage', { items: assessments[id] ?? [], total: (assessments[id] ?? []).length }));
      const acts = (actions[id] ?? []).map((a) => (opts.longTitles ? { ...(a as object), title: `${(a as { title: string }).title}: ${opts.longTitles}` } : a));
      if (sub === '/actions') return json(route, fx('ActionPage', { items: acts, total: acts.length }));
      return json(route, r, 200, { ETag: `"risk-${id.slice(-2)}"` });
    }
    if (p === '/risk-dashboard') return json(route, riskDashboard);
    if (p === '/models') return json(route, page('aegis_nexus__routers__infrastructure__ModelPage', [model, model2]));
    if (p === `/models/${M}`) return json(route, opts.modelArchived ? { ...model, status: 'archived' } : model, 200, { ETag: '"m-v3"' });
    // M2 на проверке (validating): как backend — модель читают роли с draft_model:read, состав — с infrastructure_draft:manage
    const roles: readonly string[] = USERS[me].roles;
    const draftRead = roles.some((r) => r === 'Admin' || r === 'Modeler' || r === 'Analyst');
    const draftManage = roles.some((r) => r === 'Admin' || r === 'Modeler');
    if (p === `/models/${M2}`) {
      if (!draftRead) return json(route, { status: 403, title: 'Permission denied', code: 'auth.forbidden', detail: 'The requested action is not permitted' }, 403);
      return json(route, model2, 200, { ETag: '"m2-v1"' });
    }
    if (p === `/models/${M2}/components` && !draftManage) {
      return json(route, { status: 403, title: 'Permission denied', code: 'auth.forbidden', detail: 'The requested action is not permitted' }, 403);
    }
    if (p === `/models/${M}/archive`) return json(route, { status: 409, title: 'Conflict', code: 'model.etag_mismatch', detail: 'Model was modified', correlation_id: 'corr-409' }, 409);
    if (p === `/models/${M}/components`) return json(route, page('ComponentPage', components));
    // 0.20.0 (issue #83): источник актива — «База данных» из внешнего набора, остальные — ручной ввод
    if (p.startsWith(`/models/${M}/components/`) && p.endsWith('/provenance')) {
      const fromDataset = p.includes(byKey('db'));
      return json(route, fx('ComponentProvenancePage', { items: [fromDataset
        ? { source_type: 'csv', source_ref: `external-dataset-version:${DATASET_SOURCE_VERSION};sha256:${DATASET_SOURCE_SHA}`, observed_at: T0, confidence: '1', verification_status: 'reviewed', verified_by_role: null, field_name: null, note: 'Dataset version v1', source_dataset_version_id: DATASET_SOURCE_VERSION, source_sha256: DATASET_SOURCE_SHA }
        : { source_type: 'manual', source_ref: null, observed_at: T0, confidence: '0.8', verification_status: 'unverified', verified_by_role: null, field_name: null, note: null, source_dataset_version_id: null, source_sha256: null }] }));
    }
    if (p === `/models/${M}/dependencies`) return json(route, page('DependencyPage', dependencies));
    // 0.22.0: бизнес-сервисы модели с активами
    if (p === `/models/${M}/business-services`) {
      return json(route, page('BusinessServicePage', [
        fx('BusinessServiceRead', { id: '45454545-4545-4545-8545-454545454501', model_id: M, external_key: 'svc-erp', name: 'Учёт и расчёты (ERP)', criticality: 'critical', rto_target_minutes: 60, rpo_target_minutes: 15,
          components: [{ component_id: byKey('erp'), mandatory: true, weight: '1' }, { component_id: byKey('db'), mandatory: true, weight: '0.9' }] }),
        fx('BusinessServiceRead', { id: '45454545-4545-4545-8545-454545454502', model_id: M, external_key: 'svc-mail', name: 'Корпоративная почта', criticality: 'medium', rto_target_minutes: 240, rpo_target_minutes: 60,
          components: [{ component_id: byKey('mail'), mandatory: true, weight: '1' }] }),
      ]));
    }
    if (p.startsWith(`/models/${M2}/`)) return json(route, page(p.endsWith('components') ? 'ComponentPage' : 'DependencyPage', []));
    // --- scenario / parameter set editors ---
    if (p === '/scenarios' && m === 'POST') {
      return json(route, fx('ScenarioVersionRead', { scenario_id: svid(90), version_id: svid(91), organization_id: ORG, model_id: body.model_id, name: body.name, description: body.description ?? null, version_no: 1, status: 'draft', validation_status: 'pending', checksum: null, created_at: T0, published_at: null }), 201, { ETag: '"sc-draft"' });
    }
    if (p === `/scenarios/${svid(90)}/versions/${svid(91)}/publish`) {
      if (req.headers()['if-match'] !== '"sc-draft"') return json(route, { status: 428, title: 'If-Match required', code: 'resource.precondition_required' }, 428);
      return json(route, fx('ScenarioVersionRead', { scenario_id: svid(90), version_id: svid(91), organization_id: ORG, model_id: M, name: 'Новый сценарий', description: null, version_no: 1, status: 'published', validation_status: 'synthetic_only', checksum: 'sc1', created_at: T0, published_at: T0 }), 200, { ETag: '"sc-pub"' });
    }
    if (p === '/parameter-sets' && m === 'POST') {
      return json(route, fx('ParameterSetRead', { id: '66666666-6666-4666-8666-666666666699', organization_id: ORG, model_id: body.model_id, name: body.name, version_no: 1, mode: body.mode, max_steps: body.max_steps, step_duration_minutes: String(body.step_duration_minutes ?? 60), monte_carlo_iterations: body.monte_carlo_iterations, parameters: body.parameters, checksum: null, status: 'draft', created_at: T0, published_at: null }), 201, { ETag: '"ps-draft"' });
    }
    if (p === '/parameter-sets/66666666-6666-4666-8666-666666666699/publish') {
      if (req.headers()['if-match'] !== '"ps-draft"') return json(route, { status: 428, title: 'If-Match required' }, 428);
      return json(route, fx('ParameterSetRead', { ...pset, id: '66666666-6666-4666-8666-666666666699', name: 'MC 500' }), 200, { ETag: '"ps-pub"' });
    }
    // 0.22.0: состав опубликованной версии сценария — атака начинается с межсетевого экрана
    const scenarioVersionPath = /^\/scenarios\/([0-9a-f-]+)\/versions\/([0-9a-f-]+)$/.exec(p);
    if (scenarioVersionPath && m === 'GET') {
      const sv = scenarios.find((x) => x.scenario_id === scenarioVersionPath[1] && x.version_id === scenarioVersionPath[2]);
      if (!sv) return json(route, { status: 404, title: 'Scenario not found', code: 'scenario.not_found', detail: 'The requested published scenario version was not found' }, 404);
      return json(route, fx('ScenarioVersionDetail', { ...sv,
        seeds: [{ component_id: byKey('fw'), initial_state: 'failed', start_step: 0, initial_failure_probability: '0.6' }],
        recoveries: [{ component_id: byKey('fw'), recovery_start_delay_steps: 2, recovery_time_steps: 3 }],
        common_cause_events: [] }));
    }
    if (p === '/scenarios') return json(route, page('ScenarioVersionPage', scenarios));
    if (p === '/parameter-sets') return json(route, page('ParameterSetPage', [pset]));
    // --- protective controls / control sets ---
    if (p === '/protective-controls' && m === 'POST') {
      return json(route, fx('ProtectiveControlRead', { id: PCID, organization_id: ORG, name: body.name, control_type: body.control_type, version_no: 1, status: 'draft', description: body.description ?? null, checksum: null, created_at: T0, published_at: null }), 201, { ETag: '"pc-draft"' });
    }
    if (p === `/protective-controls/${PCID}/publish`) {
      if (req.headers()['if-match'] !== '"pc-draft"') return json(route, { status: 428, title: 'If-Match required' }, 428);
      return json(route, fx('ProtectiveControlRead', { id: PCID, organization_id: ORG, name: 'EDR', control_type: 'endpoint', version_no: 1, status: 'published', description: null, checksum: 'pc1', created_at: T0, published_at: T0 }), 200, { ETag: '"pc-pub"' });
    }
    if (p === '/control-sets' && m === 'POST') {
      return json(route, fx('ControlSetRead', { id: CS_NEW, organization_id: ORG, model_id: body.model_id, name: body.name, version_no: 1, status: 'draft', checksum: null, effect_count: body.effects.length, created_at: T0, published_at: null }), 201, { ETag: '"cs-draft"' });
    }
    if (p === `/control-sets/${CS_NEW}/publish`) {
      if (req.headers()['if-match'] !== '"cs-draft"') return json(route, { status: 428, title: 'If-Match required' }, 428);
      return json(route, fx('ControlSetRead', { id: CS_NEW, organization_id: ORG, model_id: M, name: 'EDR set', version_no: 1, status: 'published', checksum: 'cs1', effect_count: 1, created_at: T0, published_at: T0 }), 200, { ETag: '"cs-pub"' });
    }
    if (p === '/control-sets') return json(route, page('ControlSetPage', [cset]));
    // 0.22.0: меры защиты и эффекты набора
    if (p === '/protective-controls' && m === 'GET') {
      return json(route, page('ProtectiveControlPage', [fx('ProtectiveControlRead', { id: PCID, organization_id: ORG, name: 'EDR на серверах', control_type: 'preventive', version_no: 1, status: 'published', description: 'Обнаружение и блокировка на серверах', checksum: 'pc1', created_at: T0, published_at: T0 })]));
    }
    if (p === `/control-sets/${CS}/effects`) {
      return json(route, fx('ControlEffectPage', { total: 1, items: [{ protective_control_id: PCID, target_type: 'component', target_id: byKey('fw'), parameter_name: 'failure_probability_multiplier', multiplier: '0.5' }] }));
    }
    if (p === '/simulation-runs' && m === 'POST') {
      runBodies.push(body);
      if (opts.launchError) {
        const e = opts.launchError;
        return route.fulfill({ status: e.status, contentType: 'application/problem+json', body: JSON.stringify({ status: e.status, title: 'Rejected', code: e.code, detail: e.detail, correlation_id: 'corr-launch' }) });
      }
      created = body;
      newRunPolls = 0;
      return json(route, fx('RunAccepted', { run_id: NEW_RUN, status: 'queued', status_url: `/api/v1/simulation-runs/${NEW_RUN}`, result_url: `/api/v1/simulation-runs/${NEW_RUN}/result`, correlation_id: 'c-run' }), 202);
    }
    if (p === '/simulation-runs') {
      const shown = opts.runIdsOnly ? runs.filter((r) => opts.runIdsOnly!.includes(r.id)) : runs;
      const items = created ? [newRunState(), ...shown.map(runResponse)] : shown.map(runResponse);
      return json(route, fx('RunPage', { ...page('RunPage', items), total: opts.runsTotal ?? items.length }));
    }
    if (p === `/simulation-runs/${NEW_RUN}`) {
      newRunPolls++;
      return json(route, newRunState());
    }
    if (p === `/simulation-runs/${NEW_RUN}/result`) return json(route, result(70));
    for (const r of runs) if (p === `/simulation-runs/${r.id}`) return json(route, runResponse(r));
    if (p === `/simulation-runs/${B}/result`) return json(route, { ...result(80, opts.runResultWithRecovering), ...(opts.financial ? { financial: finDeterministic() } : {}) });
    if (p === `/simulation-runs/${T}/result`) return json(route, { ...result(60), ...(opts.financial ? { financial: finMonteCarlo() } : {}) });
    if (p.endsWith('/cascade-trace')) return json(route, trace);
    if (p === `/simulation-runs/${B}/export`) return route.fulfill({ status: 200, contentType: 'text/csv', body: 'a,b\r\n1,2\r\n', headers: { 'Content-Disposition': `attachment; filename="run-${B}.csv"` } });
    if (p === '/simulation-comparisons') {
      comparisonBodies.push(body);
      if (opts.riskNotAssessed && body.risk_id) return json(route, { status: 409, title: 'Conflict', code: 'comparison.risk_not_assessed', detail: 'The risk has no assessment' }, 409);
      return json(route, { baseline_impact_score: 80, treated_impact_score: 60, absolute_reduction: 20, relative_reduction_percent: 25, paired: true, ...(opts.financial ? { financial: comparisonFinancial(body) } : {}) });
    }
    if (p === '/simulation-comparisons/export') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}', headers: { 'Content-Disposition': 'attachment; filename="comparison.json"' } });
    // --- external datasets (V14) ---
    if (p === '/ml/external-datasets/uploads' && m === 'POST') { extUploaded = true; return json(route, extAsset(), 201); }
    if (p === '/ml/external-datasets/uploads' && m === 'GET') {
      const st = url.searchParams.get('status');
      const limit = Number(url.searchParams.get('limit') ?? 50);
      const offset = Number(url.searchParams.get('offset') ?? 0);
      let all = [...(extUploaded ? [extAsset()] : []), ...registry];
      if (url.searchParams.get('sort') === 'oldest') all = all.reverse();
      if (st) all = all.filter((a) => a.status === st);
      return json(route, fx('ExternalDatasetAssetPage', { items: all.slice(offset, offset + limit), total: all.length, limit, offset }));
    }
    if (p === `/ml/external-datasets/uploads/${XB}/profiles`) return json(route, [xbVersion()]);
    // --- V14.6a external training (eligibility + mapping; обучение отключено) ---
    if (p === `/ml/external-datasets/uploads/${XS}`) return json(route, fx('ExternalDatasetAssetRead', { id: XS, original_filename: 'scenario_dataset.csv', asset_format: 'csv', declared_media_type: 'text/csv', detected_media_type: 'text/csv', byte_size: 4096, sha256: 'c'.repeat(64), status: 'approved', created_at: T0 }));
    if (p === `/ml/external-datasets/uploads/${XS}/validation-jobs`) return json(route, reprofileJob ? [fx('ExternalDatasetValidationJobRead', reprofileJob)] : []);
    if (p === `/ml/external-datasets/versions/${XSV}/reprofiling-jobs` && m === 'POST') {
      reprofileJob = {
        id: XSV.replace(/51$/, '60'), asset_id: XS, dataset_name: body.dataset_name, target_column: body.target_column,
        status: 'queued', profiler_version: 'external-profiler-2.0', max_rows: 500000, outcome: null, failure_code: null,
        dataset_version_id: null, based_on_version_id: XSV, training_eligible: false, created_at: T0, started_at: null, completed_at: null,
      };
      return json(route, fx('ExternalDatasetValidationJobRead', reprofileJob), 202, { Location: `/api/v1/ml/external-datasets/validation-jobs/${reprofileJob.id}` });
    }
    if (p === `/ml/external-datasets/uploads/${XS}/profiles`) return json(route, [scenarioVersion()]);
    if (p === `/ml/external-datasets/versions/${XSV}`) return json(route, scenarioVersion());
    // 0.20.0 (issue #83): проверки набора для модели инфраструктуры — у мока нет учётной записи с правом
    if (p.startsWith('/ml/external-datasets/versions/') && p.endsWith('/infrastructure-readiness')) {
      const version = p.split('/')[4];
      return json(route, fx('InfrastructureReadinessRead', {
        purpose: 'infrastructure_model', records_schema: 'infrastructure-records-1.0', dataset_version_id: version,
        source_sha256: DATASET_SOURCE_SHA, records: null, ready: false, granted: false, can_import: false,
        checks: (['schema', 'file_sha256', 'provenance', 'usage_rights', 'privacy_findings', 'organization'] as const)
          .map((code) => ({ code, passed: code !== 'schema', reasons: code === 'schema' ? ['infrastructure_dataset.schema_invalid'] : [] })),
      }));
    }
    if (p === `/ml/external-datasets/versions/${XSV}/provenance`) return json(route, { status: 404, title: 'Provenance not recorded', code: 'ml.dataset.provenance_not_found' }, 404);
    if (p === `/ml/external-datasets/versions/${XSV}/review-history`) {
      return json(route, fx('ExternalDatasetReviewHistoryRead', {
        submission: { id: XSV.replace(/51$/, '53'), dataset_version_id: XSV, submitted_by: U2, profile_checksum: 'f'.repeat(64), status: 'approved', submitted_at: T0, decided_at: T0 },
        decisions: [
          { id: XSV.replace(/51$/, '54'), decision: 'approved', decided_by: U, decided_at: T0, profile_checksum: 'f'.repeat(64) },
          { id: XSV.replace(/51$/, '55'), decision: 'approved', decided_by: U3, decided_at: T0, profile_checksum: 'f'.repeat(64) },
        ],
      }));
    }
    if (p === `/ml/external-training/dataset-versions/${XSV}/training-eligibility`) {
      const blockers = scenarioTarget === null ? [{ code: 'policy.target_not_profiled' }] : [];
      return json(route, fx('ExternalTrainingEligibilityRead', { dataset_version_id: XSV, evaluated_at: T0, rule_version: 'v14.6a-1', eligible: blockers.length === 0, blockers, approved_mapping: null, training_enabled: false, experimental_training_enabled: false }));
    }
    if (p === `/ml/external-training/dataset-versions/${XSV}/mappings` && m === 'POST') {
      fmMapping = {
        id: FMID, dataset_version_id: XSV, version_no: 1, based_on_mapping_id: null, status: 'draft', row_version: 1,
        feature_schema_version: body.feature_schema_version, split_strategy: body.split.strategy, target_column: body.target.column,
        target_kind: body.target.kind, positive_label: body.target.positive_label ?? null,
        mapping_document: { ...body, dataset_version_id: XSV, profile_checksum: 'f'.repeat(64) },
        mapping_checksum: '1'.repeat(64), profile_checksum: 'f'.repeat(64), provenance_checksum: null, policy_snapshot: null, policy_snapshot_checksum: null,
        created_by: USERS[me].id, created_at: T0, updated_at: T0, submitted_by: null, submitted_at: null, decided_at: null,
        superseded_by: null, superseded_at: null, revoked_at: null, revoked_by: null, approval_mode: 'two_person', holder_approved_by: null,
        approvals_required: 2, approvals_count: 0, decisions: [],
      };
      return json(route, fmRead(), 201, { ETag: '"fm-1"', Location: `/api/v1/ml/external-training/mappings/${FMID}` });
    }
    if (p === `/ml/external-training/dataset-versions/${XSV}/mappings`) {
      return json(route, fx('FeatureMappingPage', { items: fmMapping ? [fmSummary()] : [], total: fmMapping ? 1 : 0, limit: 50, offset: 0 }));
    }
    if (p === `/ml/external-training/mappings/${FMID}` && fmMapping) return json(route, fmRead(), 200, { ETag: '"fm-1"' });
    // 0.21.0 (issue #93): у мока нет держателя права experimental_ml и нет экспериментальных прогонов
    if (p.startsWith('/ml/external-training/dataset-versions/') && p.endsWith('/experimental-readiness')) {
      return json(route, fx('ExperimentalReadinessRead', {
        dataset_version_id: p.split('/')[4], purpose: 'experimental_ml', label: 'Эксперимент · внешние данные · не проверено',
        granted: false, experimental_training_enabled: false, eligible: false, blockers: [{ code: 'policy.provenance_missing' }],
        approved_mapping_id: null, preparation_id: null, preparation_status: null, can_create_mapping: false, can_prepare: false, can_train: false,
      }));
    }
    if (p.startsWith('/ml/external-training/dataset-versions/') && p.endsWith('/training-runs') && m === 'GET') {
      return json(route, fx('ExperimentalTrainingRunPage', { items: [], total: 0, limit: 20, offset: 0 }));
    }
    if (/^\/ml\/external-training\/dataset-versions\/[0-9a-f-]+\/preparations$/.test(p) && m === 'GET' && !p.includes(XSV)) {
      return json(route, fx('PrepJobPage', { items: [], total: 0, limit: 50, offset: 0 }));
    }
    if (p === `/ml/external-training/dataset-versions/${XSV}/preparations` && m === 'GET') {
      return json(route, fx('PrepJobPage', { items: [], total: 0, limit: 50, offset: 0 }));
    }
    if (/^\/ml\/external-datasets\/uploads\/[0-9a-f-]+\/profiles$/.test(p) && !p.includes(XA)) return json(route, []);
    if (p === `/ml/external-datasets/versions/${XBV}/review-history`) {
      return json(route, fx('ExternalDatasetReviewHistoryRead', {
        submission: { id: XBV.replace(/11$/, '12'), dataset_version_id: XBV, submitted_by: U, profile_checksum: 'd'.repeat(64), status: 'approved', submitted_at: T0, decided_at: T0 },
        decisions: [
          { id: XBV.replace(/11$/, '13'), decision: 'approved', decided_by: U2, decided_at: T0, profile_checksum: 'd'.repeat(64) },
          { id: XBV.replace(/11$/, '14'), decision: 'approved', decided_by: U3, decided_at: '2026-11-04T09:00:00Z', profile_checksum: 'd'.repeat(64) },
        ],
      }));
    }
    if (p === `/ml/external-datasets/versions/${XV}/review-history`) return json(route, extHistory());
    if (p === `/ml/external-datasets/versions/${XV}/review-submission` && m === 'POST') {
      const v = extVersion();
      if (USERS[me].id !== U) return json(route, { status: 403, title: 'Submission forbidden', code: 'ml.dataset.review.submit_forbidden', detail: 'Only the dataset version creator may submit it for review' }, 403);
      if (extSubmission || v.policy.blockers.length) return json(route, { status: 409, title: 'Dataset policy violation', code: 'ml.dataset.policy_violation', detail: 'dataset version has unresolved blocking conditions' }, 409);
      extSubmission = { id: XV.replace(/02$/, '20'), dataset_version_id: XV, submitted_by: U, profile_checksum: v.profile_checksum as string, status: 'pending', submitted_at: '2026-11-10T08:00:00Z', decided_at: null };
      return json(route, extHistory(), 201);
    }
    if (p === `/ml/external-datasets/versions/${XV}/review-decisions` && m === 'POST') {
      const who = USERS[me].id;
      if (!extSubmission || extSubmission.status !== 'pending') return json(route, { status: 409, title: 'Dataset policy violation', code: 'ml.dataset.policy_violation', detail: 'dataset review is no longer pending' }, 409);
      if (who === extSubmission.submitted_by) return json(route, { status: 409, title: 'Dataset policy violation', code: 'ml.dataset.policy_violation', detail: 'the dataset uploader or submitter cannot review their own version' }, 409);
      if (extVotes.some((d) => d.decided_by === who)) return json(route, { status: 409, title: 'Duplicate review vote', code: 'ml.dataset.review.duplicate_vote', detail: 'This reviewer has already voted on this dataset version' }, 409);
      const at = `2026-11-10T0${8 + extVotes.length + 1}:00:00Z`;
      extVotes.push({ id: XV.replace(/02$/, `3${extVotes.length}`), decision: body.decision, decided_by: who, decided_at: at, profile_checksum: extSubmission.profile_checksum });
      if (body.decision === 'rejected') extSubmission = { ...extSubmission, status: 'rejected', decided_at: at };
      else if (extVotes.filter((d) => d.decision === 'approved').length >= 2) extSubmission = { ...extSubmission, status: 'approved', decided_at: at };
      return json(route, extHistory(), 201);
    }
    if (p === `/ml/external-datasets/uploads/${XA}`) return json(route, extAsset());
    if (p === `/ml/external-datasets/uploads/${XA}/validation-jobs` && m === 'POST') { extJob = 'running'; return json(route, extJobRead(), 202); }
    if (p === `/ml/external-datasets/uploads/${XA}/validation-jobs`) {
      if (extJob === 'running' && ++extJobPolls >= 2) extJob = 'completed';
      return json(route, extJob === 'none' ? [] : [extJobRead()]);
    }
    if (p === `/ml/external-datasets/uploads/${XA}/profiles`) return json(route, extJob === 'completed' ? [extVersion()] : []);
    if (p === `/ml/external-datasets/versions/${XV}`) return json(route, extVersion());
    if (p === `/ml/external-datasets/versions/${XV}/findings/${XF1}/resolution`) { extSecretResolved = true; return json(route, extVersion(), 201); }
    if (p === `/ml/external-datasets/versions/${XV}/provenance` && m === 'POST') {
      extProvenance = fx('ExternalDatasetProvenanceRead', { ...body, source_uri: body.source_uri ?? null, retention_until: body.retention_until ?? null, recorded_by: U, recorded_at: T0 });
      return json(route, extProvenance, 201);
    }
    if (p === `/ml/external-datasets/versions/${XV}/provenance`) {
      return extProvenance ? json(route, extProvenance) : json(route, { status: 404, title: 'Provenance not recorded', code: 'ml.dataset.provenance_not_found' }, 404);
    }
    if (p === '/ml/external-datasets/detector-rules') {
      return json(route, [
        fx('ExternalDatasetDetectorRuleRead', { code: 'secret.api_key', finding_type: 'secret', severity: 'critical', title: 'API-ключи и токены', acceptable: false }),
        fx('ExternalDatasetDetectorRuleRead', { code: 'quality.duplicate_rows', finding_type: 'duplicate', severity: 'warning', title: 'Дублирующиеся строки', acceptable: true }),
      ]);
    }
    if (p === '/ml-capabilities') return json(route, { algorithm: 'ridge-regression-local-1.0', synthetic_only: true, local_execution: true });
    if (p === '/ml/datasets' && m === 'POST') return json(route, dataset, 201);
    if (p === '/ml/datasets') return json(route, fx('DatasetPage', { items: [dataset], total: 1 }));
    if (p === '/ml/models/train') return json(route, mlModel('draft'), 201);
    if (p === `/ml/models/${ML}/publish`) { mlStatus = 'published'; return json(route, mlModel('published')); }
    if (p === '/ml/models') return json(route, fx('aegis_nexus__routers__ml__ModelPage', { items: [mlModel(mlStatus)], total: 1 }));
    if (p === `/ml/models/${ML}/predictions`) {
      return json(route, fx('PredictionRead', { id: '12121212-1212-4212-8212-121212121212', model_id: ML, run_id: body.run_id, predicted_impact_score: 71.3, risk_band: 'high', validation_status: 'valid', feature_checksum: 'f1', prediction_checksum: 'p1', created_at: T0 }), 201);
    }
    // --- imports: AI draft (async job) ---
    if (p === '/imports/llm-draft' && m === 'POST') {
      llmPolls = 0;
      return json(route, fx('LlmDraftJobAccepted', { job_id: LLM_JOB, status: 'queued', status_url: `/api/v1/imports/llm-draft/${LLM_JOB}` }), 202);
    }
    if (p === `/imports/llm-draft/${LLM_JOB}` && m === 'GET') {
      llmPolls += 1;
      if (llmPolls < 2) return json(route, fx('LlmDraftJobRead', { job_id: LLM_JOB, status: 'running', ai_generated: true, created_at: T0, started_at: T0, finished_at: null, result: null, error: null }));
      return json(route, fx('LlmDraftJobRead', {
        job_id: LLM_JOB, status: 'succeeded', ai_generated: true, created_at: T0, started_at: T0, finished_at: T0, error: null,
        result: {
          ai_generated: true, llm_model: 'qwen2.5:7b-instruct', input_sha256: 'a'.repeat(64),
          counts: { components: 3, dependencies: 2 }, warnings: [], defaults_applied: [],
          validation: { status: 'valid' },
          draft: {
            schema_version: '1.0',
            components: [
              { external_key: 'gw', name: 'Платёжный шлюз', component_type: 'gateway', criticality: 'critical' },
              { external_key: 'proc', name: 'Процессинг', component_type: 'application', criticality: 'critical' },
              { external_key: 'db', name: 'БД процессинга', component_type: 'database', criticality: 'high' },
            ],
            dependencies: [
              { provider_id: 'proc', dependent_id: 'gw', dependency_type: 'hard' },
              { provider_id: 'proc', dependent_id: 'db', dependency_type: 'data' },
            ],
          },
        },
      }));
    }
    if (p === `/imports/llm-draft/${LLM_JOB}/accept` && m === 'POST') {
      llmAccepted.push(body);
      return json(route, fx('LlmDraftAccepted', { job_id: LLM_JOB, import_id: IMP, accepted: true }));
    }
    // --- imports ---
    if (p === '/imports' && m === 'POST') {
      importState = 'uploaded';
      return json(route, fx('ImportUploaded', { import_id: IMP, format: 'json', status: 'uploaded', size_bytes: 2048, content_sha256: 'e'.repeat(64), validate_url: `/api/v1/imports/${IMP}/validate`, preview_url: `/api/v1/imports/${IMP}/preview` }), 201);
    }
    if (p === `/imports/${IMP}/validate`) {
      importState = 'validated';
      return json(route, fx('ImportValidationAccepted', { import_id: IMP, status: 'validated', validation_status: 'valid', preview_url: `/api/v1/imports/${IMP}/preview`, issue_count: 1 }), 202);
    }
    if (p === `/imports/${IMP}/preview`) {
      return json(route, fx('ImportPreview', {
        import_id: IMP, status: importState, format: 'json', original_filename: 'infra.json', size_bytes: 2048, content_sha256: 'e'.repeat(64),
        validation_report: importState === 'uploaded' ? null : importReport, committed_model_id: importState === 'committed' ? IMPORTED_MODEL : null,
      }));
    }
    if (p === `/imports/${IMP}/commit`) {
      importState = 'committed';
      return json(route, fx('ImportCommitted', { import_id: IMP, model_id: IMPORTED_MODEL, model_status: 'draft', model_url: `/api/v1/models/${IMPORTED_MODEL}` }), 201);
    }
    return json(route, { status: 404, title: 'Not Found' }, 404);
  });
  /** Сменить текущего пользователя (/auth/me); затем перезагрузить страницу. */
  const as = (u: MockUser) => { me = u; };
  return { violations, seen, as, runBodies, finPuts, assessBodies, comparisonBodies, llmAccepted, newRunPolls: () => newRunPolls };
}
