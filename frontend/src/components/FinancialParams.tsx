// Формы финансовых параметров (FIN-1.0, контракт 0.23.0): сервисы модели и наборы мер, сумма в ₸.
// Сохранение по строке; expected_row_version защищает от одновременной правки (409).

import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useControlSetFinancials, useSaveControlSetFinancials, useSaveServiceFinancials, useServiceFinancials } from '../api/queries';
import { isApiError } from '../api/problem';
import { useAuth } from '../auth/AuthProvider';
import {
  parseAmountInput,
  type ControlSetFinancialsRead,
  type ServiceFinancialsRead,
} from '../lib/finance';
import { localizeData } from '../i18n/demoData';
import { t } from '../i18n/core';
import { ErrorPanel } from './ErrorPanel';
import { useToast } from './Toast';
import { Card, EmptyState, Notice, Spinner } from './ui';

type Err = 'invalid' | null;

function AmountInput({ id, label, value, onChange, disabled, invalid }: { id: string; label: string; value: string; onChange: (v: string) => void; disabled: boolean; invalid: boolean }) {
  return (
    <input
      id={id}
      className="input-amount"
      aria-label={label}
      aria-invalid={invalid}
      inputMode="decimal"
      autoComplete="off"
      value={value}
      disabled={disabled}
      placeholder={t('fin.notSet')}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

// ---------- сервисы модели ----------

function ServiceRow({ row, modelId, editable, onConflict }: { row: ServiceFinancialsRead; modelId: string; editable: boolean; onConflict: () => void }) {
  const save = useSaveServiceFinancials(modelId);
  const toast = useToast();
  const [vals, setVals] = useState({
    revenue: row.revenue_loss_per_hour_kzt ?? '',
    dataLoss: row.data_loss_cost_per_hour_kzt ?? '',
    fixed: row.incident_fixed_cost_kzt ?? '',
    penalty: row.rto_breach_penalty_kzt ?? '',
  });
  const [synthetic, setSynthetic] = useState(row.is_synthetic);
  const [err, setErr] = useState<Err>(null);
  const [apiErr, setApiErr] = useState<unknown>(null);
  const set = (k: keyof typeof vals) => (v: string) => setVals((p) => ({ ...p, [k]: v }));
  const bad = (v: string) => !parseAmountInput(v).ok;

  const submit = () => {
    const parsed = [vals.revenue, vals.dataLoss, vals.fixed, vals.penalty].map(parseAmountInput);
    if (parsed.some((p) => !p.ok)) {
      setErr('invalid');
      return;
    }
    const [revenue, dataLoss, fixed, penalty] = parsed.map((p) => (p.ok ? p.value : null));
    setErr(null);
    setApiErr(null);
    save.mutate(
      {
        serviceId: row.service_id,
        body: {
          revenue_loss_per_hour_kzt: revenue,
          data_loss_cost_per_hour_kzt: dataLoss,
          incident_fixed_cost_kzt: fixed,
          rto_breach_penalty_kzt: penalty,
          is_synthetic: synthetic,
          expected_row_version: row.row_version,
        },
      },
      {
        onSuccess: () => toast(t('fin.paramsSaved')),
        onError: (e) => (isApiError(e) && e.status === 409 ? onConflict() : setApiErr(e)),
      },
    );
  };

  const id = `svc-${row.service_id}`;
  return (
    <tr data-testid="svc-fin-row">
      <th scope="row">{localizeData(row.name)}</th>
      <td><AmountInput id={`${id}-rev`} label={t('fin.paramRevenuePerHour')} value={vals.revenue} onChange={set('revenue')} disabled={!editable} invalid={bad(vals.revenue)} /></td>
      <td><AmountInput id={`${id}-dl`} label={t('fin.paramDataLossPerHour')} value={vals.dataLoss} onChange={set('dataLoss')} disabled={!editable} invalid={bad(vals.dataLoss)} /></td>
      <td><AmountInput id={`${id}-fix`} label={t('fin.paramIncidentFixed')} value={vals.fixed} onChange={set('fixed')} disabled={!editable} invalid={bad(vals.fixed)} /></td>
      <td><AmountInput id={`${id}-pen`} label={t('fin.paramRtoPenalty')} value={vals.penalty} onChange={set('penalty')} disabled={!editable} invalid={bad(vals.penalty)} /></td>
      <td>
        <label className="check">
          <input type="checkbox" checked={synthetic} disabled={!editable} onChange={(e) => setSynthetic(e.target.checked)} aria-label={t('fin.synthetic')} />
        </label>
      </td>
      <td>
        {editable && <button type="button" className="btn btn--sm cell-nowrap" disabled={save.isPending} onClick={submit}>{t('fin.save')}</button>}
        {err === 'invalid' && <div className="field__error" role="alert">{t('fin.errAmount')}</div>}
        {apiErr != null && <ErrorPanel error={apiErr} compact />}
      </td>
    </tr>
  );
}

/** Конфликт версий (409): данные уже перечитаны, правки в строке заменены актуальными значениями. */
function ConflictNotice({ onRefresh }: { onRefresh: () => void }) {
  return (
    <div data-testid="fin-conflict">
      <Notice tone="warn">
        {t('fin.conflict')} <button type="button" className="btn btn--sm" onClick={onRefresh}>{t('fin.refresh')}</button>
      </Notice>
    </div>
  );
}

/** Таблица финансовых параметров сервисов модели; правка недоступна для archived и без права. */
export function ServiceFinancialsCard({ modelId, modelStatus }: { modelId: string; modelStatus: string }) {
  const { can } = useAuth();
  const q = useServiceFinancials(modelId);
  const [conflict, setConflict] = useState(false);
  const [gen, setGen] = useState(0); // новое поколение сбрасывает правки в строках до перечитанных значений
  const onConflict = () => {
    setConflict(true);
    setGen((g) => g + 1);
    void q.refetch();
  };
  const archived = modelStatus === 'archived';
  const allowed = can('PUT /api/v1/models/{model_id}/business-services/{service_id}/financials');
  const editable = allowed && !archived;
  const rows = q.data?.items ?? [];
  return (
    <Card
      title={t('fin.svcTitle')}
      actions={q.isFetching ? <Spinner inline label={t('fin.refresh')} /> : <button type="button" className="btn btn--sm" onClick={() => q.refetch()}>{t('fin.refresh')}</button>}
    >
      <p className="small muted">{t('fin.svcIntro')}</p>
      {archived && <Notice tone="info">{t('fin.archivedReadonly')}</Notice>}
      {!allowed && !archived && <Notice tone="info">{t('fin.noRightReadonly')}</Notice>}
      {conflict && <ConflictNotice onRefresh={() => { setConflict(false); setGen((g) => g + 1); void q.refetch(); }} />}
      {q.error && <ErrorPanel error={q.error} onRetry={() => q.refetch()} compact />}
      {q.isLoading ? (
        <Spinner />
      ) : !rows.length ? (
        <EmptyState>{t('fin.svcEmpty')}</EmptyState>
      ) : (
        <div className="table-wrap">
          <table className="table table--compact" data-testid="svc-fin-table">
            <caption className="sr-only">{t('fin.svcTitle')}</caption>
            <thead>
              <tr>
                <th scope="col">{t('fin.colService')}</th>
                <th scope="col">{t('fin.paramRevenuePerHour')}</th>
                <th scope="col">{t('fin.paramDataLossPerHour')}</th>
                <th scope="col">{t('fin.paramIncidentFixed')}</th>
                <th scope="col">{t('fin.paramRtoPenalty')}</th>
                <th scope="col" title={t('fin.synthetic')} aria-label={t('fin.synthetic')}>{t('fin.syntheticShort')}</th>
                <th scope="col" />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <ServiceRow key={`${r.service_id}-${r.row_version ?? 'new'}-${gen}`} row={r} modelId={modelId} editable={editable} onConflict={onConflict} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="small muted">{t('fin.dataLossUnused')}</p>
    </Card>
  );
}

// ---------- наборы мер ----------

function ControlSetForm({ setId, name, data, editable, onConflict }: { setId: string; name: string; data: ControlSetFinancialsRead; editable: boolean; onConflict: () => void }) {
  const save = useSaveControlSetFinancials(setId);
  const toast = useToast();
  const [impl, setImpl] = useState(data.implementation_cost_kzt ?? '');
  const [maint, setMaint] = useState(data.annual_maintenance_kzt ?? '');
  const [synthetic, setSynthetic] = useState(data.is_synthetic);
  const [err, setErr] = useState<Err>(null);
  const [apiErr, setApiErr] = useState<unknown>(null);

  const submit = () => {
    const a = parseAmountInput(impl);
    const b = parseAmountInput(maint);
    if (!a.ok || !b.ok) {
      setErr('invalid');
      return;
    }
    setErr(null);
    setApiErr(null);
    save.mutate(
      { implementation_cost_kzt: a.value, annual_maintenance_kzt: b.value, is_synthetic: synthetic, expected_row_version: data.row_version },
      {
        onSuccess: () => toast(t('fin.paramsSaved')),
        onError: (e) => (isApiError(e) && e.status === 409 ? onConflict() : setApiErr(e)),
      },
    );
  };
  return (
    <tr data-testid="cs-fin-row">
      <th scope="row">{localizeData(name)}</th>
      <td><AmountInput id={`cs-${setId}-impl`} label={t('fin.implCost')} value={impl} onChange={setImpl} disabled={!editable} invalid={!parseAmountInput(impl).ok} /></td>
      <td><AmountInput id={`cs-${setId}-maint`} label={t('fin.annualMaintenance')} value={maint} onChange={setMaint} disabled={!editable} invalid={!parseAmountInput(maint).ok} /></td>
      <td><input type="checkbox" checked={synthetic} disabled={!editable} onChange={(e) => setSynthetic(e.target.checked)} aria-label={t('fin.synthetic')} /></td>
      <td>
        {editable && <button type="button" className="btn btn--sm" disabled={save.isPending} onClick={submit}>{t('fin.save')}</button>}
        {err === 'invalid' && <div className="field__error" role="alert">{t('fin.errAmount')}</div>}
        {apiErr != null && <ErrorPanel error={apiErr} compact />}
      </td>
    </tr>
  );
}

function ControlSetRow({ setId, name, canRead, editable, gen, onConflict }: { setId: string; name: string; canRead: boolean; editable: boolean; gen: number; onConflict: () => void }) {
  const q = useControlSetFinancials(setId, canRead);
  if (q.isLoading) return <tr><th scope="row">{localizeData(name)}</th><td colSpan={4}><Spinner inline /></td></tr>;
  if (q.error || !q.data) return <tr><th scope="row">{localizeData(name)}</th><td colSpan={4}><ErrorPanel error={q.error} onRetry={() => q.refetch()} compact /></td></tr>;
  return <ControlSetForm key={`${setId}-${q.data.row_version ?? 'new'}-${gen}`} setId={setId} name={name} data={q.data} editable={editable} onConflict={() => { onConflict(); void q.refetch(); }} />;
}

/** Внедрение и обслуживание наборов мер, ₸. */
export function ControlSetFinancialsCard({ sets }: { sets: ReadonlyArray<{ id: string; name: string }> }) {
  const { can } = useAuth();
  const canRead = can('GET /api/v1/control-sets/{control_set_id}/financials');
  const editable = can('PUT /api/v1/control-sets/{control_set_id}/financials');
  const qc = useQueryClient();
  const [conflict, setConflict] = useState(false);
  const [gen, setGen] = useState(0);
  if (!canRead) return null;
  return (
    <Card title={t('fin.csTitle')}>
      <p className="small muted">{t('fin.csIntro')}</p>
      {!editable && <Notice tone="info">{t('fin.noRightReadonly')}</Notice>}
      {conflict && (
        <ConflictNotice
          onRefresh={() => {
            setConflict(false);
            setGen((g) => g + 1);
            void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] === 'control-set' && q.queryKey[2] === 'financials' });
          }}
        />
      )}
      {!sets.length ? (
        <EmptyState>{t('fin.csEmpty')}</EmptyState>
      ) : (
        <div className="table-wrap">
          <table className="table" data-testid="cs-fin-table">
            <caption className="sr-only">{t('fin.csTitle')}</caption>
            <thead>
              <tr>
                <th scope="col">{t('sim.cnSetCol')}</th>
                <th scope="col">{t('fin.implCost')}</th>
                <th scope="col">{t('fin.annualMaintenance')}</th>
                <th scope="col">{t('fin.synthetic')}</th>
                <th scope="col" />
              </tr>
            </thead>
            <tbody>
              {sets.map((s) => (
                <ControlSetRow key={s.id} setId={s.id} name={s.name} canRead={canRead} editable={editable} gen={gen} onConflict={() => { setConflict(true); setGen((g) => g + 1); }} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
