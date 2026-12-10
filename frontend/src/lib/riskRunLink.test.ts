import { describe, expect, it } from 'vitest';
import type { RiskRead, RunRead } from '../api/types';
import { eligibleRisks, eligibleRuns, linkBody } from './riskRunLink';

const run = (id: string, over: Partial<RunRead> = {}) =>
  ({ id, model_id: 'M1', status: 'completed', created_at: '2026-01-01T00:00:00Z', ...over }) as RunRead;
const risk = (id: string, over: Partial<RiskRead> = {}) =>
  ({ id, code: id, model_id: null, source_run_id: null, ...over }) as RiskRead;

describe('eligibleRuns', () => {
  it('оставляет только завершённые запуски, новые сверху', () => {
    const r = eligibleRuns([
      run('a', { created_at: '2026-01-01T00:00:00Z' }),
      run('b', { status: 'running' }),
      run('c', { status: 'failed' }),
      run('d', { created_at: '2026-03-01T00:00:00Z' }),
    ], null);
    expect(r.map((x) => x.id)).toEqual(['d', 'a']);
  });
  it('если у риска есть модель — только запуски этой модели', () => {
    const r = eligibleRuns([run('a'), run('b', { model_id: 'M2' })], 'M1');
    expect(r.map((x) => x.id)).toEqual(['a']);
  });
  it('без модели у риска показывает запуски любых моделей; undefined — пусто', () => {
    expect(eligibleRuns([run('a'), run('b', { model_id: 'M2' })], undefined)).toHaveLength(2);
    expect(eligibleRuns(undefined, null)).toEqual([]);
  });
});

describe('eligibleRisks', () => {
  it('исключает риски другой модели и уже привязанные к запуску', () => {
    const r = eligibleRisks([
      risk('R2'),
      risk('R1', { model_id: 'M1' }),
      risk('R3', { model_id: 'M2' }),
      risk('R4', { source_run_id: 'run-1' }),
    ], { id: 'run-1', model_id: 'M1' });
    expect(r.map((x) => x.id)).toEqual(['R1', 'R2']);
  });
});

describe('linkBody', () => {
  it('UUID запуска или null для снятия связи', () => {
    expect(linkBody('x')).toEqual({ source_run_id: 'x' });
    expect(linkBody(null)).toEqual({ source_run_id: null });
  });
});
