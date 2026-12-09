// Рабочая панель: финансовые параметры бизнес-сервисов модели, только чтение (FIN-1.0).
// Правка — в технической консоли; ссылка показывается только роли с правом изменения модели.

import { Link } from 'react-router';
import { isApiError } from '../api/problem';
import { useServiceFinancials } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';
import { formatKzt } from '../lib/finance';
import { consoleUrl } from '../routes';
import { ErrorPanel } from './ErrorPanel';
import { Card, EmptyState, Spinner } from './ui';

const amount = (v: string | null | undefined) => (v == null || v === '' ? t('fin.notSet') : formatKzt(v));

export function WorkspaceServiceFinancials({ modelId }: { modelId: string }) {
  const { can } = useAuth();
  const allowed = can('GET /api/v1/models/{model_id}/business-services/financials');
  const q = useServiceFinancials(modelId, allowed);
  const rows = q.data?.items ?? [];
  const forbidden = isApiError(q.error) && q.error.status === 403;
  const canEdit = can('PUT /api/v1/models/{model_id}/business-services/{service_id}/financials');
  if (!allowed) return null;
  return (
    <Card
      title={t('fin.svcTitle')}
      actions={canEdit ? <Link to={consoleUrl.model(modelId)} className="btn btn--sm btn--ghost" data-testid="ws-svc-fin-edit">{t('fin.wsSvcEdit')}</Link> : undefined}
    >
      <p className="small muted">{t('fin.wsSvcReadonly')}</p>
      {forbidden ? (
        <EmptyState>{t('fin.wsSvcNoAccess')}</EmptyState>
      ) : q.error ? (
        <ErrorPanel error={q.error} onRetry={() => q.refetch()} compact />
      ) : q.isLoading ? (
        <Spinner />
      ) : !rows.length ? (
        <EmptyState>{t('fin.wsSvcNoRows')}</EmptyState>
      ) : (
        <div className="table-wrap">
          <table className="table table--compact" data-testid="ws-svc-fin-table">
            <caption className="sr-only">{t('fin.svcTitle')}</caption>
            <thead>
              <tr>
                <th scope="col">{t('fin.colService')}</th>
                <th scope="col" className="ta-right">{t('fin.paramRevenuePerHour')}</th>
                <th scope="col" className="ta-right">{t('fin.paramIncidentFixed')}</th>
                <th scope="col" className="ta-right">{t('fin.paramRtoPenalty')}</th>
                <th scope="col" title={t('fin.synthetic')} aria-label={t('fin.synthetic')}>{t('fin.syntheticShort')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.service_id}>
                  <th scope="row">{localizeData(r.name)}</th>
                  <td className="ta-right">{amount(r.revenue_loss_per_hour_kzt)}</td>
                  <td className="ta-right">{amount(r.incident_fixed_cost_kzt)}</td>
                  <td className="ta-right">{amount(r.rto_breach_penalty_kzt)}</td>
                  <td>{r.is_synthetic ? '✓' : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
