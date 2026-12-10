import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router';
import { isRunActive, useApproveRun, useComponents, useBusinessServices, useCancelRun, useCascadeTrace, useExportRun, useRun, useRunResult } from '../api/queries';
import { localizeErrorText } from '../api/problem';
import { useLabels } from '../api/useLabels';
import { useAuth } from '../auth/AuthProvider';
import { ErrorPanel } from '../components/ErrorPanel';
import { ResultView } from '../components/ResultView';
import { RunLinkRisk } from '../components/RunLinkRisk';
import { ServerExport } from '../components/ServerExport';
import { Card, ConfirmDialog, DateTime, Field, Id, KeyValue, Notice, PageHeader, ProgressBar, Spinner, StatusBadge, statusText } from '../components/ui';
import { useToast } from '../components/Toast';
import { extractFinancial } from '../lib/finance';
import { normalizeCascade, normalizeResult } from '../lib/result';
import { withComponentNames } from '../lib/runOutcome';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

export function RunDetailPage() {
  const { id = '' } = useParams();
  const run = useRun(id);
  const completed = run.data?.status === 'completed';
  const result = useRunResult(id, completed);
  const cascade = useCascadeTrace(id, completed);
  const cancel = useCancelRun(id);
  const approve = useApproveRun(id);
  const exporter = useExportRun(id);
  const labels = useLabels();
  const { can } = useAuth();
  const toast = useToast();
  const [confirm, setConfirm] = useState<'cancel' | 'approve' | null>(null);
  const [note, setNote] = useState('');
  const services = useBusinessServices(run.data?.model_id, completed);
  const serviceNames = useMemo(() => new Map((services.data?.items ?? []).map((x) => [x.id, localizeData(x.name)] as const)), [services.data]);
  const components = useComponents(completed ? run.data?.model_id ?? '' : '');
  const normalized = useMemo(
    () => (result.data ? withComponentNames(normalizeResult(result.data), components.data?.items) : null),
    [result.data, components.data],
  );
  const steps = useMemo(() => (cascade.data ? normalizeCascade(cascade.data) : null), [cascade.data]);

  if (run.isLoading) return <Spinner />;
  if (run.error || !run.data) return <ErrorPanel error={run.error} onRetry={() => run.refetch()} />;
  const r = run.data;
  const active = isRunActive(r.status);
  const canCancel = can('POST /api/v1/simulation-runs/{run_id}/cancel') && (r.status === 'queued' || r.status === 'running');
  const errorText = r.error ? localizeErrorText(r.error) ?? JSON.stringify(r.error) : null;

  return (
    <>
      <PageHeader
        title={t('sim.rdTitle', { id: r.id.slice(0, 8) })}
        subtitle={<><Link to="/console/simulation/runs">{t('sim.rdRuns')}</Link> / {r.mode === 'deterministic' ? t('sim.ovModeDet') : t('sim.ovModeProb')} / {r.control_set_id ? t('sim.ovWithControls') : t('sim.ovNoControls')}</>}
        actions={
          <>
            {completed && (
              <Link className="btn" to={r.control_set_id ? `/console/simulation/compare?treated=${r.id}` : `/console/simulation/compare?baseline=${r.id}`}>{t('sim.rdCompare')}</Link>
            )}
            {completed && <RunLinkRisk run={r} />}
            {completed && can('POST /api/v1/simulation-runs/{run_id}/publication/approve') && (
              <button type="button" className="btn" onClick={() => setConfirm('approve')}>{t('sim.rdApprove')}</button>
            )}
            {canCancel && (
              <button type="button" className="btn btn--danger-ghost" onClick={() => setConfirm('cancel')} disabled={cancel.isPending}>{t('sim.rdCancel')}</button>
            )}
          </>
        }
      />

      <Card>
        <div className="run-status">
          <StatusBadge status={r.status} />
          <span className="muted small" title={r.phase}>{t('sim.rdPhase')} {statusText(r.phase)}</span>
          {active && <ProgressBar value={r.progress_percent} label={t('sim.rdProgress')} />}
          {active && <span className="muted small">{t('sim.rdAutoUpdate')}</span>}
        </div>
        <ErrorPanel error={cancel.error ?? approve.error} onRetry={() => run.refetch()} compact />
        <KeyValue
          items={[
            ['ID', <Id value={r.id} />],
            [t('sim.gModel'), <>{labels.model(r.model_id)} <Id value={r.model_id} /></>],
            [t('sim.gScenario'), <>{labels.scenario(r.scenario_version_id)} <Id value={r.scenario_version_id} /></>],
            [t('sim.rdParamSet'), <>{labels.parameterSet(r.parameter_set_version_id)} <Id value={r.parameter_set_version_id} /></>],
            [t('sim.rdControlSet'), r.control_set_id ? <>{labels.controlSet(r.control_set_id)} <Id value={r.control_set_id} /></> : t('sim.ovNoControls')],
            [t('sim.rdSeed'), <span className="mono">{r.master_seed}</span>],
            [t('sim.gIterations'), r.iteration_count === null ? '—' : `${r.iterations_completed ?? 0} / ${r.iteration_count}`],
            [t('sim.rdCurrentStep'), r.current_step ?? '—'],
            [t('sim.rdValidation'), <span title={r.validation_status}>{statusText(r.validation_status)}</span>],
            [t('sim.rdVersions'), <span className="mono">{r.simulator_version} / {r.impact_method_version}</span>],
            [t('sim.gCreated'), <DateTime value={r.created_at} />],
            [t('sim.rdStarted'), <DateTime value={r.started_at} />],
            [t('sim.rdFinished'), <DateTime value={r.finished_at} />],
          ]}
        />
      </Card>

      {r.status === 'failed' && <Notice tone="error">{errorText ? t('sim.rdFailedWith', { e: errorText }) : t('sim.rdFailedPlain')}</Notice>}
      {r.status === 'cancelled' && <Notice tone="info">{t('sim.rdCancelled')}</Notice>}
      {r.status === 'cancel_requested' && <Notice tone="warn">{t('sim.rdCancelRequested')}</Notice>}

      {completed &&
        (result.isLoading ? (
          <Spinner label={t('sim.rdLoadingResult')} />
        ) : result.error ? (
          <ErrorPanel error={result.error} onRetry={() => result.refetch()} />
        ) : normalized ? (
          <ResultView
            result={normalized}
            isTreated={!!r.control_set_id}
            cascade={steps}
            serviceNames={serviceNames}
            showFinancial
            financial={extractFinancial(result.data)}
            exportSlot={can('GET /api/v1/simulation-runs/{run_id}/export') && <ServerExport mutation={exporter} fileBase={`aegis-run-${r.id}`} />}
          />
        ) : null)}

      <ConfirmDialog
        open={confirm === 'cancel'}
        title={t('sim.rdCancelTitle')}
        danger
        busy={cancel.isPending}
        confirmLabel={t('sim.rdCancel')}
        onCancel={() => setConfirm(null)}
        onConfirm={() => cancel.mutate(undefined, { onSuccess: () => toast(t('sim.rdCancelToast'), 'info'), onSettled: () => setConfirm(null) })}
      >
        <p>{t('sim.rdCancelBody')}</p>
      </ConfirmDialog>

      <ConfirmDialog
        open={confirm === 'approve'}
        title={t('sim.rdApproveTitle')}
        busy={approve.isPending}
        confirmLabel={t('sim.rdApproveConfirm')}
        onCancel={() => setConfirm(null)}
        onConfirm={() =>
          approve.mutate(
            { decision_note: note.trim() || null },
            { onSuccess: () => { toast(t('sim.rdApproveToast')); result.refetch(); }, onSettled: () => setConfirm(null) },
          )
        }
      >
        <Field label={t('sim.rdNoteLabel')} htmlFor="decision-note">
          <textarea id="decision-note" rows={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </ConfirmDialog>
    </>
  );
}
