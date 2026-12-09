// Обзор: производные только из подтверждённых серверных данных (реестр рисков, сводка рисков,
// модели инфраструктуры, сценарии, наборы мер защиты, запуски моделирования).
// Никаких вычисленных «индексов» и оценок: только счётчики и фильтры по полям API.
// Обзор живёт в Рабочей панели; риски из «Требует внимания» открываются в карточке риска Рабочей
// панели (/workspace/risks/:riskId), остальные переходы — на страницы технической консоли (/console/...).

import type { ControlSetRead, ModelRead, RiskDashboard, RiskRead, RunRead, ScenarioVersionRead } from '../api/types';
import { consoleUrl, ROUTES, workspaceUrl } from '../routes';
import { lazyRecord, pluralRu, t } from '../i18n/core';
import { BAND_LABEL, label, RISK_STATUS_LABEL } from './labels';
import { localizeData } from '../i18n/demoData';

/**
 * Подпись переходов из рабочей панели на технические страницы консоли (русский текст).
 * Для интерфейса используйте t('sim.ovToConsole'): константа не следует за языком.
 */
export const TO_CONSOLE = 'Открыть в консоли';

export type SourceId = 'models' | 'scenarios' | 'controlSets' | 'runs' | 'risks' | 'dashboard';

/** Названия источников для пользователя (ошибки, «проверено», заметка о данных). */
export const SOURCE_LABEL: Record<SourceId, string> = lazyRecord<SourceId>({
  risks: () => t('sim.ovSrcRisks'),
  dashboard: () => t('sim.ovSrcDashboard'),
  runs: () => t('sim.ovSrcRuns'),
  models: () => t('sim.ovSrcModels'),
  scenarios: () => t('sim.ovSrcScenarios'),
  controlSets: () => t('sim.ovSrcControlSets'),
});

/** Источник данных: `undefined` — роль не может его читать, он ещё не загружен или не загрузился. */
export interface OverviewData {
  models?: ModelRead[];
  scenarios?: ScenarioVersionRead[];
  controlSets?: ControlSetRead[];
  runs?: RunRead[];
  runsTotal?: number;
  risks?: RiskRead[];
  dashboard?: RiskDashboard;
  /** Источники, запрос которых окончательно завершился ошибкой. */
  errors?: Partial<Record<SourceId, boolean>>;
}

/**
 * Активные риски — те, по которым ещё нужно решение или план (backend: identified → assessed →
 * treatment_planned). `accepted` (риск принят) и `closed` не требуют плана реагирования.
 */
export const ACTIVE_RISK_STATUSES: readonly string[] = ['identified', 'assessed', 'treatment_planned'];
export const isActiveRisk = (r: RiskRead) => ACTIVE_RISK_STATUSES.includes(r.status);

export type Severity = 'critical' | 'high' | 'medium';

export interface AttentionItem {
  key: string;
  severity: Severity;
  title: string;
  meta: string;
  to: string;
  /** Ссылка ведёт в техническую консоль (помечается «Открыть в консоли»). */
  console: boolean;
  /** Для сортировки внутри одного уровня: новее — выше. */
  at: string;
}

const SEVERITY_ORDER: Record<Severity, number> = { critical: 0, high: 1, medium: 2 };

/** Текущий уровень риска: после мер, если оценён остаточный риск, иначе до мер (как в сводке API). */
export function currentBand(r: RiskRead): string | null {
  return r.latest_residual_band ?? r.latest_inherent_band;
}

/**
 * `riskCard` — роль может открыть карточку риска (GET /risks/{risk_id}): тогда риск ведёт в
 * Рабочую панель, иначе — в реестр консоли (риски в списке есть только при праве чтения реестра).
 */
export function attentionItems(d: OverviewData, scenarioName: (id: string) => string, opts: { riskCard?: boolean } = {}): AttentionItem[] {
  const out: AttentionItem[] = [];
  const riskTo = (id: string) => (opts.riskCard ? { to: workspaceUrl.risk(id), console: false } : { to: ROUTES.risks, console: true });

  if (d.dashboard && d.dashboard.overdue_actions > 0) {
    out.push({
      key: 'overdue-actions',
      severity: 'high',
      title: t('sim.ovAttOverdueTitle', { n: d.dashboard.overdue_actions }),
      meta: t('sim.ovAttOverdueMeta'),
      to: ROUTES.risks,
      console: true,
      at: '9999',
    });
  }

  for (const r of d.risks ?? []) {
    if (!isActiveRisk(r)) continue;
    const band = currentBand(r);
    // «Открытые» меры — planned/in_progress (как open_action_count в API)
    if ((band === 'critical' || band === 'high') && r.open_action_count === 0) {
      // treatment_planned без открытых мер: все меры завершены или отменены, а уровень остаётся высоким
      const planDone = r.status === 'treatment_planned';
      out.push({
        key: `risk-noaction-${r.id}`,
        severity: band === 'critical' ? 'critical' : 'high',
        title: `${r.code} · ${localizeData(r.title)}`,
        meta: planDone
          ? t('sim.ovAttPlanDone', { band: label(BAND_LABEL, band) })
          : t('sim.ovAttNoAction', { band: label(BAND_LABEL, band) }),
        ...riskTo(r.id),
        at: r.updated_at,
      });
    } else if (r.assessment_count === 0) {
      out.push({
        key: `risk-unassessed-${r.id}`,
        severity: 'medium',
        title: `${r.code} · ${localizeData(r.title)}`,
        meta: t('sim.ovAttUnassessed', { status: label(RISK_STATUS_LABEL, r.status) }),
        ...riskTo(r.id),
        at: r.updated_at,
      });
    }
  }

  for (const r of d.runs ?? []) {
    if (r.status !== 'failed') continue;
    out.push({
      key: `run-${r.id}`,
      severity: 'high',
      title: t('sim.ovAttRunFailed', { name: scenarioName(r.scenario_version_id) }),
      meta: r.control_set_id ? t('sim.ovAttRunWithControls') : t('sim.ovAttRunNoControls'),
      to: consoleUrl.run(r.id),
      console: true,
      at: r.updated_at,
    });
  }

  for (const m of d.models ?? []) {
    if (m.status !== 'validating') continue;
    out.push({
      key: `model-${m.id}`,
      severity: 'medium',
      title: t('sim.ovAttModelTitle', { name: localizeData(m.name), version: m.version_no }),
      meta: t('sim.ovAttModelMeta'),
      to: consoleUrl.model(m.id),
      console: true,
      at: m.updated_at,
    });
  }

  return out.sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity] || b.at.localeCompare(a.at));
}

export type StepState = 'done' | 'next' | 'open' | 'locked' | 'unknown' | 'error';

export interface WorkflowStep {
  id: 'contour' | 'scenario' | 'run' | 'compare' | 'risk';
  title: string;
  purpose: string;
  /** Фактическое состояние по данным сервера; пусто, если данных нет. */
  fact: string | null;
  state: StepState;
  to: string;
  cta: string;
  /** Ссылка ведёт в техническую консоль (помечается «Открыть в консоли»). */
  console: boolean;
  /** Источники шага, которые не загрузились (для сообщения и повторной попытки). */
  failed: SourceId[];
}

export interface StepAccess {
  contour: boolean;
  scenario: boolean;
  run: boolean;
  /** Право создать запуск: тогда шаг ведёт в сценарий Рабочей панели, иначе — к списку запусков в консоли. */
  runCreate?: boolean;
  compare: boolean;
  risk: boolean;
}

/** Число с русским существительным («3 риска»); формы передаёт вызывающий. */
export const count = (n: number, one: string, few: string, many: string) => `${n} ${pluralRu(n, one, few, many)}`;

/**
 * Поля, которые backend сравнения требует совпадающими (routers/comparisons.py: model, scenario,
 * parameter set, master seed, iterations), плюс оба запуска завершены, baseline — без набора мер,
 * treated — с набором мер.
 */
const PAIR_FIELDS = ['model_id', 'scenario_version_id', 'parameter_set_version_id', 'master_seed', 'iteration_count'] as const;

export function isComparablePair(baseline: RunRead, treated: RunRead): boolean {
  return (
    baseline.id !== treated.id &&
    baseline.status === 'completed' &&
    treated.status === 'completed' &&
    baseline.control_set_id === null &&
    treated.control_set_id !== null &&
    PAIR_FIELDS.every((f) => baseline[f] === treated[f])
  );
}

/** Самая свежая сопоставимая пара «без мер / с мерами» среди загруженных запусков. */
export function findComparablePair(runs: RunRead[]): { baseline: RunRead; treated: RunRead } | null {
  const completed = runs.filter((r) => r.status === 'completed');
  const treated = completed.filter((r) => r.control_set_id !== null).sort((a, b) => b.created_at.localeCompare(a.created_at));
  const baselines = completed.filter((r) => r.control_set_id === null).sort((a, b) => b.created_at.localeCompare(a.created_at));
  for (const t of treated) {
    const b = baselines.find((x) => isComparablePair(x, t));
    if (b) return { baseline: b, treated: t };
  }
  return null;
}

/**
 * Рабочий путь из пяти шагов. «Готово» — только если сервер подтверждает наличие результата шага.
 * Первый незавершённый доступный шаг помечается как следующий. Если обязательный источник шага
 * не загрузился — состояние «ошибка» с названием источника (а не бесконечная загрузка).
 */
export function workflowSteps(d: OverviewData, access: StepAccess): WorkflowStep[] {
  const models = d.models;
  const published = models?.filter((m) => m.status === 'published').length;
  // к запуску готовы только сценарии опубликованных моделей (сценарии архивных моделей не запускаются)
  const launchableModels = models ? new Set(models.filter((m) => m.status === 'published').map((m) => m.id)) : null;
  const scenarios = d.scenarios?.filter((s) => s.status === 'published' && (!launchableModels || launchableModels.has(s.model_id))).length;
  const completed = d.runs?.filter((r) => r.status === 'completed');
  const treated = completed?.filter((r) => r.control_set_id).length;
  const pair = d.runs ? findComparablePair(d.runs) : undefined;
  const partialRuns = d.runs !== undefined && d.runsTotal !== undefined && d.runsTotal > d.runs.length;
  const controlSets = d.controlSets?.filter((c) => c.status === 'published').length;
  const risks = d.dashboard?.total ?? d.risks?.length;

  let compareFact: string | null = null;
  if (pair) compareFact = t('sim.ovFactPair');
  else if (treated !== undefined) {
    compareFact = treated === 0 ? t('sim.ovFactNoTreated') : t('sim.ovFactNoPair');
    if (partialRuns) compareFact += t('sim.ovFactPartial', { n: d.runs!.length });
  }
  if (compareFact && controlSets !== undefined) compareFact += t('sim.ovFactControlSets', { n: controlSets });

  const steps: Array<Omit<WorkflowStep, 'state' | 'failed'> & { done: boolean | undefined; allowed: boolean; sources: SourceId[] }> = [
    {
      id: 'contour',
      title: t('sim.ovStepContourTitle'),
      purpose: t('sim.ovStepContourPurpose'),
      allowed: access.contour,
      sources: ['models'],
      done: published === undefined ? undefined : published > 0,
      fact: models === undefined ? null : models.length === 0 ? t('sim.ovFactNoModels') : t('sim.ovFactPublished', { p: published ?? 0, n: models.length }),
      to: ROUTES.models,
      cta: t('sim.ovCtaModels'),
      console: true,
    },
    {
      id: 'scenario',
      title: t('sim.ovStepScenarioTitle'),
      purpose: t('sim.ovStepScenarioPurpose'),
      allowed: access.scenario,
      sources: ['scenarios'],
      done: scenarios === undefined ? undefined : scenarios > 0,
      fact: scenarios === undefined ? null : scenarios ? t('sim.ovFactScenarios', { n: scenarios }) : t('sim.ovFactNoScenarios'),
      to: ROUTES.scenarios,
      cta: t('sim.ovCtaScenarios'),
      console: true,
    },
    {
      id: 'run',
      title: t('sim.ovStepRunTitle'),
      purpose: t('sim.ovStepRunPurpose'),
      allowed: access.run,
      sources: ['runs'],
      done: completed === undefined ? undefined : completed.length > 0,
      fact: completed === undefined ? null : completed.length ? t('sim.ovFactCompleted', { n: completed.length }) : t('sim.ovFactNoCompleted'),
      to: access.runCreate ? ROUTES.workspaceNewRun : ROUTES.runs,
      cta: access.runCreate ? t('sim.ovCtaNewRun') : t('sim.ovCtaRuns'),
      console: !access.runCreate,
    },
    {
      id: 'compare',
      title: t('sim.ovStepCompareTitle'),
      purpose: t('sim.ovStepComparePurpose'),
      allowed: access.compare,
      sources: ['runs', 'controlSets'],
      done: pair === undefined ? undefined : pair !== null,
      fact: compareFact,
      to: consoleUrl.compare(pair ? { baseline: pair.baseline.id, treated: pair.treated.id } : undefined),
      cta: pair ? t('sim.ovCtaCompareOpen') : t('sim.ovCtaComparePick'),
      console: true,
    },
    {
      id: 'risk',
      title: t('sim.ovStepRiskTitle'),
      purpose: t('sim.ovStepRiskPurpose'),
      allowed: access.risk,
      sources: ['dashboard', 'risks'],
      done: risks === undefined ? undefined : risks > 0,
      fact:
        risks === undefined
          ? null
          : risks
            ? t('sim.ovFactRisks', { n: risks }) + (d.dashboard ? t('sim.ovFactOpenActions', { n: d.dashboard.open_actions }) : '')
            : t('sim.ovFactNoRisks'),
      to: ROUTES.risks,
      cta: t('sim.ovCtaRisks'),
      console: true,
    },
  ];

  let nextMarked = false;
  return steps.map(({ done, allowed, sources, ...s }) => {
    const failed = allowed ? sources.filter((src) => d.errors?.[src]) : [];
    let state: StepState;
    if (!allowed) state = 'locked';
    else if (done === undefined) state = failed.length ? 'error' : 'unknown';
    else if (done) state = 'done';
    else if (!nextMarked) {
      state = 'next';
      nextMarked = true;
    } else state = 'open';
    return { ...s, state, failed };
  });
}

/** Распределение рисков по уровням из сводки API; «не оценены» — остаток от общего числа. */
/** Терминальные статусы риска: принятые и закрытые не входят в «активные» (как на странице «Риски»). */
export const CLOSED_RISK_STATUSES: ReadonlySet<string> = new Set(['accepted', 'closed']);

/**
 * Уровни только активных рисков — по последней оценке после мер, иначе до мер. Сводка сервера
 * (risk-dashboard) считает и закрытые риски, поэтому при доступном списке берётся он.
 */
export function activeBandBreakdown(
  risks: ReadonlyArray<{ status: string; latest_residual_band?: string | null; latest_inherent_band?: string | null }>,
): { rows: Array<{ band: string; label: string; count: number }>; total: number } {
  const active = risks.filter((r) => !CLOSED_RISK_STATUSES.has(r.status));
  const counts: Record<string, number> = {};
  for (const r of active) {
    const band = r.latest_residual_band ?? r.latest_inherent_band ?? 'unassessed';
    counts[band] = (counts[band] ?? 0) + 1;
  }
  const order = ['critical', 'high', 'medium', 'low'];
  const rows = order.map((b) => ({ band: b, label: label(BAND_LABEL, b), count: counts[b] ?? 0 }));
  if (counts.unassessed) rows.push({ band: 'unassessed', label: t('sim.ovUnassessed'), count: counts.unassessed });
  return { rows, total: active.length };
}

/**
 * Критические и высокие активные риски до мер (последняя оценка «до») и после мер (последняя «после»,
 * иначе «до»). Показывает эффект мер там, где сводка «после» одна скрывает историю.
 */
export function beforeAfterHighBands(
  risks: ReadonlyArray<{ status: string; latest_residual_band?: string | null; latest_inherent_band?: string | null }>,
): { before: number; after: number; criticalBefore: number; assessed: number } {
  const hi = (b: string | null | undefined) => b === 'critical' || b === 'high';
  const active = risks.filter((r) => !CLOSED_RISK_STATUSES.has(r.status) && (r.latest_inherent_band || r.latest_residual_band));
  let before = 0;
  let after = 0;
  let criticalBefore = 0;
  for (const r of active) {
    if ((r.latest_inherent_band ?? r.latest_residual_band) === 'critical') criticalBefore += 1;
    if (hi(r.latest_inherent_band ?? r.latest_residual_band)) before += 1;
    if (hi(r.latest_residual_band ?? r.latest_inherent_band)) after += 1;
  }
  return { before, after, criticalBefore, assessed: active.length };
}

/**
 * Последний запуск на каждую связку «сценарий + режим расчёта + с мерами / без мер»: повторные прогоны
 * одного демо-сценария не забивают список. Порядок — от новых к старым; hidden — сколько запусков свёрнуто.
 */
export function latestRunPerScenario<T extends { created_at: string; scenario_version_id: string; mode?: string | null; control_set_id: string | null }>(
  runs: readonly T[],
  limit: number,
): { items: T[]; hidden: number } {
  const sorted = [...runs].sort((a, b) => b.created_at.localeCompare(a.created_at));
  const seen = new Set<string>();
  const unique: T[] = [];
  for (const r of sorted) {
    const key = `${r.scenario_version_id}|${r.mode ?? ''}|${r.control_set_id ? 'treated' : 'baseline'}`;
    if (seen.has(key)) continue;
    seen.add(key);
    unique.push(r);
  }
  return { items: unique.slice(0, limit), hidden: runs.length - Math.min(unique.length, limit) };
}

export function bandBreakdown(dashboard: RiskDashboard): Array<{ band: string; label: string; count: number }> {
  const order = ['critical', 'high', 'medium', 'low'];
  const rows = order.map((b) => ({ band: b, label: label(BAND_LABEL, b), count: dashboard.by_band[b] ?? 0 }));
  for (const [b, n] of Object.entries(dashboard.by_band)) if (!order.includes(b)) rows.push({ band: b, label: b, count: n });
  const assessed = rows.reduce((a, r) => a + r.count, 0);
  if (dashboard.total > assessed) rows.push({ band: 'unassessed', label: t('sim.ovUnassessed'), count: dashboard.total - assessed });
  return rows;
}
