// Рабочая панель: список рисков для работы (/workspace/risks).
//
// Источник — только GET /api/v1/risks (limit ≤ 200 по контракту). Сортировка, фильтры и признак
// «требует внимания» — src/lib/riskCard.ts. Просрочка мер по одному RiskRead не определяется,
// поэтому в списке не показывается (она видна в карточке риска по GET /risks/{id}/actions).
// Страница только читает данные: никаких POST/PATCH/PUT/DELETE.

import { Link, useSearchParams } from 'react-router';
import { useRisks } from '../api/queries';
import type { RiskRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { rolesAllowed } from '../auth/rbac';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, EmptyState, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { labelCap, RISK_CATEGORY_LABEL, RISK_STATUS_LABEL, roleLabel } from '../lib/labels';
import {
  attentionText,
  bandText,
  coverageNote,
  currentBand,
  filterRisks,
  parseView,
  RISK_VIEWS,
  scoreText,
  sortRisks,
  viewCounts,
  type RiskView,
} from '../lib/riskCard';
import { formatKztCompact } from '../lib/finance';
import { consoleAvailable } from '../navigation';
import { ROUTES, workspaceUrl } from '../routes';
import { lazyRecord, t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

const ToConsole = () => <span className="to-console">{t('sim.ovToConsole')}</span>;

const EMPTY_VIEW: Record<RiskView, string> = lazyRecord<RiskView>({
  active: () => t('infra.rlEmptyActive'),
  attention: () => t('infra.rlEmptyAttention'),
  settled: () => t('infra.rlEmptySettled'),
  all: () => t('infra.rlEmptyAll'),
});

function Score({ value, band, title }: { value: number | null; band: string | null; title: string }) {
  return (
    <span className="risk-row__score" title={band ? `${title}: ${band}` : title}>
      <span className="risk-row__score-label">{title}</span>
      {value === null ? (
        <span className="muted">{t('infra.rlNoScore')}</span>
      ) : (
        <>
          <strong>{scoreText(value)}</strong> <StatusBadge status={band} label={bandText(band)} />
        </>
      )}
    </span>
  );
}

function RiskRow({ r }: { r: RiskRead }) {
  const attention = attentionText(r);
  const band = currentBand(r);
  return (
    <li>
      <Link className={`risk-row ${attention ? 'risk-row--attention' : ''}`} to={workspaceUrl.risk(r.id)} data-testid="risk-row">
        <span className="risk-row__main">
          <span className="risk-row__title">
            <span className="mono risk-row__code">{r.code}</span> {localizeData(r.title)}
          </span>
          <span className="risk-row__meta">
            <span title={r.category}>{labelCap(RISK_CATEGORY_LABEL, r.category)}</span>
            {' · '}
            <span title={r.status}>{labelCap(RISK_STATUS_LABEL, r.status)}</span>
            {' · '}
            <span>{t('infra.rlOpenActions', { n: r.open_action_count })}</span>
            {' · '}
            <span data-testid="risk-row-ale">{t('fin.aleShort', { v: formatKztCompact(r.financial?.ale_kzt) })}</span>
          </span>
          {attention && (
            <span className="risk-row__attention" data-testid="risk-attention">
              <Icon name="alert" size={14} /> {t('infra.rlNeedsAttention', { text: attention })}
            </span>
          )}
        </span>
        <span className="risk-row__scores" title={t('infra.rlCurrentLevel', { v: band ? bandText(band) : t('infra.rlNoScore') })}>
          <Score value={r.latest_inherent_score} band={r.latest_inherent_band} title={t('infra.rpBefore')} />
          <Score value={r.latest_residual_score} band={r.latest_residual_band} title={t('infra.rpAfter')} />
        </span>
        <Icon name="chevronRight" />
      </Link>
    </li>
  );
}

export function WorkspaceRisksPage() {
  const { can } = useAuth();
  if (!can('GET /api/v1/risks')) {
    const roles = rolesAllowed('GET /api/v1/risks').map(roleLabel).join(', ');
    return (
      <>
        <PageHeader title={t('infra.rlTitle')} />
        <Card>
          <Notice tone="warn">{t('infra.rlNoRight', { roles: roles || '—' })}</Notice>
          <Link to={ROUTES.workspace} className="btn">{t('infra.rlBackOverview')}</Link>
        </Card>
      </>
    );
  }
  return <RisksList />;
}

function RisksList() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const view = parseView(params.get('view'));
  const risks = useRisks(true);
  const items = risks.data?.items ?? [];
  const counts = viewCounts(items);
  const shown = sortRisks(filterRisks(items, view));
  const note = risks.data ? coverageNote(items.length, risks.data.total) : null;
  const toConsole = consoleAvailable(can);

  const setView = (v: RiskView) => {
    const next = new URLSearchParams(params);
    if (v === 'active') next.delete('view');
    else next.set('view', v);
    setParams(next, { replace: true });
  };

  let body;
  if (risks.isLoading) body = <Spinner label={t('infra.rlLoading')} />;
  else if (risks.error && !risks.data) body = <ErrorPanel error={risks.error} onRetry={() => risks.refetch()} />;
  else if (!items.length) {
    body = (
      <EmptyState>
        {t('infra.rlEmptyAll')}
        {toConsole && (
          <>
            {' '}
            {t('infra.rlRegisterPre')} <Link to={ROUTES.risks}>{t('infra.rlRegisterLink')} <ToConsole /></Link>{t('infra.rlRegisterPost')}
          </>
        )}
      </EmptyState>
    );
  } else {
    body = (
      <>
        {risks.error && <ErrorPanel error={risks.error} compact onRetry={() => risks.refetch()} />}
        {note && (
          <p className="small muted" data-testid="risks-coverage">
            {note}
          </p>
        )}
        {shown.length ? (
          <ul className="risk-list" aria-label={t('infra.rlTitle')}>
            {shown.map((r) => (
              <RiskRow key={r.id} r={r} />
            ))}
          </ul>
        ) : (
          <EmptyState>{EMPTY_VIEW[view]}</EmptyState>
        )}
      </>
    );
  }

  return (
    <>
      <PageHeader title={t('infra.rlTitle')} subtitle={t('infra.rlSubtitle')} />
      <Card>
        <div className="seg" role="group" aria-label={t('infra.rlViewsAria')}>
          {RISK_VIEWS.map((v) => (
            <button
              key={v.id}
              type="button"
              className={`seg__btn ${view === v.id ? 'seg__btn--active' : ''}`}
              aria-pressed={view === v.id}
              onClick={() => setView(v.id)}
            >
              {v.label}
              {risks.data && <span className="seg__count">{counts[v.id]}</span>}
            </button>
          ))}
        </div>
        <p className="small muted">{t('infra.rlOrderNote')}</p>
        {body}
      </Card>
    </>
  );
}
