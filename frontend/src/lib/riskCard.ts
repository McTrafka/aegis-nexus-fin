// Рабочая панель: список рисков и карточка риска (/workspace/risks, /workspace/risks/:riskId).
//
// Чистая presentation-логика без React: приоритет и фильтры списка, оценка до/после мер,
// порядок и просрочка мер реагирования, владелец, расшифровка asset_ids по компонентам модели.
// Только поля OpenAPI 0.17.0-working (RiskRead, AssessmentRead, ActionRead, ComponentRead).
// Никаких собственных индексов, процентов эффективности и других неподтверждённых метрик.

import type { ActionRead, AssessmentRead, ComponentRead, RiskRead } from '../api/types';
import { BAND_LABEL, label, labelCap } from './labels';
import { ACTIVE_RISK_STATUSES, currentBand } from './overview';
import { compareText, t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

export { currentBand };

// ---------------------------------------------------------------- риск: статус и уровень

/** Активный риск — нужно решение или план (identified → assessed → treatment_planned). */
export const isActive = (r: Pick<RiskRead, 'status'>) => ACTIVE_RISK_STATUSES.includes(r.status);

/** Принятые и закрытые риски не требуют плана реагирования и не попадают в предупреждения. */
export const isSettled = (r: Pick<RiskRead, 'status'>) => r.status === 'accepted' || r.status === 'closed';

const isHighBand = (band: string | null) => band === 'critical' || band === 'high';

export type AttentionReason = 'unassessed' | 'no-open-actions';

/**
 * Почему активный риск требует внимания — только по полям RiskRead (без /actions):
 *  - `unassessed` — по риску нет ни одной оценки;
 *  - `no-open-actions` — текущий уровень высокий или критический, а открытых мер нет.
 * Просрочку мер по одному RiskRead определить нельзя, поэтому в списке она не утверждается.
 */
export function attentionReasons(r: RiskRead): AttentionReason[] {
  if (!isActive(r)) return [];
  if (r.assessment_count === 0) return ['unassessed'];
  return isHighBand(currentBand(r)) && r.open_action_count === 0 ? ['no-open-actions'] : [];
}

export const needsAttention = (r: RiskRead) => attentionReasons(r).length > 0;

export function attentionText(r: RiskRead): string | null {
  const reasons = attentionReasons(r);
  if (reasons.includes('unassessed')) return t('infra.rcUnassessed');
  if (reasons.includes('no-open-actions')) {
    return r.status === 'treatment_planned'
      ? t('infra.rcNoOpenReassess')
      : t('infra.rcBandNoOpen', { band: label(BAND_LABEL, currentBand(r)) });
  }
  return null;
}

// ---------------------------------------------------------------- список: приоритет и фильтры

/**
 * Группы приоритета списка (меньше — выше):
 *  0 — активные критические; 1 — активные высокие; 2 — активные без оценки;
 *  3 — активные без открытых мер; 4 — остальные активные; 5 — принятые и закрытые.
 * Уровень — текущий (после мер, если есть остаточная оценка, иначе до мер).
 */
export function priorityGroup(r: RiskRead): number {
  if (!isActive(r)) return 5;
  const band = currentBand(r);
  if (band === 'critical') return 0;
  if (band === 'high') return 1;
  if (r.assessment_count === 0 || band === null) return 2;
  if (r.open_action_count === 0) return 3;
  return 4;
}

const score = (r: RiskRead) => r.latest_residual_score ?? r.latest_inherent_score ?? -1;

/** Сортировка списка: группа приоритета → текущий балл ↓ → обновлён ↓ → код. */
export function sortRisks(risks: readonly RiskRead[]): RiskRead[] {
  return [...risks].sort(
    (a, b) =>
      priorityGroup(a) - priorityGroup(b) ||
      score(b) - score(a) ||
      b.updated_at.localeCompare(a.updated_at) ||
      compareText(a.code, b.code),
  );
}

export type RiskView = 'active' | 'attention' | 'settled' | 'all';

export const RISK_VIEWS: Array<{ id: RiskView; label: string }> = [
  { id: 'active', get label() { return t('infra.rcViewActive'); } },
  { id: 'attention', get label() { return t('infra.rcViewAttention'); } },
  { id: 'settled', get label() { return t('infra.rcViewSettled'); } },
  { id: 'all', get label() { return t('infra.rcViewAll'); } },
];

export function parseView(v: string | null | undefined): RiskView {
  return RISK_VIEWS.some((x) => x.id === v) ? (v as RiskView) : 'active';
}

export function filterRisks(risks: readonly RiskRead[], view: RiskView): RiskRead[] {
  switch (view) {
    case 'active':
      return risks.filter(isActive);
    case 'attention':
      return risks.filter(needsAttention);
    case 'settled':
      return risks.filter(isSettled);
    default:
      return [...risks];
  }
}

export function viewCounts(risks: readonly RiskRead[]): Record<RiskView, number> {
  return {
    active: risks.filter(isActive).length,
    attention: risks.filter(needsAttention).length,
    settled: risks.filter(isSettled).length,
    all: risks.length,
  };
}

/**
 * Честная пометка о неполной выборке: backend отдаёт не больше limit записей, упорядоченных по
 * времени изменения (ORDER BY updated_at DESC). `null` — загружены все.
 */
export function coverageNote(loaded: number, total: number | undefined): string | null {
  if (total === undefined || total <= loaded) return null;
  return t('infra.rcCoverage', { loaded, total });
}

// ---------------------------------------------------------------- владелец

/** Владелец без UUID: API не отдаёт имя произвольного пользователя, имя не придумывается. */
export function ownerText(ownerId: string | null | undefined, currentUserId: string | null | undefined): string {
  if (!ownerId) return t('infra.rcOwnerNone');
  if (currentUserId && ownerId === currentUserId) return t('infra.rcOwnerYou');
  return t('infra.rcOwnerOther');
}

// ---------------------------------------------------------------- оценка

export const bandText = (band: string | null | undefined) => (band ? labelCap(BAND_LABEL, band) : t('infra.rcNoAssessment'));

export type Trend = 'none' | 'no-residual' | 'lower' | 'same' | 'higher';

export interface TrendView {
  trend: Trend;
  text: string;
  tone: 'muted' | 'ok' | 'warn';
}

/** Как изменилась оценка после мер — только по баллам API (до мер / после мер). */
export function assessmentTrend(r: Pick<RiskRead, 'latest_inherent_score' | 'latest_residual_score'>): TrendView {
  const before = r.latest_inherent_score;
  const after = r.latest_residual_score;
  if (before === null) return { trend: 'none', text: t('infra.rcTrendNone'), tone: 'muted' };
  if (after === null) return { trend: 'no-residual', text: t('infra.rcTrendNoResidual'), tone: 'muted' };
  if (after < before) return { trend: 'lower', text: t('infra.rcTrendLower', { before, after }), tone: 'ok' };
  if (after === before) return { trend: 'same', text: t('infra.rcTrendSame'), tone: 'warn' };
  return { trend: 'higher', text: t('infra.rcTrendHigher', { before, after }), tone: 'warn' };
}

/** История оценок: последняя первой (по времени оценки, затем по id для устойчивости). */
export function sortAssessments(items: readonly AssessmentRead[]): AssessmentRead[] {
  return [...items].sort((a, b) => b.assessed_at.localeCompare(a.assessed_at) || b.id.localeCompare(a.id));
}

/** Начальные значения формы оценки: последняя оценка риска; без оценок — 3×3 и пустые остальные поля. */
export interface AssessmentFormDefaults {
  likelihood: string;
  impact: string;
  resLikelihood: string;
  resImpact: string;
  freq: string;
  resFreq: string;
  rationale: string;
}
export function assessmentDefaults(items: readonly AssessmentRead[] | undefined): AssessmentFormDefaults {
  const last = items && items.length ? sortAssessments(items)[0] : undefined;
  const s = (v: number | string | null | undefined) => (v === null || v === undefined ? '' : String(v));
  if (!last) return { likelihood: '3', impact: '3', resLikelihood: '', resImpact: '', freq: '', resFreq: '', rationale: '' };
  return {
    likelihood: s(last.likelihood),
    impact: s(last.impact),
    resLikelihood: s(last.residual_likelihood),
    resImpact: s(last.residual_impact),
    freq: s(last.annual_frequency),
    resFreq: s(last.residual_annual_frequency),
    rationale: '',
  };
}

// ---------------------------------------------------------------- меры реагирования

export const OPEN_ACTION_STATUSES: readonly string[] = ['planned', 'in_progress'];
export const isOpenAction = (a: Pick<ActionRead, 'status'>) => OPEN_ACTION_STATUSES.includes(a.status);

/** Текущая календарная дата пользователя в форме YYYY-MM-DD (как due_date в API). */
export function localToday(now: Date = new Date()): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())}`;
}

/** Просрочена только открытая мера (planned / in_progress) со сроком раньше текущей даты. */
export function isOverdue(a: Pick<ActionRead, 'status' | 'due_date'>, today: string): boolean {
  return isOpenAction(a) && !!a.due_date && a.due_date.slice(0, 10) < today;
}

export type ActionGroup = 'overdue' | 'open' | 'completed' | 'cancelled' | 'other';

export function actionGroup(a: ActionRead, today: string): ActionGroup {
  if (isOverdue(a, today)) return 'overdue';
  if (isOpenAction(a)) return 'open';
  if (a.status === 'completed') return 'completed';
  if (a.status === 'cancelled') return 'cancelled';
  return 'other';
}

const GROUP_ORDER: Record<ActionGroup, number> = { overdue: 0, open: 1, completed: 2, other: 3, cancelled: 4 };

/** Порядок мер: просроченные открытые → запланированные и выполняемые → завершённые → отменённые. */
export function sortActions(items: readonly ActionRead[], today: string): ActionRead[] {
  const due = (a: ActionRead) => a.due_date ?? '9999-12-31';
  return [...items].sort((a, b) => {
    const ga = actionGroup(a, today);
    const gb = actionGroup(b, today);
    if (ga !== gb) return GROUP_ORDER[ga] - GROUP_ORDER[gb];
    if (ga === 'overdue' || ga === 'open') return due(a).localeCompare(due(b)) || compareText(localizeData(a.title), localizeData(b.title));
    return (b.completed_at ?? b.updated_at).localeCompare(a.completed_at ?? a.updated_at) || compareText(localizeData(a.title), localizeData(b.title));
  });
}

export interface ActionsSummary {
  total: number;
  open: number;
  overdue: number;
  /** Сообщение о состоянии плана реагирования; `null` — открытые меры есть и не просрочены. */
  message: string | null;
  tone: 'muted' | 'warn' | 'info';
}

/** Состояние плана реагирования по фактическим мерам из GET /risks/{id}/actions. */
export function actionsSummary(risk: RiskRead, items: readonly ActionRead[], today: string): ActionsSummary {
  const open = items.filter(isOpenAction).length;
  const overdue = items.filter((a) => isOverdue(a, today)).length;
  const base = { total: items.length, open, overdue };
  if (!items.length) return { ...base, message: t('infra.rcNoActionsYet'), tone: 'muted' };
  if (overdue) {
    return {
      ...base,
      message: t('infra.rcOverdue', { n: overdue }),
      tone: 'warn',
    };
  }
  if (!open && isActive(risk) && isHighBand(currentBand(risk))) {
    return { ...base, message: t('infra.rcNoOpenRecheck'), tone: 'warn' };
  }
  if (!open) return { ...base, message: t('infra.rcNoOpen'), tone: 'info' };
  return { ...base, message: null, tone: 'info' };
}

/** Доказательство выполнения: без evidence выполнение не называется подтверждённым. */
export function evidenceText(a: Pick<ActionRead, 'status' | 'evidence'>): string | null {
  const ev = a.evidence?.trim();
  if (ev) return ev;
  return a.status === 'completed' ? t('infra.rcNoEvidence') : null;
}

// ---------------------------------------------------------------- следующее действие

/**
 * Понятное следующее действие владельца. Если меры ещё не загружены (или не загрузились),
 * используются только счётчики RiskRead и просрочка не утверждается.
 */
export function nextStep(risk: RiskRead, actions: readonly ActionRead[] | undefined, today: string): string {
  if (risk.status === 'closed') return t('infra.rcNextClosed');
  if (risk.status === 'accepted') return t('infra.rcNextAccepted');
  if (risk.assessment_count === 0 || risk.latest_inherent_score === null) {
    return t('infra.rcNextAssess');
  }
  const overdue = actions?.filter((a) => isOverdue(a, today)).length ?? 0;
  if (overdue) return t('infra.rcNextOverdue');
  const open = actions ? actions.filter(isOpenAction).length : risk.open_action_count;
  if (!open && isHighBand(currentBand(risk))) {
    return risk.action_count > 0 || risk.status === 'treatment_planned'
      ? t('infra.rcNextReassess')
      : t('infra.rcNextAssign', { band: bandLower(currentBand(risk)) });
  }
  if (open) {
    return risk.latest_residual_score === null
      ? t('infra.rcNextDoOpenAssess', { n: open })
      : t('infra.rcNextDoOpen', { n: open });
  }
  if (risk.latest_residual_score === null && risk.action_count > 0) return t('infra.rcNextAssessAfter');
  return t('infra.rcNextDecide');
}

// ---------------------------------------------------------------- затронутые активы

export interface ResolvedAssets {
  /** Сопоставленные компоненты в порядке asset_ids (без повторов). */
  known: ComponentRead[];
  /** ID, которых нет среди загруженных компонентов модели. */
  unknown: string[];
}

/** Сопоставление asset_ids с компонентами модели; повторяющиеся ID учитываются один раз. */
export function resolveAssets(assetIds: readonly string[], components: readonly ComponentRead[]): ResolvedAssets {
  const byId = new Map(components.map((c) => [c.id, c] as const));
  const known: ComponentRead[] = [];
  const unknown: string[] = [];
  for (const id of new Set(assetIds)) {
    const c = byId.get(id);
    if (c) known.push(c);
    else unknown.push(id);
  }
  return { known, unknown };
}

export const uniqueAssetCount = (assetIds: readonly string[]) => new Set(assetIds).size;

export function unknownAssetsText(n: number): string {
  return t('infra.rcUnknownAssets', { n });
}

const withAssets = (n: number) => t('infra.rcWithAssets', { n });

export type AssetsState =
  | { kind: 'none' }
  | { kind: 'no-model'; count: number }
  | { kind: 'no-access'; count: number }
  | { kind: 'loading'; count: number }
  | { kind: 'error'; count: number }
  | { kind: 'resolved'; count: number; known: ComponentRead[]; unknown: string[]; truncated: boolean };

export interface AssetsInput {
  assetIds: readonly string[];
  modelId: string | null;
  /** Роль может прочитать состав модели (известно по статусу модели или заранее известно, что нет). */
  access: 'yes' | 'no' | 'unknown';
  components?: { items: readonly ComponentRead[]; total: number };
  loading?: boolean;
  error?: boolean;
}

/** Состояние блока «Затронутые активы» — без UUID в основном интерфейсе. */
export function assetsState(i: AssetsInput): AssetsState {
  const n = uniqueAssetCount(i.assetIds);
  if (!n) return { kind: 'none' };
  if (!i.modelId) return { kind: 'no-model', count: n };
  if (i.access === 'no') return { kind: 'no-access', count: n };
  if (i.components) {
    const { known, unknown } = resolveAssets(i.assetIds, i.components.items);
    return { kind: 'resolved', count: n, known, unknown, truncated: i.components.items.length < i.components.total };
  }
  if (i.error) return { kind: 'error', count: n };
  return { kind: 'loading', count: n };
}

export function assetsHeadline(s: AssetsState): string {
  switch (s.kind) {
    case 'none':
      return t('infra.rcAssetsNone');
    case 'no-model':
      return `${withAssets(s.count)}. ${t('infra.rcAssetsNoModel')}`;
    case 'no-access':
      return `${withAssets(s.count)}. ${t('infra.rcAssetsNoAccess')}`;
    case 'loading':
      return `${withAssets(s.count)}. ${t('infra.rcAssetsLoading')}`;
    case 'error':
      return `${withAssets(s.count)}. ${t('infra.rcAssetsError')}`;
    case 'resolved':
      return withAssets(s.count);
  }
}

// ---------------------------------------------------------------- подписи

export const scoreText = (v: number | null | undefined) => (v === null || v === undefined ? '—' : String(v));

/** Вероятность × влияние (шкала 1–5); `null`, если одной из величин нет. */
export function factorsText(likelihood: number | null | undefined, impact: number | null | undefined): string | null {
  if (likelihood === null || likelihood === undefined || impact === null || impact === undefined) return null;
  return t('infra.rcFactors', { l: likelihood, i: impact, r: likelihood * impact });
}

export const bandLower = (band: string | null | undefined) => label(BAND_LABEL, band);

/** Срок меры (YYYY-MM-DD) → ДД.ММ.ГГГГ без сдвига часового пояса. */
export function formatDueDate(due: string | null | undefined): string {
  if (!due) return t('infra.rcDueNone');
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(due);
  return m ? `${m[3]}.${m[2]}.${m[1]}` : due;
}
