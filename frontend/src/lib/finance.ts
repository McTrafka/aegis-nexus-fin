// Финансовый модуль FIN-1.0: форматирование сумм в тенге, частот, ROSI и окупаемости, тексты пометок.
//
// Суммы в контракте — десятичные строки ("9250000.00"). Для показа они разбираются как строки
// и BigInt, а не через Number: точность не теряется даже на больших значениях.

import type { components } from '../api/schema';
import { noNegativeZero } from './format';
import { getLang, locale, pluralEn, pluralRu, t, type MsgKey } from '../i18n/core';

type S = components['schemas'];

export type SimulationFinancial = S['SimulationFinancial'];
export type FinancialServiceResult = S['FinancialServiceResult'];
export type FinancialTotal = S['FinancialTotal'];
export type RiskFinancial = S['RiskFinancial'];
export type ComparisonFinancial = S['ComparisonFinancial'];
export type ServiceFinancialsRead = S['BusinessServiceFinancialsRead'];
export type ServiceFinancialsWrite = S['BusinessServiceFinancialsWrite'];
export type ServiceFinancialsPage = S['BusinessServiceFinancialsPage'];
export type ControlSetFinancialsRead = S['ControlSetFinancialsRead'];
export type ControlSetFinancialsWrite = S['ControlSetFinancialsWrite'];

/** Неразрывный пробел: сумма и «₸» не переносятся на разные строки. */
export const NBSP = ' ';
export const KZT = '₸';

/** Деньги и частоты приходят строками (или числами) — null/пусто означает «нет данных». */
export type Decimalish = string | number | null | undefined;

interface Parsed {
  negative: boolean;
  int: string;
  frac: string;
}

function parseDecimal(v: Decimalish): Parsed | null {
  if (v === null || v === undefined || v === '') return null;
  if (typeof v === 'number') {
    if (!Number.isFinite(v)) return null;
    return parseDecimal(Math.abs(v) < 1e21 ? String(v).includes('e') ? v.toFixed(8) : String(v) : v.toFixed(0));
  }
  const m = /^([+-]?)(\d+)(?:\.(\d+))?$/.exec(v.trim());
  if (!m) return null;
  return { negative: m[1] === '-', int: m[2].replace(/^0+(?=\d)/, ''), frac: m[3] ?? '' };
}

function separators(): { group: string; decimal: string } {
  const parts = new Intl.NumberFormat(locale()).formatToParts(1234567.5);
  const group = parts.find((p) => p.type === 'group')?.value ?? NBSP;
  const decimal = parts.find((p) => p.type === 'decimal')?.value ?? ',';
  return { group: /\s/.test(group) ? NBSP : group, decimal };
}

function groupInt(int: string, group: string): string {
  return int.replace(/\B(?=(\d{3})+(?!\d))/g, group);
}

/** Округление десятичной строки до `digits` знаков (ROUND_HALF_UP по модулю), без Number. */
function roundParsed(p: Parsed, digits: number): Parsed {
  if (p.frac.length <= digits) return { ...p, frac: p.frac.padEnd(digits, '0') };
  const up = p.frac.charCodeAt(digits) >= 53; // '5'
  let scaled = BigInt(p.int + p.frac.slice(0, digits));
  if (up) scaled += 1n;
  const s = scaled.toString().padStart(digits + 1, '0');
  const cut = s.length - digits;
  return { negative: p.negative, int: s.slice(0, cut), frac: s.slice(cut) };
}

function isZero(p: Parsed): boolean {
  return /^0*$/.test(p.int) && /^0*$/.test(p.frac);
}

function formatParsed(p: Parsed, digits: number): string {
  const r = roundParsed(p, digits);
  const { group, decimal } = separators();
  const neg = r.negative && !isZero(r) ? '-' : '';
  return `${neg}${groupInt(r.int, group)}${digits > 0 ? decimal + r.frac : ''}`;
}

/**
 * Сумма в тенге: «9 250 000 ₸». По умолчанию — целые тенге (карточки), `kopecks: true` — с двумя знаками
 * после запятой (таблица разбивки). null/пусто — «нет данных».
 */
export function formatKzt(value: Decimalish, opts: { kopecks?: boolean } = {}): string {
  const p = parseDecimal(value);
  if (!p) return t('fin.noData');
  return `${formatParsed(p, opts.kopecks ? 2 : 0)}${NBSP}${KZT}`;
}

/** Компактная запись больших сумм для карточек: «12,4 млн ₸»; меньше миллиона — как formatKzt. */
export function formatKztCompact(value: Decimalish): string {
  const p = parseDecimal(value);
  if (!p) return t('fin.noData');
  const digits = p.int.length;
  if (digits <= 6) return formatKzt(value);
  const shift = digits > 12 ? 12 : digits > 9 ? 9 : 6;
  const unit: MsgKey = shift === 12 ? 'fin.unitTrillion' : shift === 9 ? 'fin.unitBillion' : 'fin.unitMillion';
  const scaled: Parsed = { negative: p.negative, int: p.int.slice(0, digits - shift), frac: p.int.slice(digits - shift) + p.frac };
  const r = roundParsed(scaled, 1);
  // округление до 1000 млн → следующая единица: 999 960 000 → «1 млрд ₸», а не «1000 млн ₸»
  if (r.int.length > 3 && shift < 12) return formatKztCompact(`${p.negative ? '-' : ''}${r.int}${'0'.repeat(shift)}`);
  const { decimal } = separators();
  const body = r.frac === '0' ? r.int : `${r.int}${decimal}${r.frac}`;
  return `${p.negative ? '-' : ''}${body}${NBSP}${t(unit)}${NBSP}${KZT}`;
}

function numberOf(v: Decimalish): number | null {
  const p = parseDecimal(v);
  if (!p) return null;
  const n = Number(`${p.negative ? '-' : ''}${p.int}${p.frac ? '.' + p.frac : ''}`);
  return Number.isFinite(n) ? n : null;
}

/** Форма числительного: 1 → one, 0,3 → few (русская норма «0,3 раза»). */
function pluralKind(n: number): 'one' | 'few' | 'many' {
  if (!Number.isInteger(n)) return 'few';
  const lang = getLang();
  if (lang === 'ru') return pluralRu(n, 'one', 'few', 'many') as 'one' | 'few' | 'many';
  if (lang === 'en') return pluralEn(n, 'one', 'many') as 'one' | 'many';
  return 'many';
}

function plainNumber(v: Decimalish, maxDigits: number): string | null {
  const n = numberOf(v);
  if (n === null) return null;
  return n.toLocaleString(locale(), { maximumFractionDigits: maxDigits, minimumFractionDigits: 0 });
}

/** Частота события: «0,3 раза в год»; null — «нет данных». */
export function formatFrequency(value: Decimalish): string {
  const n = numberOf(value);
  const text = plainNumber(value, 4);
  if (n === null || text === null) return t('fin.noData');
  return t('fin.perYear', { n: text, k: pluralKind(n) });
}

/** ROSI в процентах: «125 %»; на вход — `rosi_percent` ("125.00"). */
export function formatRosiPercent(value: Decimalish): string {
  const text = plainNumber(value, 2);
  return text === null ? t('fin.noData') : `${text}${NBSP}%`;
}

/** Окупаемость: «1,8 года»; не окупается — «не окупается»; нет данных — «нет данных». */
export function formatPayback(years: Decimalish, paysBack: boolean | null | undefined): string {
  if (paysBack === false) return t('fin.notPayingBack');
  const n = numberOf(years);
  const text = plainNumber(years, 2);
  if (n === null || text === null) return t('fin.noData');
  return t('fin.years', { n: text, k: pluralKind(n) });
}

/** Доля 0..1 (строка "0.250000") в процентах: «25 %». */
export function formatShare(value: Decimalish): string {
  const n = numberOf(value);
  if (n === null) return t('fin.noData');
  return `${noNegativeZero(n * 100, 1).toLocaleString(locale(), { maximumFractionDigits: 1, minimumFractionDigits: 0 })}${NBSP}%`;
}

/** Часы простоя из `downtime_hours` ("1.5000"). */
export function formatHours(value: Decimalish): string {
  const text = plainNumber(value, 2);
  return text === null ? t('fin.noData') : t('fin.hours', { n: text });
}

// ---------- пометки (notes) ----------

const NOTE_KEYS: Readonly<Record<string, MsgKey>> = {
  data_loss_not_calculated: 'fin.noteDataLossNotCalculated',
  deterministic_conditional: 'fin.noteDeterministicConditional',
  service_without_parameters: 'fin.noteServiceWithoutParameters',
  partial_parameters: 'fin.notePartialParameters',
  unrecovered_to_horizon: 'fin.noteUnrecoveredToHorizon',
  no_parameters_in_model: 'fin.noteNoParametersInModel',
  synthetic_parameters: 'fin.noteSyntheticParameters',
  frequency_from_likelihood_scale: 'fin.noteFrequencyFromScale',
  residual_uses_inherent_loss: 'fin.noteResidualUsesInherentLoss',
  no_assessment: 'fin.noteNoAssessment',
  no_source_run: 'fin.noteNoSourceRun',
  source_run_without_financial: 'fin.noteSourceRunWithoutFinancial',
  frequency_assumed_one_per_year: 'fin.noteFrequencyAssumedOne',
  control_costs_not_set: 'fin.noteControlCostsNotSet',
  partial_control_costs: 'fin.notePartialControlCosts',
  not_paying_back: 'fin.noteNotPayingBack',
};

/** Текст пометки по коду из словаря интерфейса; неизвестный код (новая пометка сервера) показывается как есть. */
export function noteText(code: string): string {
  const key = NOTE_KEYS[code];
  return key ? t(key) : code;
}

export function knownNoteCodes(): string[] {
  return Object.keys(NOTE_KEYS);
}

const PARAM_KEYS: Readonly<Record<string, MsgKey>> = {
  revenue_loss_per_hour_kzt: 'fin.paramRevenuePerHour',
  data_loss_cost_per_hour_kzt: 'fin.paramDataLossPerHour',
  incident_fixed_cost_kzt: 'fin.paramIncidentFixed',
  rto_breach_penalty_kzt: 'fin.paramRtoPenalty',
};

/** Название параметра по коду поля контракта. */
export function paramName(code: string): string {
  const key = PARAM_KEYS[code];
  return key ? t(key) : code;
}

/** Откуда взята частота ALE риска. */
export function riskFrequencySource(src: RiskFinancial['annual_frequency_source']): string | null {
  if (src === 'assessment') return t('fin.freqEntered');
  if (src === 'likelihood_scale') return t('fin.freqByScale');
  return null;
}

/** Откуда взята частота в сравнении. */
export function comparisonFrequencySource(src: ComparisonFinancial['annual_frequency_source']): string {
  switch (src) {
    case 'request':
      return t('fin.cmpFreqRequest');
    case 'risk_assessment':
      return t('fin.cmpFreqRiskAssessment');
    case 'risk_likelihood_scale':
      return t('fin.cmpFreqRiskScale');
    case 'assumed_one_per_year':
      return t('fin.cmpFreqAssumed');
    default:
      return String(src);
  }
}

// ---------- ввод сумм и частот ----------

const AMOUNT_RE = /^[0-9]{1,15}(\.[0-9]{1,2})?$/;
const FREQ_RE = /^[0-9]{1,4}(\.[0-9]{1,4})?$/;

export type ParseResult = { ok: true; value: string | null } | { ok: false };

function normalizeInput(raw: string): string {
  return raw.replace(/[\s  ]/g, '').replace(',', '.');
}

/** Сумма из поля формы: пусто → null («не задано»), иначе десятичная строка по шаблону контракта. */
export function parseAmountInput(raw: string): ParseResult {
  const s = normalizeInput(raw);
  if (s === '') return { ok: true, value: null };
  return AMOUNT_RE.test(s) ? { ok: true, value: s } : { ok: false };
}

/** Годовая частота из поля формы: 0…1000, до 4 знаков. */
export function parseFrequencyInput(raw: string): ParseResult {
  const s = normalizeInput(raw);
  if (s === '') return { ok: true, value: null };
  if (!FREQ_RE.test(s)) return { ok: false };
  return Number(s) <= 1000 ? { ok: true, value: s } : { ok: false };
}

/** Шкала вероятности (FIN-1.0 §4): 1→0,1; 2→0,3; 3→1; 4→3; 5→10 событий в год. */
export const LIKELIHOOD_SCALE: Readonly<Record<number, string>> = { 1: '0.1', 2: '0.3', 3: '1', 4: '3', 5: '10' };

/** Блок `financial` документа результата или null (старые результаты, неожиданный формат). */
export function extractFinancial(doc: unknown): SimulationFinancial | null {
  if (!doc || typeof doc !== 'object') return null;
  const f = (doc as { financial?: unknown }).financial;
  if (!f || typeof f !== 'object') return null;
  const x = f as Partial<SimulationFinancial>;
  return Array.isArray(x.services) && x.total && typeof x.total === 'object' ? (f as SimulationFinancial) : null;
}
