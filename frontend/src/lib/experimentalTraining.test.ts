import { describe, expect, it } from 'vitest';
import spec from '../../contract/openapi-0.23.0-working.json';
import type { ExperimentalReadinessRead } from '../api/types';
import { EXPERIMENT_LABEL, experimentGate, failureLabel, metricSummary, runMetrics } from './experimentalTraining';

const ready: ExperimentalReadinessRead = {
  dataset_version_id: 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee',
  purpose: 'experimental_ml',
  label: EXPERIMENT_LABEL,
  granted: true,
  experimental_training_enabled: true,
  eligible: true,
  blockers: [],
  approved_mapping_id: '12121212-1212-4212-8212-121212121212',
  preparation_id: '13131313-1313-4313-8313-131313131313',
  preparation_status: 'succeeded',
  can_create_mapping: false,
  can_prepare: false,
  can_train: true,
};

describe('experimental training (issue #93)', () => {
  it('the label is the one of the contract', () => {
    const schemas = (spec as unknown as { components: { schemas: Record<string, { properties: Record<string, { const?: string }> }> } }).components.schemas;
    expect(schemas.ExperimentalTrainingRunRead.properties.label.const).toBe(EXPERIMENT_LABEL);
    expect(schemas.ExperimentalTrainingRunRead.properties.validation_status.const).toBe('experimental_external');
  });

  it('only the holder may act; an ordinary admin gets an explanation', () => {
    expect(experimentGate(ready, 'train')).toEqual({ allowed: true, reasons: [] });
    const other = experimentGate({ ...ready, granted: false, can_train: false }, 'train');
    expect(other.allowed).toBe(false);
    expect(other.reasons[0]).toContain('experimental_ml');
  });

  it('training needs the switch and a succeeded preparation', () => {
    const off = experimentGate({ ...ready, experimental_training_enabled: false, can_train: false }, 'train');
    expect(off.reasons.join(' ')).toContain('выключено');
    const unprepared = experimentGate({ ...ready, preparation_status: 'queued', can_train: false }, 'train');
    expect(unprepared.reasons.join(' ')).toContain('подготовка');
    expect(experimentGate(undefined, 'mapping').allowed).toBe(false);
  });

  it('metrics show aggregates only', () => {
    expect(metricSummary({ rows: 18, positives: 9, auc: 0.61234, accuracy: 0.5, brier: 0.25 }))
      .toBe('AUC 0.612 · точность 0.500 · Brier 0.250 · строк 18');
    expect(metricSummary({ rows: 10, rmse: 1.5, mae: 1, r2: null })).toBe('RMSE 1.500 · MAE 1.000 · R² — · строк 10');
    expect(runMetrics({ metrics: null })).toEqual({ validation: '—', test: '—' });
  });

  it('failure codes are labelled', () => {
    expect(failureLabel('policy.blocked')).toContain('право');
    expect(failureLabel('checksum_drift.asset')).toContain('Контрольная сумма');
    expect(failureLabel(null)).toBe('');
  });
});
