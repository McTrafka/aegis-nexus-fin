// Правки перед показом: предзаполнение оценки, формулировка пошагового ущерба, пошаговая пара,
// порядок рисков по сценарию, отрицательный ноль.

import { describe, expect, it } from 'vitest';
import type { AssessmentRead, RiskRead, RunRead } from '../api/types';
import { isDeterministicPair } from './compare';
import { formatShare } from './finance';
import { formatNumber, formatPercent, noNegativeZero } from './format';
import { assessmentDefaults } from './riskCard';
import { riskMatchesScenario, sortRisksByScenario } from './riskRunLink';
import { financialLossKey } from './runOutcome';
import { t } from '../i18n/core';

const as = (id: string, at: string, over: Partial<AssessmentRead> = {}) =>
  ({ id, assessed_at: at, likelihood: 2, impact: 4, residual_likelihood: null, residual_impact: null, annual_frequency: null, residual_annual_frequency: null, rationale: 'старое', ...over }) as AssessmentRead;

describe('assessmentDefaults', () => {
  it('без оценок — 3×3 и пустое остальное', () => {
    expect(assessmentDefaults([])).toEqual({ likelihood: '3', impact: '3', resLikelihood: '', resImpact: '', freq: '', resFreq: '', rationale: '' });
    expect(assessmentDefaults(undefined).likelihood).toBe('3');
  });
  it('берёт последнюю оценку, обоснование пустое', () => {
    const d = assessmentDefaults([
      as('a', '2026-01-01T00:00:00Z'),
      as('b', '2026-05-01T00:00:00Z', { likelihood: 5, impact: 4, residual_likelihood: 2, residual_impact: 3, annual_frequency: '2.5000', residual_annual_frequency: '0.5000' }),
    ]);
    expect(d).toEqual({ likelihood: '5', impact: '4', resLikelihood: '2', resImpact: '3', freq: '2.5000', resFreq: '0.5000', rationale: '' });
  });
});

describe('financialLossKey / формулировка по режиму', () => {
  it('пошаговый режим — «при реализации сценария», Монте-Карло — прежняя', () => {
    expect(financialLossKey('deterministic')).toBe('sim.roSumFinLossDet');
    expect(financialLossKey('monte_carlo')).toBe('sim.roSumFinLoss');
    expect(t('sim.roSumFinLossDet', { v: '1 ₸' })).toContain('при реализации сценария');
  });
});

describe('isDeterministicPair', () => {
  it('true только если оба запуска пошаговые', () => {
    expect(isDeterministicPair({ mode: 'deterministic' }, { mode: 'deterministic' })).toBe(true);
    expect(isDeterministicPair({ mode: 'deterministic' }, { mode: 'monte_carlo' })).toBe(false);
    expect(isDeterministicPair({ mode: 'monte_carlo' }, { mode: 'monte_carlo' })).toBe(false);
    expect(isDeterministicPair(undefined, { mode: 'deterministic' })).toBe(false);
  });
});

describe('риски по сценарию', () => {
  const runs = [
    { id: 'r1', scenario_version_id: 'S1' },
    { id: 'r2', scenario_version_id: 'S2' },
  ] as RunRead[];
  const risk = (id: string, src: string | null) => ({ id, source_run_id: src }) as RiskRead;
  const ids = new Set(['S1']);
  it('riskMatchesScenario', () => {
    expect(riskMatchesScenario(risk('a', 'r1'), ids, runs)).toBe(true);
    expect(riskMatchesScenario(risk('b', 'r2'), ids, runs)).toBe(false);
    expect(riskMatchesScenario(risk('c', null), ids, runs)).toBe(false);
    expect(riskMatchesScenario(risk('d', 'unknown'), ids, runs)).toBe(false);
    expect(riskMatchesScenario(risk('a', 'r1'), ids, undefined)).toBe(false);
  });
  it('сначала риски того же сценария, порядок внутри групп сохраняется', () => {
    const sorted = sortRisksByScenario([risk('x', 'r2'), risk('y', null), risk('z', 'r1'), risk('w', 'r1')], ids, runs);
    expect(sorted.map((r) => r.id)).toEqual(['z', 'w', 'x', 'y']);
  });
});

describe('отрицательный ноль', () => {
  it('не выводится «-0»', () => {
    expect(Object.is(noNegativeZero(-0, 3), 0)).toBe(true);
    expect(formatNumber(-0, 3)).not.toContain('-');
    expect(formatNumber(-0.0001, 3)).not.toContain('-');
    expect(formatPercent(-0, 3, true)).not.toContain('-');
    expect(formatPercent(-0.0000001, 1, true)).not.toContain('-');
    expect(formatShare('-0.0000')).not.toContain('-');
  });
  it('настоящие отрицательные значения сохраняются', () => {
    expect(formatNumber(-1.5, 2)).toMatch(/[-−]/);
  });
});
