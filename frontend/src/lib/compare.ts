// Сравнение Baseline / Treated.
//
// Источник итоговых показателей — POST /api/v1/simulation-comparisons (ответ в OpenAPI 0.17.0-working
// описан как object без схемы, поэтому читается нормализатором). Проверка paired выполняется
// по типизированным RunRead обоих запусков; разбивка по компонентам и сервисам — по результатам.

import type { RunRead } from '../api/types';
import { t } from '../i18n/core';
import { num, pick, type NormalizedResult } from './result';

export interface Delta {
  baseline: number | null;
  treated: number | null;
  absolute: number | null; // baseline - treated (положительное = снижение риска)
  relativePct: number | null; // % снижения относительно baseline
}

export interface ItemDelta extends Delta {
  id: string;
  name: string;
}

export interface PairingCheck {
  key: string;
  label: string;
  baseline: string | null;
  treated: string | null;
  match: boolean;
}

export interface ComparisonIssue {
  level: 'error' | 'warning';
  message: string;
}

export function delta(baseline: number | null, treated: number | null): Delta {
  if (baseline === null || treated === null) return { baseline, treated, absolute: null, relativePct: null };
  const absolute = baseline - treated;
  const relativePct = baseline === 0 ? (treated === 0 ? 0 : null) : (absolute / Math.abs(baseline)) * 100;
  return { baseline, treated, absolute, relativePct };
}

const s = (v: unknown) => (v === null || v === undefined ? null : String(v));

/** Проверка совместимости и paired по полям RunRead. */
export function checkPairing(base: RunRead, treat: RunRead): { pairing: PairingCheck[]; paired: boolean; issues: ComparisonIssue[] } {
  const issues: ComparisonIssue[] = [];
  if (base.control_set_id) issues.push({ level: 'error', message: t('sim.cmBaseWithCs') });
  if (!treat.control_set_id) issues.push({ level: 'error', message: t('sim.cmTreatNoCs') });
  if (base.id === treat.id) issues.push({ level: 'error', message: t('sim.cmSameRun') });
  if (base.status !== 'completed' || treat.status !== 'completed') issues.push({ level: 'error', message: t('sim.cmNotCompleted') });

  const rows: Array<Omit<PairingCheck, 'match'>> = [
    { key: 'model_id', label: t('sim.cmRowModel'), baseline: base.model_id, treated: treat.model_id },
    { key: 'scenario_version_id', label: t('sim.cmRowScenario'), baseline: base.scenario_version_id, treated: treat.scenario_version_id },
    { key: 'parameter_set_version_id', label: t('sim.cmRowParams'), baseline: base.parameter_set_version_id, treated: treat.parameter_set_version_id },
    { key: 'mode', label: t('sim.cmRowMode'), baseline: base.mode, treated: treat.mode },
    { key: 'master_seed', label: t('sim.cmRowSeed'), baseline: s(base.master_seed), treated: s(treat.master_seed) },
    { key: 'iteration_count', label: t('sim.cmRowIter'), baseline: s(base.iteration_count), treated: s(treat.iteration_count) },
    { key: 'simulator_version', label: t('sim.cmRowSim'), baseline: base.simulator_version, treated: treat.simulator_version },
    { key: 'impact_method_version', label: t('sim.cmRowImpactMethod'), baseline: base.impact_method_version, treated: treat.impact_method_version },
  ];
  // совпадение — по исходным кодам; режим показывается на языке интерфейса
  const MODE_LABEL: Record<string, string> = { deterministic: t('sim.cmModeDet'), monte_carlo: t('sim.cmModeMc') };
  const shown = (key: string, v: string | null): string | null => (key === 'mode' && v ? MODE_LABEL[v] ?? v : v);
  const pairing = rows.map((r) => ({ ...r, match: r.baseline === r.treated, baseline: shown(r.key, r.baseline), treated: shown(r.key, r.treated) }));

  const critical = new Set(['model_id', 'scenario_version_id', 'parameter_set_version_id']);
  const incompatible = pairing.filter((p) => critical.has(p.key) && !p.match);
  if (incompatible.length) {
    issues.push({ level: 'error', message: t('sim.cmIncompatible', { list: incompatible.map((p) => p.label.toLowerCase()).join(', ') }) });
  }
  const paired = pairing.every((p) => p.match);
  if (!paired) {
    issues.push({
      level: 'warning',
      message: t('sim.cmNotPaired'),
    });
  }
  return { pairing, paired, issues };
}

function byId<T extends { id: string; name: string }>(a: T[], b: T[], getter: (x: T) => number | null): ItemDelta[] {
  const names = new Map<string, string>();
  for (const x of [...a, ...b]) if (!names.has(x.id)) names.set(x.id, x.name);
  const ma = new Map(a.map((x) => [x.id, x]));
  const mb = new Map(b.map((x) => [x.id, x]));
  return [...names.entries()].map(([id, name]) => {
    const va = ma.get(id);
    const vb = mb.get(id);
    return { id, name, ...delta(va ? getter(va) : null, vb ? getter(vb) : null) };
  });
}

export function itemDeltas(base: NormalizedResult, treat: NormalizedResult) {
  return {
    components: byId(base.components, treat.components, (c) => c.contribution),
    services: byId(base.services, treat.services, (x) => x.impact),
    serviceAvailability: byId(base.services, treat.services, (x) => x.availability),
    p50: delta(base.quantiles?.p50 ?? null, treat.quantiles?.p50 ?? null),
    p90: delta(base.quantiles?.p90 ?? null, treat.quantiles?.p90 ?? null),
    p95: delta(base.quantiles?.p95 ?? null, treat.quantiles?.p95 ?? null),
  };
}

export interface ServerComparison {
  impact: Delta;
  paired: boolean | null;
  warnings: string[];
  /** Какие ключи ответа были распознаны — показывается в UI для прозрачности. */
  source: 'server' | 'results';
}

/**
 * Итоги сравнения из ответа POST /simulation-comparisons; если backend не прислал
 * какой-то показатель, он вычисляется из impact score результатов (fallback).
 */
export function normalizeComparison(raw: unknown, base: NormalizedResult | null, treat: NormalizedResult | null): ServerComparison {
  const b = num(pick(raw, 'impact_score.baseline', 'baseline_impact_score', 'baseline_impact', 'baseline.impact_score', 'baseline.mean_impact_score', 'summary.baseline_impact_score'));
  const t = num(pick(raw, 'impact_score.treated', 'treated_impact_score', 'treated_impact', 'treated.impact_score', 'treated.mean_impact_score', 'summary.treated_impact_score'));
  const abs = num(pick(raw, 'impact_score.absolute_reduction', 'absolute_reduction', 'reduction.absolute', 'summary.absolute_reduction', 'impact_reduction'));
  const rel = num(pick(raw, 'impact_score.relative_reduction_percent', 'relative_reduction_percent', 'relative_reduction_pct', 'reduction.relative_percent', 'summary.relative_reduction_percent'));
  const relFrac = rel === null ? num(pick(raw, 'relative_reduction', 'reduction.relative')) : null;
  const pairedRaw = pick(raw, 'paired', 'is_paired', 'pairing.paired');
  const warnRaw = pick(raw, 'warnings');
  const warnings = Array.isArray(warnRaw) ? warnRaw.map((w) => (typeof w === 'string' ? w : JSON.stringify(w))) : [];

  if (b !== null && t !== null) {
    const d = delta(b, t);
    return {
      impact: {
        baseline: b,
        treated: t,
        absolute: abs ?? d.absolute,
        relativePct: rel ?? (relFrac !== null ? (Math.abs(relFrac) <= 1 ? relFrac * 100 : relFrac) : d.relativePct),
      },
      paired: typeof pairedRaw === 'boolean' ? pairedRaw : null,
      warnings,
      source: 'server',
    };
  }
  return {
    impact: delta(base?.impactScore ?? null, treat?.impactScore ?? null),
    paired: typeof pairedRaw === 'boolean' ? pairedRaw : null,
    warnings,
    source: 'results',
  };
}

/** Оба запуска пары пошаговые (deterministic): меры, снижающие вероятности, не меняют исход, ROSI не информативен. */
export function isDeterministicPair(a: Pick<RunRead, 'mode'> | null | undefined, b: Pick<RunRead, 'mode'> | null | undefined): boolean {
  return !!a && !!b && a.mode === 'deterministic' && b.mode === 'deterministic';
}
