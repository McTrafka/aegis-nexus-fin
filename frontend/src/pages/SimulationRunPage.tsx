// Рабочая панель: состояние и результат запуска (/workspace/simulations/:runId).
//
// Источники: GET /simulation-runs/{id} (состояние, прогресс), GET /simulation-runs/{id}/result и
// /cascade-trace (после завершения), GET /simulation-runs (поиск сопоставимой пары для сравнения),
// каталоги сценариев, наборов параметров, мер, модели и её компонентов — только для названий.
// Каждое значение на странице берётся из этих ответов (src/lib/runOutcome.ts); отсутствующие
// показатели не показываются.

import { useMemo, type ReactNode } from 'react';
import { Link, useParams } from 'react-router';
import { useAllComponents, useBusinessServices, useCascadeTrace, useComparison, useControlSets, useModelInfo, useParameterSets, useRun, useRunResult, useRuns, useScenarios } from '../api/queries';
import { isApiError } from '../api/problem';
import { useAuth } from '../auth/AuthProvider';
import { canReadAnyModel, canReadModelContent, rolesAllowed } from '../auth/rbac';
import { CascadeChart } from '../components/Charts';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { runTitleDetail, useTitleDetail } from '../lib/titleDetail';
import { Card, DateTime, EmptyState, KeyValue, Notice, PageHeader, ProgressBar, Spinner, Stat } from '../components/ui';
import { formatDataLoss, formatMinutes, formatNumber, formatPercent, formatRecovery } from '../lib/format';
import { COMPONENT_STATE_LABEL, label, roleLabel, RUN_STATUS_LABEL } from '../lib/labels';
import { t } from '../i18n/core';
import { normalizeCascade, normalizeResult } from '../lib/result';
import { isDeterministicPair, normalizeComparison } from '../lib/compare';
import {
  assetNameUnavailable,
  availableMetrics,
  componentStates,
  failureFrequencies,
  isStageActive,
  outcomeSummary,
  pairCheck,
  runErrorText,
  runProgress,
  runStage,
  servicesWithData,
  shareText,
  STAGE_TEXT,
  warningText,
  withComponentNames,
  type PairCheck,
} from '../lib/runOutcome';
import { draftParamsFromRun } from '../lib/simulationLaunch';
import { consoleUrl, ROUTES, workspaceUrl } from '../routes';
import { deterministicNote, deterministicTitle, isDeterministic, isMonteCarlo, modeLabel, monteCarloShape } from '../lib/executionSemantics';
import { ExplanationPanel } from '../components/ExplanationPanel';
import { RunLinkRisk } from '../components/RunLinkRisk';
import { FinancialPanel } from '../components/FinancialPanel';
import { WorkspaceEconomics, WorkspaceEconomicsEmpty } from '../components/WorkspaceEconomics';
import { extractFinancial } from '../lib/finance';
import { localizeData } from '../i18n/demoData';

const ToConsole = () => <span className="to-console">{t('sim.ovToConsole')}</span>;
const fmt = (v: number) => formatNumber(v);

export function SimulationRunPage() {
  const { runId = '' } = useParams();
  const { can } = useAuth();
  if (!can('GET /api/v1/simulation-runs/{run_id}')) {
    const roles = rolesAllowed('GET /api/v1/simulation-runs/{run_id}').map(roleLabel).join(', ');
    return (
      <>
        <PageHeader title={t('sim.srTitleRun')} />
        <Card>
          <Notice tone="warn">{t('sim.srNoView', { roles: roles || '—' })}</Notice>
          <Link to={ROUTES.workspace} className="btn">{t('sim.nsBackOverview')}</Link>
        </Card>
      </>
    );
  }
  return <RunView runId={runId} />;
}

function RunView({ runId }: { runId: string }) {
  useTitleDetail(runTitleDetail(runId));
  const { can, user } = useAuth();
  const canResult = can('GET /api/v1/simulation-runs/{run_id}/result');
  const canCreate = can('POST /api/v1/simulation-runs');
  const canCompare = can('POST /api/v1/simulation-comparisons');
  const canList = can('GET /api/v1/simulation-runs');

  const run = useRun(runId, { backoff: true });
  const stage = runStage(run.data?.status);
  const completed = stage === 'completed';
  const result = useRunResult(runId, completed && canResult);
  const trace = useCascadeTrace(runId, completed && canResult);
  const runs = useRuns(0, completed && canList);
  // только названия; без права чтения каталога показываются короткие ID
  const scenarios = useScenarios(can('GET /api/v1/scenarios'));
  const parameterSets = useParameterSets(can('GET /api/v1/parameter-sets'));
  const controlSets = useControlSets(can('GET /api/v1/control-sets'));

  const modelAllowed = canReadAnyModel(user);
  const model = useModelInfo(run.data?.model_id, completed && canResult && modelAllowed);
  const modelForbidden = isApiError(model.error) && model.error.status === 403;
  const componentAccess: 'yes' | 'no' | 'unknown' = !modelAllowed || modelForbidden
    ? 'no'
    : model.data
      ? canReadModelContent(user, model.data.status) ? 'yes' : 'no'
      : 'unknown';
  const components = useAllComponents(run.data?.model_id, completed && canResult && componentAccess === 'yes');
  const services = useBusinessServices(run.data?.model_id, completed && canResult && componentAccess === 'yes');

  const normalized = useMemo(() => (result.data ? normalizeResult(result.data) : null), [result.data]);
  const steps = useMemo(() => (trace.data ? normalizeCascade(trace.data) : []), [trace.data]);

  if (run.isLoading) return <Spinner label={t('sim.srLoadingRun')} />;
  if (run.error || !run.data) {
    const notFound = isApiError(run.error) && run.error.status === 404;
    return (
      <>
        <PageHeader title={t('sim.srTitleRun')} />
        {notFound ? (
          <Notice tone="warn">{t('sim.srNotFound')}</Notice>
        ) : (
          <ErrorPanel error={run.error} onRetry={() => run.refetch()} />
        )}
        <Link to={ROUTES.workspace} className="btn">{t('sim.nsBackOverview')}</Link>
      </>
    );
  }

  const r = run.data;
  const st = STAGE_TEXT[stage];
  const active = isStageActive(stage);
  const progress = runProgress(r);
  const scenario = scenarios.data?.items.find((s) => s.version_id === r.scenario_version_id);
  const ps = parameterSets.data?.items.find((p) => p.id === r.parameter_set_version_id);
  const cs = r.control_set_id ? controlSets.data?.items.find((c) => c.id === r.control_set_id) : undefined;
  const scenarioName = scenario ? `${localizeData(scenario.name)} · v${scenario.version_no}` : t('sim.srScenarioId', { id: r.scenario_version_id.slice(0, 8) });
  const csName = r.control_set_id ? (cs ? `${localizeData(cs.name)} · v${cs.version_no}` : t('sim.srSetId', { id: r.control_set_id.slice(0, 8) })) : null;
  const treated = r.control_set_id !== null;
  const check = completed ? pairCheck(r, { allowed: canList, isLoading: runs.isLoading, error: runs.error, data: runs.data }) : null;
  const errorText = stage === 'failed' ? runErrorText(r) : null;

  const actions: ReactNode[] = [];
  if (completed && canCreate) {
    const opposite = treated ? 'baseline' : 'treated';
    actions.push(
      <Link key="pair" className="btn" to={workspaceUrl.newRun(draftParamsFromRun(r, opposite))} title={r.mode === 'deterministic' ? t('fin.econDetPairHint') : undefined}>
        {treated ? t('sim.srPairNo') : t('sim.srPairWith')}
      </Link>,
    );
  }
  if (!active && canCreate) {
    actions.push(
      <Link key="again" className="btn" to={workspaceUrl.newRun(draftParamsFromRun(r, treated ? 'treated' : 'baseline'))}>
        {t('sim.srRepeat')}
      </Link>,
    );
  }
  if (completed) actions.push(<RunLinkRisk key="link-risk" run={r} />);
  actions.push(
    <Link key="console" className="btn btn--ghost" to={consoleUrl.run(r.id)}>
      {t('sim.srTech')} <ToConsole />
    </Link>,
  );

  const stateCard = (
        <Card title={completed ? t('sim.srRunInfo') : t('sim.srState')}>
          <div className={`run-stage run-stage--${st.tone}`} data-stage={stage} role="status" aria-live="polite">
            <span className="run-stage__title">{st.title}</span>
            <span className="run-stage__text">{st.text}</span>
          </div>
          {active && progress.percent !== null && <ProgressBar value={progress.percent} label={t('sim.srProgressLabel')} />}
          <KeyValue
            items={[
              [t('sim.srServerStatus'), label(RUN_STATUS_LABEL, r.status)],
              ...(progress.percent !== null ? [[t('sim.rnProgress'), `${progress.percent} %`] as [ReactNode, ReactNode]] : []),
              ...(progress.iterations ? [[t('sim.srDoneIter'), progress.iterations] as [ReactNode, ReactNode]] : []),
              [t('sim.srCreated'), <DateTime value={r.created_at} />],
              ...(r.finished_at ? [[t('sim.srFinished'), <DateTime value={r.finished_at} />] as [ReactNode, ReactNode]] : []),
            ]}
          />
          {active && <p className="small muted">{t('sim.srAutoRefresh')}</p>}
          {stage === 'failed' && (
            <Notice tone="error">
              {t('sim.srFailedHead')}{errorText ? `: ${errorText}` : '.'} {t('sim.srFailedTail')}
            </Notice>
          )}
          {stage === 'cancelled' && <Notice tone="warn">{t('sim.srCancelled')}</Notice>}
        </Card>
  );

  return (
    <>
      <PageHeader
        title={completed ? t('sim.srTitleResult') : t('sim.srTitleRun')}
        subtitle={<>{scenarioName} · {treated ? t('sim.srWithMeasures', { name: csName ?? '' }) : t('sim.srWithoutMeasures')}</>}
      />
      <Notice tone="info">
        {t('sim.srSynthNote')}
      </Notice>

      {!completed && stateCard}

      {completed && (
        <Outcome
          canResult={canResult}
          result={result}
          normalized={normalized}
          trace={trace}
          steps={steps}
          scenarioName={scenarioName}
          csName={csName}
          run={r}
          model={model}
          components={components}
          services={services.data?.items}
          componentAccess={componentAccess}
        />
      )}

      {check && <PairSection check={check} treated={treated} canCompare={canCompare} onRetry={() => runs.refetch()} />}
      {check && canResult && (check.state === 'pair-found' && check.pair && canCompare ? (
        <WorkspaceEconomics key={`${check.pair.baseline.id}:${check.pair.treated.id}`} baselineId={check.pair.baseline.id} treatedId={check.pair.treated.id} modelId={r.model_id} scenarioVersionId={r.scenario_version_id} deterministicPair={isDeterministicPair(check.pair.baseline, check.pair.treated)} />
      ) : check.state === 'pair-found' && !canCompare ? (
        <Card title={t('fin.econTitle')}><WorkspaceEconomicsEmpty reason="no-right" /></Card>
      ) : check.state === 'pair-not-found' ? (
        <Card title={t('fin.econTitle')}><WorkspaceEconomicsEmpty reason={check.coverage === 'checked-partial' ? 'partial' : 'no-pair'} checked={check.checked} total={check.total} /></Card>
      ) : null)}

      <Card title={t('sim.srWhatModeled')}>
        <KeyValue
          items={[
            [t('sim.nsStepScenario'), scenarioName],
            [t('sim.rdParamSet'), ps ? `${localizeData(ps.name)} · v${ps.version_no}` : r.parameter_set_version_id.slice(0, 8)],
            [t('sim.srCalcMode'), modeLabel(r.mode)],
            [t('sim.nsStepMeasures'), treated ? t('sim.srApplied', { name: csName ?? '' }) : t('sim.srNotApplied')],
            [t('sim.rdSeed'), <span className="mono">{r.master_seed}</span>],
          ]}
        />
        {r.mode === 'deterministic' && (
          <div data-testid="deterministic-semantics"><Notice tone="info"><strong>{deterministicTitle()}.</strong> {deterministicNote()}</Notice></div>
        )}
      </Card>

      {completed && stateCard}

      <Card title={t('sim.srActions')}>
        <div className="actions-row">{actions}</div>
        {completed && canCreate && !treated && r.mode === 'deterministic' && <p className="small muted" data-testid="pair-det-hint">{t('fin.econDetPairHint')}</p>}
      </Card>
    </>
  );
}

function Outcome({ canResult, result, normalized, trace, steps, scenarioName, csName, run, model, components, services: serviceCatalog, componentAccess }: {
  canResult: boolean;
  result: ReturnType<typeof useRunResult>;
  normalized: ReturnType<typeof normalizeResult> | null;
  trace: ReturnType<typeof useCascadeTrace>;
  steps: ReturnType<typeof normalizeCascade>;
  scenarioName: string;
  csName: string | null;
  run: { id: string; model_id?: string; control_set_id: string | null; mode?: string | null };
  model: ReturnType<typeof useModelInfo>;
  components: ReturnType<typeof useAllComponents>;
  services?: ReadonlyArray<{ id: string; name: string }>;
  componentAccess: 'yes' | 'no' | 'unknown';
}) {
  if (!canResult) {
    return (
      <Card title={t('sim.srResult')}>
        <Notice tone="warn">{t('sim.srNoResultAccess')}</Notice>
      </Card>
    );
  }
  if (result.isLoading) return <Spinner label={t('sim.srLoadingResult')} />;
  if (result.error || !normalized) {
    return (
      <Card title={t('sim.srResult')}>
        <p>{t('sim.srResultFail')}</p>
        <ErrorPanel error={result.error} onRetry={() => result.refetch()} compact />
      </Card>
    );
  }
  const namedResult = withComponentNames(normalized, components.data?.items);
  const summary = outcomeSummary(namedResult, run, { scenario: scenarioName, controlSet: csName }, fmt, extractFinancial(result.data));
  // в рабочей панели показываются только показатели, которые прислал сервер; пустые плитки «нет данных» выглядят как поломка
  const mcRows = isMonteCarlo(namedResult, run.mode) && !isDeterministic(namedResult, run.mode)
    ? monteCarloShape(namedResult, fmt, (v) => formatPercent(v, 1, true)).filter((r) => r.hasData)
    : [];
  const metrics = availableMetrics(namedResult);
  const states = componentStates(namedResult);
  const affected = states.affected;
  const freq = failureFrequencies(namedResult);
  const services = servicesWithData(namedResult, new Map((serviceCatalog ?? []).map((s) => [s.id, s.name] as const)));
  const modelError = model.error && (!isApiError(model.error) || model.error.status !== 403) ? model.error : null;
  const componentError = components.error ?? modelError;
  const componentLoading = !componentError && (componentAccess === 'unknown' || (componentAccess === 'yes' && components.isLoading));

  return (
    <>
      <Card title={t('sim.srSummary')}>
        <ul className="summary-list">
          {summary.lines.map((l, i) => <li key={i}>{l}</li>)}
          <li>{summary.measures}</li>
        </ul>
        <p className="small muted">{summary.synthetic}</p>
      </Card>

      <ExplanationPanel runId={run.id} hideWhenDisabled />

      {metrics.length > 0 && (
        <div className="stats-grid" aria-label={t('sim.srMetricsAria')}>
          {metrics.map((m) => (
            <Stat key={m.key} label={m.label} value={m.key === 'rto' || m.key === 'rpo' ? `${fmt(m.value)} ${normalized.timeUnit}` : fmt(m.value)} hint={m.hint} tone={m.key === 'impact' ? 'accent' : undefined} />
          ))}
        </div>
      )}

      {mcRows.length > 0 && (
        <Card title={t('sim.srSpread')}>
          <div className="stats-grid" aria-label={t('sim.srSpread')} data-testid="mc-shape">
            {mcRows.map((row) => (
              <Stat key={row.key} label={row.label} value={row.text} hint={row.hint} />
            ))}
          </div>
          <p className="small muted">{t('sim.srSpreadNote')}</p>
        </Card>
      )}

      <div className="grid-2">
        <Card title={t('sim.srAffected')}>
          {componentLoading && <Spinner inline label={t('sim.srLoadingNames')} />}
          {componentError && (
            <div className="source-error" role="alert">
              <strong>{t('sim.srNamesFail')}</strong>
              <span className="small muted">{t('sim.srOthersOk')}</span>
              <ErrorPanel error={componentError} compact />
              <button type="button" className="btn btn--sm" onClick={() => (model.error ? model.refetch() : components.refetch())}>{t('sim.nsRetry')}</button>
            </div>
          )}
          {componentAccess === 'no' && <p className="small muted">{t('sim.srNamesDenied')}</p>}
          {freq ? (
            freq.length ? (
              <>
                <p className="small muted">{t('sim.srFreqNote')}</p>
                <ul className="affected-list" data-testid="failure-frequencies">
                  {freq.map((f) => (
                    <li key={f.id}>
                      <Icon name="alert" size={16} /> <AssetLink modelId={run.model_id} id={f.id} name={f.name} /> <span className="muted small">{t('sim.srFailIn', { share: shareText(f.share) })}</span>
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <EmptyState>{t('sim.srNoFailures')}</EmptyState>
            )
          ) : affected.length ? (
            <ul className="affected-list">
              {affected.map((a) => (
                <li key={a.id}>
                  <Icon name="alert" size={16} /> <AssetLink modelId={run.model_id} id={a.id} name={a.name} /> <span className="muted small">{t('sim.srStateOf', { state: label(COMPONENT_STATE_LABEL, a.state) })}</span>
                </li>
              ))}
            </ul>
          ) : states.total === 0 || states.unknown === states.total ? (
            <EmptyState>{t('sim.srNoStates')}</EmptyState>
          ) : states.unknown === 0 ? (
            <EmptyState>{t('sim.srNoneDown')}</EmptyState>
          ) : (
            <EmptyState>{t('sim.srNoneAffected')}</EmptyState>
          )}
          {states.unknown > 0 && states.unknown < states.total && (
            <p className="small muted" data-testid="unknown-states">
              {t('sim.srUnknownStates', { unknown: states.unknown, total: states.total })}
            </p>
          )}
        </Card>
        <Card title={t('sim.srServices')}>
          {services.length ? (
            <ul className="affected-list">
              {services.map((s) => (
                <li key={s.id}>
                  <Icon name="building" size={16} /> <span>{s.name}</span>
                  <span className="muted small">
                    {s.availability !== null && t('sim.srAvail', { v: formatPercent(s.availability, 2, true) })}
                    {s.availability !== null && s.impact !== null && ' · '}
                    {s.impact !== null && t('sim.srImpact', { v: fmt(s.impact) })}
                  </span>
                  <span className="muted small">
                    {s.rto != null && t('sim.srRto', { v: formatMinutes(s.rto) })}
                    {s.rto != null && s.rpo != null && ' · '}
                    {s.rpo != null && t('sim.srRpo', { v: formatMinutes(s.rpo) })}
                    {(s.rto != null || s.rpo != null) && ' · '}
                    {t('sim.srRecovery', { v: formatRecovery(s.recoveryMinutes, s.hadImpact ?? false) })}
                    {' · '}
                    {t('sim.srDataLoss', { v: formatDataLoss(s.dataLossMinutes) })}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState>{t('sim.srNoServices')}</EmptyState>
          )}
        </Card>
      </div>

      <Card title={t('fin.wsRunFinTitle')}>
        <FinancialPanel financial={extractFinancial(result.data)} serviceNames={new Map((serviceCatalog ?? []).map((s) => [s.id, localizeData(s.name)] as const))} />
      </Card>

      <Card title={t('sim.srChainTitle')}>
        {trace.isLoading ? (
          <Spinner />
        ) : trace.error ? (
          <div className="source-error" role="alert">
            <strong>{t('sim.srChainFail')}</strong>
            <span className="small muted">{t('sim.srChainSource')}</span>
            <ErrorPanel error={trace.error} compact />
            <button type="button" className="btn btn--sm" onClick={() => trace.refetch()}>{t('sim.nsRetry')}</button>
          </div>
        ) : steps.length ? (
          <>
            <CascadeChart steps={steps} />
            <p className="small muted">{t('sim.srChainNote')}</p>
          </>
        ) : (
          isMonteCarlo(namedResult, run.mode) ? (
            <EmptyState>{t('sim.srChainMc')}</EmptyState>
          ) : (
            <EmptyState>{t('sim.srChainNone')}</EmptyState>
          )
        )}
      </Card>

      {normalized.warnings.length > 0 && (
        <Notice tone="warn">
          <strong>{t('sim.srAttention')}</strong>
          <ul>{normalized.warnings.map((w, i) => <li key={i}>{warningText(w)}</li>)}</ul>
        </Notice>
      )}
    </>
  );
}

/** Актив результата — ссылка на его паспорт на карте модели (если модель известна). */
function AssetLink({ modelId, id, name }: { modelId?: string; id: string; name: string }) {
  if (!modelId || name === assetNameUnavailable()) return <span>{name}</span>;
  return <Link to={workspaceUrl.asset(modelId, id)} title={t('sim.srOpenOnMap')}>{name}</Link>;
}

/** Итог парного сравнения прямо на странице результата: насколько меры снижают последствия. */
function InlineComparison({ baselineId, treatedId }: { baselineId: string; treatedId: string }) {
  const cmp = useComparison(baselineId, treatedId);
  if (cmp.isLoading) return <Spinner inline label={t('sim.srComparing')} />;
  if (cmp.error) return <ErrorPanel error={cmp.error} onRetry={() => cmp.refetch()} compact />;
  const c = normalizeComparison(cmp.data, null, null);
  const { baseline, treated, relativePct } = c.impact;
  if (baseline === null || treated === null) return <p className="muted">{t('sim.srNoCmp')}</p>;
  const better = treated < baseline;
  return (
    <div className="stats-grid" data-testid="inline-comparison">
      <Stat label={t('sim.nsKindBase')} value={fmt(baseline)} hint={t('sim.srAvgImpact')} />
      <Stat label={t('sim.srWithProt')} value={fmt(treated)} hint={t('sim.srSameCalc')} tone="accent" />
      <Stat
        label={better ? t('sim.srReduce') : t('sim.srChange')}
        value={relativePct === null ? '—' : `${formatNumber(Math.abs(relativePct), 0)} %`}
        hint={better ? t('sim.srBetterHint') : t('sim.srWorseHint')}
        tone={better ? undefined : 'warn'}
      />
    </div>
  );
}

function PairSection({ check, treated, canCompare, onRetry }: { check: PairCheck; treated: boolean; canCompare: boolean; onRetry: () => void }) {
  const need = treated ? t('sim.srNeedNo') : t('sim.srNeedWith');
  let body: ReactNode;
  switch (check.state) {
    case 'unavailable':
      body = <p className="muted">{t('sim.srPairUnavail')}</p>;
      break;
    case 'loading':
      body = <Spinner inline label={t('sim.srCheckingJournal')} />;
      break;
    case 'error':
      body = (
        <div className="source-error" role="alert">
          <strong>{t('sim.nsLoadFail', { name: t('sim.srJournal') })}</strong>
          <span className="small muted">{t('sim.srJournalNote')}</span>
          <button type="button" className="btn btn--sm" onClick={onRetry}>{t('sim.nsRetry')}</button>
        </div>
      );
      break;
    case 'pair-found':
      body = (
        <>
          <p className="small muted">{t('sim.srPairFound', { kind: treated ? t('sim.nsWithout') : t('sim.nsWith') })}</p>
          {canCompare && check.pair ? (
            <>
              <InlineComparison baselineId={check.pair.baseline.id} treatedId={check.pair.treated.id} />
              <div className="actions-row">
                <Link className="btn btn--sm" to={workspaceUrl.run(treated ? check.pair.baseline.id : check.pair.treated.id)}>
                  {treated ? t('sim.srOpenNo') : t('sim.srOpenWith')}
                </Link>
                <Link className="btn btn--sm btn--ghost" to={consoleUrl.compare({ baseline: check.pair.baseline.id, treated: check.pair.treated.id })}>
                  {t('sim.srCmpDetail')} <ToConsole />
                </Link>
              </div>
            </>
          ) : (
            <p className="small muted">{t('sim.srCmpRoles', { roles: rolesAllowed('POST /api/v1/simulation-comparisons').map(roleLabel).join(', ') })}</p>
          )}
        </>
      );
      break;
    default:
      body =
        check.coverage === 'checked-partial' ? (
          <>
            <p data-testid="pair-partial">
              {t('sim.srPartial', { checked: check.checked, total: check.total ?? '—' })}
            </p>
            <p className="small muted">{t('sim.srPartialNeed', { need })}</p>
            <Link className="btn btn--sm btn--ghost" to={ROUTES.runs}>
              {t('sim.ovAllRuns')} <ToConsole />
            </Link>
          </>
        ) : (
          <p data-testid="pair-absent">
            {t('sim.srAbsent', { checked: check.checked, lead: treated ? t('sim.srAbsentT') : t('sim.srAbsentF'), need })}
          </p>
        );
  }
  return <Card title={t('sim.srCmpTitle')}>{body}</Card>;
}
