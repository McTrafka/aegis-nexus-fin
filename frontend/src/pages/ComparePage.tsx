import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useBusinessServices, useComparison, useComponents, useExportComparison, useRisks, useRun, useRunResult, useRuns } from '../api/queries';
import { useLabels } from '../api/useLabels';
import { useAuth } from '../auth/AuthProvider';
import { ReductionChart } from '../components/Charts';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { ComparisonEconomics } from '../components/ComparisonEconomics';
import { ServerExport } from '../components/ServerExport';
import { Card, Field, Notice, PageHeader, Spinner, Stat } from '../components/ui';
import { checkPairing, isDeterministicPair, itemDeltas, normalizeComparison, type Delta, type ItemDelta, type PairingCheck } from '../lib/compare';
import { flatten } from '../lib/csv';
import { formatNumber, formatPercent, shortId } from '../lib/format';
import { normalizeResult } from '../lib/result';
import { riskMatchesScenario, sortRisksByScenario } from '../lib/riskRunLink';
import { assetNameUnavailable, withComponentNames } from '../lib/runOutcome';
import { chartLabels, idHint, withServiceNames } from '../lib/names';
import { parseFrequencyInput, type ComparisonFinancial } from '../lib/finance';
import { localizeData } from '../i18n/demoData';
import { t } from '../i18n/core';

function tone(d: Delta) {
  if (d.absolute === null) return undefined;
  return d.absolute > 0 ? 'ok' : d.absolute < 0 ? 'error' : undefined;
}

/** Название с коротким id рядом; полный id — только в подсказке. */
function ItemName({ id, name }: { id: string; name: string }) {
  const hint = idHint(id, name);
  return <span title={id}>{name}{hint && <> <span className="muted mono small">{hint}</span></>}</span>;
}

const deltaCols = (digits = 3, pct = false): Column<ItemDelta>[] => [
  { key: 'name', header: t('sim.cpObject'), render: (x) => <ItemName id={x.id} name={x.name} /> },
  { key: 'b', header: t('sim.chNoControls'), align: 'right', render: (x) => (pct ? formatPercent(x.baseline, 3, true) : formatNumber(x.baseline, digits)) },
  { key: 't', header: t('sim.chWithControls'), align: 'right', render: (x) => (pct ? formatPercent(x.treated, 3, true) : formatNumber(x.treated, digits)) },
  {
    key: 'abs',
    header: pct ? t('sim.cpChangePp') : t('sim.cpAbsReduction'),
    align: 'right',
    render: (x) => {
      // Для доступности рост — улучшение: показываем treated − baseline
      const v = pct && x.absolute !== null ? -x.absolute * 100 : x.absolute;
      return <span className={v === null ? '' : v > 0 ? 'pos' : v < 0 ? 'neg' : ''}>{formatNumber(v, digits)}</span>;
    },
  },
  ...(pct ? [] : [{ key: 'rel', header: t('sim.cpRelReduction'), align: 'right' as const, render: (x: ItemDelta) => formatPercent(x.relativePct) }]),
];

const pairCols = (): Column<PairingCheck>[] => [
  { key: 'label', header: t('sim.cpParam'), render: (p) => p.label },
  { key: 'b', header: t('sim.chNoControls'), render: (p) => <span className="mono" title={p.baseline ?? ''}>{p.baseline && p.baseline.length > 20 ? shortId(p.baseline) : p.baseline ?? '—'}</span> },
  { key: 't', header: t('sim.chWithControls'), render: (p) => <span className="mono" title={p.treated ?? ''}>{p.treated && p.treated.length > 20 ? shortId(p.treated) : p.treated ?? '—'}</span> },
  { key: 'm', header: t('sim.cpMatch'), render: (p) => (p.match ? <span className="pos">✓ {t('sim.cpMatches')}</span> : <span className="neg">✕ {t('sim.cpDiffers')}</span>) },
];

export function ComparePage() {
  const [params, setParams] = useSearchParams();
  const baselineId = params.get('baseline') ?? '';
  const treatedId = params.get('treated') ?? '';
  const runs = useRuns();
  const labels = useLabels();
  const { can } = useAuth();

  const completed = (runs.data?.items ?? []).filter((r) => r.status === 'completed');
  const baselines = completed.filter((r) => !r.control_set_id);
  const treateds = completed.filter((r) => !!r.control_set_id);

  const bRun = useRun(baselineId);
  const tRun = useRun(treatedId);
  const bRes = useRunResult(baselineId || null);
  const tRes = useRunResult(treatedId || null);
  // Частота события для ALE/ROSI: по умолчанию 1 в год, из риска или вручную (взаимоисключающие)
  const [freqMode, setFreqMode] = useState<'default' | 'risk' | 'manual'>('default');
  const [riskId, setRiskId] = useState('');
  const [manualFreq, setManualFreq] = useState('');
  const [appliedFreq, setAppliedFreq] = useState(''); // применяется по blur / Enter — не на каждое нажатие
  const manual = parseFrequencyInput(manualFreq);
  const manualInvalid = freqMode === 'manual' && !manual.ok;
  const applyManual = () => setAppliedFreq(manual.ok && manual.value ? manual.value : '');
  const extra = freqMode === 'risk' && riskId ? { risk_id: riskId } : freqMode === 'manual' && appliedFreq ? { annual_frequency: appliedFreq } : {};
  const hasExtra = 'risk_id' in extra || 'annual_frequency' in extra;
  const canListRisks = can('GET /api/v1/risks');
  const risksQ = useRisks(canListRisks);
  // основное сравнение не зависит от выбора частоты; экономика мер — отдельный запрос с risk_id / annual_frequency
  const server = useComparison(baselineId, treatedId);
  const econ = useComparison(baselineId, treatedId, extra);
  const econFailed = hasExtra && !!econ.error;
  const econFinancial = econFailed ? undefined : ((econ.data ?? server.data) as { financial?: ComparisonFinancial | null } | undefined)?.financial;  // названия активов и бизнес-сервисов — из модели сравниваемых запусков (как на карточке запуска)
  const modelId = bRun.data?.model_id ?? tRun.data?.model_id ?? '';
  const comps = useComponents(modelId);
  const svcs = useBusinessServices(modelId);
  const exporter = useExportComparison({ baseline_run_id: baselineId, treated_run_id: treatedId, ...(econFailed ? {} : extra) });
  const scenarioIds = new Set([bRun.data?.scenario_version_id, tRun.data?.scenario_version_id].filter((x): x is string => !!x));
  const modelRisks = sortRisksByScenario((risksQ.data?.items ?? []).filter((x) => !!modelId && x.model_id === modelId), scenarioIds, runs.data?.items);
  const pickedRisk = modelRisks.find((x) => x.id === riskId);
  const otherScenario = freqMode === 'risk' && !!pickedRisk && !riskMatchesScenario(pickedRisk, scenarioIds, runs.data?.items);
  const detPair = isDeterministicPair(bRun.data, tRun.data);
  // выбранный риск относится к модели прежней пары запусков — при смене пары или модели сбрасываем
  useEffect(() => { setRiskId(''); }, [baselineId, treatedId, modelId]);

  const view = useMemo(() => {
    if (!bRun.data || !tRun.data) return null;
    const pair = checkPairing(bRun.data, tRun.data);
    const serviceNames = new Map((svcs.data?.items ?? []).map((x) => [x.id, x.name] as const));
    const named = (r: unknown) => withServiceNames(withComponentNames(normalizeResult(r), comps.data?.items), serviceNames);
    const b = bRes.data ? named(bRes.data) : null;
    const tr = tRes.data ? named(tRes.data) : null;
    const items = b && tr ? itemDeltas(b, tr) : null;
    const summary = server.data ? normalizeComparison(server.data, b, tr) : null;
    return { pair, items, summary };
  }, [bRun.data, tRun.data, bRes.data, tRes.data, server.data, comps.data, svcs.data]);

  const set = (key: 'baseline' | 'treated', v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(key, v);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const both = !!baselineId && !!treatedId;
  const loading = both && (bRun.isLoading || tRun.isLoading || server.isLoading);
  const impact = view?.summary?.impact;
  const serverScalars = server.data ? flatten(server.data).filter(([, v]) => v !== null && v !== undefined && typeof v !== 'object').slice(0, 40) : [];

  return (
    <>
      <PageHeader
        title={t('sim.cpTitle')}
        subtitle={t('sim.cpSubtitle')}
        actions={both && server.data && can('POST /api/v1/simulation-comparisons/export') && <ServerExport mutation={exporter} fileBase={`aegis-compare-${baselineId.slice(0, 8)}-${treatedId.slice(0, 8)}`} />}
      />

      <Card>
        {runs.error && <ErrorPanel error={runs.error} onRetry={() => runs.refetch()} />}
        <div className="form form--grid">
          <Field label={t('sim.cpBaselineRun')} htmlFor="baseline" hint={!runs.isLoading && !baselines.length ? t('sim.cpNoBaselines') : undefined}>
            <select id="baseline" value={baselineId} onChange={(e) => set('baseline', e.target.value)}>
              <option value="">{runs.isLoading ? t('sim.cpLoading') : t('sim.gChoose')}</option>
              {baselines.map((r) => <option key={r.id} value={r.id}>{labels.run(r)}</option>)}
            </select>
          </Field>
          <Field label={t('sim.cpTreatedRun')} htmlFor="treated" hint={!runs.isLoading && !treateds.length ? t('sim.cpNoTreateds') : undefined}>
            <select id="treated" value={treatedId} onChange={(e) => set('treated', e.target.value)}>
              <option value="">{runs.isLoading ? t('sim.cpLoading') : t('sim.gChoose')}</option>
              {treateds.map((r) => <option key={r.id} value={r.id}>{labels.run(r)}</option>)}
            </select>
          </Field>
        </div>
        <div className="form form--grid" data-testid="freq-controls">
          <Field label={t('fin.cmpFreqMode')} htmlFor="freq-mode" hint={t('fin.cmpFreqModeHint')}>
            <select id="freq-mode" value={freqMode} onChange={(e) => setFreqMode(e.target.value as typeof freqMode)}>
              <option value="default">{t('fin.cmpFreqDefault')}</option>
              {canListRisks && <option value="risk">{t('fin.cmpFreqFromRisk')}</option>}
              <option value="manual">{t('fin.cmpFreqManual')}</option>
            </select>
          </Field>
          {freqMode === 'risk' && (
            <Field label={t('fin.cmpRisk')} htmlFor="freq-risk" hint={!modelRisks.length && !risksQ.isLoading ? t('fin.cmpNoRisks') : undefined}>
              <select id="freq-risk" value={riskId} onChange={(e) => setRiskId(e.target.value)}>
                <option value="">{t('sim.gChoose')}</option>
                {modelRisks.map((x) => <option key={x.id} value={x.id}>{`${x.code} — ${localizeData(x.title)}`}</option>)}
              </select>
              {otherScenario && <p className="small muted" role="alert" data-testid="risk-other-scenario">{t('fin.cmpRiskOtherScenario')}</p>}
            </Field>
          )}
          {freqMode === 'manual' && (
            <Field label={t('fin.cmpFreqValue')} htmlFor="freq-manual" error={manualInvalid ? t('fin.errFrequency') : undefined}>
              <input id="freq-manual" inputMode="decimal" value={manualFreq} onChange={(e) => setManualFreq(e.target.value)} onBlur={applyManual} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); applyManual(); } }} aria-invalid={manualInvalid} />
            </Field>
          )}
        </div>
        {hasExtra && econ.error && (
          <div data-testid="freq-error"><ErrorPanel error={econ.error} compact onRetry={() => econ.refetch()} /></div>
        )}
      </Card>

      {!both && <Notice tone="info">{t('sim.cpPickTwo')}</Notice>}
      {loading && <Spinner label={t('sim.cpComparing')} />}
      {(bRun.error || tRun.error) && <ErrorPanel error={bRun.error ?? tRun.error} />}
      {server.error && <ErrorPanel error={server.error} onRetry={() => server.refetch()} />}

      {view && (
        <>
          {view.pair.issues.filter((i) => i.level === 'error').map((i, k) => <Notice key={`e${k}`} tone="error">{i.message}</Notice>)}
          {view.pair.issues.filter((i) => i.level === 'warning').map((i, k) => <Notice key={`w${k}`} tone="warn">{i.message}</Notice>)}
          {view.summary?.paired === false && view.pair.paired && <Notice tone="warn">{t('sim.cpServerNotPaired')}</Notice>}
          {view.pair.paired && view.summary?.paired !== false && <Notice tone="ok">{t('sim.cpPaired')}</Notice>}
          {view.summary?.warnings.map((w, k) => <Notice key={`sw${k}`} tone="warn">{w}</Notice>)}

          {impact && (
            <>
              <div className="stats-grid">
                <Stat label={t('sim.cpImpactBase')} value={formatNumber(impact.baseline)} />
                <Stat label={t('sim.cpImpactTreated')} value={formatNumber(impact.treated)} tone="accent" />
                <Stat label={t('sim.cpAbsolute')} value={formatNumber(impact.absolute)} tone={tone(impact)} />
                <Stat label={t('sim.cpRelative')} value={formatPercent(impact.relativePct)} tone={tone(impact)} />
                {view.items && <Stat label={t('sim.cpP95Reduction')} value={formatPercent(view.items.p95.relativePct)} hint={`${formatNumber(view.items.p95.baseline)} → ${formatNumber(view.items.p95.treated)}`} tone={tone(view.items.p95)} />}
              </div>
              {view.summary?.source === 'results' && (
                <p className="small muted">{t('sim.cpFromResults')}</p>
              )}
            </>
          )}

          {server.data && !econFailed && !econ.isLoading && <ComparisonEconomics financial={econFinancial} deterministicPair={detPair} />}

          {view.items && (
            <div className="grid-2">
              <Card title={t('sim.cpQuantiles')}>
                <ReductionChart
                  title={t('sim.cpQuantiles')}
                  items={[
                    { name: t('sim.cpImpactSeries'), baseline: impact?.baseline ?? null, treated: impact?.treated ?? null },
                    { name: 'p50', baseline: view.items.p50.baseline, treated: view.items.p50.treated },
                    { name: 'p90', baseline: view.items.p90.baseline, treated: view.items.p90.treated },
                    { name: 'p95', baseline: view.items.p95.baseline, treated: view.items.p95.treated },
                  ]}
                />
              </Card>
              <Card title={t('sim.cpContribTitle')}>
                <ReductionChart title={t('sim.cpContribShort')} items={chartLabels(view.items.components, assetNameUnavailable())} />
              </Card>
            </div>
          )}

          <Card title={t('sim.cpPairingTitle')}>
            <DataTable columns={pairCols()} rows={view.pair.pairing} rowKey={(p) => p.key} />
          </Card>
          {view.items && (
            <>
              <Card title={t('sim.cpByComponents')}>
                <DataTable columns={deltaCols()} rows={view.items.components} rowKey={(x) => x.id} empty={t('sim.rvNoComponents')} />
              </Card>
              <Card title={t('sim.cpByServices')}>
                <DataTable columns={deltaCols(2)} rows={view.items.services} rowKey={(x) => x.id} empty={t('sim.rvNoServices')} />
              </Card>
              <Card title={t('sim.cpByAvailability')}>
                <DataTable columns={deltaCols(3, true)} rows={view.items.serviceAvailability} rowKey={(x) => x.id} empty={t('sim.cpNoAvailability')} />
              </Card>
            </>
          )}
          {serverScalars.length > 0 && (
            <Card title={t('sim.cpTechValues')}>
              <details>
                <summary>{t('sim.cpShowResponse')}</summary>
                <dl className="kv">
                  {serverScalars.map(([k, v]) => (
                    <div className="kv__row" key={k}><dt><code>{k}</code></dt><dd className="mono break">{String(v)}</dd></div>
                  ))}
                </dl>
              </details>
            </Card>
          )}
          <p className="small muted">
            {t('sim.cpOpenRuns')} <Link to={`/console/simulation/runs/${baselineId}`}>{t('sim.cpRunNoControls')}</Link> · <Link to={`/console/simulation/runs/${treatedId}`}>{t('sim.cpRunWithControls')}</Link>
          </p>
        </>
      )}
    </>
  );
}
