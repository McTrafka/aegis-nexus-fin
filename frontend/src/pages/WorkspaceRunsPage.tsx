// Рабочая панель: история запусков моделирования (/workspace/simulations).
//
// Источники — только чтение: GET /simulation-runs (useRuns, как в консоли), названия сценариев и наборов мер
// из каталогов (если роли они доступны), связанные риски — один GET /risks (source_run_id). Ущерба в RunRead
// нет, поэтому он не показывается. Строка ведёт на страницу запуска /workspace/simulations/:id.

import { Link, useNavigate, useSearchParams } from 'react-router';
import { PAGE_MAX, useControlSets, useRisks, useRuns, useScenarios } from '../api/queries';
import type { RunRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { rolesAllowed } from '../auth/rbac';
import { DataTable, type Column } from '../components/DataTable';
import { Card, DateTime, Notice, PageHeader, Pager, StatusBadge } from '../components/ui';
import { localizeData } from '../i18n/demoData';
import { t } from '../i18n/core';
import { RUN_STATUS_LABEL, roleLabel } from '../lib/labels';
import { risksByRun, runControlsText, runModeText, sortRunsNewestFirst } from '../lib/runHistory';
import { ROUTES, workspaceUrl } from '../routes';

export function WorkspaceRunsPage() {
  const { can } = useAuth();
  if (!can('GET /api/v1/simulation-runs')) {
    const roles = rolesAllowed('GET /api/v1/simulation-runs').map(roleLabel).join(', ');
    return (
      <>
        <PageHeader title={t('sim.whTitle')} />
        <Card>
          <Notice tone="warn">{t('sim.whNoRight', { roles: roles || '—' })}</Notice>
          <Link to={ROUTES.workspace} className="btn">{t('sim.whBackOverview')}</Link>
        </Card>
      </>
    );
  }
  return <RunsHistory />;
}

function RunsHistory() {
  const { can } = useAuth();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const offset = Math.max(0, Number(params.get('offset')) || 0);
  const canRisks = can('GET /api/v1/risks');
  const canCreate = can('POST /api/v1/simulation-runs');
  const runs = useRuns(offset);
  const scenarios = useScenarios(can('GET /api/v1/scenarios'));
  const controlSets = useControlSets(can('GET /api/v1/control-sets'));
  const risks = useRisks(canRisks);

  const scenarioById = new Map((scenarios.data?.items ?? []).map((s) => [s.version_id, s] as const));
  const controlById = new Map((controlSets.data?.items ?? []).map((c) => [c.id, c] as const));
  const riskMap = risksByRun(risks.data?.items);
  const rows = runs.data ? sortRunsNewestFirst(runs.data.items) : undefined;

  const scenarioName = (id: string) => {
    const s = scenarioById.get(id);
    return s ? `${localizeData(s.name)} · v${s.version_no}` : t('sim.whScenarioFallback');
  };
  const controlName = (id: string | null) => {
    const c = id ? controlById.get(id) : undefined;
    return c ? `${localizeData(c.name)} · v${c.version_no}` : null;
  };

  const cols: Column<RunRead>[] = [
    { key: 'created', header: t('sim.whColDate'), className: 'cell-nowrap', render: (r) => <DateTime value={r.created_at} /> },
    { key: 'scenario', header: t('sim.whColScenario'), render: (r) => scenarioName(r.scenario_version_id) },
    { key: 'mode', header: t('sim.whColMode'), render: (r) => runModeText(r) },
    {
      key: 'controls',
      header: t('sim.whColControls'),
      render: (r) => <span className={r.control_set_id ? 'tag tag--treated' : 'tag'}>{runControlsText(r, controlName(r.control_set_id))}</span>,
    },
    { key: 'status', header: t('sim.whColStatus'), render: (r) => <StatusBadge status={r.status} label={RUN_STATUS_LABEL[r.status] ?? r.status} /> },
    {
      key: 'risks',
      header: t('sim.whColRisks'),
      render: (r) => {
        if (!canRisks) return <span className="muted">{t('sim.whRisksNoRight')}</span>;
        if (risks.isLoading) return <span className="muted">…</span>;
        const linked = riskMap.get(r.id);
        if (!linked?.length) return <span className="muted">{t('sim.whNoRisks')}</span>;
        return (
          <span className="mono">
            {linked.map((k, i) => (
              <span key={k.id}>
                {i > 0 && ', '}
                {can('GET /api/v1/risks/{risk_id}') ? <Link to={workspaceUrl.risk(k.id)} title={localizeData(k.title)}>{k.code}</Link> : k.code}
              </span>
            ))}
          </span>
        );
      },
    },
    { key: 'open', header: '', render: (r) => <Link to={workspaceUrl.run(r.id)} className="btn btn--sm btn--ghost">{t('sim.whOpen')}</Link> },
  ];

  return (
    <>
      <PageHeader
        title={t('sim.whTitle')}
        subtitle={t('sim.whSubtitle')}
        actions={canCreate ? <Link to={ROUTES.workspaceNewRun} className="btn btn--primary">{t('sim.whNew')}</Link> : undefined}
      />
      <Card>
        {runs.data && <p className="small muted">{t('sim.whTotal', { n: runs.data.total })}</p>}
        <DataTable
          caption={t('sim.whTitle')}
          columns={cols}
          rows={rows}
          rowKey={(r) => r.id}
          loading={runs.isFetching}
          error={runs.error && !runs.data ? runs.error : undefined}
          onRetry={() => runs.refetch()}
          empty={
            <>
              {t('sim.whEmpty')} {canCreate && <Link to={ROUTES.workspaceNewRun}>{t('sim.whRunFirst')}</Link>}
            </>
          }
          onRowClick={(r) => navigate(workspaceUrl.run(r.id))}
        />
        {runs.data && (
          <Pager
            offset={offset}
            limit={PAGE_MAX}
            total={runs.data.total}
            onChange={(o) => {
              const next = new URLSearchParams(params);
              if (o) next.set('offset', String(o));
              else next.delete('offset');
              setParams(next, { replace: true });
            }}
          />
        )}
      </Card>
    </>
  );
}
