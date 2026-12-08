// Защитные контроли и Control Sets (ТЗ 5.6).
// API: создание и публикация мер и наборов, чтение меры по ID; списка мер в API нет, список — только опубликованных наборов
// Control Sets. Списка защитных контролей нет (ожидает Backend) — контроли этой сессии и найденные
// по ID собираются в локальный справочник страницы для эффектов набора.

import { useMemo, useState } from 'react';
import { api } from '../api/client';
import { useComponents, useControlSets, useCreateControlSet, useCreateProtectiveControl, useDependencies, useModels, useProtectiveControls } from '../api/queries';
import { useLabels } from '../api/useLabels';
import type { ControlEffectCreate, ControlSetRead, ProtectiveControlRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ControlSetFinancialsCard } from '../components/FinancialParams';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, Checksum, DateTime, Field, Id, Modal, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { buildControlSet, type EffectRow } from '../lib/editors';
import { DraftCard, type Draft } from './SimulationEditors';
import { lazyRecord, t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

const params = (): Array<[ControlEffectCreate['parameter_name'], string]> => [
  ['failure_probability_multiplier', t('sim.cnPFail')],
  ['propagation_probability_multiplier', t('sim.cnPProp')],
  ['recovery_time_multiplier', t('sim.cnPRecovery')],
];

function ControlEditor({ onCreated }: { onCreated: (c: ProtectiveControlRead, etag: string | null) => void }) {
  const create = useCreateProtectiveControl();
  const [name, setName] = useState('');
  const [type, setType] = useState('');
  const [description, setDescription] = useState('');
  const invalid = !name.trim() || name.length > 200 || !type.trim() || type.length > 100 || description.length > 2000;
  return (
    <div className="form">
      <Field label={t('sim.cnName')} htmlFor="pc-name"><input id="pc-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></Field>
      <Field label={t('sim.cnType')} htmlFor="pc-type" hint={t('sim.cnTypeHint')}><input id="pc-type" value={type} maxLength={100} onChange={(e) => setType(e.target.value)} /></Field>
      <Field label={t('sim.cnDescOptional')} htmlFor="pc-desc"><textarea id="pc-desc" rows={3} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
      <ErrorPanel error={create.error} compact />
      <div className="form__actions">
        <button
          type="button"
          className="btn btn--primary"
          disabled={invalid || create.isPending}
          onClick={() => create.mutate({ name: name.trim(), control_type: type.trim(), description: description.trim() || null }, { onSuccess: (r) => onCreated(r.data, r.etag) })}
        >
          {create.isPending ? <Spinner inline label={t('sim.cnCreating')} /> : t('sim.cnCreateDraft')}
        </button>
      </div>
    </div>
  );
}

function ControlLookup({ onFound }: { onFound: (c: ProtectiveControlRead) => void }) {
  const [id, setId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const valid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id.trim());
  return (
    <div className="toolbar">
      <label htmlFor="pc-lookup">{t('sim.cnFindById')}</label>
      <input id="pc-lookup" className="mono" placeholder="protective_control_id" value={id} onChange={(e) => setId(e.target.value)} size={38} />
      <button
        type="button"
        className="btn btn--sm"
        disabled={!valid || busy}
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            onFound(await api.protectiveControls.get(id.trim()));
            setId('');
          } catch (e) {
            setError(e);
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? <Spinner inline label="" /> : t('sim.cnFind')}
      </button>
      {error ? <ErrorPanel error={error} compact /> : null}
    </div>
  );
}

function ControlSetEditor({ controls, onCreated }: { controls: ProtectiveControlRead[]; onCreated: (c: ControlSetRead, etag: string | null) => void }) {
  const models = useModels();
  const published = (models.data?.items ?? []).filter((m) => m.status === 'published');
  const [modelId, setModelId] = useState('');
  const comps = useComponents(modelId);
  const deps = useDependencies(modelId);
  const create = useCreateControlSet();
  const [name, setName] = useState('');
  const [rows, setRows] = useState<EffectRow[]>([]);
  const [errors, setErrors] = useState<string[]>([]);
  const publishedControls = controls.filter((c) => c.status === 'published');
  const compName = useMemo(() => new Map((comps.data?.items ?? []).map((c) => [c.id, localizeData(c.name)] as const)), [comps.data]);
  const upd = (i: number, patch: Partial<EffectRow>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const blank = (): EffectRow => ({ control_id: publishedControls[0]?.id ?? '', target_type: 'component', target_id: '', parameter_name: 'failure_probability_multiplier', multiplier: '0.5' });

  return (
    <div className="form">
      <div className="form--grid">
        <Field label={t('sim.cnModelPublished')} htmlFor="cs-model">
          <select id="cs-model" value={modelId} onChange={(e) => { setModelId(e.target.value); setRows([]); }}>
            <option value="">{t('sim.gChoose')}</option>
            {published.map((m) => <option key={m.id} value={m.id}>{localizeData(m.name)} · v{m.version_no}</option>)}
          </select>
        </Field>
        <Field label={t('sim.cnSetName')} htmlFor="cs-name"><input id="cs-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></Field>
      </div>
      {!publishedControls.length && <Notice tone="warn">{t('sim.cnNoPublished')}</Notice>}
      {modelId && (comps.isLoading || deps.isLoading) && <Spinner label={t('sim.cnModelComposition')} />}
      {modelId && !comps.isLoading && !deps.isLoading && (
        <fieldset className="rows">
          <legend>{t('sim.cnEffects')}</legend>
          {rows.map((r, i) => (
            <div className="rows__block" key={i}>
              <div className="rows__row">
                <select aria-label={t('sim.cnAriaControl', { n: i + 1 })} value={r.control_id} onChange={(e) => upd(i, { control_id: e.target.value })}>
                  <option value="">{t('sim.cnControlOpt')}</option>
                  {publishedControls.map((c) => <option key={c.id} value={c.id}>{localizeData(c.name)} · v{c.version_no}</option>)}
                </select>
                <select aria-label={t('sim.cnAriaTargetType', { n: i + 1 })} value={r.target_type} onChange={(e) => upd(i, { target_type: e.target.value as EffectRow['target_type'], target_id: '' })}>
                  <option value="component">{t('sim.cnTargetComponent')}</option>
                  <option value="dependency">{t('sim.cnTargetDependency')}</option>
                  <option value="redundancy_group">{t('sim.cnTargetGroup')}</option>
                </select>
                <select aria-label={t('sim.cnAriaParam', { n: i + 1 })} value={r.parameter_name} onChange={(e) => upd(i, { parameter_name: e.target.value as EffectRow['parameter_name'] })}>
                  {params().map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
                <input aria-label={t('sim.cnAriaMultiplier', { n: i + 1 })} inputMode="decimal" value={r.multiplier} onChange={(e) => upd(i, { multiplier: e.target.value })} placeholder="0…10" />
                <button type="button" className="icon-btn" aria-label={t('sim.cnAriaRemove', { n: i + 1 })} onClick={() => setRows(rows.filter((_, j) => j !== i))}>✕</button>
              </div>
              <div className="rows__row rows__row--wide">
                <span className="muted small">{t('sim.cnTarget')}</span>
                {r.target_type === 'component' ? (
                  <select aria-label={t('sim.cnAriaTarget', { n: i + 1 })} value={r.target_id} onChange={(e) => upd(i, { target_id: e.target.value })}>
                    <option value="">{t('sim.cnTargetComponent')}</option>
                    {(comps.data?.items ?? []).map((c) => <option key={c.id} value={c.id}>{localizeData(c.name)} ({c.external_key})</option>)}
                  </select>
                ) : r.target_type === 'dependency' ? (
                  <select aria-label={t('sim.cnAriaTarget', { n: i + 1 })} value={r.target_id} onChange={(e) => upd(i, { target_id: e.target.value })}>
                    <option value="">{t('sim.cnTargetDependency')}</option>
                    {(deps.data?.items ?? []).map((d) => <option key={d.id} value={d.id}>{compName.get(d.provider_id) ?? '?'} → {compName.get(d.dependent_id) ?? '?'} · {d.dependency_type}</option>)}
                  </select>
                ) : (
                  <input aria-label={t('sim.cnAriaTarget', { n: i + 1 })} className="mono" placeholder={t('sim.cnGroupPlaceholder')} value={r.target_id} onChange={(e) => upd(i, { target_id: e.target.value })} />
                )}
              </div>
            </div>
          ))}
          <button type="button" className="btn btn--sm btn--ghost" disabled={!publishedControls.length} onClick={() => setRows([...rows, blank()])}><Icon name="plus" size={16} /> {t('sim.cnEffect')}</button>
        </fieldset>
      )}
      {errors.length > 0 && <Notice tone="error"><ul>{errors.map((e) => <li key={e}>{e}</li>)}</ul></Notice>}
      <ErrorPanel error={comps.error ?? deps.error ?? create.error} compact />
      <div className="form__actions">
        <button
          type="button"
          className="btn btn--primary"
          disabled={create.isPending || !modelId}
          onClick={() => {
            const { body, errors: e } = buildControlSet(modelId, name, rows);
            setErrors(e);
            if (body) create.mutate(body, { onSuccess: (r) => onCreated(r.data, r.etag) });
          }}
        >
          {create.isPending ? <Spinner inline label={t('sim.cnCreating')} /> : t('sim.cnCreateDraft')}
        </button>
      </div>
    </div>
  );
}

/** Типы мер защиты (control_type — свободная строка; известные значения переводятся). */
const CONTROL_TYPE_LABEL: Record<string, string> = lazyRecord<string>({
  preventive: () => t('sim.cnTypePreventive'),
  detective: () => t('sim.cnTypeDetective'),
  corrective: () => t('sim.cnTypeCorrective'),
  compensating: () => t('sim.cnTypeCompensating'),
  deterrent: () => t('sim.cnTypeDeterrent'),
});

export function ControlsPage() {
  const q = useControlSets();
  const labels = useLabels();
  const { can } = useAuth();
  const [dialog, setDialog] = useState<'control' | 'set' | null>(null);
  const [sessionControls, setControls] = useState<ProtectiveControlRead[]>([]);
  const published = useProtectiveControls(can('GET /api/v1/protective-controls'));
  // опубликованные с сервера (0.22.0) + созданные или найденные в этом сеансе (в т.ч. черновики)
  const controls = useMemo(() => {
    const seen = new Set(sessionControls.map((c) => c.id));
    return [...sessionControls, ...(published.data?.items ?? []).filter((c) => !seen.has(c.id))];
  }, [sessionControls, published.data]);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const upsertControl = (c: ProtectiveControlRead) => setControls((x) => [c, ...x.filter((y) => y.id !== c.id)]);
  const upsertDraft = (d: Draft) => {
    setDrafts((x) => [d, ...x.filter((y) => y.id !== d.id)]);
    if (d.kind === 'control') setControls((x) => x.map((c) => (c.id === d.id ? { ...c, status: d.status, checksum: d.checksum } : c)));
  };

  const ctrlCols: Column<ProtectiveControlRead>[] = [
    { key: 'n', header: t('sim.cnMeasure'), render: (c) => localizeData(c.name) },
    { key: 't', header: t('sim.cnColType'), render: (c) => CONTROL_TYPE_LABEL[c.control_type] ?? c.control_type },
    { key: 'v', header: t('sim.gVersion'), render: (c) => `v${c.version_no}` },
    { key: 's', header: t('sim.gStatus'), render: (c) => <StatusBadge status={c.status} /> },
    { key: 'd', header: t('sim.cnDescription'), render: (c) => localizeData(c.description) ?? '—' },
    { key: 'id', header: 'ID', render: (c) => <Id value={c.id} /> },
  ];
  const setCols: Column<ControlSetRead>[] = [
    { key: 'name', header: t('sim.cnSetCol'), render: (x) => localizeData(x.name) },
    { key: 'v', header: t('sim.gVersion'), render: (x) => `v${x.version_no}` },
    { key: 'status', header: t('sim.gStatus'), render: (x) => <StatusBadge status={x.status} /> },
    { key: 'eff', header: t('sim.cnEffectsCol'), align: 'right', render: (x) => x.effect_count },
    { key: 'model', header: t('sim.gModel'), render: (x) => labels.model(x.model_id) },
    { key: 'checksum', header: t('sim.cnChecksum'), render: (x) => <Checksum value={x.checksum} /> },
    { key: 'id', header: 'ID', render: (x) => <Id value={x.id} /> },
    { key: 'pub', header: t('sim.ctPublished'), render: (x) => <DateTime value={x.published_at} /> },
  ];

  return (
    <>
      <PageHeader
        title={t('sim.cnTitle')}
        subtitle={t('sim.cnSubtitle')}
        actions={
          <>
            {can('POST /api/v1/protective-controls') && <button type="button" className="btn" onClick={() => setDialog('control')}><Icon name="plus" /> {t('sim.cnNewMeasure')}</button>}
            {can('POST /api/v1/control-sets') && <button type="button" className="btn btn--primary" onClick={() => setDialog('set')}><Icon name="plus" /> {t('sim.cnNewSet')}</button>}
          </>
        }
      />

      {drafts.map((d) => <DraftCard key={d.id} draft={d} onPublished={upsertDraft} note={d.kind === 'control' ? t('sim.cnDraftNote') : undefined} />)}

      <Card title={t('sim.cnTitle')}>
        <DataTable columns={ctrlCols} rows={controls} rowKey={(c) => c.id} loading={published.isLoading} error={published.error} onRetry={() => published.refetch()} empty={t('sim.cnNoMeasures')} caption={t('sim.cnTitle')} />
        <p className="small muted">{t('sim.cnShownNote')}</p>
        <ControlLookup onFound={upsertControl} />
      </Card>

      <Card title={t('sim.cnPublishedSets')}>
        <DataTable columns={setCols} rows={q.data?.items} rowKey={(x) => x.id} loading={q.isFetching} error={q.error} onRetry={() => q.refetch()} empty={t('sim.cnNoSets')} />
      </Card>

      <ControlSetFinancialsCard sets={(q.data?.items ?? []).map((x) => ({ id: x.id, name: x.name }))} />

      <Modal open={dialog === 'control'} title={t('sim.cnNewMeasureModal')} onClose={() => setDialog(null)}>
        <ControlEditor
          onCreated={(c, etag) => {
            setDialog(null);
            upsertControl(c);
            upsertDraft({ kind: 'control', id: c.id, name: c.name, version: c.version_no, status: c.status, checksum: c.checksum, etag });
          }}
        />
      </Modal>
      <Modal open={dialog === 'set'} title={t('sim.cnNewSetModal')} onClose={() => setDialog(null)}>
        <ControlSetEditor
          controls={controls}
          onCreated={(c, etag) => {
            setDialog(null);
            upsertDraft({ kind: 'control_set', id: c.id, name: c.name, version: c.version_no, status: c.status, checksum: c.checksum, etag });
          }}
        />
      </Modal>
    </>
  );
}
