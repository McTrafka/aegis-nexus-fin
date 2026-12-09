// Обзор: что такое AEGIS, что требует внимания и какой следующий шаг.
// Только подтверждённые серверные данные; запросы, запрещённые роли, не выполняются.

import { Link } from 'react-router';
import { lazyRecord, t } from '../i18n/core';
import { ROUTES, workspaceUrl } from '../routes';
import { useControlSets, useModels, useRiskDashboard, useRisks, useRuns, useScenarios } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { rolesAllowed, type Operation } from '../auth/rbac';
import { Kpi } from '../components/blocks';
import { RiskMoneyCard } from '../components/RiskMoneyCard';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon, type IconName } from '../components/Icon';
import { Card, DateTime, EmptyState, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { label, roleLabel, RUN_STATUS_LABEL } from '../lib/labels';
import { activeBandBreakdown, attentionItems, bandBreakdown, beforeAfterHighBands, latestRunPerScenario, SOURCE_LABEL, workflowSteps, type Severity, type SourceId, type StepState, type WorkflowStep } from '../lib/overview';
import { localizeData } from '../i18n/demoData';

const ATTENTION_LIMIT = 6;

const ToConsole = () => <span className="to-console">{t('sim.ovToConsole')}</span>;

const SEVERITY: Record<Severity, { icon: IconName; tone: string; text: string }> = {
  critical: { icon: 'alert', tone: 'coral', get text() { return t('sim.ovSevCritical'); } },
  high: { icon: 'alert', tone: 'amber', get text() { return t('sim.ovSevHigh'); } },
  medium: { icon: 'clock', tone: 'steel', get text() { return t('sim.ovSevMedium'); } },
};

const STEP_STATE: Record<StepState, string> = lazyRecord<StepState>({
  done: () => t('sim.ovStateDone'),
  next: () => t('sim.ovStateNext'),
  open: () => t('sim.ovStateOpen'),
  locked: () => t('sim.ovStateLocked'),
  unknown: () => t('sim.ovStateUnknown'),
  error: () => t('sim.ovStateError'),
});

/** Операции, по которым определяется, может ли роль выполнять шаг рабочего пути. */
const STEP_OPERATION: Record<WorkflowStep['id'], Operation> = {
  contour: 'GET /api/v1/models',
  scenario: 'GET /api/v1/scenarios',
  run: 'GET /api/v1/simulation-runs',
  compare: 'POST /api/v1/simulation-comparisons',
  risk: 'GET /api/v1/risks',
};

function Workflow({ steps, onRetry }: { steps: WorkflowStep[]; onRetry: (sources: SourceId[]) => void }) {
  return (
    <ol className="workflow">
      {steps.map((s, i) => (
        <li key={s.id} className={`workflow__step workflow__step--${s.state}`} aria-current={s.state === 'next' ? 'step' : undefined}>
          <span className="workflow__num" aria-hidden="true">{s.state === 'done' ? <Icon name="check" size={18} /> : i + 1}</span>
          <div className="workflow__body">
            <div className="workflow__head">
              <h3 className="workflow__title">{s.title}</h3>
              <span className="workflow__state">{STEP_STATE[s.state]}</span>
            </div>
            <p className="workflow__purpose">{s.purpose}</p>
            {s.state === 'locked' ? (
              <p className="workflow__fact">{t('sim.ovPerformedBy')} {rolesAllowed(STEP_OPERATION[s.id]).map(roleLabel).join(', ') || '—'}</p>
            ) : (
              <div className="workflow__foot">
                {s.fact ? <span className="workflow__fact">{s.fact}</span> : s.state === 'unknown' ? <Spinner inline label="" /> : null}
                {s.failed.length > 0 && (
                  <span className="workflow__error" role="status">
                    {t('sim.ovLoadFailed')} {s.failed.map((src) => SOURCE_LABEL[src]).join(', ')}
                    <button type="button" className="btn btn--sm btn--ghost" onClick={() => onRetry(s.failed)}>
                      {t('sim.ovRetry')}
                    </button>
                  </span>
                )}
                <Link to={s.to} className={`btn btn--sm ${s.state === 'next' ? 'btn--accent' : 'btn--ghost'}`}>
                  {s.cta} {s.console && <ToConsole />} <Icon name="chevronRight" size={16} />
                </Link>
              </div>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

export function OverviewPage() {
  const { can } = useAuth();
  const canRuns = can('GET /api/v1/simulation-runs');
  const canScenarios = can('GET /api/v1/scenarios');
  const canControls = can('GET /api/v1/control-sets');
  const canRisks = can('GET /api/v1/risks');
  const canDashboard = can('GET /api/v1/risk-dashboard');

  const models = useModels();
  const runs = useRuns(0, canRuns);
  const scenarios = useScenarios(canScenarios);
  const controls = useControlSets(canControls);
  const risks = useRisks(canRisks);
  const dashboard = useRiskDashboard(canDashboard);
  // уровни активных рисков из списка (как на странице «Риски»); без списка — сводка сервера
  const bands = risks.data ? activeBandBreakdown(risks.data.items) : dashboard.data ? { rows: bandBreakdown(dashboard.data), total: dashboard.data.total } : null;

  const scenarioById = new Map((scenarios.data?.items ?? []).map((s) => [s.version_id, s] as const));
  const scenarioName = (id: string) => {
    const s = scenarioById.get(id);
    return s ? `${localizeData(s.name)} · v${s.version_no}` : t('sim.ovScenarioFallback');
  };

  const data = {
    models: models.data?.items,
    scenarios: scenarios.data?.items,
    controlSets: controls.data?.items,
    runs: runs.data?.items,
    runsTotal: runs.data?.total,
    risks: risks.data?.items,
    dashboard: dashboard.data,
  };
  const attention = attentionItems(data, scenarioName, { riskCard: can('GET /api/v1/risks/{risk_id}') });

  const modelItems = models.data?.items ?? [];
  const publishedModels = modelItems.filter((m) => m.status === 'published').length;
  const validatingModels = modelItems.filter((m) => m.status === 'validating').length;
  const runItems = runs.data?.items ?? [];
  const activeRuns = runItems.filter((r) => r.status === 'queued' || r.status === 'running' || r.status === 'cancel_requested').length;
  const failedRuns = runItems.filter((r) => r.status === 'failed').length;
  const { items: recentRuns, hidden: collapsedRuns } = latestRunPerScenario(runItems, 5);
  const effect = risks.data ? beforeAfterHighBands(risks.data.items) : null;

  // Все источники обзора, которые роль действительно запрашивает
  const allSources = [
    { id: 'risks', enabled: canRisks, q: risks },
    { id: 'dashboard', enabled: canDashboard, q: dashboard },
    { id: 'runs', enabled: canRuns, q: runs },
    { id: 'models', enabled: true, q: models },
    { id: 'scenarios', enabled: canScenarios, q: scenarios },
    { id: 'controlSets', enabled: canControls, q: controls },
  ].filter((s) => s.enabled) as Array<{ id: SourceId; enabled: boolean; q: { error: unknown; data: unknown; isLoading: boolean; refetch: () => unknown } }>;
  const retry = (ids: SourceId[]) => allSources.filter((s) => ids.includes(s.id)).forEach((s) => s.q.refetch());
  // Источники списка «Требует внимания» — для честного пустого состояния
  const sources = allSources
    .filter((s) => s.id === 'risks' || s.id === 'dashboard' || s.id === 'runs' || s.id === 'models')
    .map((s) => ({ ...s, name: SOURCE_LABEL[s.id] }));
  const sourceErrors: Partial<Record<SourceId, boolean>> = Object.fromEntries(allSources.filter((x) => x.q.error && !x.q.data).map((x) => [x.id, true]));
  const steps = workflowSteps({ ...data, errors: sourceErrors }, {
    contour: can('GET /api/v1/models'),
    scenario: canScenarios,
    run: canRuns,
    runCreate: can('POST /api/v1/simulation-runs'),
    compare: can('POST /api/v1/simulation-comparisons'),
    risk: canRisks,
  });
  const failed = sources.filter((s) => s.q.error);
  const checked = sources.filter((s) => s.q.data);
  const attentionLoading = sources.some((s) => s.q.isLoading);
  const retryAll = () => failed.forEach((s) => s.q.refetch());

  return (
    <>
      <PageHeader
        title={t('sim.ovTitle')}
        actions={
          <>
            {can('POST /api/v1/simulation-runs') && (
              <Link to={ROUTES.workspaceNewRun} className="btn btn--ghost">
                <Icon name="play" size={16} /> {t('sim.ovNewRun')}
              </Link>
            )}
            {can('GET /api/v1/models') && (
              <Link to={ROUTES.workspaceInfrastructure} className="btn btn--accent" data-testid="overview-open-model">
                <Icon name="layers" size={16} /> {t('sim.ovOpenModel')}
              </Link>
            )}
          </>
        }
        subtitle={t('sim.ovSubtitle')}
      />

      <div className="kpis kpis--fit">
        {canDashboard && (
          <Kpi
            icon="alert"
            label={t('sim.ovKpiCritical')}
            tone="coral"
            value={dashboard.data?.by_band.critical ?? (dashboard.data ? 0 : undefined)}
            hint={effect && effect.assessed > 0
              ? t('sim.ovKpiBeforeAfter', { before: effect.before, after: effect.after, criticalBefore: effect.criticalBefore, total: effect.assessed })
              : dashboard.data ? t('sim.ovKpiCriticalHint', { high: dashboard.data.by_band.high ?? 0, total: dashboard.data.total }) : undefined}
            loading={dashboard.isLoading}
            to={ROUTES.risks}
            linkNote={t('sim.ovToConsole')}
          />
        )}
        {canDashboard && (
          <Kpi
            icon="shield"
            label={t('sim.ovKpiOpenActions')}
            tone={dashboard.data && dashboard.data.overdue_actions > 0 ? 'amber' : 'teal'}
            value={dashboard.data?.open_actions}
            hint={dashboard.data ? t('sim.ovKpiOverdue', { n: dashboard.data.overdue_actions }) : undefined}
            loading={dashboard.isLoading}
            to={ROUTES.risks}
            linkNote={t('sim.ovToConsole')}
          />
        )}
        {canRuns && (
          <Kpi
            icon="play"
            label={t('sim.ovKpiRuns')}
            tone="steel"
            value={runs.data?.total}
            hint={runs.data ? t('sim.ovKpiRunsHint', { active: activeRuns, failed: failedRuns }) + (runs.data.total > runItems.length ? t('sim.ovKpiRunsLast', { n: runItems.length }) : '') : undefined}
            loading={runs.isLoading}
            to={ROUTES.runs}
            linkNote={t('sim.ovToConsole')}
          />
        )}
        <Kpi
          icon="layers"
          label={t('sim.ovKpiModels')}
          tone="steel"
          value={models.data ? publishedModels : undefined}
          hint={models.data ? t('sim.ovKpiModelsHint', { total: models.data.total, validating: validatingModels }) : undefined}
          loading={models.isLoading}
          to={ROUTES.models}
          linkNote={t('sim.ovToConsole')}
        />
      </div>

      <div className="grid-main overview-top">
        <div className="overview-col">
          <Card title={t('sim.ovAttentionTitle')}>
            {failed.length > 0 && (
              <ErrorPanel error={failed[0].q.error} compact onRetry={retryAll} />
            )}
            {attentionLoading && !attention.length ? (
              <Spinner />
            ) : attention.length ? (
              <ul className="attention">
                {attention.slice(0, ATTENTION_LIMIT).map((a) => {
                  const sev = SEVERITY[a.severity];
                  return (
                    <li key={a.key}>
                      <Link className="attention__row" to={a.to}>
                        <span className={`attention__icon attention__icon--${sev.tone}`} aria-hidden="true"><Icon name={sev.icon} /></span>
                        <span className="attention__text">
                          <span className="attention__title">{a.title}</span>
                          <span className="attention__meta">
                            <span className={`attention__sev attention__sev--${sev.tone}`}>{sev.text}</span> · {a.meta}
                          </span>
                        </span>
                        {a.console && <ToConsole />}
                        <Icon name="chevronRight" />
                      </Link>
                    </li>
                  );
                })}
              </ul>
            ) : failed.length ? (
              <EmptyState>{t('sim.ovCheckFailed')} {failed.map((s) => s.name).join(', ')}.</EmptyState>
            ) : (
              <EmptyState>{t('sim.ovNoUrgent')}</EmptyState>
            )}
            {attention.length > ATTENTION_LIMIT && (
              <p className="small muted">{t('sim.ovMoreItems', { n: attention.length - ATTENTION_LIMIT })}</p>
            )}
            {checked.length > 0 && <p className="small muted">{t('sim.ovChecked')} {checked.map((s) => s.name).join(', ')}.</p>}
          </Card>

          {canDashboard && (
            <Card
              title={t('sim.ovBandsTitle')}
              actions={
                canRisks ? (
                  <Link to={ROUTES.workspaceRisks} className="btn btn--sm btn--ghost">{t('sim.ovAllRisks')}</Link>
                ) : (
                  <Link to={ROUTES.risks} className="btn btn--sm btn--ghost">{t('sim.ovRiskRegister')} <ToConsole /></Link>
                )
              }
            >
              {dashboard.error ? (
                <ErrorPanel error={dashboard.error} compact onRetry={() => dashboard.refetch()} />
              ) : dashboard.isLoading ? (
                <Spinner />
              ) : bands && bands.total > 0 ? (
                <ul className="bands" aria-label={t('sim.ovBandsAria')}>
                  {bands.rows.map((b) => (
                    <li key={b.band} className={`bands__row bands__row--${b.band}`}>
                      <span className="bands__label">{b.label}</span>
                      <span className="bands__bar" aria-hidden="true">
                        <span style={{ width: `${(b.count / bands.total) * 100}%` }} />
                      </span>
                      <strong className="bands__count">{b.count}</strong>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState>
                  {t('sim.ovNoRisksPre')}<Link to={ROUTES.risks}>{t('sim.ovNoRisksLink')} <ToConsole /></Link>{t('sim.ovNoRisksPost')}
                </EmptyState>
              )}
              <p className="small muted">
                {t('sim.ovBandsNote')}
                {risks.data ? t('sim.ovBandsNoteActive') : ''}
              </p>
            </Card>
          )}

          {canRisks && risks.data && <RiskMoneyCard risks={risks.data.items} total={risks.data.total} canOpen={canRisks} />}

        </div>
        <Card title={t('sim.ovWorkflowTitle')}>
          <Workflow steps={steps} onRetry={retry} />
        </Card>
      </div>

      {canRuns && (
        <Card title={t('sim.ovRecentRuns')} actions={<Link to={ROUTES.runs} className="btn btn--sm btn--ghost">{t('sim.ovAllRuns')} <ToConsole /></Link>}>
          {runs.error ? (
            <ErrorPanel error={runs.error} compact onRetry={() => runs.refetch()} />
          ) : runs.isLoading ? (
            <Spinner />
          ) : recentRuns.length ? (
            <>
            <ul className="runs-mini">
              {recentRuns.map((r) => (
                <li key={r.id}>
                  <Link to={workspaceUrl.run(r.id)} className="runs-mini__row">
                    <span className="runs-mini__main">
                      <span>{scenarioName(r.scenario_version_id)}</span>
                      <span className="muted small">
                        <DateTime value={r.created_at} /> · {r.mode === 'deterministic' ? t('sim.ovModeDet') : t('sim.ovModeProb')} · {r.control_set_id ? t('sim.ovWithControls') : t('sim.ovNoControls')}
                      </span>
                    </span>
                    <StatusBadge status={r.status} label={label(RUN_STATUS_LABEL, r.status)} />
                  </Link>
                </li>
              ))}
            </ul>
            {collapsedRuns > 0 && <p className="small muted" data-testid="runs-collapsed">{t('sim.ovRunsCollapsed', { n: collapsedRuns })}</p>}
            </>
          ) : (
            <EmptyState>
              {t('sim.ovNoRuns')} {can('POST /api/v1/simulation-runs') && <Link to={ROUTES.workspaceNewRun}>{t('sim.ovRunFirst')}</Link>}
            </EmptyState>
          )}
        </Card>
      )}

      <details className="sources-note">
        <summary>{t('sim.ovSourcesSummary')}</summary>
        <p>
          {t('sim.ovSourcesFrom')} {allSources.map((s) => SOURCE_LABEL[s.id]).join(', ')}. {t('sim.ovSourcesNoIndex')}
        </p>
        <p>{t('sim.ovSourcesMissing')}</p>
      </details>
    </>
  );
}
