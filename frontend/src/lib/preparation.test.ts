import { describe, expect, it } from 'vitest';
import type { PrepResult } from '../api/types';
import spec from '../../contract/openapi-0.23.0-working.json';
import { accountingHolds, isActivePrep, PREP_FAILURE_LABEL, PREP_STATUS_LABEL, prepareGate, splitSummary } from './preparation';

const MAP = '12121212-1212-4212-8212-121212121212';
const result: PrepResult = {
  rows_read: 80, rows: { train: 56, validation: 12, test: 12 }, excluded: {},
  groups: { total: 20, train: 14, validation: 3, test: 3 }, group_overlap: 0, design_width: 5,
  levels_per_categorical: { zone: 4 }, split_checksum: 'a'.repeat(64), preprocessing_checksum: 'b'.repeat(64),
  config_checksum: 'c'.repeat(64), result_checksum: 'd'.repeat(64),
};

type SchemaDoc = { components: { schemas: Record<string, { properties: Record<string, { enum?: string[]; anyOf?: { enum?: string[] }[] }> }> } };
const schemas = (spec as unknown as SchemaDoc).components.schemas;

describe('preparation', () => {
  it('метки покрывают все статусы и коды отказа из контракта', () => {
    expect(Object.keys(PREP_STATUS_LABEL).sort()).toEqual([...schemas.PrepJobRead.properties.status.enum!].sort());
    const codes = schemas.PrepJobRead.properties.failure_code.anyOf!.flatMap((s) => s.enum ?? []);
    expect(Object.keys(PREP_FAILURE_LABEL).sort()).toEqual([...codes].sort());
  });

  it('активны только queued и running', () => {
    expect(['queued', 'running', 'succeeded', 'failed', 'cancelled'].map((s) => isActivePrep({ status: s as never })))
      .toEqual([true, true, false, false, false]);
  });

  it('постановка: только Admin, включённый worker, утверждённый mapping и без активной задачи', () => {
    expect(prepareGate({ canRun: true, workerEnabled: true, approvedMappingId: MAP, jobs: [] })).toEqual({ allowed: true, reasons: [] });
    expect(prepareGate({ canRun: false, workerEnabled: true, approvedMappingId: MAP, jobs: [] }).allowed).toBe(false);
    const off = prepareGate({ canRun: true, workerEnabled: false, approvedMappingId: MAP, jobs: [] });
    expect(off.allowed).toBe(false);
    expect(off.reasons.join(' ')).toContain('AEGIS_ML_WORKER_ENABLED=false');
    expect(prepareGate({ canRun: true, workerEnabled: true, approvedMappingId: null, jobs: [] }).allowed).toBe(false);
    expect(prepareGate({ canRun: true, workerEnabled: true, approvedMappingId: MAP, jobs: [{ status: 'running', mapping_id: MAP }] }).allowed).toBe(false);
    expect(prepareGate({ canRun: true, workerEnabled: true, approvedMappingId: MAP, jobs: [{ status: 'failed', mapping_id: MAP }] }).allowed).toBe(true);
  });

  it('сводка и учёт строк — только агрегаты', () => {
    expect(splitSummary(result)).toBe('train 56 · validation 12 · test 12');
    expect(splitSummary({ ...result, rows_read: 81, excluded: { target_missing: 1 } })).toBe('train 56 · validation 12 · test 12 · исключено 1');
    expect(splitSummary(null)).toBe('—');
    expect(accountingHolds(result)).toBe(true);
    expect(accountingHolds({ ...result, rows_read: 79 })).toBe(false);
    expect(accountingHolds(null)).toBe(false);
  });
});
