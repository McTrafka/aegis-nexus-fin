import { useState, type ReactNode } from 'react';
import { FinancialPanel } from './FinancialPanel';
import type { SimulationFinancial } from '../lib/finance';
import type { CascadeStep, ComponentState, NormalizedResult, ServiceImpact } from '../lib/result';
import { flatten } from '../lib/csv';
import { formatDataLoss, formatDuration, formatMinutes, formatNumber, formatPercent, formatRecovery, shortId } from '../lib/format';
import { AvailabilityChart, CascadeChart, ContributionChart, DistributionChart } from './Charts';
import { DataTable, type Column } from './DataTable';
import { Card, Checksum, KeyValue, Notice, Stat, StatusBadge, statusText } from './ui';
import { serviceLabel } from '../lib/names';
import { translateAssumption } from '../lib/assumptions';
import { deterministicNote, deterministicTitle, isDeterministic, isMonteCarlo, monteCarloShape } from '../lib/executionSemantics';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

const compCols = (): Column<ComponentState>[] => [
  { key: 'name', header: t('sim.rvColComponent'), render: (c) => <>{c.name} {c.id !== c.name && <span className="muted mono small" title={c.id}>{shortId(c.id)}</span>}</> },
  { key: 'state', header: t('sim.rvColState'), render: (c) => <StatusBadge status={c.state} /> },
  { key: 'pf', header: t('sim.rvColPfail'), align: 'right', render: (c) => formatPercent(c.failureProbability, 2, true) },
  { key: 'contrib', header: t('sim.rvColContribution'), align: 'right', render: (c) => formatNumber(c.contribution, 3) },
  { key: 'down', header: t('sim.rvColDowntime'), align: 'right', render: (c) => formatDuration(c.downtime) },
];

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Название сервиса: из каталога модели, иначе из результата; UUID остаётся только в подсказке. */
export function serviceDisplayName(s: Pick<ServiceImpact, 'id' | 'name'>, names?: ReadonlyMap<string, string>): string {
  const known = names?.get(s.id);
  if (known) return localizeData(known);
  return s.name && s.name !== s.id && !UUID_RE.test(s.name) ? localizeData(s.name) : t('sim.rvService');
}

const svcCols = (names?: ReadonlyMap<string, string>): Column<ServiceImpact>[] => [
  { key: 'name', header: t('sim.rvService'), render: (s) => <span title={s.id}>{serviceDisplayName(s, names)}</span> },
  { key: 'avail', header: t('sim.rvColAvail'), align: 'right', render: (s) => formatPercent(s.availability, 3, true) },
  { key: 'impact', header: t('sim.rvColImpact'), align: 'right', render: (s) => formatNumber(s.impact) },
  { key: 'rto', header: t('sim.rvColRto'), align: 'right', render: (s) => formatMinutes(s.rto) },
  { key: 'rpo', header: t('sim.rvColRpo'), align: 'right', render: (s) => formatMinutes(s.rpo) },
  { key: 'rec', header: t('sim.rvColRecovery'), align: 'right', render: (s) => formatRecovery(s.recoveryMinutes, s.hadImpact) },
  { key: 'loss', header: t('sim.rvColDataLoss'), align: 'right', render: (s) => formatDataLoss(s.dataLossMinutes) },
  { key: 'first', header: t('sim.rvColFirst'), align: 'right', render: (s) => (s.firstImpactStep === null ? '—' : formatNumber(s.firstImpactStep, 0)) },
];

export function ResultView({
  result,
  isTreated,
  cascade,
  exportSlot,
  serviceNames,
  financial,
  showFinancial = false,
}: {
  result: NormalizedResult;
  isTreated: boolean;
  /** Каскад из /cascade-trace; если не передан — из самого результата. */
  cascade?: CascadeStep[] | null;
  exportSlot?: ReactNode;
  /** Названия бизнес-сервисов модели (id → name); без них UUID заменяется общей подписью. */
  serviceNames?: ReadonlyMap<string, string>;
  /** Блок `financial` документа результата (FIN-1.0); null — результат рассчитан до финансового модуля. */
  financial?: SimulationFinancial | null;
  /** Показывать вкладки «Результат» | «Финансы» (страница запуска). */
  showFinancial?: boolean;
}) {
  const [tab, setTab] = useState<'result' | 'finance'>('result');
  const r = result;
  const steps = cascade && cascade.length ? cascade : r.cascade;
  const deterministic = isDeterministic(r);
  const isMc = !deterministic && (isMonteCarlo(r) || r.distribution.length > 0);
  const shape = isMc ? monteCarloShape(r, (v) => formatNumber(v), (v) => formatPercent(v, 1, true)) : [];
  const ci = r.confidenceInterval;

  return (
    <>
      <div className="result-head">
        <div className="result-head__marks">
          {r.synthetic !== false && <span className="tag tag--synthetic">{t('sim.rvSynthetic')}</span>}
          {r.publicationStatus && <StatusBadge status={r.publicationStatus} />}
          {isTreated ? <span className="tag tag--treated">{t('sim.rvTreated')}</span> : <span className="tag">{t('sim.rvBaseline')}</span>}
        </div>
        <div className="result-head__actions">{exportSlot}</div>
      </div>

      {showFinancial && (
        <div className="tabs" role="tablist" aria-label={t('fin.tabsAria')}>
          <button type="button" role="tab" id="result-tab-result" aria-controls="result-panel-result" aria-selected={tab === 'result'} className={`tab ${tab === 'result' ? 'tab--active' : ''}`} onClick={() => setTab('result')}>{t('fin.tabResult')}</button>
          <button type="button" role="tab" id="result-tab-finance" aria-controls="result-panel-finance" aria-selected={tab === 'finance'} className={`tab ${tab === 'finance' ? 'tab--active' : ''}`} onClick={() => setTab('finance')}>{t('fin.tabFinance')}</button>
        </div>
      )}

      {showFinancial && tab === 'finance' ? (
        <div role="tabpanel" id="result-panel-finance" aria-labelledby="result-tab-finance"><FinancialPanel financial={financial} serviceNames={serviceNames} /></div>
      ) : (
      <div {...(showFinancial ? { role: 'tabpanel', id: 'result-panel-result', 'aria-labelledby': 'result-tab-result' } : {})}>
      {deterministic && (
        <div data-testid="deterministic-semantics"><Notice tone="info"><strong>{deterministicTitle()}.</strong> {deterministicNote()}</Notice></div>
      )}

      <div className="stats-grid">
        <Stat label={t('sim.rvImpactScore')} value={formatNumber(r.impactScore)} tone="accent" hint={r.mean !== null && r.impactScore !== r.mean ? t('sim.rvMean', { v: formatNumber(r.mean) }) : undefined} />
        {shape.filter((row) => row.key !== 'zero_impact').map((row) => (
          <Stat key={row.key} label={row.key} value={row.text} hint={row.hasData ? undefined : row.hint} tone={row.hasData ? undefined : 'warn'} />
        ))}
        {isMc && <Stat label="p50" value={formatNumber(r.quantiles?.p50)} />}
        {isMc && <Stat label="p90" value={formatNumber(r.quantiles?.p90)} tone="warn" />}
        {isMc && <Stat label="p95" value={formatNumber(r.quantiles?.p95)} tone="error" />}
        {isMc && (
          <Stat
            label={t('sim.rvCi') + (ci?.level ? ` ${formatPercent(ci.level, 0, true)}` : '')}
            value={ci ? `${formatNumber(ci.lower)} – ${formatNumber(ci.upper)}` : '—'}
          />
        )}
        {shape.filter((row) => row.key === 'zero_impact').map((row) => (
          <Stat key={row.key} label={row.label} value={row.text} hint={row.hint} tone={row.hasData ? undefined : 'warn'} />
        ))}
        <Stat label={t('sim.rvColRto')} value={formatDuration(r.rto, r.timeUnit)} />
        <Stat label={t('sim.rvColRpo')} value={formatDuration(r.rpo, r.timeUnit)} />
        <Stat label={t('sim.rvCascadeEvents')} value={formatNumber(r.traceEventCount, 0)} />
      </div>

      {r.warnings.length > 0 && (
        <Notice tone="warn">
          <strong>{t('sim.rvWarnings', { n: r.warnings.length })}</strong>
          <ul>{r.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        </Notice>
      )}

      <div className="grid-2">
        <Card title={t('sim.rvDistTitle')}>
          <DistributionChart bins={r.distribution} quantiles={r.quantiles} />
        </Card>
        <Card title={t('sim.chContribLabel')}>
          <ContributionChart components={r.components} />
        </Card>
        <Card title={t('sim.chAvailLabel')}>
          <AvailabilityChart services={r.services.map((x) => ({ ...x, name: serviceLabel(x, serviceNames) }))} />
        </Card>
        <Card title={t('sim.chCascadeLabel')}>
          <CascadeChart steps={steps} />
        </Card>
      </div>

      <Card title={t('sim.rvServicesImpact')}>
        <DataTable columns={svcCols(serviceNames)} rows={r.services} rowKey={(s) => s.id} empty={t('sim.rvNoServices')} />
      </Card>
      <Card title={t('sim.rvComponentsState')}>
        <DataTable columns={compCols()} rows={r.components} rowKey={(c) => c.id} empty={t('sim.rvNoComponents')} />
      </Card>

      <div className="grid-2">
        <Card title={t('sim.rvAssumptions')}>
          {r.assumptions.length ? <ul className="plain-list">{r.assumptions.map((a, i) => {
            const tr = translateAssumption(a);
            return tr.known
              ? <li key={i} title={tr.original}>{tr.text}</li>
              : <li key={i}>{tr.text} <span className="muted small">{t('sim.rvOriginalText')}</span></li>;
          })}</ul> : <span className="muted">{t('sim.rvNotProvided')}</span>}
        </Card>
        <Card title={t('sim.rvProvenance')}>
          <KeyValue
            items={[
              [t('sim.rvChecksum'), <Checksum value={r.checksum} />],
              [t('sim.rvSeed'), <span className="mono">{r.seed ?? '—'}</span>],
              [t('sim.rvIterations'), formatNumber(r.iterations, 0)],
              ...flatten(r.provenance ?? {})
                .filter(([k]) => !['master_seed', 'seed', 'iterations', 'checksum'].includes(k))
                .slice(0, 40)
                .map(([k, v]) => [<code key={k}>{k}</code>, <span className="mono break" title={typeof v === 'string' && statusText(v) !== v ? v : undefined}>{v === null || v === undefined ? '—' : statusText(String(v))}</span>] as [ReactNode, ReactNode]),
            ]}
          />
        </Card>
      </div>
      </div>
      )}
    </>
  );
}
