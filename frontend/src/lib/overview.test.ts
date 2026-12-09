import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import type { ModelRead, RiskDashboard, RiskRead, RunRead, ScenarioVersionRead } from '../api/types';
import { attentionItems, bandBreakdown, beforeAfterHighBands, latestRunPerScenario, count, currentBand, findComparablePair, isComparablePair, TO_CONSOLE, workflowSteps } from './overview';
import { CONSOLE_ROUTES, matchesRoute } from '../routes';

const T0 = '2026-11-01T00:00:00Z';
const ID = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;

const risk = (n: number, p: Partial<RiskRead>): RiskRead => ({
  id: ID(n), organization_id: ID(0), code: `R-${n}`, title: `Риск ${n}`, description: null, category: 'cyber', status: 'assessed',
  owner_user_id: null, model_id: null, source_run_id: null, version_no: 1, asset_ids: [],
  latest_inherent_score: null, latest_inherent_band: null, latest_residual_score: null, latest_residual_band: null,
  assessment_count: 1, action_count: 0, open_action_count: 0, created_by: ID(0), created_at: T0, updated_at: T0, ...p,
});

const run = (n: number, p: Partial<RunRead>): RunRead => ({
  id: ID(100 + n), model_id: ID(1), scenario_version_id: ID(50), parameter_set_version_id: ID(60), mode: 'monte_carlo', control_set_id: null,
  status: 'completed', phase: 'finished', progress_percent: 100, current_step: 1, iterations_completed: 1, iteration_count: 1,
  simulator_version: '1', impact_method_version: '1', master_seed: 1, validation_status: 'valid', error: null,
  created_at: T0, updated_at: T0, started_at: T0, finished_at: T0, ...p,
} as RunRead);

const model = (n: number, status: ModelRead['status']): ModelRead => ({
  id: ID(200 + n), organization_id: ID(0), version_no: 1, status, name: `M${n}`, description: null, checksum: null,
  created_by: ID(0), created_at: T0, updated_at: T0, published_at: null, archived_at: null,
} as ModelRead);

const scenario = (status: string): ScenarioVersionRead => ({
  scenario_id: ID(49), version_id: ID(50), organization_id: ID(0), model_id: ID(201), name: 'Ransomware', description: null,
  version_no: 1, status, validation_status: 'valid', checksum: null, created_at: T0, published_at: null,
} as ScenarioVersionRead);

const dashboard = (p: Partial<RiskDashboard>): RiskDashboard => ({ total: 0, by_band: {}, by_status: {}, open_actions: 0, overdue_actions: 0, ...p });
const all = { contour: true, scenario: true, run: true, compare: true, risk: true };

describe('overview: требует внимания', () => {
  it('текущий уровень — остаточный, если он оценён', () => {
    expect(currentBand(risk(1, { latest_inherent_band: 'critical', latest_residual_band: 'medium' }))).toBe('medium');
    expect(currentBand(risk(1, { latest_inherent_band: 'high' }))).toBe('high');
  });

  it('критический риск без мер — выше ошибок запусков и моделей на проверке', () => {
    const items = attentionItems(
      {
        risks: [
          risk(1, { latest_inherent_band: 'critical', open_action_count: 0 }),
          risk(2, { latest_inherent_band: 'high', open_action_count: 2 }),
          risk(3, { assessment_count: 0, status: 'identified' }),
          risk(4, { latest_inherent_band: 'low' }),
        ],
        runs: [run(1, { status: 'failed' }), run(2, {})],
        models: [model(1, 'validating'), model(2, 'published')],
        dashboard: dashboard({ overdue_actions: 2 }),
      },
      () => 'Ransomware · v1',
    );
    expect(items.map((i) => i.key)).toEqual([
      `risk-noaction-${ID(1)}`,
      'overdue-actions',
      `run-${ID(101)}`,
      `risk-unassessed-${ID(3)}`,
      `model-${ID(201)}`,
    ]);
    expect(items[2].title).toContain('Ransomware · v1');
    expect(items[2].to).toBe(`/console/simulation/runs/${ID(101)}`);
  });

  it('без данных и без проблем — пусто, ничего не придумывает', () => {
    expect(attentionItems({}, () => '')).toEqual([]);
    expect(attentionItems({ risks: [risk(1, { latest_inherent_band: 'high', open_action_count: 1 })], dashboard: dashboard({}) }, () => '')).toEqual([]);
  });
});

describe('overview: риски без плана реагирования (семантика backend)', () => {
  const keys = (risks: RiskRead[]) => attentionItems({ risks }, () => '').map((i) => i.key);

  it('активный критический риск без мер — показывается как критичный', () => {
    const items = attentionItems({ risks: [risk(1, { status: 'assessed', latest_inherent_band: 'critical' })] }, () => '');
    expect(items).toHaveLength(1);
    expect(items[0]).toMatchObject({ key: `risk-noaction-${ID(1)}`, severity: 'critical' });
    expect(items[0].meta).toContain('открытых мер реагирования нет');
  });

  it('treatment_planned с высоким уровнем и без открытых мер — показывается: меры завершены/отменены, риск не снижен', () => {
    const items = attentionItems(
      { risks: [risk(2, { status: 'treatment_planned', latest_inherent_band: 'high', latest_residual_band: 'high', action_count: 2, open_action_count: 0 })] },
      () => '',
    );
    expect(items).toHaveLength(1);
    expect(items[0].severity).toBe('high');
    expect(items[0].meta).toContain('меры завершены или отменены');
  });

  it('treatment_planned с открытыми мерами — не показывается', () => {
    expect(keys([risk(3, { status: 'treatment_planned', latest_inherent_band: 'critical', open_action_count: 1 })])).toEqual([]);
  });

  it('принятый (accepted) риск — не показывается, даже критический и без мер', () => {
    expect(keys([risk(4, { status: 'accepted', latest_inherent_band: 'critical' })])).toEqual([]);
    expect(keys([risk(5, { status: 'accepted', assessment_count: 0 })])).toEqual([]);
  });

  it('закрытый (closed) риск — не показывается', () => {
    expect(keys([risk(6, { status: 'closed', latest_inherent_band: 'critical' })])).toEqual([]);
    expect(keys([risk(7, { status: 'closed', assessment_count: 0 })])).toEqual([]);
  });
});

describe('overview: рабочий путь', () => {
  it('первый незавершённый шаг становится следующим', () => {
    const steps = workflowSteps(
      { models: [model(1, 'published')], scenarios: [scenario('published')], runs: [run(1, {})], controlSets: [], dashboard: dashboard({}) },
      all,
    );
    expect(steps.map((s) => s.state)).toEqual(['done', 'done', 'done', 'next', 'open']);
    expect(steps[0].fact).toBe('Опубликовано: 1 из 1 версии');
    expect(steps[3].fact).toBe('Завершённых запусков с мерами защиты нет · наборов мер: 0');
    expect(steps[3].cta).toBe('Выбрать запуски для сравнения');
  });

  it('сценарий архивной модели не считается готовым к запуску', () => {
    const steps = workflowSteps(
      { models: [model(1, 'archived'), model(2, 'published')], scenarios: [scenario('published')], runs: [], controlSets: [], dashboard: dashboard({}) },
      all,
    );
    expect(steps[1].state).toBe('next');
    expect(steps[1].fact).toBe('Опубликованных сценариев нет');
  });

  it('сопоставимая пара (та же модель, сценарий, параметры, seed, итерации) завершает шаг сравнения', () => {
    const base = run(1, {});
    const treated = run(2, { control_set_id: ID(7), created_at: '2026-11-02T00:00:00Z' });
    expect(isComparablePair(base, treated)).toBe(true);
    const step = workflowSteps({ runs: [base, treated] }, all).find((s) => s.id === 'compare')!;
    expect(step.state).toBe('done');
    expect(step.to).toBe(`/console/simulation/compare?baseline=${base.id}&treated=${treated.id}`);
    expect(step.cta).toBe('Открыть сравнение');
  });

  it('несвязанные baseline и treated не завершают шаг сравнения', () => {
    const base = run(1, {});
    for (const diff of [
      { scenario_version_id: ID(51) },
      { parameter_set_version_id: ID(61) },
      { master_seed: 2 },
      { iteration_count: 500 },
      { model_id: ID(2) },
    ] as Partial<RunRead>[]) {
      const treated = run(2, { control_set_id: ID(7), ...diff });
      expect(isComparablePair(base, treated)).toBe(false);
      const step = workflowSteps({ runs: [base, treated] }, all).find((s) => s.id === 'compare')!;
      expect(step.state).not.toBe('done');
      expect(step.cta).toBe('Выбрать запуски для сравнения');
      expect(step.fact).toContain('Сопоставимой пары нет');
    }
  });

  it('незавершённый запуск не образует пару', () => {
    expect(findComparablePair([run(1, {}), run(2, { control_set_id: ID(7), status: 'failed' })])).toBeNull();
    expect(findComparablePair([run(1, { status: 'running' }), run(2, { control_set_id: ID(7) })])).toBeNull();
  });

  it('только одна сторона (без мер или с мерами) не завершает шаг сравнения', () => {
    const onlyBase = workflowSteps({ runs: [run(1, {}), run(2, {})] }, all).find((s) => s.id === 'compare')!;
    expect(onlyBase.state).not.toBe('done');
    expect(onlyBase.fact).toBe('Завершённых запусков с мерами защиты нет');
    const onlyTreated = workflowSteps({ runs: [run(1, { control_set_id: ID(7) })] }, all).find((s) => s.id === 'compare')!;
    expect(onlyTreated.state).not.toBe('done');
    expect(onlyTreated.fact).toContain('Сопоставимой пары нет');
  });

  it('если запусков больше загруженных, явно говорит, что проверены только последние', () => {
    const step = workflowSteps({ runs: [run(1, { control_set_id: ID(7) })], runsTotal: 350 }, all).find((s) => s.id === 'compare')!;
    expect(step.fact).toContain('(проверены последние 1)');
  });

  it('ошибка источника шага — состояние «ошибка» с названием источника, а не загрузка', () => {
    const steps = workflowSteps({ models: [model(1, 'published')], errors: { scenarios: true } }, all);
    const scen = steps.find((s) => s.id === 'scenario')!;
    expect(scen.state).toBe('error');
    expect(scen.failed).toEqual(['scenarios']);
    // загрузка продолжается только там, где ошибки нет
    expect(steps.find((s) => s.id === 'run')!.state).toBe('unknown');
  });

  it('ошибка наборов мер не ломает шаг сравнения, но называется', () => {
    const steps = workflowSteps({ runs: [run(1, {}), run(2, { control_set_id: ID(7) })], errors: { controlSets: true } }, all);
    const cmp = steps.find((s) => s.id === 'compare')!;
    expect(cmp.state).toBe('done');
    expect(cmp.failed).toEqual(['controlSets']);
    expect(cmp.fact).not.toContain('наборов мер');
  });

  it('ошибка журнала запусков переводит шаги запуска и сравнения в «ошибку»', () => {
    const steps = workflowSteps({ errors: { runs: true } }, all);
    expect(steps.find((s) => s.id === 'run')!.state).toBe('error');
    expect(steps.find((s) => s.id === 'compare')!.state).toBe('error');
    expect(steps.find((s) => s.id === 'compare')!.failed).toEqual(['runs']);
  });

  it('для недоступной роли ошибки источников не показываются', () => {
    const steps = workflowSteps({ errors: { scenarios: true } }, { ...all, scenario: false });
    expect(steps.find((s) => s.id === 'scenario')).toMatchObject({ state: 'locked', failed: [] });
  });

  it('недоступные роли шаги заблокированы, незагруженные — неизвестны', () => {
    const steps = workflowSteps({ models: [], dashboard: dashboard({ total: 3, open_actions: 1 }) }, { ...all, scenario: false, run: false, compare: false });
    expect(steps.map((s) => s.state)).toEqual(['next', 'locked', 'locked', 'locked', 'done']);
    expect(steps[4].fact).toBe('В реестре: 3 риска · открытых мер: 1');
    expect(workflowSteps({}, all).every((s) => s.state === 'unknown' && s.fact === null)).toBe(true);
  });
});

describe('overview: уровни рисков и склонения', () => {
  it('добавляет «не оценены» из остатка общего числа', () => {
    const rows = bandBreakdown(dashboard({ total: 5, by_band: { critical: 1, low: 2 } }));
    expect(rows.map((r) => [r.band, r.count])).toEqual([['critical', 1], ['high', 0], ['medium', 0], ['low', 2], ['unassessed', 2]]);
  });

  it('строки ландшафта в сумме дают общее число рисков', () => {
    for (const d of [dashboard({ total: 5, by_band: { critical: 1, high: 1, low: 2 } }), dashboard({ total: 0, by_band: {} }), dashboard({ total: 3, by_band: { critical: 3 } })]) {
      expect(bandBreakdown(d).reduce((a, r) => a + r.count, 0)).toBe(d.total);
    }
    expect(bandBreakdown(dashboard({ total: 5, by_band: { critical: 1, high: 1, low: 2 } })).find((r) => r.band === 'unassessed')).toMatchObject({ label: 'не оценены', count: 1 });
  });

  it('склоняет существительные', () => {
    expect(count(1, 'риск', 'риска', 'рисков')).toBe('1 риск');
    expect(count(3, 'риск', 'риска', 'рисков')).toBe('3 риска');
    expect(count(11, 'риск', 'риска', 'рисков')).toBe('11 рисков');
    expect(count(22, 'риск', 'риска', 'рисков')).toBe('22 риска');
  });
});

describe('ссылки обзора ведут в техническую консоль', () => {
  it('все переходы «Требует внимания» и рабочего пути — существующие адреса консоли', () => {
    const base = run(201, { status: 'completed' });
    const treated = run(202, { status: 'completed', control_set_id: ID(900) });
    const data = {
      models: [model(1, 'published'), model(2, 'validating')],
      scenarios: [scenario('published')],
      controlSets: [],
      runs: [run(101, { status: 'failed' }), base, treated],
      runsTotal: 3,
      risks: [risk(1, { latest_inherent_band: 'critical', open_action_count: 0 }), risk(2, { assessment_count: 0 })],
      dashboard: dashboard({ total: 2, overdue_actions: 1 }),
    };
    const targets = [
      ...attentionItems(data, () => 's').map((a) => a.to),
      ...workflowSteps(data, all).map((s) => s.to),
      ...workflowSteps({ ...data, runs: [] }, all).map((s) => s.to),
    ];
    expect(targets.length).toBeGreaterThan(8);
    for (const to of targets) {
      expect(to.startsWith('/console/'), to).toBe(true);
      expect(matchesRoute(to, CONSOLE_ROUTES), to).toBe(true);
    }
  });

  it('риск из «Требует внимания» открывает карточку Рабочей панели при праве чтения риска', () => {
    const data = {
      risks: [risk(1, { latest_inherent_band: 'critical', open_action_count: 0 }), risk(2, { assessment_count: 0 }), risk(3, { status: 'accepted', latest_inherent_band: 'critical' })],
      dashboard: dashboard({ total: 3, overdue_actions: 1 }),
    };
    const items = attentionItems(data, () => 's', { riskCard: true });
    const risky = items.filter((a) => a.key.startsWith('risk-'));
    expect(risky.map((a) => a.to)).toEqual([`/workspace/risks/${ID(1)}`, `/workspace/risks/${ID(2)}`]);
    for (const a of risky) expect(a.console).toBe(false);
    // сводная просрочка — не конкретный риск: остаётся в реестре консоли
    expect(items.find((a) => a.key === 'overdue-actions')).toMatchObject({ to: '/console/risks', console: true });
    // без права карточки — реестр консоли
    for (const a of attentionItems(data, () => 's').filter((x) => x.key.startsWith('risk-'))) expect(a).toMatchObject({ to: '/console/risks', console: true });
  });

  it('высокий treatment_planned без открытых мер сохраняет пояснение о переоценке', () => {
    const items = attentionItems({ risks: [risk(1, { status: 'treatment_planned', latest_inherent_band: 'high', open_action_count: 0, action_count: 2 })] }, () => 's', { riskCard: true });
    expect(items[0].meta).toContain('нужна переоценка или новые меры');
  });

  it('шаг «Запустить моделирование» ведёт в сценарий Рабочей панели только при праве на запуск', () => {
    const data = { models: [model(1, 'published')], scenarios: [scenario('published')], runs: [] };
    const withCreate = workflowSteps(data, { ...all, runCreate: true }).find((s) => s.id === 'run')!;
    expect(withCreate.to).toBe('/workspace/simulations/new');
    expect(withCreate.cta).toBe('Новый запуск');
    expect(withCreate.console).toBe(false);
    const readOnly = workflowSteps(data, all).find((s) => s.id === 'run')!;
    expect(readOnly.to).toBe('/console/simulation/runs');
    expect(readOnly.console).toBe(true);
    // остальные шаги — технические ссылки, помеченные «Открыть в консоли»
    for (const s of workflowSteps(data, { ...all, runCreate: true }).filter((x) => x.id !== 'run')) expect(s.console, s.id).toBe(true);
  });

  it('страница обзора не содержит жёстко заданных адресов — только константы маршрутов', () => {
    const src = readFileSync(fileURLToPath(new URL('../pages/OverviewPage.tsx', import.meta.url)), 'utf8');
    expect(src).not.toMatch(/to=["'`{]+\/(?!\/)/);
    expect(src).toContain('<ToConsole />');
    expect(TO_CONSOLE).toBe('Открыть в консоли');
  });
});

describe('до и после мер', () => {
  it('высокие и критические риски до мер → после мер', () => {
    const risks = [
      risk(1, { latest_inherent_band: 'high', latest_residual_band: 'medium' }),
      risk(2, { latest_inherent_band: 'high', latest_residual_band: 'medium' }),
      risk(3, { latest_inherent_band: 'critical', latest_residual_band: 'high' }),
      risk(4, { latest_inherent_band: 'medium', latest_residual_band: null }),
      risk(5, { status: 'closed', latest_inherent_band: 'critical', latest_residual_band: 'low' }),
      risk(6, {}),
    ];
    expect(beforeAfterHighBands(risks)).toEqual({ before: 3, after: 1, criticalBefore: 1, assessed: 4 });
  });
});

describe('последние запуски по сценарию', () => {
  const at = (h: number) => `2026-11-01T${String(h).padStart(2, '0')}:00:00Z`;
  it('повторные прогоны сворачиваются; с мерами и без мер — разные записи', () => {
    const runs = [
      run(1, { created_at: at(1) }),
      run(2, { created_at: at(2) }),
      run(3, { created_at: at(3) }),
      run(4, { created_at: at(4), control_set_id: ID(70) }),
      run(5, { created_at: at(5), scenario_version_id: ID(51) }),
    ];
    const r = latestRunPerScenario(runs, 5);
    expect(r.items.map((x) => x.id)).toEqual([ID(105), ID(104), ID(103)]);
    expect(r.hidden).toBe(2);
  });
  it('лимит учитывается в hidden', () => {
    const runs = [run(1, { created_at: at(1) }), run(2, { created_at: at(2), scenario_version_id: ID(51) })];
    const r = latestRunPerScenario(runs, 1);
    expect(r.items).toHaveLength(1);
    expect(r.hidden).toBe(1);
  });
});
