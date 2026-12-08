// Рабочая панель → «Инфраструктура»: цифровая модель инфраструктуры для пользователя.
// Только чтение: GET /models, GET /models/{id}/components (до 5 страниц по 200),
// GET /models/{id}/dependencies, GET …/components/{id}/provenance (источник актива). Опубликованные модели; без редактирования, UUID и
// технических деталей. Изменения и импорт — в Технической консоли.

import { useMemo } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useAllComponents, useBusinessServices, useDependencies, useModelScenarioDetails, useModels, useRisks } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { canReadAnyModel, canReadModelContent, rolesAllowed } from '../auth/rbac';
import { WorkspaceServiceFinancials } from '../components/WorkspaceServiceFinancials';
import { InfraViewSwitch } from '../components/InfraViewSwitch';
import { AssetPassport, InfraKpis, mapHint, Topology } from '../components/InfrastructureView';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, EmptyState, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { isApiError } from '../api/problem';
import { modelTitle, pickAsset, pickModel, publishedModels } from '../lib/infrastructureView';
import { roleLabel } from '../lib/labels';
import { ROUTES, workspaceUrl } from '../routes';
import { t } from '../i18n/core';

export function WorkspaceInfrastructurePage() {
  const { user, can } = useAuth();
  const [params, setParams] = useSearchParams();
  const readAny = canReadAnyModel(user);
  const models = useModels();
  const published = useMemo(() => publishedModels(models.data?.items ?? []), [models.data]);
  const model = pickModel(published, params.get('model'));
  const contentOk = !!model && canReadModelContent(user, model.status);
  const comps = useAllComponents(model?.id, contentOk);
  const deps = useDependencies(contentOk && model ? model.id : '');
  const services = useBusinessServices(model?.id, contentOk);
  const risks = useRisks(can('GET /api/v1/risks'));
  const scenarioDetails = useModelScenarioDetails(model?.id, can('GET /api/v1/scenarios'));

  const components = comps.data?.items ?? [];
  const dependencies = deps.data?.items ?? [];
  const byId = useMemo(() => new Map(components.map((c) => [c.id, c] as const)), [components]);
  const asset = pickAsset(components, dependencies, params.get('asset'));
  // сервер — окончательный арбитр: 403 на состав означает «недоступно роли», а не сбой загрузки
  const forbidden = [comps.error, deps.error].some((e) => isApiError(e) && e.status === 403);
  const canLaunch = can('POST /api/v1/simulation-runs');
  const canImport = can('POST /api/v1/imports');

  const set = (k: 'model' | 'asset', v: string) => {
    const next = new URLSearchParams(params);
    next.set(k, v);
    if (k === 'model') next.delete('asset');
    setParams(next, { replace: true });
  };

  const launchParams = model ? new URLSearchParams({ model: model.id }) : undefined;
  const actions = (
    <>
      {canImport && (
        <Link to={ROUTES.import} className="btn btn--ghost" data-testid="infra-import">
          <Icon name="plus" size={16} /> {t('infra.pgUploadInfra')}
        </Link>
      )}
      {canLaunch && model && contentOk && (
        <Link to={workspaceUrl.newRun(launchParams)} className="btn btn--accent" data-testid="infra-launch">
          <Icon name="play" size={16} /> {t('infra.pgLaunchSim')}
        </Link>
      )}
    </>
  );

  const header = (
    <PageHeader
      title={t('infra.pgWsTitle')}
      subtitle={t('infra.pgWsSubtitle')}
      actions={actions}
    />
  );

  if (!readAny) {
    return (
      <>
        {header}
        <Card>
          <EmptyState>{t('infra.pgNoReadAccess', { roles: rolesAllowed('GET /api/v1/models').map(roleLabel).join(', ') || '—' })}</EmptyState>
        </Card>
      </>
    );
  }

  return (
    <>
      {header}
      {published.length > 0 && <InfraViewSwitch active="map" model={model?.id} asset={params.get('asset')} />}

      {models.error ? (
        <ErrorPanel error={models.error} onRetry={() => models.refetch()} />
      ) : models.isLoading ? (
        <Spinner label={t('infra.pgLoadingModels')} />
      ) : !published.length ? (
        <Card>
          <EmptyState>
            <span data-testid="infra-empty">
              {t('infra.pgNoPublished')}{' '}
              {canImport ? t('infra.pgNoPublishedCanImport') : t('infra.pgNoPublishedAdmin')}
            </span>
          </EmptyState>
        </Card>
      ) : (
        <>
          <div className="toolbar ws-infra__toolbar">
            <label htmlFor="ws-infra-model">{t('infra.pgModelLabel')}</label>
            <select id="ws-infra-model" value={model?.id ?? ''} onChange={(e) => set('model', e.target.value)}>
              {published.map((m) => <option key={m.id} value={m.id}>{modelTitle(m)}</option>)}
            </select>
            <StatusBadge status="published" label={t('infra.pgPublished')} />
          </div>

          {!contentOk ? (
            <Card>
              <EmptyState>{t('infra.pgContentForbidden')}</EmptyState>
            </Card>
          ) : (
            <>
              <InfraKpis
                components={components}
                deps={dependencies}
                totals={{ components: comps.data?.total, dependencies: deps.data?.total }}
                loadingAssets={comps.isLoading}
                loadingLinks={deps.isLoading}
                services={services.error ? undefined : { count: services.data?.total ?? 0, loading: services.isLoading }}
              />

              {forbidden ? (
                <Card><EmptyState>{t('infra.pgContentForbidden')}</EmptyState></Card>
              ) : comps.error || deps.error ? (
                <div data-testid="infra-error">
                  <p className="muted">{comps.error ? t('infra.pgLoadFailAssets') : t('infra.pgLoadFailLinks')}</p>
                  <ErrorPanel error={comps.error ?? deps.error} onRetry={() => { if (comps.error) comps.refetch(); if (deps.error) deps.refetch(); }} />
                </div>
              ) : comps.isLoading || deps.isLoading ? (
                <Spinner label={t('infra.pgLoadingAssetsLinks')} />
              ) : !components.length ? (
                <Card><EmptyState>{t('infra.deNoAssets')}</EmptyState></Card>
              ) : (
                <div className="grid-main ws-infra">
                  <Card title={t('infra.ivMapTitle')}>
                    <p className="small muted">{mapHint()}</p>
                    <Topology components={components} deps={dependencies} selected={asset?.id ?? null} onSelect={(id) => set('asset', id)} />
                  </Card>
                  <Card title={t('infra.pgPassportTitle')}>
                    <AssetPassport asset={asset} deps={dependencies} byId={byId} onSelect={(id) => set('asset', id)} services={services.data?.items} risks={risks.data?.items.filter((r) => r.model_id === model?.id)}  scenarios={scenarioDetails.items} canLaunch={can('POST /api/v1/simulation-runs')} />
                  </Card>
                </div>
              )}
              {model && !forbidden && <WorkspaceServiceFinancials modelId={model.id} />}
            </>
          )}
        </>
      )}
    </>
  );
}
