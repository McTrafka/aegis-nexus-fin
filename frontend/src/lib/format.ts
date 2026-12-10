// Форматирование значений для UI. Все даты — в локальном часовом поясе пользователя;
// числа и даты — по правилам текущего языка интерфейса.

import { locale, t } from '../i18n/core';

export function shortId(id: string | null | undefined, head = 8): string {
  if (!id) return '—';
  return id.length <= head + 4 ? id : `${id.slice(0, head)}…`;
}

const dateFmts = new Map<string, Intl.DateTimeFormat>();
function dateFmt(): Intl.DateTimeFormat {
  const loc = locale();
  let f = dateFmts.get(loc);
  if (!f) {
    f = new Intl.DateTimeFormat(loc, {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
    dateFmts.set(loc, f);
  }
  return f;
}

export function formatDateTime(v: string | number | Date | null | undefined): string {
  if (v === null || v === undefined || v === '') return '—';
  const d = v instanceof Date ? v : new Date(v);
  return Number.isNaN(d.getTime()) ? String(v) : dateFmt().format(d);
}

/** Отрицательный ноль и значения, округляющиеся до нуля, показываются как 0 (без «-0»). */
export function noNegativeZero(v: number, digits: number): number {
  return Math.abs(v) < 0.5 * 10 ** -digits ? 0 : v;
}

export function formatNumber(v: unknown, digits = 2): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—';
  return noNegativeZero(v, digits).toLocaleString(locale(), { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}

export function formatPercent(v: unknown, digits = 1, isFraction = false): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—';
  const p = noNegativeZero(isFraction ? v * 100 : v, digits);
  return `${p.toLocaleString(locale(), { maximumFractionDigits: digits, minimumFractionDigits: digits })} %`;
}

export function formatDuration(value: number | null | undefined, unit = t('shell.unitHours')): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${formatNumber(value, 2)} ${unit}`;
}

export function shortChecksum(c: string | null | undefined): string {
  if (!c) return '—';
  const s = c.replace(/^sha256:/i, '');
  return s.length > 16 ? `${s.slice(0, 12)}…${s.slice(-4)}` : s;
}

/**
 * Минуты в читаемый вид: меньше часа — «30 мин», далее «1 ч 30 мин», «24 ч».
 * Единое правило для RTO/RPO и расчётного времени восстановления.
 */
export function formatMinutes(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const total = Math.round(value);
  if (total < 60) return t('shell.minutes', { n: formatNumber(total, 0) });
  const h = Math.floor(total / 60);
  const m = total % 60;
  return m === 0 ? t('shell.hours', { n: formatNumber(h, 0) }) : t('shell.hoursMinutes', { h: formatNumber(h, 0), m });
}

/** Расчётное время восстановления сервиса: null после воздействия — «не восстановлен к концу сценария». */
export function formatRecovery(minutes: number | null | undefined, hadImpact: boolean): string {
  if (typeof minutes === 'number' && Number.isFinite(minutes)) return formatMinutes(minutes);
  return hadImpact ? t('shell.notRecovered') : '—';
}

/** Расчётная потеря данных: null — показатель не моделируется; 0 показывается как есть. */
export function formatDataLoss(minutes: number | null | undefined): string {
  return typeof minutes === 'number' && Number.isFinite(minutes) ? formatMinutes(minutes) : t('shell.notCalculated');
}
