import { describe, expect, it } from 'vitest';
import type { RiskRead } from '../api/types';
import { summarizeAle } from './RiskMoneyCard';

const risk = (code: string, ale: string | null | undefined, withFin = true) =>
  ({ id: code, code, title: code, financial: withFin ? { ale_kzt: ale } : null }) as unknown as RiskRead;

describe('summarizeAle', () => {
  it('пустой список', () => {
    expect(summarizeAle([])).toEqual({ total: 0, count: 0, top: null });
  });
  it('пропускает null, пустую строку, NaN и риски без финансового блока', () => {
    const s = summarizeAle([risk('A', null), risk('B', ''), risk('C', 'abc'), risk('D', undefined), risk('E', null, false)]);
    expect(s).toEqual({ total: 0, count: 0, top: null });
  });
  it('суммирует и находит максимум', () => {
    const s = summarizeAle([risk('A', '100.50'), risk('B', null), risk('C', '900'), risk('D', '50')]);
    expect(s.count).toBe(3);
    expect(s.total).toBeCloseTo(1050.5);
    expect(s.top?.code).toBe('C');
  });
});
