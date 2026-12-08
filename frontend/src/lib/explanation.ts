// Тексты для AI-объяснения результата (issue #84). Факты и предложения приходят с сервера;
// здесь только подписи. Названия (label) — недоверенные данные: выводятся как обычный текст.

import type { ExplanationFact } from '../api/types';
import { isApiError } from '../api/problem';
import { lazyRecord, t } from '../i18n/core';
import { formatHours, formatKzt, noteText } from './finance';

const STATE: Record<string, string> = lazyRecord<string>({
  failed: () => t('sim.exStateFailed'),
  degraded: () => t('sim.exStateDegraded'),
  recovering: () => t('sim.exStateRecovering'),
  recovered: () => t('sim.exStateRecovered'),
  operational: () => t('sim.exStateOperational'),
});

/** Включено ли объяснение на сервере: true/false из /simulation-capabilities, null — неизвестно. */
export function explanationEnabled(caps: unknown): boolean | null {
  const block = (caps as { llm_explanation?: { enabled?: unknown } } | undefined)?.llm_explanation;
  return typeof block?.enabled === 'boolean' ? block.enabled : null;
}

const ERROR_TEXT: Record<string, string> = lazyRecord<string>({
  'llm_explain.unknown_fact': () => t('sim.exErrUnknownFact'),
  'llm_explain.invalid_statement': () => t('sim.exErrInvalidStatement'),
  'llm_explain.invalid_output': () => t('sim.exErrInvalidOutput'),
  'llm_explain.unavailable': () => t('sim.exErrUnavailable'),
  'llm_explain.model_missing': () => t('sim.exErrModelMissing'),
  'llm_explain.busy': () => t('sim.exErrBusy'),
  'llm_explain.disabled': () => t('sim.exErrDisabled'),
  'llm_explain.audit_unavailable': () => t('sim.exErrAudit'),
  'result.not_ready': () => t('sim.exErrNotReady'),
});

export function explanationErrorText(error: unknown): string {
  const code = isApiError(error) ? error.code : (error as { code?: string } | null | undefined)?.code;
  return (code && ERROR_TEXT[code]) || t('sim.exErrFallback');
}

const num = (v: unknown) => (v === null || v === undefined || v === '' ? t('sim.esNoData') : String(v));

/** Краткое описание факта для списка «Факты, на которые ссылается объяснение». */
export function factSummary(f: ExplanationFact): string {
  switch (f.kind) {
    case 'execution_mode':
      return t('sim.exFactMode', { v: f.value === 'deterministic' ? t('sim.exModeDet') : f.value === 'monte_carlo' ? 'Monte Carlo' : num(f.value) });
    case 'impact_score':
      return t('sim.exFactImpact', { v: num(f.value) });
    case 'quantile':
      return t('sim.exFactQuantile', { q: f.quantile ?? '', v: num(f.value) });
    case 'zero_impact_share':
      return t('sim.exFactZeroShare', { v: num(f.value) });
    case 'iterations':
      return t('sim.exFactIterations', { v: num(f.value) });
    case 'asset_impact':
      return t('sim.exFactAsset', {
        label: f.label ?? t('sim.exNameUnavailable'),
        state: STATE[f.final_state ?? ''] ?? num(f.final_state),
        crit: num(f.criticality),
        step: num(f.first_impact_step),
        contrib: num(f.contribution),
      });
    case 'service_impact':
      return t('sim.exFactService', { label: f.label ?? t('sim.exNameUnavailable'), impact: num(f.service_impact), avail: num(f.availability) });
    case 'financial_total': {
      const v = formatKzt(f.loss_kzt ?? null);
      const body = f.mode === 'monte_carlo' ? t('fin.factTotalMc', { v }) : t('fin.factTotalDet', { v });
      return body + (f.complete === false ? t('fin.factPartial') : '') + (f.is_synthetic === true ? t('fin.factSynthetic') : '');
    }
    case 'financial_quantile': {
      const v = formatKzt(f.value === undefined || f.value === null ? null : String(f.value));
      return f.quantile === 'mean' ? t('fin.factMean', { v }) : t('fin.factQuantile', { q: (f.quantile ?? '').toUpperCase(), v });
    }
    case 'service_loss': {
      const args = { label: f.label ?? t('sim.exNameUnavailable'), v: formatKzt(f.loss_kzt ?? null) };
      const parts = [f.mode === 'monte_carlo' ? t('fin.factServiceMc', args) : t('fin.factServiceDet', args)];
      if (f.downtime_hours !== undefined && f.downtime_hours !== null) parts.push(t('fin.factDowntime', { v: formatHours(f.downtime_hours) }));
      if (f.rto_breached === true) parts.push(t('fin.factRtoBreached'));
      if (f.unrecovered_to_horizon === true) parts.push(t('fin.factUnrecovered'));
      if (f.complete === false) parts.push(t('fin.factParamsPartial'));
      return parts.join('; ');
    }
    case 'financial_note':
      return f.code ? noteText(f.code) : num(f.value);
    default:
      return num(f.value);
  }
}

/** Предел ожидания на клиенте: дольше задача не опрашивается (сервер сам обрывает вызов модели по таймауту). */
export const EXPLANATION_MAX_WAIT_MS = 15 * 60_000;

export type ExplanationView =
  | { kind: 'idle' }
  | { kind: 'waiting'; status: 'queueing' | 'queued' | 'running' }
  | { kind: 'succeeded' }
  | { kind: 'failed'; text: string }
  | { kind: 'lost'; text: string }
  | { kind: 'timeout'; text: string }
  | { kind: 'disabled' };

const lostText = () => t('sim.exLost');
const timeoutText = () => t('sim.exTimeout');

/**
 * Состояние блока объяснения. Задачи живут в памяти одного процесса API, поэтому после перезапуска
 * статус отвечает 404 (llm_explain.job_not_found): это не «ожидание», а потерянная задача — опрос
 * останавливается, кнопка снова доступна. Ожидание дольше EXPLANATION_MAX_WAIT_MS тоже прекращается.
 */
export function explanationView(s: {
  enabled: boolean | null;
  creating: boolean;
  createError: unknown;
  jobId: string;
  status: string | undefined;
  jobError: unknown;
  startedAt: number | null;
  now: number;
}): ExplanationView {
  const disabled = (e: unknown) => isApiError(e) && (e.status === 503 || e.code === 'llm_explain.disabled');
  if (s.enabled === false || disabled(s.createError) || disabled(s.jobError)) return { kind: 'disabled' };
  if (s.creating) return { kind: 'waiting', status: 'queueing' };
  if (s.createError) return { kind: 'failed', text: explanationErrorText(s.createError) };
  if (!s.jobId) return { kind: 'idle' };
  if (s.jobError) {
    return isApiError(s.jobError) && s.jobError.status === 404
      ? { kind: 'lost', text: lostText() }
      : { kind: 'failed', text: t('sim.exStatusFailed') };
  }
  if (s.status === 'succeeded') return { kind: 'succeeded' };
  if (s.status === 'failed') return { kind: 'failed', text: '' };
  if (s.startedAt !== null && s.now - s.startedAt > EXPLANATION_MAX_WAIT_MS) return { kind: 'timeout', text: timeoutText() };
  return { kind: 'waiting', status: s.status === 'running' ? 'running' : 'queued' };
}

/** Опрашивать ли задачу: только пока она в очереди или выполняется, без ошибки и в пределах ожидания. */
export function shouldPoll(status: string | undefined, hasError: boolean, startedAt: number | null, now: number): boolean {
  if (hasError || status === 'succeeded' || status === 'failed') return false;
  return startedAt === null || now - startedAt <= EXPLANATION_MAX_WAIT_MS;
}
