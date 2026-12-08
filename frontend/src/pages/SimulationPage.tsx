// Моделирование кибератак (ТЗ v2.0, раздел 6):
// сценарии = опубликованные версии сценариев, запуск = POST /simulation-runs,
// цепочка = каскад событий последнего завершённого запуска сценария (/cascade-trace).

import { Fragment, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { newIdempotencyKey } from '../api/http';
import { useCascadeTrace, useControlSets, useCreateRun, useParameterSets, useRuns, useScenarios } from '../api/queries';
import { useLabels } from '../api/useLabels';
import type { RunCreate, RunRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { section } from '../navigation';
import { Kpi, NotInApi, SubNav } from '../components/blocks';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, DateTime, EmptyState, Notice, PageHeader, Spinner, StatusBadge, statusText } from '../components/ui';
import { useToast } from '../components/Toast';
import { normalizeCascade } from '../lib/result';
import { controlSetsFor, isLaunchableScenario, iterationLimit, iterationsError, parameterSetsFor, seedError } from '../lib/simulationLaunch';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

/** Подразделы «Моделирование атак» — из общей навигации (src/navigation.ts). */
export const SIM_NAV = section('simulation').items ?? [];

// Правила совместимости входов и ограничения seed/iterations — общие с Рабочей панелью
// (src/lib/simulationLaunch.ts, повторяют проверки backend create_run).

function Chain({ run }: { run: RunRead | undefined }) {
  const trace = useCascadeTrace(run?.id ?? '', !!run);
  const steps = useMemo(() => (trace.data ? normalizeCascade(trace.data) : []), [trace.data]);
  if (!run) return <EmptyState>{t('sim.spChainNoRuns')}</EmptyState>;
  if (trace.isLoading) return <Spinner />;
  if (trace.error || !steps.length) {
    return <EmptyState>{t('sim.spChainNoTrace', { id: run.id.slice(0, 8) })}</EmptyState>;
  }
  const shown = steps.slice(0, 12);
  const maxFailed = Math.max(...steps.map((s) => s.failed));
  return (
    <>
      <div className="chain" aria-label={t('sim.spChainAria')}>
        {shown.map((s, i) => (
          <Fragment key={s.step}>
            {i > 0 && <Icon name="arrowRight" className="chain__arrow" />}
            <div className="chain__step">
              <span className={`chain__dot ${s.failed > 0 && s.failed === maxFailed ? 'chain__dot--hot' : ''}`}>{s.step}</span>
              <span>{t('sim.chStep', { l: s.step })}</span>
              <span className="muted small">{t('sim.spStepStats', { events: s.events, failed: s.failed })}</span>
            </div>
          </Fragment>
        ))}
      </div>
      <p className="small muted">
        {t('sim.spRun')} <Link to={`/console/simulation/runs/${run.id}`}>{run.id.slice(0, 8)}</Link> · <DateTime value={run.finished_at ?? run.updated_at} />
        {steps.length > shown.length && t('sim.spShownFirst', { shown: shown.length, total: steps.length })}. {t('sim.spChainNote')}
      </p>
    </>
  );
}

export function SimulationPage() {
  const [params, setParams] = useSearchParams();
  const scenarios = useScenarios();
  const paramSets = useParameterSets();
  const controls = useControlSets();
  const runs = useRuns();
  const labels = useLabels();
  const create = useCreateRun();
  const { can } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const idem = useRef(newIdempotencyKey());

  const published = (scenarios.data?.items ?? []).filter((s) => isLaunchableScenario(s));
  const scenarioId = params.get('scenario') ?? published[0]?.version_id ?? '';
  const scenario = published.find((s) => s.version_id === scenarioId);
  const psOptions = parameterSetsFor(scenario, paramSets.data?.items ?? []);
  const csOptions = controlSetsFor(scenario, controls.data?.items ?? []);

  const [psId, setPsId] = useState('');
  const [csId, setCsId] = useState('');
  const [seed, setSeed] = useState('9090');
  const [iter, setIter] = useState('');
  const [errors, setErrors] = useState<Record<string, string>>({});
  const ps = psOptions.find((p) => p.id === psId) ?? psOptions[0];

  const runItems = runs.data?.items ?? [];
  const lastCompleted = runItems
    .filter((r) => r.status === 'completed' && r.scenario_version_id === scenarioId)
    .sort((a, b) => (b.finished_at ?? b.updated_at).localeCompare(a.finished_at ?? a.updated_at))[0];
  const recent = [...runItems].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 5);

  const selectScenario = (id: string) => {
    const next = new URLSearchParams(params);
    next.set('scenario', id);
    setParams(next, { replace: true });
    setPsId('');
    setCsId('');
  };

  const launch = async () => {
    const e: Record<string, string> = {};
    const seedN = Number(seed.trim());
    if (!scenario) e.scenario = t('sim.spErrScenario');
    if (!ps) e.ps = t('sim.spErrPs');
    const se = seedError(seed);
    if (se) e.seed = se;
    const ie = iterationsError(iter, ps);
    if (ie) e.iter = ie;
    setErrors(e);
    if (Object.keys(e).length || !scenario || !ps) return;
    const body: RunCreate = { scenario_version_id: scenario.version_id, parameter_set_version_id: ps.id, master_seed: seedN, include_trace: true };
    if (csId) body.control_set_id = csId;
    if (iter.trim() !== '' && ps.mode === 'monte_carlo') body.iterations = Number(iter.trim());
    const accepted = await create.mutateAsync({ body, idempotencyKey: idem.current }).catch(() => null);
    if (accepted) {
      idem.current = newIdempotencyKey();
      toast(t('sim.spQueued', { status: accepted.status }));
      navigate(`/console/simulation/runs/${accepted.run_id}`);
    }
  };

  const runCols: Column<RunRead>[] = [
    { key: 'd', header: t('sim.spDateTime'), render: (r) => <DateTime value={r.created_at} /> },
    { key: 's', header: t('sim.gScenario'), render: (r) => labels.scenario(r.scenario_version_id) },
    { key: 't', header: t('sim.rnType'), render: (r) => (r.control_set_id ? <span className="tag tag--treated">{t('sim.rnWithControls')}</span> : <span className="tag">{t('sim.rnNoControls')}</span>) },
    { key: 'st', header: t('sim.gStatus'), render: (r) => <StatusBadge status={r.status} /> },
    { key: 'p', header: t('sim.rnProgress'), align: 'right', render: (r) => `${r.progress_percent} %` },
    { key: 'o', header: '', render: (r) => <Link to={`/console/simulation/runs/${r.id}`} className="icon-btn" aria-label={t('sim.spOpenRun', { id: r.id.slice(0, 8) })}><Icon name="chevronRight" /></Link> },
  ];

  const loadErr = scenarios.error || paramSets.error || controls.error;

  return (
    <>
      <PageHeader title={t('sim.spTitle')} subtitle={t('sim.spSubtitle')} />
      <SubNav items={SIM_NAV} label={t('shell.subnavSim')} />

      <div className="kpis">
        <Kpi icon="target" label={t('sim.spReady')} value={scenarios.data ? published.length : undefined} loading={scenarios.isLoading} to="/console/simulation/scenarios" />
        <Kpi icon="play" label={t('sim.spLaunched')} tone="steel" value={runs.data?.total} loading={runs.isLoading} to="/console/simulation/runs" />
        <Kpi icon="chart" label={t('sim.spAvgResult')} unavailable={t('sim.spAvgResultNA')} />
      </div>

      {loadErr && <ErrorPanel error={loadErr} />}

      <div className="grid-main">
        <Card title={t('sim.spScenarios')} actions={<Link to="/console/simulation/scenarios" className="btn btn--sm btn--ghost">{t('sim.spAllScenarios')}</Link>}>
          {scenarios.isLoading ? (
            <Spinner />
          ) : published.length ? (
            <div className="scenario-grid">
              {published.slice(0, 6).map((s) => (
                <button key={s.version_id} type="button" className="scenario-card" aria-pressed={s.version_id === scenarioId} onClick={() => selectScenario(s.version_id)}>
                  <Icon name="target" size={28} className="scenario-card__icon" />
                  <span>
                    <span className="scenario-card__title">{localizeData(s.name)}</span>
                    <br />
                    <span className="scenario-card__text">v{s.version_no} · {labels.model(s.model_id)}{s.description ? ` · ${localizeData(s.description)}` : ''}</span>
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <EmptyState>{t('sim.spNoScenarios')}</EmptyState>
          )}
          <p className="small muted">{t('sim.spScenarioTypeNote')}</p>
        </Card>

        <Card title={t('sim.ctParamsTitle')}>
          <div>
            <div className="param-row">
              <Icon name="shieldCheck" />
              <span>{t('sim.spSafeMode')}</span>
              <span className="toggle"><span className="toggle__track" aria-hidden="true" /> <span className="small">{t('sim.spAlwaysOn')}</span></span>
            </div>
            <p className="small muted">{t('sim.spSafeNote')}</p>
            <div className="param-row">
              <Icon name="layers" />
              <label htmlFor="sim-ps">{t('sim.rdParamSet')}</label>
              <select id="sim-ps" value={ps?.id ?? ''} onChange={(e) => setPsId(e.target.value)}>
                {!psOptions.length && <option value="">{t('sim.spNonePublished')}</option>}
                {psOptions.map((p) => <option key={p.id} value={p.id}>{localizeData(p.name)} · v{p.version_no} · {statusText(p.mode)}</option>)}
              </select>
            </div>
            {errors.ps && <div className="field__error">{errors.ps}</div>}
            <div className="param-row">
              <Icon name="shield" />
              <label htmlFor="sim-cs">{t('sim.spControls')}</label>
              <select id="sim-cs" value={csId} onChange={(e) => setCsId(e.target.value)}>
                <option value="">{t('sim.spNoControlsOpt')}</option>
                {csOptions.map((c) => <option key={c.id} value={c.id}>{t('sim.spWithControlsOpt', { name: localizeData(c.name), version: c.version_no })}</option>)}
              </select>
            </div>
            <div className="param-row">
              <Icon name="cpu" />
              <label htmlFor="sim-seed">{t('sim.rdSeed')}</label>
              <input id="sim-seed" inputMode="numeric" value={seed} onChange={(e) => setSeed(e.target.value)} aria-invalid={!!errors.seed} />
            </div>
            {errors.seed && <div className="field__error">{errors.seed}</div>}
            <div className="param-row">
              <Icon name="history" />
              <label htmlFor="sim-iter">{t('sim.spRepeatsLabel', { limit: iterationLimit(ps) ?? '—' })}</label>
              <input id="sim-iter" inputMode="numeric" value={iter} placeholder={ps?.monte_carlo_iterations ? t('sim.spPlaceholderSet', { n: ps.monte_carlo_iterations }) : t('sim.spDefault')} onChange={(e) => setIter(e.target.value)} aria-invalid={!!errors.iter} />
            </div>
            {errors.iter && <div className="field__error">{errors.iter}</div>}
          </div>
          <NotInApi title={t('sim.spNotInApiTitle')} needs={[t('sim.spNeedScope'), t('sim.spNeedDuration'), t('sim.spNeedAssets'), t('sim.spNeedConfirm')]} />
          {errors.scenario && <Notice tone="error">{errors.scenario}</Notice>}
          <ErrorPanel error={create.error} compact />
          {can('POST /api/v1/simulation-runs') ? (
            <button type="button" className="btn btn--primary btn--block" disabled={create.isPending || !scenario} onClick={launch}>
              {create.isPending ? <Spinner inline label={t('sim.spLaunching')} /> : <><Icon name="play" /> {t('sim.spLaunch')}</>}
            </button>
          ) : (
            <Notice tone="warn">{t('sim.spNoPermission')}</Notice>
          )}
        </Card>
      </div>

      <Card title={t('sim.spChain')}>
        <Chain run={lastCompleted} />
      </Card>

      <Card title={t('sim.ovRecentRuns')} actions={<Link to="/console/simulation/runs" className="btn btn--sm btn--ghost">{t('sim.ovAllRuns')}</Link>}>
        <DataTable columns={runCols} rows={runs.data ? recent : undefined} rowKey={(r) => r.id} loading={runs.isLoading} error={runs.error} onRetry={() => runs.refetch()} empty={t('sim.spNoRuns')} onRowClick={(r) => navigate(`/console/simulation/runs/${r.id}`)} />
        <p className="small muted">{t('sim.spRunsNote')}</p>
      </Card>
    </>
  );
}
