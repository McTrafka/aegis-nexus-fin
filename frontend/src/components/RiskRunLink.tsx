// Блок карточки риска «Ущерб события берётся из запуска»: текущий запуск и смена связи (PATCH source_run_id).
// Кнопка видна только при праве на изменение риска; выбор — из завершённых запусков той же модели.

import { useState } from 'react';
import { Link } from 'react-router';
import { useLinkRiskRun, useRun, useRuns } from '../api/queries';
import { useLabels } from '../api/useLabels';
import type { RiskRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { formatKzt } from '../lib/finance';
import { eligibleRuns } from '../lib/riskRunLink';
import { workspaceUrl } from '../routes';
import { t } from '../i18n/core';
import { ErrorPanel } from './ErrorPanel';
import { useToast } from './Toast';
import { Card, DateTime, Field, KeyValue, Modal, Notice, Spinner } from './ui';

export function RiskRunLink({ risk }: { risk: RiskRead }) {
  const { can } = useAuth();
  const canChange = can('PATCH /api/v1/risks/{risk_id}');
  const canRun = can('GET /api/v1/simulation-runs/{run_id}');
  const labels = useLabels();
  const run = useRun(risk.source_run_id ?? '', { enabled: !!risk.source_run_id && canRun });
  const [open, setOpen] = useState(false);

  const loss = risk.financial?.single_loss_kzt;
  const current = risk.source_run_id
    ? (
        <span data-testid="risk-run-current">
          {run.data ? labels.run(run.data) : risk.source_run_id.slice(0, 8)}
          {run.data && <span className="muted small"> · <DateTime value={run.data.created_at} /></span>}
          {canRun && <> · <Link to={workspaceUrl.run(risk.source_run_id)}>{t('fin.riskRunOpen')}</Link></>}
        </span>
      )
    : null;

  return (
    <Card
      title={t('fin.riskRunTitle')}
      actions={canChange ? <button type="button" className="btn btn--sm" data-testid="risk-run-change" onClick={() => setOpen(true)}>{risk.source_run_id ? t('fin.riskRunChange') : t('fin.riskRunChoose')}</button> : undefined}
    >
      {current ? (
        <KeyValue
          items={[
            [t('fin.riskRunCurrent'), current],
            [t('fin.riskRunDamage'), <span data-testid="risk-run-damage">{loss ? formatKzt(loss) : t('fin.noData')}</span>],
          ]}
        />
      ) : (
        <p className="muted" data-testid="risk-run-none">{t('fin.riskRunNone')}</p>
      )}
      <Modal open={open} title={t('fin.riskRunTitle')} onClose={() => setOpen(false)}>
        {open && <RunPickerForm key={risk.id} risk={risk} onDone={() => setOpen(false)} />}
      </Modal>
    </Card>
  );
}

function RunPickerForm({ risk, onDone }: { risk: RiskRead; onDone: () => void }) {
  const { can } = useAuth();
  const canList = can('GET /api/v1/simulation-runs');
  const runs = useRuns(0, canList);
  const labels = useLabels();
  const link = useLinkRiskRun();
  const toast = useToast();
  const items = eligibleRuns(runs.data?.items, risk.model_id);
  const [value, setValue] = useState(risk.source_run_id ?? '');

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const runId = value || null;
    link.mutate({ riskId: risk.id, runId }, {
      onSuccess: () => {
        toast(runId ? t('fin.riskRunSaved') : t('fin.riskRunDetached'));
        onDone();
      },
    });
  };

  if (!canList) return <Notice tone="warn">{t('fin.riskRunNoList')}</Notice>;
  if (runs.isLoading) return <Spinner label={t('fin.riskRunPick')} />;
  return (
    <form className="form" onSubmit={submit} data-testid="risk-run-form">
      {runs.error && <ErrorPanel error={runs.error} compact onRetry={() => runs.refetch()} />}
      <Field label={t('fin.riskRunPick')} htmlFor="risk-run-select" hint={t('fin.riskRunPickHint')}>
        <select id="risk-run-select" value={value} onChange={(e) => setValue(e.target.value)}>
          <option value="">{t('fin.riskRunDetach')}</option>
          {items.map((r) => <option key={r.id} value={r.id}>{labels.run(r)}</option>)}
          {risk.source_run_id && !items.some((r) => r.id === risk.source_run_id) && <option value={risk.source_run_id}>{risk.source_run_id.slice(0, 8)}</option>}
        </select>
      </Field>
      {!runs.error && items.length === 0 && <p className="small muted">{t('fin.riskRunEmpty')}</p>}
      <ErrorPanel error={link.error} compact />
      <div className="form__actions">
        <button type="button" className="btn" onClick={onDone}>{t('fin.cancel')}</button>
        <button type="submit" className="btn btn--primary" disabled={link.isPending || value === (risk.source_run_id ?? '')}>{t('fin.riskRunSave')}</button>
      </div>
    </form>
  );
}
