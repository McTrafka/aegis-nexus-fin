// Рабочая панель: карточка риска для владельца (/workspace/risks/:riskId).
//
// Источники (только GET, независимые — ошибка одного не скрывает остальные):
//  - GET /risks/{risk_id}              — сам риск (основной источник; без него карточки нет);
//  - GET /risks/{risk_id}/assessments  — история оценок;
//  - GET /risks/{risk_id}/actions      — меры реагирования;
//  - GET /models/{model_id}            — название модели и её статус (только если роль может читать модели);
//  - GET /models/{model_id}/components — названия активов (только если роль может читать состав модели).
// Страница read-only: при открытии не выполняется ни один POST, PATCH, PUT или DELETE.
// UUID и служебные поля — только в свёрнутых «Технических деталях».

import { assetTypeLabel } from '../lib/infrastructureView';
import { useMemo, type ReactNode } from 'react';
import { Link, useParams } from 'react-router';
import { useAllComponents, useModelInfo, useRisk, useRiskActions, useRiskAssessments } from '../api/queries';
import { isApiError } from '../api/problem';
import type { ActionRead, AssessmentRead, RiskRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { canReadAnyModel, canReadModelContent, rolesAllowed } from '../auth/rbac';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, DateTime, EmptyState, KeyValue, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import {
  ACTION_STATUS_LABEL,
  ACTION_TYPE_LABEL,
  CRITICALITY_LABEL,
  labelCap,
  MODEL_STATUS_LABEL,
  label,
  RISK_CATEGORY_LABEL,
  RISK_STATUS_LABEL,
  roleLabel,
} from '../lib/labels';
import {
  actionGroup,
  actionsSummary,
  assessmentTrend,
  assetsHeadline,
  assetsState,
  bandText,
  evidenceText,
  factorsText,
  formatDueDate,
  isOverdue,
  localToday,
  nextStep,
  ownerText,
  scoreText,
  sortActions,
  sortAssessments,
  unknownAssetsText,
  type AssetsState,
} from '../lib/riskCard';
import { RiskFinancialBlock } from '../components/RiskFinancialBlock';
import { RiskRunLink } from '../components/RiskRunLink';
import { consoleAvailable } from '../navigation';
import { ROUTES, workspaceUrl } from '../routes';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

function BackLink() {
  return (
    <Link to={ROUTES.workspaceRisks} className="btn btn--ghost">
      {t('infra.rpBackAll')}
    </Link>
  );
}

export function WorkspaceRiskPage() {
  const { riskId = '' } = useParams();
  const { can } = useAuth();
  if (!can('GET /api/v1/risks/{risk_id}')) {
    const roles = rolesAllowed('GET /api/v1/risks/{risk_id}').map(roleLabel).join(', ');
    return (
      <>
        <PageHeader title={t('infra.rpTitle')} />
        <Card>
          <Notice tone="warn">{t('infra.rpNoRight', { roles: roles || '—' })}</Notice>
          <Link to={ROUTES.workspace} className="btn">{t('infra.rlBackOverview')}</Link>
        </Card>
      </>
    );
  }
  return <RiskView riskId={riskId} />;
}

/** Локальная ошибка вторичного источника: блок называет источник и даёт повторить, остальное работает. */
function SourceError({ what, note, error, onRetry }: { what: string; note?: string; error: unknown; onRetry: () => void }) {
  const forbidden = isApiError(error) && error.status === 403;
  return (
    <div className="source-error" role="alert">
      <strong>{forbidden ? t('infra.rpNoAccessWhat', { what }) : t('infra.rpLoadFailedWhat', { what })}</strong>
      {note && <span className="small muted">{note}</span>}
      <ErrorPanel error={error} compact />
      {!forbidden && (
        <button type="button" className="btn btn--sm" onClick={onRetry}>
          {t('infra.rpRetry')}
        </button>
      )}
    </div>
  );
}

function RiskView({ riskId }: { riskId: string }) {
  const { can, user } = useAuth();
  const risk = useRisk(riskId);
  // оценки и меры не зависят от ответа по самому риску — запрашиваются параллельно
  const assessments = useRiskAssessments(riskId);
  const actions = useRiskActions(riskId);
  const today = localToday();

  const r = risk.data;
  const modelAllowed = canReadAnyModel(user);
  const model = useModelInfo(r?.model_id, !!r?.model_id && modelAllowed);
  const modelForbidden = isApiError(model.error) && model.error.status === 403;
  const contentAccess: 'yes' | 'no' | 'unknown' = !modelAllowed || modelForbidden
    ? 'no'
    : model.data
      ? canReadModelContent(user, model.data.status) ? 'yes' : 'no'
      : 'unknown';
  const components = useAllComponents(r?.model_id, contentAccess === 'yes' && !!r?.asset_ids.length);

  const sortedAssessments = useMemo(() => (assessments.data ? sortAssessments(assessments.data.items) : undefined), [assessments.data]);
  const sortedActions = useMemo(() => (actions.data ? sortActions(actions.data.items, today) : undefined), [actions.data, today]);

  if (risk.isLoading) return <Spinner label={t('infra.rpLoading')} />;
  if (!r) {
    const status = isApiError(risk.error) ? risk.error.status : 0;
    return (
      <>
        <PageHeader title={t('infra.rpTitle')} />
        {status === 404 ? (
          <Notice tone="warn">{t('infra.rpNotFound')}</Notice>
        ) : status === 403 ? (
          <Notice tone="warn">{t('infra.rpForbidden')}</Notice>
        ) : (
          <ErrorPanel error={risk.error} onRetry={() => risk.refetch()} />
        )}
        <div className="actions-row">
          <BackLink />
        </div>
      </>
    );
  }

  const canManage = can('PATCH /api/v1/risks/{risk_id}') || can('POST /api/v1/risks/{risk_id}/assessments') || can('PATCH /api/v1/risk-actions/{action_id}');
  const toConsole = consoleAvailable(can);
  // сервер — окончательный арбитр: 403 на состав модели означает «недоступно роли», а не сбой загрузки
  const componentsForbidden = isApiError(components.error) && components.error.status === 403;
  const assets: AssetsState = assetsState({
    assetIds: r.asset_ids,
    modelId: r.model_id,
    access: componentsForbidden ? 'no' : contentAccess,
    components: components.data,
    loading: components.isLoading || model.isLoading,
    error: !!components.error || (!!model.error && !modelForbidden),
  });

  return (
    <>
      <PageHeader
        title={`${r.code} · ${localizeData(r.title)}`}
        subtitle={localizeData(r.description) ?? t('infra.rpNoDescription')}
        actions={
          <>
            <BackLink />
            {canManage && toConsole && (
              <Link to={ROUTES.risks} className="btn btn--ghost" data-testid="risk-to-console">
                {t('infra.rpOpenInConsole')}
              </Link>
            )}
          </>
        }
      />
      {risk.error && <ErrorPanel error={risk.error} compact onRetry={() => risk.refetch()} />}

      <Card title={t('infra.rpBrief')}>
        <div className="risk-next" data-testid="risk-next">
          <Icon name="arrowRight" size={18} />
          <span>
            <span className="risk-next__label">{t('infra.rpNextAction')}</span>
            <span className="risk-next__text">{nextStep(r, actions.data?.items, today)}</span>
          </span>
        </div>
        <KeyValue
          items={[
            [t('infra.rpCategory'), <span title={r.category}>{labelCap(RISK_CATEGORY_LABEL, r.category)}</span>],
            [t('infra.mpStatus'), <span title={r.status}>{labelCap(RISK_STATUS_LABEL, r.status)}</span>],
            [t('infra.rpOwner'), <span data-testid="risk-owner">{ownerText(r.owner_user_id, user?.id)}</span>],
            [t('infra.rpUpdated'), <DateTime value={r.updated_at} />],
          ]}
        />
        {!canManage && <p className="small muted">{t('infra.rpViewOnly', { roles: rolesAllowed('PATCH /api/v1/risks/{risk_id}').map(roleLabel).join(', ') || '—' })}</p>}
      </Card>

      <Assessment risk={r} q={assessments} sorted={sortedAssessments} />
      <RiskFinancialBlock financial={r.financial} />
      <RiskRunLink risk={r} />
      <Actions risk={r} q={actions} sorted={sortedActions} today={today} currentUserId={user?.id} />

      <div className="grid-2">
        <Assets state={assets} modelId={model.data?.status === 'published' ? model.data.id : null} onRetry={() => (model.error ? model.refetch() : components.refetch())} />
        <Origin risk={r} model={model} modelAllowed={modelAllowed} modelForbidden={modelForbidden} canRun={can('GET /api/v1/simulation-runs/{run_id}')} />
      </div>

      <TechDetails risk={r} assessments={sortedAssessments} actions={sortedActions} unknownAssets={assets.kind === 'resolved' ? assets.unknown : r.asset_ids} />
    </>
  );
}

// ---------------------------------------------------------------- оценка

function ScoreCard({ kind, title, score, band, factors, empty }: { kind: 'before' | 'after'; title: string; score: number | null; band: string | null; factors: string | null; empty: string }) {
  return (
    <div className={`score-card ${score === null ? 'score-card--empty' : `score-card--${band ?? 'none'}`}`} data-testid={`score-${kind}`}>
      <div className="score-card__title">{title}</div>
      {score === null ? (
        <div className="score-card__empty">{empty}</div>
      ) : (
        <>
          <div className="score-card__value">
            <strong>{scoreText(score)}</strong>
            <span className="muted">{t('infra.rpOutOf25')}</span>
          </div>
          <StatusBadge status={band} label={bandText(band)} />
          {factors && <div className="score-card__factors">{factors}</div>}
        </>
      )}
    </div>
  );
}

function Assessment({ risk, q, sorted }: { risk: RiskRead; q: ReturnType<typeof useRiskAssessments>; sorted: AssessmentRead[] | undefined }) {
  const trend = assessmentTrend(risk);
  const latest = sorted?.[0];
  return (
    <Card title={t('infra.rpAssessTitle')}>
      <div className="score-pair">
        <ScoreCard
          kind="before"
          title={t('infra.rpBefore')}
          score={risk.latest_inherent_score}
          band={risk.latest_inherent_band}
          factors={latest ? factorsText(latest.likelihood, latest.impact) : null}
          empty={t('infra.rpNotAssessed')}
        />
        <ScoreCard
          kind="after"
          title={t('infra.rpAfter')}
          score={risk.latest_residual_score}
          band={risk.latest_residual_band}
          factors={latest ? factorsText(latest.residual_likelihood, latest.residual_impact) : null}
          empty={risk.latest_inherent_score === null ? t('infra.rpNotAssessed') : t('infra.rpNotAssessedAfter')}
        />
      </div>
      {/* «После мер ещё не оценено» уже показано в карточке «После мер» — не дублируем строкой */}
      {trend.trend !== 'no-residual' && (
        <p className={`risk-trend risk-trend--${trend.tone}`} data-testid="risk-trend">
          {trend.text}
        </p>
      )}
      <p className="small muted">{t('infra.rpScoreNote')}</p>

      <h3 className="risk-subtitle">{t('infra.rpHistory')}</h3>
      {q.isLoading ? (
        <Spinner inline label={t('infra.rpHistoryLoading')} />
      ) : q.error && !sorted ? (
        <SourceError what={t('infra.rpWhatHistory')} note={t('infra.rpHistoryNote')} error={q.error} onRetry={() => q.refetch()} />
      ) : sorted && sorted.length ? (
        <>
          {q.error && <SourceError what={t('infra.rpWhatHistoryStale')} error={q.error} onRetry={() => q.refetch()} />}
          <ul className="assess-list" aria-label={t('infra.rpHistory')}>
            {sorted.map((a) => (
              <li key={a.id} className="assess-list__row">
                <span className="assess-list__date"><DateTime value={a.assessed_at} /></span>
                <span>
                  {t('infra.rpBefore')}: <strong>{a.inherent_score}</strong> <StatusBadge status={a.inherent_band} label={bandText(a.inherent_band)} />
                </span>
                <span>
                  {t('infra.rpAfter')}:{' '}
                  {a.residual_score === null ? (
                    <span className="muted">{t('infra.rpNotRated')}</span>
                  ) : (
                    <>
                      <strong>{a.residual_score}</strong> <StatusBadge status={a.residual_band} label={bandText(a.residual_band)} />
                    </>
                  )}
                </span>
                <span className="assess-list__why">{a.rationale?.trim() ? t('infra.rpRationale', { text: localizeData(a.rationale) }) : t('infra.rpNoRationale')}</span>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <EmptyState>{t('infra.rpNoAssessments')}</EmptyState>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- меры реагирования

function Actions({ risk, q, sorted, today, currentUserId }: {
  risk: RiskRead;
  q: ReturnType<typeof useRiskActions>;
  sorted: ActionRead[] | undefined;
  today: string;
  currentUserId: string | undefined;
}) {
  let body: ReactNode;
  if (q.isLoading) body = <Spinner inline label={t('infra.rpActionsLoading')} />;
  else if (q.error && !sorted) {
    body = <SourceError what={t('infra.rpWhatActions')} note={t('infra.rpActionsNote')} error={q.error} onRetry={() => q.refetch()} />;
  } else if (sorted) {
    const summary = actionsSummary(risk, sorted, today);
    body = (
      <>
        {q.error && <SourceError what={t('infra.rpWhatActionsStale')} error={q.error} onRetry={() => q.refetch()} />}
        {summary.message && (
          summary.overdue > 0 || summary.tone === 'warn' ? (
            <Notice tone="warn"><span data-testid="actions-summary">{summary.message}</span></Notice>
          ) : (
            <p className="muted" data-testid="actions-summary">{summary.message}</p>
          )
        )}
        {sorted.length > 0 && (
          <ul className="action-list" aria-label={t('infra.rpActionsTitle')}>
            {sorted.map((a) => {
              const group = actionGroup(a, today);
              const evidence = evidenceText(a);
              return (
                <li key={a.id} className={`action-item action-item--${group}`} data-testid="action-item" data-group={group}>
                  <div className="action-item__head">
                    <span className="action-item__title">{localizeData(a.title)}</span>
                    <span className="action-item__badges">
                      {isOverdue(a, today) && <span className="badge badge--warn">{t('infra.rpOverdueBadge')}</span>}
                      <span className="badge badge--neutral" title={a.status}>{labelCap(ACTION_STATUS_LABEL, a.status)}</span>
                    </span>
                  </div>
                  {a.description && <p className="action-item__desc">{localizeData(a.description)}</p>}
                  <dl className="action-item__facts">
                    <div><dt>{t('infra.rpFactResponse')}</dt><dd title={a.action_type}>{labelCap(ACTION_TYPE_LABEL, a.action_type)}</dd></div>
                    <div><dt>{t('infra.rpFactDue')}</dt><dd>{formatDueDate(a.due_date)}</dd></div>
                    <div><dt>{t('infra.rpOwner')}</dt><dd>{ownerText(a.owner_user_id, currentUserId)}</dd></div>
                    {evidence && (
                      <div className="action-item__evidence">
                        <dt>{a.evidence?.trim() ? t('infra.rpFactEvidence') : t('infra.rpFactConfirmation')}</dt>
                        <dd className={a.evidence?.trim() ? '' : 'muted'}>{evidence}</dd>
                      </div>
                    )}
                  </dl>
                </li>
              );
            })}
          </ul>
        )}
      </>
    );
  }
  return (
    <Card title={t('infra.rpActionsTitle')}>
      <p className="small muted">{t('infra.rpActionsIntro')}</p>
      {body}
    </Card>
  );
}

// ---------------------------------------------------------------- активы и происхождение

function Assets({ state, onRetry, modelId }: { state: AssetsState; onRetry: () => void; modelId?: string | null }) {
  return (
    <Card title={t('infra.rpAssetsTitle')}>
      <p data-testid="assets-headline">{assetsHeadline(state)}</p>
      {state.kind === 'loading' && <Spinner inline label={t('infra.rpAssetsLoading')} />}
      {state.kind === 'error' && (
        <div className="source-error" role="alert">
          <span className="small muted">{t('infra.rpAssetsLoadFail')}</span>
          <button type="button" className="btn btn--sm" onClick={onRetry}>{t('infra.rpRetry')}</button>
        </div>
      )}
      {state.kind === 'resolved' && (
        <>
          {state.known.length > 0 && (
            <ul className="asset-list" aria-label={t('infra.rpAssetsTitle')}>
              {state.known.map((c) => (
                <li key={c.id}>
                  <span className="asset-list__name">{modelId ? <Link to={workspaceUrl.asset(modelId, c.id)} title={t('infra.rpOpenOnMap')}>{localizeData(c.name)}</Link> : localizeData(c.name)}</span>
                  <span className="asset-list__meta">
                    {c.component_type && <span>{assetTypeLabel(c.component_type)}</span>}
                    <span title={c.criticality}>{t('infra.rpCriticalityOf', { v: label(CRITICALITY_LABEL, c.criticality) })}</span>
                  </span>
                </li>
              ))}
            </ul>
          )}
          {state.unknown.length > 0 && (
            <p className="small muted" data-testid="assets-unknown">
              {unknownAssetsText(state.unknown.length)}
              {state.truncated ? t('infra.rpUnknownTrunc') : t('infra.rpUnknownMissing')} {t('infra.rpIdsInDetails')}
            </p>
          )}
        </>
      )}
    </Card>
  );
}

function Origin({ risk, model, modelAllowed, modelForbidden, canRun }: {
  risk: RiskRead;
  model: ReturnType<typeof useModelInfo>;
  modelAllowed: boolean;
  modelForbidden: boolean;
  canRun: boolean;
}) {
  let modelText: ReactNode = t('infra.rpNotSpecified');
  if (risk.model_id) {
    if (!modelAllowed || modelForbidden) modelText = t('infra.rpModelNoAccess');
    else if (model.isLoading) modelText = <Spinner inline label={t('infra.rpModelLoading')} />;
    else if (model.data) {
      modelText = (
        <>
          {model.data.status === 'published' ? (
            <Link to={workspaceUrl.infrastructure(model.data.id)}>{localizeData(model.data.name)} · v{model.data.version_no}</Link>
          ) : (
            <>{localizeData(model.data.name)} · v{model.data.version_no}</>
          )}{' '}
          <span className="muted small" title={model.data.status}>({label(MODEL_STATUS_LABEL, model.data.status)})</span>
        </>
      );
    } else if (model.error) {
      modelText = (
        <span className="source-error">
          <span>{t('infra.rpModelNameFail')}</span>
          <button type="button" className="btn btn--sm" onClick={() => model.refetch()}>{t('infra.rpRetry')}</button>
        </span>
      );
    }
  }
  return (
    <Card title={t('infra.rpOriginTitle')}>
      <KeyValue
        items={[
          [
            t('infra.rpOrigin'),
            risk.source_run_id ? (
              <span data-testid="risk-source">
                {t('infra.rpFromSimulation')}
                {canRun && (
                  <>
                    {' · '}
                    <Link to={workspaceUrl.run(risk.source_run_id)}>{t('infra.rpOpenResult')}</Link>
                  </>
                )}
              </span>
            ) : (
              <span data-testid="risk-source">{t('infra.rpManual')}</span>
            ),
          ],
          [t('infra.rpInfraModel'), <span data-testid="risk-model">{modelText}</span>],
          [t('infra.rpRegistered'), <DateTime value={risk.created_at} />],
        ]}
      />
    </Card>
  );
}

// ---------------------------------------------------------------- технические детали

function TechDetails({ risk, assessments, actions, unknownAssets }: {
  risk: RiskRead;
  assessments: AssessmentRead[] | undefined;
  actions: ActionRead[] | undefined;
  unknownAssets: readonly string[];
}) {
  const rows: Array<[string, string]> = [
    ['risk_id', risk.id],
    ['status', risk.status],
    ['category', risk.category],
    ['version_no', String(risk.version_no)],
    ['owner_user_id', risk.owner_user_id ?? '—'],
    ['created_by', risk.created_by],
    ['model_id', risk.model_id ?? '—'],
    ['source_run_id', risk.source_run_id ?? '—'],
    ['asset_ids', risk.asset_ids.length ? risk.asset_ids.join(', ') : '—'],
    [t('infra.rpTechNoName'), unknownAssets.length ? unknownAssets.join(', ') : '—'],
  ];
  return (
    <details className="tech-details" data-testid="tech-details">
      <summary>{t('infra.rpTechDetails')}</summary>
      <dl className="tech-details__list">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt className="mono">{k}</dt>
            <dd className="mono">{v}</dd>
          </div>
        ))}
      </dl>
      {assessments && assessments.length > 0 && (
        <>
          <h4>{t('infra.rpTechAssessments')}</h4>
          <ul className="tech-details__items">
            {assessments.map((a) => (
              <li key={a.id} className="mono">
                id {a.id} · method_version {a.method_version} · checksum {a.checksum} · assessed_by {a.assessed_by}
              </li>
            ))}
          </ul>
        </>
      )}
      {actions && actions.length > 0 && (
        <>
          <h4>{t('infra.rpActionsTitle')}</h4>
          <ul className="tech-details__items">
            {actions.map((a) => (
              <li key={a.id} className="mono">
                id {a.id} · action_type {a.action_type} · status {a.status} · owner_user_id {a.owner_user_id ?? '—'} · version_no {a.version_no}
              </li>
            ))}
          </ul>
        </>
      )}
    </details>
  );
}
