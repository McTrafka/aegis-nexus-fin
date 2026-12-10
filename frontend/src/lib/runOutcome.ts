// Состояние и результат запуска для Рабочей панели (/workspace/simulations/:runId).
//
// Всё, что показывается пользователю, выводится только из ответов API:
//  - состояние, прогресс и итерации — RunRead (GET /simulation-runs/{id});
//  - показатели — результат (GET /simulation-runs/{id}/result, нормализатор src/lib/result.ts);
//  - каскад — GET /simulation-runs/{id}/cascade-trace.
// Если показателя нет в ответе, он не показывается и не заменяется оценкой. Эффективность мер
// защиты здесь не утверждается: она определяется только сравнением сопоставимой пары запусков.

import { localizeErrorText } from '../api/problem';
import type { RunRead } from '../api/types';
import { compareText, getLang, t } from '../i18n/core';
import { formatMinutes } from './format';
import { formatKzt, type SimulationFinancial } from './finance';
import { isComparablePair } from './overview';
import type { NormalizedResult } from './result';
import { localizeData } from '../i18n/demoData';

/** Русский текст-заглушка; в интерфейсе (и при сравнении названий) используйте assetNameUnavailable(). */
export const ASSET_NAME_UNAVAILABLE = 'Название актива недоступно';
export const assetNameUnavailable = () => t('sim.roAssetUnavailable');

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function readableAssetName(name: string | undefined, id: string): string | undefined {
  const value = name?.trim();
  return value && value !== id.trim() && !UUID.test(value) ? localizeData(value) : undefined;
}

/**
 * Выбирает понятное название из состава модели или из результата, отбрасывая идентификаторы.
 */
export function withComponentNames(
  result: NormalizedResult,
  components: readonly { id: string; name: string }[] | undefined,
): NormalizedResult {
  const names = new Map(components?.map((component) => [component.id, component.name]));
  return {
    ...result,
    components: result.components.map((component) => {
      const name = readableAssetName(names.get(component.id), component.id)
        ?? readableAssetName(component.name, component.id)
        ?? assetNameUnavailable();
      return { ...component, name };
    }),
  };
}

/** Десятичный разделитель по языку интерфейса: «8,7» (ru, kk) или «8.7» (en). */
const decimal = (s: string) => (getLang() === 'en' ? s : s.replace('.', ','));

export type RunStage = 'preparing' | 'running' | 'cancelling' | 'completed' | 'failed' | 'cancelled' | 'unknown';

export function runStage(status: string | null | undefined): RunStage {
  switch (status) {
    case 'queued':
      return 'preparing';
    case 'running':
      return 'running';
    case 'cancel_requested':
      return 'cancelling';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'unknown';
  }
}

export const STAGE_TEXT: Record<RunStage, { title: string; text: string; tone: 'info' | 'ok' | 'warn' | 'error' }> = {
  preparing: { get title() { return t('sim.roStPreparingTitle'); }, get text() { return t('sim.roStPreparingText'); }, tone: 'info' },
  running: { get title() { return t('sim.roStRunningTitle'); }, get text() { return t('sim.roStRunningText'); }, tone: 'info' },
  cancelling: { get title() { return t('sim.roStCancellingTitle'); }, get text() { return t('sim.roStCancellingText'); }, tone: 'warn' },
  completed: { get title() { return t('sim.roStCompletedTitle'); }, get text() { return t('sim.roStCompletedText'); }, tone: 'ok' },
  failed: { get title() { return t('sim.roStFailedTitle'); }, get text() { return t('sim.roStFailedText'); }, tone: 'error' },
  cancelled: { get title() { return t('sim.roStCancelledTitle'); }, get text() { return t('sim.roStCancelledText'); }, tone: 'warn' },
  unknown: { get title() { return t('sim.roStUnknownTitle'); }, get text() { return t('sim.roStUnknownText'); }, tone: 'warn' },
};

export const isStageActive = (s: RunStage) => s === 'preparing' || s === 'running' || s === 'cancelling';

/** Прогресс только из подтверждённых полей RunRead; null — сервер его не сообщил. */
export function runProgress(run: Pick<RunRead, 'progress_percent' | 'iterations_completed' | 'iteration_count'>): {
  percent: number | null;
  iterations: string | null;
} {
  const p = run.progress_percent;
  const percent = typeof p === 'number' && Number.isFinite(p) ? Math.max(0, Math.min(100, p)) : null;
  const iterations = run.iteration_count !== null && run.iteration_count > 0 ? t('sim.roIterOf', { done: run.iterations_completed ?? 0, total: run.iteration_count }) : null;
  return { percent, iterations };
}

/** Текст ошибки запуска из RunRead.error (как в консоли) или null. */
export function runErrorText(run: Pick<RunRead, 'error'>): string | null {
  const e = run.error as Record<string, unknown> | null;
  if (!e) return null;
  return localizeErrorText(e) ?? JSON.stringify(e);
}

/**
 * Интервал опроса состояния: штатные 2 с в начале, затем реже (×2 каждые 15 ответов), не чаще
 * базового и не реже 15 с. Для завершённого запуска опрос не нужен (false).
 */
export function pollInterval(active: boolean, updates: number, baseMs: number, maxMs = 15_000): number | false {
  if (!active) return false;
  const factor = 2 ** Math.floor(Math.max(0, updates) / 15);
  return Math.min(maxMs, baseMs * factor);
}

// ---------- результат ----------

/** Подтверждённый набор рабочих состояний компонента. Всё остальное известное — «затронут». */
export const OK_STATES: ReadonlySet<string> = new Set(['ok', 'operational', 'up', 'healthy', 'normal', 'available', 'running', 'active', 'nominal']);

export interface AffectedComponent {
  id: string;
  name: string;
  state: string;
}

/** Состояние известно, только если сервер передал непустое значение (нормализатор подставляет «—»). */
export const isKnownState = (state: string | null | undefined): state is string => !!state && state.trim() !== '' && state.trim() !== '—';

export interface ComponentStates {
  /** Компоненты с переданным состоянием вне рабочего набора. */
  affected: AffectedComponent[];
  /** С подтверждённым рабочим состоянием. */
  operational: number;
  /** Без переданного состояния — не считаются ни рабочими, ни затронутыми. */
  unknown: number;
  total: number;
}

export function componentStates(r: NormalizedResult): ComponentStates {
  const out: ComponentStates = { affected: [], operational: 0, unknown: 0, total: r.components.length };
  for (const c of r.components) {
    if (!isKnownState(c.state)) out.unknown++;
    else if (OK_STATES.has(c.state.trim().toLowerCase())) out.operational++;
    else out.affected.push({ id: c.id, name: c.name, state: c.state });
  }
  return out;
}

/** Компоненты, состояние которых в результате передано и отличается от рабочего. */
export function affectedComponents(r: NormalizedResult): AffectedComponent[] {
  return componentStates(r).affected;
}

/**
 * Утверждения о состоянии активов — только по переданным состояниям:
 *  - «ни один актив не перешёл…» — только если состояния переданы для всех компонентов и все рабочие;
 *  - если состояний нет ни у одного компонента — так и сказано;
 *  - если часть неизвестна — подтверждённые затронутые активы и отдельное указание на неизвестные.
 */
export interface FrequentFailure {
  id: string;
  name: string;
  /** Доля повторов (0..1), в которых актив отказал. */
  share: number;
}

const isSampled = (r: Pick<NormalizedResult, 'mode' | 'executionSemantics'>) =>
  r.executionSemantics === 'sampled_iterations' || r.mode === 'monte_carlo';

/**
 * Монте-Карло: состояние «на конец расчёта» относится к одному повтору и ничего не говорит о
 * других. Показываем, как часто каждый актив отказывал по всем повторам (failure_frequency).
 * null — режим не Монте-Карло или сервер частоты не передал.
 */
export function failureFrequencies(r: NormalizedResult): FrequentFailure[] | null {
  if (!isSampled(r)) return null;
  const known = r.components.filter((c) => c.failureProbability !== null);
  if (!known.length) return null;
  return known
    .filter((c) => (c.failureProbability ?? 0) > 0)
    .map((c) => ({ id: c.id, name: c.name, share: c.failureProbability as number }))
    .sort((a, b) => b.share - a.share || compareText(a.name, b.name));
}

/** Доля повторов в процентах: «8,7 %», «12 %». */
export function shareText(share: number): string {
  const v = share * 100;
  return `${v >= 10 || v === 0 ? Math.round(v) : decimal(v.toFixed(1))} %`;
}

export function assetStatements(r: NormalizedResult): string[] {
  const st = componentStates(r);
  if (st.total === 0) return [];
  const freq = failureFrequencies(r);
  if (freq) {
    if (!freq.length) return [t('sim.roNoFailuresMc')];
    const lines: string[] = [];
    const mean = r.meanImpactedComponents;
    if (mean !== null && mean !== undefined) {
      lines.push(t('sim.roMeanImpacted', { n: decimal(String(Math.round(mean * 10) / 10)), k: Math.max(1, Math.ceil(mean)) }));
    }
    const head = freq.slice(0, 3).map((f) => t('sim.roFreqItem', { name: f.name, share: shareText(f.share) })).join(', ');
    lines.push(t('sim.roFreqLine', { k: freq.length, head }));
    return lines;
  }
  if (st.unknown === st.total) return [t('sim.roNoStates')];
  const lines: string[] = [];
  if (st.affected.length) {
    const head = st.affected.slice(0, 3).map((a) => a.name).join(', ');
    const n = st.affected.length;
    lines.push(t('sim.roAffected', { n, head, more: n > 3 ? t('sim.roAndMore', { n: n - 3 }) : '' }));
  } else if (st.unknown === 0) {
    lines.push(t('sim.roNoneAffected'));
  } else {
    lines.push(t('sim.roNoneAffectedKnown'));
  }
  if (st.unknown > 0) lines.push(t('sim.roUnknownStates', { n: st.unknown }));
  return lines;
}

export interface ServiceLine {
  id: string;
  name: string;
  availability: number | null;
  impact: number | null;
  rto?: number | null;
  rpo?: number | null;
  recoveryMinutes?: number | null;
  dataLossMinutes?: number | null;
  hadImpact?: boolean;
}

/**
 * Бизнес-сервисы с переданными показателями (без показателей сервис не выводится). Названия —
 * из каталога сервисов модели; если его нет, сервис называется по целевому RTO, а не по UUID.
 */
export function servicesWithData(r: NormalizedResult, names?: ReadonlyMap<string, string>): ServiceLine[] {
  return r.services
    .filter((s) => s.availability !== null || s.impact !== null)
    .map((s) => {
      const known = localizeData(names?.get(s.id)) ?? readableAssetName(s.name, s.id);
      const name = known ?? (s.rto !== null ? t('sim.roServiceRto', { rto: formatMinutes(s.rto) }) : t('sim.roService'));
      return { id: s.id, name, availability: s.availability, impact: s.impact, rto: s.rto, rpo: s.rpo, recoveryMinutes: s.recoveryMinutes, dataLossMinutes: s.dataLossMinutes, hadImpact: s.hadImpact };
    })
    .sort((a, b) => (a.availability ?? 1) - (b.availability ?? 1));
}

/** Предупреждения расчёта понятным языком; неизвестные — как есть. */
export function warningText(w: string): string {
  const m = /^(\d+) control effect\(s\) matched no scenario parameter$/.exec(w.trim());
  if (m) {
    const n = Number(m[1]);
    return t('sim.roWarnNoMatch', { n });
  }
  return w;
}

export interface Metric {
  key: string;
  label: string;
  value: number;
  hint: string;
}

/** Показатели, которые есть в результате. Отсутствующие — не показываются. */
export function availableMetrics(r: NormalizedResult): Metric[] {
  const out: Metric[] = [];
  const add = (key: string, label: string, v: number | null | undefined, hint: string) => {
    if (typeof v === 'number' && Number.isFinite(v)) out.push({ key, label, value: v, hint });
  };
  add('impact', t('sim.roMImpact'), r.impactScore, t('sim.roMImpactHint'));
  add('p50', t('sim.roMP50'), r.quantiles?.p50, t('sim.roMP50Hint'));
  add('p90', t('sim.roMP90'), r.quantiles?.p90, t('sim.roMP90Hint'));
  add('p95', t('sim.roMP95'), r.quantiles?.p95, t('sim.roMP95Hint'));
  add('rto', t('sim.roMRto'), r.rto, t('sim.roMRtoHint'));
  add('rpo', t('sim.roMRpo'), r.rpo, t('sim.roMRpoHint'));
  return out;
}

export interface OutcomeSummary {
  /** Короткие утверждения, каждое — только по данным ответа. */
  lines: string[];
  measures: string;
  synthetic: string;
}


const num = (v: unknown): number | null => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

/** Пошаговый (deterministic) расчёт — ущерб при реализации сценария, не математическое ожидание. */
export function financialLossKey(mode: string | null | undefined): 'sim.roSumFinLoss' | 'sim.roSumFinLossDet' {
  return mode === 'deterministic' ? 'sim.roSumFinLossDet' : 'sim.roSumFinLoss';
}

/** Строки о деньгах по документу financial (FIN-1.0); пусто, если итога нет. */
function financialLines(f: SimulationFinancial | null | undefined): string[] {
  const total = f?.total;
  if (!f || !total) return [];
  const out: string[] = [];
  if (f.mode === 'monte_carlo') {
    if (num(total.mean_kzt) === null) return [];
    out.push(t('sim.roSumFinMc', { mean: formatKzt(total.mean_kzt), p50: formatKzt(total.p50_kzt), p90: formatKzt(total.p90_kzt) }));
    if (num(total.p50_kzt) === 0) out.push(t('sim.roSumZeroTypical'));
  } else {
    if (num(total.loss_kzt) === null) return [];
    out.push(t(financialLossKey(f.mode), { v: formatKzt(total.loss_kzt) }));
  }
  if (total.complete === false) out.push(t('sim.roSumFinPartial'));
  return out;
}

/** Пояснение про «типичный 0» уже дано в строках о деньгах. */
const hasZeroMoneyNote = (f: SimulationFinancial | null | undefined) => f?.mode === 'monte_carlo' && num(f.total?.p50_kzt) === 0;

/**
 * Краткий человеческий вывод. Утверждения строятся только из переданных значений; если данных нет,
 * об этом сказано прямо. Про меры защиты — только факт применения набора, без оценки эффективности.
 */
export function outcomeSummary(
  r: NormalizedResult,
  run: Pick<RunRead, 'control_set_id'>,
  names: { scenario: string; controlSet?: string | null },
  fmt: (v: number) => string,
  financial?: SimulationFinancial | null,
): OutcomeSummary {
  const lines: string[] = [];
  const services = servicesWithData(r);
  // деньги идут первыми: условный показатель последствий — вторым
  lines.push(...financialLines(financial));
  if (r.impactScore !== null) lines.push(t('sim.roSumImpact', { name: names.scenario, v: fmt(r.impactScore) }));
  const p50 = r.quantiles?.p50 ?? null;
  const p90 = r.quantiles?.p90 ?? null;
  if (p50 !== null && p90 !== null) lines.push(t('sim.roSumSpread', { p50: fmt(p50), p90: fmt(p90) }));
  if (p50 === 0 && !hasZeroMoneyNote(financial)) lines.push(t('sim.roSumZeroTypical'));
  lines.push(...assetStatements(r));
  if (services.length) lines.push(t('sim.roSumServices', { n: services.length }));
  if (!lines.length) lines.push(t('sim.roSumNoMetrics'));

  const measures = run.control_set_id
    ? t('sim.roMeasuresApplied', { name: names.controlSet ?? t('sim.roControlSetFallback') })
    : t('sim.roMeasuresNone');
  const synthetic = t('sim.roSynthetic');
  return { lines, measures, synthetic };
}

// ---------- сравнение ----------

/** Сопоставимый запуск «без мер / с мерами» для данного, по правилам backend сравнения. */
export function counterpartFor(run: RunRead, runs: readonly RunRead[]): { baseline: RunRead; treated: RunRead } | null {
  const others = runs.filter((r) => r.id !== run.id).sort((a, b) => b.created_at.localeCompare(a.created_at));
  if (run.control_set_id === null) {
    const tr = others.find((x) => isComparablePair(run, x));
    return tr ? { baseline: run, treated: tr } : null;
  }
  const b = others.find((x) => isComparablePair(x, run));
  return b ? { baseline: b, treated: run } : null;
}

/**
 * Проверка сопоставимой пары по журналу запусков (GET /simulation-runs, последние 200).
 * Отсутствие пары утверждается только по фактически проверенной выборке:
 *  - unavailable — роль не может читать журнал (запрос не выполняется), вывода о паре нет;
 *  - loading / error — вывода о паре нет; при ошибке источник называется и предлагается повтор;
 *  - pair-found — пара найдена (даже если журнал неполный);
 *  - pair-not-found — с охватом checked-complete (проверены все запуски) или checked-partial
 *    (total > items.length: проверены только последние, более ранние — нет).
 */
export type PairCheckState = 'unavailable' | 'loading' | 'error' | 'pair-found' | 'pair-not-found';
export type PairCoverage = 'checked-complete' | 'checked-partial';

export interface PairCheck {
  state: PairCheckState;
  coverage: PairCoverage | null;
  pair: { baseline: RunRead; treated: RunRead } | null;
  checked: number;
  total: number | null;
}

export function pairCheck(
  run: RunRead,
  source: { allowed: boolean; isLoading: boolean; error: unknown; data?: { items: RunRead[]; total: number } },
): PairCheck {
  const none = { pair: null, checked: 0, total: null, coverage: null };
  if (!source.allowed) return { state: 'unavailable', ...none };
  if (!source.data) return { state: source.error ? 'error' : 'loading', ...none };
  const { items, total } = source.data;
  const coverage: PairCoverage = total > items.length ? 'checked-partial' : 'checked-complete';
  const pair = counterpartFor(run, items);
  return { state: pair ? 'pair-found' : 'pair-not-found', coverage, pair, checked: items.length, total };
}
