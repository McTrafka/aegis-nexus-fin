import { describe, expect, it } from 'vitest';
import type { RiskRead, RunRead } from '../api/types';
import { risksByRun, runControlsText, runModeText, sortRunsNewestFirst } from './runHistory';

const run = (id: string, created_at: string, extra: Partial<RunRead> = {}) => ({ id, created_at, ...extra }) as RunRead;
const risk = (id: string, code: string, source_run_id: string | null) => ({ id, code, source_run_id }) as RiskRead;

describe('sortRunsNewestFirst', () => {
  it('новые сверху, исходный массив не меняется', () => {
    const src = [run('a', '2026-01-01T10:00:00Z'), run('c', '2026-03-01T10:00:00Z'), run('b', '2026-02-01T10:00:00Z')];
    expect(sortRunsNewestFirst(src).map((r) => r.id)).toEqual(['c', 'b', 'a']);
    expect(src.map((r) => r.id)).toEqual(['a', 'c', 'b']);
  });
  it('равные даты — стабильно по id; undefined — пустой список', () => {
    expect(sortRunsNewestFirst([run('b', 'x'), run('a', 'x')]).map((r) => r.id)).toEqual(['a', 'b']);
    expect(sortRunsNewestFirst(undefined)).toEqual([]);
  });
});

describe('risksByRun', () => {
  it('группирует риски по source_run_id, сортирует по коду, пропускает несвязанные', () => {
    const m = risksByRun([risk('1', 'R-2', 'run1'), risk('2', 'R-1', 'run1'), risk('3', 'R-3', null), risk('4', 'R-4', 'run2')]);
    expect(m.get('run1')?.map((r) => r.code)).toEqual(['R-1', 'R-2']);
    expect(m.get('run2')?.map((r) => r.code)).toEqual(['R-4']);
    expect(m.size).toBe(2);
  });
  it('undefined — пустая карта', () => {
    expect(risksByRun(undefined).size).toBe(0);
  });
});

describe('подписи', () => {
  it('режим: пошаговый и Монте-Карло с числом повторов', () => {
    expect(runModeText({ mode: 'deterministic', iteration_count: null })).toBe('Пошаговый');
    expect(runModeText({ mode: 'monte_carlo', iteration_count: 1000 })).toBe('Монте-Карло, 1000 повторов');
    expect(runModeText({ mode: 'monte_carlo', iteration_count: null })).toBe('Монте-Карло');
    expect(runModeText({ mode: 'other', iteration_count: null })).toBe('other');
  });
  it('меры: без мер, с мерами, с названием набора', () => {
    expect(runControlsText({ control_set_id: null })).toBe('Без мер');
    expect(runControlsText({ control_set_id: 'c' })).toBe('С мерами');
    expect(runControlsText({ control_set_id: 'c' }, 'Базовый набор · v1')).toBe('С мерами: Базовый набор · v1');
  });
});
