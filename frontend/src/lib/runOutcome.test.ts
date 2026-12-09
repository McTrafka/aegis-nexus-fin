import { describe, expect, it } from 'vitest';
import type { RunRead } from '../api/types';
import { COMPONENT_STATE_LABEL, label } from './labels';
import { normalizeResult } from './result';
import {
  affectedComponents,
  assetStatements,
  availableMetrics,
  componentStates,
  counterpartFor,
  isStageActive,
  outcomeSummary,
  pairCheck,
  pollInterval,
  runErrorText,
  runProgress,
  runStage,
  servicesWithData,
  STAGE_TEXT,
  withComponentNames,
} from './runOutcome';

const T0 = '2026-11-01T00:00:00Z';
const ID = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const run = (n: number, p: Partial<RunRead> = {}): RunRead => ({
  id: ID(100 + n), model_id: ID(1), scenario_version_id: ID(50), parameter_set_version_id: ID(60), mode: 'monte_carlo', control_set_id: null,
  status: 'completed', phase: 'finished', progress_percent: 100, current_step: 1, iterations_completed: 200, iteration_count: 200,
  simulator_version: '1', impact_method_version: '1', master_seed: 9090, validation_status: 'valid', error: null,
  created_at: `2026-11-0${n}T00:00:00Z`, updated_at: T0, started_at: T0, finished_at: T0, ...p,
});
const fmt = (v: number) => v.toFixed(1);

describe('состояния запуска', () => {
  it('статусы сервера → понятные этапы', () => {
    expect(runStage('queued')).toBe('preparing');
    expect(runStage('running')).toBe('running');
    expect(runStage('cancel_requested')).toBe('cancelling');
    expect(runStage('completed')).toBe('completed');
    expect(runStage('failed')).toBe('failed');
    expect(runStage('cancelled')).toBe('cancelled');
    expect(runStage('weird')).toBe('unknown');
    expect(runStage(undefined)).toBe('unknown');
    expect(STAGE_TEXT.preparing.title).toBe('Подготовка');
    expect(STAGE_TEXT.running.title).toBe('Выполняется');
    expect(STAGE_TEXT.completed.title).toBe('Завершено');
    expect(STAGE_TEXT.failed.title).toBe('Ошибка');
    expect(STAGE_TEXT.cancelled.title).toBe('Отменено');
    expect(['preparing', 'running', 'cancelling'].every((s) => isStageActive(s as never))).toBe(true);
    expect(['completed', 'failed', 'cancelled', 'unknown'].some((s) => isStageActive(s as never))).toBe(false);
  });

  it('прогресс — только из полей RunRead', () => {
    expect(runProgress(run(1, { status: 'running', progress_percent: 40, iterations_completed: 80 }))).toEqual({ percent: 40, iterations: '80 из 200' });
    expect(runProgress(run(1, { progress_percent: 140 })).percent).toBe(100);
    expect(runProgress(run(1, { mode: 'deterministic', iteration_count: null, iterations_completed: null })).iterations).toBeNull();
    expect(runProgress(run(1, { iterations_completed: null, iteration_count: 50 })).iterations).toBe('0 из 50');
  });

  it('текст ошибки запуска', () => {
    expect(runErrorText(run(1, { error: { detail: 'Worker timeout' } }))).toBe('Worker timeout');
    expect(runErrorText(run(1, { error: { message: 'boom' } }))).toBe('boom');
    expect(runErrorText(run(1, { error: { code: 'x' } }))).toBe('{"code":"x"}');
    expect(runErrorText(run(1))).toBeNull();
  });

  it('опрос: штатно, затем реже, без опроса после завершения', () => {
    expect(pollInterval(true, 0, 2000)).toBe(2000);
    expect(pollInterval(true, 14, 2000)).toBe(2000);
    expect(pollInterval(true, 15, 2000)).toBe(4000);
    expect(pollInterval(true, 30, 2000)).toBe(8000);
    expect(pollInterval(true, 1000, 2000)).toBe(15000);
    expect(pollInterval(false, 3, 2000)).toBe(false);
  });
});

describe('результат: только данные API', () => {
  const full = normalizeResult({
    impact_score: 80,
    quantiles: { p50: 75, p90: 90, p95: 95 },
    components: [
      { id: 'c1', name: 'Межсетевой экран', state: 'failed' },
      { id: 'c2', name: 'VPN-шлюз', state: 'degraded' },
      { id: 'c3', name: 'ERP', state: 'ok' },
    ],
    business_services: [{ id: 'pay', name: 'Платежи', availability: 0.99, impact: 40 }, { id: 'x', name: 'Пустой' }],
  });

  it('показатели: только переданные', () => {
    expect(availableMetrics(full).map((m) => m.key)).toEqual(['impact', 'p50', 'p90', 'p95']);
    expect(availableMetrics(normalizeResult({}))).toEqual([]);
    expect(availableMetrics(normalizeResult({ impact_score: 5 })).map((m) => m.key)).toEqual(['impact']);
  });

  it('затронутые активы — по состоянию из результата; сервисы — только с показателями', () => {
    expect(affectedComponents(full).map((a) => a.name)).toEqual(['Межсетевой экран', 'VPN-шлюз']);
    expect(servicesWithData(full).map((s) => s.name)).toEqual(['Платежи']);
  });

  it('краткий вывод: числа только из ответа', () => {
    const s = outcomeSummary(full, { control_set_id: null }, { scenario: 'Ransomware · v2' }, fmt);
    expect(s.lines[0]).toContain('80.0');
    expect(s.lines.join(' ')).toContain('Затронуто 2 актива модели: Межсетевой экран, VPN-шлюз');
    expect(s.lines.join(' ')).toContain('типичный 75.0, неблагоприятный (p90) 90.0');
    expect(s.measures).toMatch(/не применялись/);
    expect(s.synthetic).toMatch(/не реальный инцидент/);
  });

  it('нет показателей — нет выдуманных чисел и оценок', () => {
    const s = outcomeSummary(normalizeResult({}), { control_set_id: null }, { scenario: 'S' }, fmt);
    expect(s.lines).toEqual(['Сервер не передал показателей для краткого вывода — подробности доступны в технической консоли.']);
    expect(s.lines.join(' ')).not.toMatch(/\d/);
    // без компонентов не утверждается, что ничего не затронуто
    expect(s.lines.join(' ')).not.toMatch(/ни один актив/);
  });

  it('все компоненты в рабочем состоянии — так и сказано', () => {
    const s = outcomeSummary(normalizeResult({ components: [{ id: 'a', name: 'A', state: 'ok' }] }), { control_set_id: null }, { scenario: 'S' }, fmt);
    expect(s.lines).toContain('По данным расчёта ни один актив модели не перешёл в нерабочее состояние.');
  });

  it('меры защиты: факт применения без заявлений об эффективности', () => {
    const s = outcomeSummary(full, { control_set_id: ID(70) }, { scenario: 'S', controlSet: 'EDR · v1' }, fmt);
    expect(s.measures).toContain('«EDR · v1»');
    expect(s.measures).toMatch(/только сравнение/);
    expect(`${s.lines.join(' ')} ${s.measures}`).not.toMatch(/снизил|эффективн[а-я]* (мер )?(подтвержд|доказ)|сократил/);
  });
});

describe('сопоставимая пара для сравнения', () => {
  it('baseline ↔ treated с теми же входами, seed и итерациями', () => {
    const base = run(1);
    const treated = run(2, { control_set_id: ID(70) });
    const otherSeed = run(3, { control_set_id: ID(70), master_seed: 1 });
    expect(counterpartFor(base, [base, otherSeed, treated])).toEqual({ baseline: base, treated });
    expect(counterpartFor(treated, [base, treated])).toEqual({ baseline: base, treated });
    expect(counterpartFor(otherSeed, [base, otherSeed])).toBeNull();
  });

  it('незавершённый или другой сценарий — пары нет', () => {
    const base = run(1);
    expect(counterpartFor(base, [base, run(2, { control_set_id: ID(70), status: 'running' })])).toBeNull();
    expect(counterpartFor(base, [base, run(2, { control_set_id: ID(70), scenario_version_id: ID(51) })])).toBeNull();
    expect(counterpartFor(base, [base, run(2, { control_set_id: ID(70), iteration_count: 100 })])).toBeNull();
  });
});

describe('состояния активов: неизвестное не считается рабочим', () => {
  const res = (states: Array<string | undefined>) =>
    normalizeResult({ components: states.map((state, i) => ({ id: `c${i}`, name: `Актив ${i}`, ...(state === undefined ? {} : { state }) })) });
  const NONE = 'По данным расчёта ни один актив модели не перешёл в нерабочее состояние.';

  it('все компоненты operational → допустим вывод «ни один актив…»', () => {
    const r = res(['operational', 'ok', 'Healthy']);
    expect(componentStates(r)).toMatchObject({ operational: 3, unknown: 0, total: 3, affected: [] });
    expect(assetStatements(r)).toEqual([NONE]);
  });

  it('все компоненты без state → только «сервер не передал состояния»', () => {
    for (const r of [res([undefined, undefined]), res(['', '—', '  '])]) {
      expect(componentStates(r).unknown).toBe(componentStates(r).total);
      expect(assetStatements(r)).toEqual(['Сервер не передал состояния активов модели.']);
      const s = outcomeSummary(r, { control_set_id: null }, { scenario: 'S' }, fmt);
      expect(s.lines.join(' ')).not.toContain('ни один актив');
    }
  });

  it('смесь operational и «—» → нет утверждения «ни один актив…»', () => {
    const r = res(['operational', undefined, 'ok']);
    const lines = assetStatements(r);
    expect(lines).not.toContain(NONE);
    expect(lines.join(' ')).not.toMatch(/ни один актив/);
    expect(lines).toEqual(['Среди активов с переданным состоянием затронутых нет.', 'Состояние 1 актива сервером не передано.']);
  });

  it('смесь failed и «—» → failed отображается, неизвестные отмечаются отдельно', () => {
    const r = res(['failed', undefined, '—']);
    expect(affectedComponents(r)).toEqual([{ id: 'c0', name: 'Актив 0', state: 'failed' }]);
    expect(assetStatements(r)).toEqual(['Затронуто 1 актив модели: Актив 0.', 'Состояние 2 активов сервером не передано.']);
  });

  it('нет компонентов — нет утверждений об активах', () => {
    expect(assetStatements(normalizeResult({}))).toEqual([]);
  });
});

describe('понятные названия и состояния активов результата', () => {
  const UUID = '3570d0ad-8564-48e6-bceb-88bc3f4f87c5';

  it('подставляет название из состава модели вместо UUID', () => {
    const result = normalizeResult({ components: [{ id: UUID, name: UUID, state: 'failed' }] });
    const named = withComponentNames(result, [{ id: UUID, name: 'Платёжный шлюз' }]);
    expect(affectedComponents(named)).toEqual([{ id: UUID, name: 'Платёжный шлюз', state: 'failed' }]);
  });

  it('неизвестный актив не показывает UUID', () => {
    const result = normalizeResult({ components: [{ id: UUID, name: UUID, state: 'degraded' }] });
    expect(withComponentNames(result, []).components[0].name).toBe('Название актива недоступно');
  });

  const v7 = '01890ABC-DEF0-7123-8123-456789ABCDEF';
  const nil = '00000000-0000-0000-0000-000000000000';
  const unavailable = 'Название актива недоступно';

  it.each([
    ['UUID v7 в результате', v7, '', unavailable],
    ['nil UUID в результате', nil, '', unavailable],
    ['UUID в каталоге', UUID, v7, unavailable],
    ['UUID в каталоге и понятное имя в результате', 'Платёжный шлюз', v7, 'Платёжный шлюз'],
    ['пустое имя каталога', 'Платёжный шлюз', '', 'Платёжный шлюз'],
    ['имя каталога из пробелов', 'Платёжный шлюз', '   ', 'Платёжный шлюз'],
    ['имена равны идентификатору', 'asset-1', ' asset-1 ', unavailable],
  ])('%s', (_description, resultName, catalogName, expected) => {
    const id = 'asset-1';
    const result = normalizeResult({ components: [{ id, name: resultName, final_state: 'failed' }] });
    const named = withComponentNames(result, [{ id, name: catalogName }]);
    expect(named.components[0].name).toBe(expected);
    expect(assetStatements(named)).toEqual([`Затронуто 1 актив модели: ${expected}.`]);
  });

  it('переводит технические состояния на русский', () => {
    expect(['failed', 'recovered', 'degraded', 'recovering'].map((state) => label(COMPONENT_STATE_LABEL, state))).toEqual([
      'отказ',
      'восстановлен',
      'работает с ограничениями',
      'восстанавливается',
    ]);
  });
});

describe('проверка сопоставимой пары — честные состояния', () => {
  const base = run(1);
  const treated = run(2, { control_set_id: ID(70) });
  const other = run(3, { control_set_id: ID(70), master_seed: 5 });
  const page = (items: RunRead[], total = items.length) => ({ items, total });

  it('pair found (полная выборка)', () => {
    const c = pairCheck(base, { allowed: true, isLoading: false, error: null, data: page([base, treated]) });
    expect(c).toMatchObject({ state: 'pair-found', coverage: 'checked-complete', checked: 2, total: 2 });
    expect(c.pair).toEqual({ baseline: base, treated });
  });

  it('полная выборка, пары нет', () => {
    expect(pairCheck(base, { allowed: true, isLoading: false, error: null, data: page([base, other]) })).toMatchObject({
      state: 'pair-not-found', coverage: 'checked-complete', pair: null,
    });
  });

  it('total > 200, пары нет — только «среди последних»', () => {
    const items = [base, other];
    expect(pairCheck(base, { allowed: true, isLoading: false, error: null, data: page(items, 500) })).toMatchObject({
      state: 'pair-not-found', coverage: 'checked-partial', checked: 2, total: 500,
    });
  });

  it('total > 200, пара найдена — не скрывается', () => {
    const c = pairCheck(treated, { allowed: true, isLoading: false, error: null, data: page([treated, base], 500) });
    expect(c).toMatchObject({ state: 'pair-found', coverage: 'checked-partial' });
    expect(c.pair).toEqual({ baseline: base, treated });
  });

  it('загрузка, ошибка и недоступный журнал — без вывода о паре', () => {
    expect(pairCheck(base, { allowed: true, isLoading: true, error: null })).toMatchObject({ state: 'loading', pair: null, coverage: null });
    expect(pairCheck(base, { allowed: true, isLoading: false, error: new Error('500') })).toMatchObject({ state: 'error', pair: null, coverage: null });
    expect(pairCheck(base, { allowed: false, isLoading: false, error: null })).toMatchObject({ state: 'unavailable', pair: null, coverage: null });
    // недоступный журнал: даже переданные данные не используются
    expect(pairCheck(base, { allowed: false, isLoading: false, error: null, data: page([base, treated]) }).state).toBe('unavailable');
  });

  it('ошибка повторного запроса при уже загруженном журнале — вывод по загруженным данным', () => {
    expect(pairCheck(base, { allowed: true, isLoading: false, error: new Error('x'), data: page([base, treated]) }).state).toBe('pair-found');
  });
});

describe('краткий вывод: деньги первыми', () => {
  const full = normalizeResult({ impact_score: 80, quantiles: { p50: 75, p90: 90 } });
  const mcFin = (p50: string) => ({ mode: 'monte_carlo', total: { mean_kzt: '1500000', p50_kzt: p50, p90_kzt: '9000000', complete: true } }) as never;
  it('Monte Carlo: первая строка — ущерб в ₸, показатель последствий идёт позже', () => {
    const s = outcomeSummary(full, { control_set_id: null }, { scenario: 'S' }, fmt, mcFin('2000000'));
    expect(s.lines[0]).toMatch(/₸/);
    expect(s.lines[0]).toMatch(/P50/);
    expect(s.lines.findIndex((l) => l.includes('показатель последствий'))).toBeGreaterThan(0);
    expect(s.lines.join(' ')).not.toContain('Типичный исход равен 0');
  });
  it('P50 = 0: коротко объясняется, что в большинстве повторов ущерба нет (один раз)', () => {
    const s = outcomeSummary(full, { control_set_id: null }, { scenario: 'S' }, fmt, mcFin('0'));
    expect(s.lines.filter((l) => l.includes('Типичный исход равен 0'))).toHaveLength(1);
  });
  it('детерминированный расчёт: одна сумма; без financial — прежний вывод', () => {
    const s = outcomeSummary(full, { control_set_id: null }, { scenario: 'S' }, fmt, { mode: 'deterministic', total: { loss_kzt: '420000', complete: false } } as never);
    expect(s.lines[0]).toMatch(/420/);
    expect(s.lines.join(' ')).toMatch(/неполная/);
    expect(outcomeSummary(full, { control_set_id: null }, { scenario: 'S' }, fmt, null).lines[0]).toContain('80.0');
  });
});
