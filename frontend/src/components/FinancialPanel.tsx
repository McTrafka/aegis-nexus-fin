// Вкладка «Финансы» результата запуска (FIN-1.0, контракт 0.23.0): ущерб в ₸ по документу `financial`.
// Показывает только то, что вернул сервер; пометки приходят кодами и переводятся словарём интерфейса.

import { serviceLabel } from '../lib/names';
import { formatMinutes } from '../lib/format';
import {
  formatHours,
  formatKzt,
  formatKztCompact,
  formatShare,
  noteText,
  paramName,
  type FinancialServiceResult,
  type SimulationFinancial,
} from '../lib/finance';
import { t } from '../i18n/core';
import { DataTable, type Column } from './DataTable';
import { Card, Notice, Stat } from './ui';

const minutesOf = (v: string | null | undefined): number | null => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

function Flags({ s, mc }: { s: FinancialServiceResult; mc: boolean }) {
  const items: string[] = [];
  if (s.status === 'no_parameters') items.push(t('fin.flagNoParameters'));
  const missing = s.missing_parameters ?? [];
  if (s.status === 'calculated' && missing.length) items.push(t('fin.flagMissing', { list: missing.map(paramName).join(', ') }));
  if (!mc && s.unrecovered_to_horizon) items.push(t('fin.flagUnrecovered'));
  if (mc && s.monte_carlo?.unrecovered_share && Number(s.monte_carlo.unrecovered_share) > 0) {
    items.push(t('fin.flagUnrecoveredShare', { share: formatShare(s.monte_carlo.unrecovered_share) }));
  }
  if (s.data_loss === 'not_calculated') items.push(t('fin.flagDataLoss'));
  return (
    <ul className="plain-list" data-testid="fin-flags">
      {items.map((x) => (
        <li key={x} className="small">{x}</li>
      ))}
    </ul>
  );
}

/** Составляющие в одной ячейке: подпись и сумма друг под другом; сумма не переносится внутри. */
function Stacked({ rows }: { rows: Array<[string, string]> }) {
  return (
    <dl className="stacked">
      {rows.map(([k, v]) => (
        <div key={k} className="stacked__row">
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

const columns = (names: ReadonlyMap<string, string> | undefined, mc: boolean): Column<FinancialServiceResult>[] => {
  const noParams = (s: FinancialServiceResult) => s.status === 'no_parameters';
  const money = (v: string | null | undefined, s: FinancialServiceResult) => (noParams(s) ? '—' : formatKzt(v, { kopecks: true }));
  const cols: Column<FinancialServiceResult>[] = [
    { key: 'service', header: t('fin.colService'), render: (s) => serviceLabel({ id: s.service_id }, names) },
  ];
  if (!mc) {
    cols.push(
      { key: 'down', header: t('fin.colDowntime'), align: 'right', render: (s) => (s.affected === false ? t('fin.notAffected') : s.downtime_minutes == null ? '—' : <>{formatMinutes(minutesOf(s.downtime_minutes))} <span className="muted small">({formatHours(s.downtime_hours)})</span></>) },
      {
        key: 'rto',
        header: t('fin.colRto'),
        align: 'right',
        render: (s) => (
          <>
            {s.rto_target_minutes == null ? '—' : formatMinutes(s.rto_target_minutes)}
            {s.rto_breached === true && <> <span className="badge badge--error">{t('fin.rtoBreached')}</span></>}
          </>
        ),
      },
      {
        key: 'parts',
        header: t('fin.colBreakdown'),
        render: (s) => (
          <Stacked
            rows={[
              [t('fin.colRevenue'), money(s.revenue_loss_kzt, s)],
              [t('fin.colPenalty'), money(s.rto_breach_penalty_kzt, s)],
              [t('fin.colFixed'), money(s.incident_fixed_cost_kzt, s)],
            ]}
          />
        ),
      },
    );
  } else {
    cols.push(
      { key: 'aff', header: t('fin.colAffectedShare'), align: 'right', render: (s) => formatShare(s.monte_carlo?.affected_share) },
      { key: 'rtob', header: t('fin.colRtoBreachShare'), align: 'right', render: (s) => formatShare(s.monte_carlo?.rto_breach_share) },
      {
        key: 'quantiles',
        header: t('fin.colQuantiles'),
        render: (s) => (
          <Stacked
            rows={[
              ['P50', money(s.monte_carlo?.p50_kzt, s)],
              ['P90', money(s.monte_carlo?.p90_kzt, s)],
              ['P95', money(s.monte_carlo?.p95_kzt, s)],
            ]}
          />
        ),
      },
    );
  }
  cols.push(
    { key: 'loss', header: mc ? t('fin.colMean') : t('fin.colLoss'), align: 'right', render: (s) => <strong>{money(s.loss_kzt, s)}</strong> },
    { key: 'flags', header: t('fin.colFlags'), className: 'col-notes', render: (s) => <Flags s={s} mc={mc} /> },
  );
  return cols;
};

export function FinancialPanel({
  financial,
  serviceNames,
}: {
  /** null/undefined: результат рассчитан до появления финансового модуля. */
  financial: SimulationFinancial | null | undefined;
  serviceNames?: ReadonlyMap<string, string>;
}) {
  if (!financial) {
    return (
      <div data-testid="fin-absent">
        <Notice tone="info">{t('fin.runNoFinancial')}</Notice>
      </div>
    );
  }
  const mc = financial.mode === 'monte_carlo';
  const total = financial.total;
  const notes = financial.notes ?? [];
  return (
    <div data-testid="fin-panel">
      <div className="result-head__marks">
        {financial.is_synthetic && <span className="tag tag--synthetic" data-testid="fin-synthetic">{t('fin.syntheticTag')}</span>}
        <span className="tag">{mc ? t('fin.modeMc') : t('fin.modeDet')}</span>
        <span className="tag mono">{financial.method_version}</span>
      </div>

      <div className="stats-grid">
        {mc ? (
          <>
            <Stat label={t('fin.totalMean')} value={formatKztCompact(total.mean_kzt)} hint={formatKzt(total.mean_kzt)} tone="accent" />
            <Stat label="P50" value={formatKztCompact(total.p50_kzt)} hint={formatKzt(total.p50_kzt)} />
            <Stat label="P90" value={formatKztCompact(total.p90_kzt)} hint={formatKzt(total.p90_kzt)} tone="warn" />
            <Stat label="P95" value={formatKztCompact(total.p95_kzt)} hint={formatKzt(total.p95_kzt)} tone="error" />
          </>
        ) : (
          <Stat label={t('fin.totalLoss')} value={formatKztCompact(total.loss_kzt)} hint={formatKzt(total.loss_kzt)} tone="accent" />
        )}
        <Stat label={t('fin.servicesCalculated')} value={total.services_calculated} />
        <Stat label={t('fin.servicesNoParams')} value={total.services_without_parameters} tone={total.services_without_parameters > 0 ? 'warn' : undefined} />
      </div>

      {!total.complete && <Notice tone="warn">{t('fin.incomplete')}</Notice>}

      <Card title={t('fin.servicesTitle')}>
        <DataTable tableClassName="table--compact" columns={columns(serviceNames, mc)} rows={financial.services} rowKey={(s) => s.service_id} empty={t('fin.noServices')} caption={t('fin.servicesTitle')} />
      </Card>

      {notes.length > 0 && (
        <Card title={t('fin.notesTitle')}>
          <ul className="plain-list" data-testid="fin-notes">
            {notes.map((n) => (
              <li key={n}>{noteText(n)}</li>
            ))}
          </ul>
        </Card>
      )}
      <p className="small muted">{t('fin.currencyNote')}</p>
    </div>
  );
}
