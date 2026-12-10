// Кнопка «Привязать к риску» на странице результата завершённого запуска: выбор риска → PATCH source_run_id.
// Видна только при праве изменять риски и читать их реестр.

import { useState } from 'react';
import { Link } from 'react-router';
import { useLinkRiskRun, useRisks } from '../api/queries';
import type { RunRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { eligibleRisks } from '../lib/riskRunLink';
import { workspaceUrl } from '../routes';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';
import { ErrorPanel } from './ErrorPanel';
import { useToast } from './Toast';
import { Field, Modal, Spinner } from './ui';

export function RunLinkRisk({ run }: { run: Pick<RunRead, 'id' | 'model_id' | 'status'> }) {
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  if (run.status !== 'completed' || !can('PATCH /api/v1/risks/{risk_id}') || !can('GET /api/v1/risks')) return null;
  return (
    <>
      <button type="button" className="btn" data-testid="run-link-risk" onClick={() => setOpen(true)}>{t('fin.runLinkBtn')}</button>
      <Modal open={open} title={t('fin.runLinkTitle')} onClose={() => setOpen(false)}>
        {open && <RiskPickerForm run={run} onDone={() => setOpen(false)} />}
      </Modal>
    </>
  );
}

function RiskPickerForm({ run, onDone }: { run: Pick<RunRead, 'id' | 'model_id'>; onDone: () => void }) {
  const risks = useRisks();
  const link = useLinkRiskRun();
  const toast = useToast();
  const items = eligibleRisks(risks.data?.items, run);
  const [riskId, setRiskId] = useState('');
  const chosen = riskId || items[0]?.id || '';
  const [done, setDone] = useState<{ id: string; code: string } | null>(null);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const r = items.find((x) => x.id === chosen);
    if (!r) return;
    link.mutate({ riskId: r.id, runId: run.id }, {
      onSuccess: () => {
        toast(t('fin.runLinkDone', { code: r.code }));
        setDone({ id: r.id, code: r.code });
      },
    });
  };

  if (risks.isLoading) return <Spinner label={t('fin.runLinkPick')} />;
  if (done) {
    return (
      <div className="form" data-testid="run-link-done">
        <p>{t('fin.runLinkDone', { code: done.code })}</p>
        <div className="form__actions">
          <button type="button" className="btn" onClick={onDone}>{t('fin.cancel')}</button>
          <Link className="btn btn--primary" to={workspaceUrl.risk(done.id)}>{t('fin.runLinkOpenRisk')}</Link>
        </div>
      </div>
    );
  }
  return (
    <form className="form" onSubmit={submit} data-testid="run-link-form">
      {risks.error && <ErrorPanel error={risks.error} compact onRetry={() => risks.refetch()} />}
      <Field label={t('fin.runLinkPick')} htmlFor="run-link-risk-select" hint={t('fin.runLinkHint')}>
        <select id="run-link-risk-select" value={chosen} onChange={(e) => setRiskId(e.target.value)} disabled={items.length === 0}>
          {items.map((r) => <option key={r.id} value={r.id}>{`${r.code} · ${localizeData(r.title)}`}</option>)}
        </select>
      </Field>
      {!risks.error && items.length === 0 && <p className="small muted">{t('fin.runLinkEmpty')}</p>}
      <ErrorPanel error={link.error} compact />
      <div className="form__actions">
        <button type="button" className="btn" onClick={onDone}>{t('fin.cancel')}</button>
        <button type="submit" className="btn btn--primary" disabled={link.isPending || !chosen}>{t('fin.runLinkSave')}</button>
      </div>
    </form>
  );
}
