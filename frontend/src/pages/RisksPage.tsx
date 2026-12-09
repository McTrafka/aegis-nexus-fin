import { useState } from 'react';
import type { RiskRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { AssessmentForm } from '../components/AssessmentForm';
import { formatKztCompact, formatKzt } from '../lib/finance';
import { useRiskDashboard, useRisks } from '../api/queries';
import { section } from '../navigation';
import { Kpi } from '../components/blocks';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, Modal, PageHeader, StatusBadge } from '../components/ui';
import { MlSection } from './MlPage';
import { label, RISK_CATEGORY_LABEL } from '../lib/labels';
import { bandBreakdown } from '../lib/overview';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

export const columns = (onAssess?: (r: RiskRead) => void): Column<RiskRead>[] => [
  { key: 'code', header: t('infra.rgColCode'), render: (r) => <span className="mono nowrap" data-testid="risk-code">{r.code}</span> },
  // Категория — под названием, оценки «до / после мер» — в одной ячейке: таблица помещается в 1280 px без прокрутки.
  {
    key: 'title',
    header: t('infra.rgColRisk'),
    render: (r) => (
      <>
        {localizeData(r.title)}
        <div className="small muted" data-testid="risk-category">{t('infra.rgColCategory')}: {label(RISK_CATEGORY_LABEL, r.category)}</div>
      </>
    ),
  },
  {
    key: 'score',
    header: `${t('infra.rpBefore')} / ${t('infra.rpAfter')}`,
    render: (r) => (
      <dl className="stacked">
        <div className="stacked__row"><dt>{t('infra.rpBefore')}</dt><dd>{r.latest_inherent_score === null ? '—' : <><strong>{r.latest_inherent_score}</strong> <StatusBadge status={r.latest_inherent_band} /></>}</dd></div>
        <div className="stacked__row"><dt>{t('infra.rpAfter')}</dt><dd>{r.latest_residual_score === null ? '—' : <><strong>{r.latest_residual_score}</strong> <StatusBadge status={r.latest_residual_band} /></>}</dd></div>
      </dl>
    ),
  },
  {
    key: 'ale',
    header: t('fin.colAle'),
    align: 'right',
    render: (r) => (
      <span className="nowrap" data-testid="risk-ale-cell" title={r.financial?.ale_kzt ? t('fin.aleTitle', { v: formatKzt(r.financial.ale_kzt) }) : undefined}>
        {formatKztCompact(r.financial?.ale_kzt)}
      </span>
    ),
  },
  { key: 'status', header: t('infra.mpStatus'), render: (r) => <StatusBadge status={r.status} /> },
  { key: 'actions', header: t('infra.rgColActions'), render: (r) => `${r.open_action_count} / ${r.action_count}` },
  ...(onAssess
    ? [{ key: 'assess', header: '', className: 'cell-nowrap', render: (r: RiskRead) => <button type="button" className="btn btn--sm" onClick={() => onAssess(r)}>{t('fin.assessBtn')}</button> }]
    : []),
];

/** Подразделы «Риски и реагирование» — из общей навигации (src/navigation.ts). */
export const RISK_NAV = section('risks').items ?? [];

export function RisksPage() {
  const dashboard = useRiskDashboard();
  const risks = useRisks();
  const { can } = useAuth();
  const [assessing, setAssessing] = useState<RiskRead | null>(null);
  const canAssess = (r: RiskRead) => can('POST /api/v1/risks/{risk_id}/assessments') && !!r.id;
  const landscape = dashboard.data ? bandBreakdown(dashboard.data) : [];
  const critical = dashboard.data?.by_band.critical ?? 0;

  return (
    <>
      <PageHeader title={t('infra.rgTitle')} subtitle={t('infra.rgSubtitle')} />

      <div className="kpis">
        <Kpi icon="alert" label={t('infra.rgKpiCritical')} tone="coral" value={critical} loading={dashboard.isLoading} />
        <Kpi icon="shield" label={t('infra.rgKpiOpenActions')} value={dashboard.data?.open_actions} loading={dashboard.isLoading} />
        <Kpi icon="clock" label={t('infra.rgKpiOverdue')} tone="amber" value={dashboard.data?.overdue_actions} loading={dashboard.isLoading} />
        <Kpi icon="chart" label={t('infra.rgKpiTotal')} tone="steel" value={dashboard.data?.total} loading={dashboard.isLoading} />
      </div>

      {(dashboard.error || risks.error) && <ErrorPanel error={dashboard.error ?? risks.error} onRetry={() => { dashboard.refetch(); risks.refetch(); }} />}

      <Card title={t('infra.rgRegisterTitle')}>
        <DataTable
          tableClassName="table--compact"
          columns={columns(can('POST /api/v1/risks/{risk_id}/assessments') ? setAssessing : undefined)}
          rows={risks.data?.items}
          rowKey={(r) => r.id}
          loading={risks.isLoading}
          empty={t('infra.rgRegisterEmpty')}
        />
      </Card>

      <div className="grid-2">
        <Card title={t('infra.rgLandscapeTitle')}>
          <div className="kv kv--counts" data-testid="risk-landscape">
            {landscape.map((row) => (
              <div className="kv__row" key={row.band}>
                <span><StatusBadge status={row.band} label={row.label} /></span>
                <strong>{row.count}</strong>
              </div>
            ))}
          </div>
          <p className="small muted">{t('infra.rgLandscapeNote')}</p>
        </Card>
        <Card title={t('infra.rgRegisterState')}>
          <div className="kv kv--counts">
            {Object.entries(dashboard.data?.by_status ?? {}).map(([status, count]) => (
              <div className="kv__row" key={status}><span><StatusBadge status={status} /></span><strong>{count}</strong></div>
            ))}
          </div>
        </Card>
        {/* Блок «Моделирование информационных рисков» скрыт: в контракте 0.22.0 нет серверного расчёта «до/после»
            без сохранения и отдельного подтверждения применения (RSK 04). Вернуть, когда появятся. */}
        <Card title={t('infra.rgPlanTitle')}>
          <p>{t('infra.rgPlanText')}</p>
          <p className="muted">{t('infra.rgPlanCounts', { open: dashboard.data?.open_actions ?? '—', overdue: dashboard.data?.overdue_actions ?? '—' })}</p>
        </Card>
      </div>

      <Modal open={!!assessing && canAssess(assessing)} title={assessing ? t('fin.assessTitle', { code: assessing.code }) : ''} onClose={() => setAssessing(null)}>
        {assessing && <AssessmentForm key={assessing.id} riskId={assessing.id} onDone={() => setAssessing(null)} />}
      </Modal>

      <MlSection />
    </>
  );
}
