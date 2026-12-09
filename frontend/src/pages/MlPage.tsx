import type { ReactNode } from 'react';
import { useMemo, useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { useCreateDataset, useMlCapabilities, useMlDatasets, useMlModels, usePredict, usePublishMlModel, useRuns, useTrainModel } from '../api/queries';
import { useLabels } from '../api/useLabels';
import type { DatasetRead, MlModelRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { formatDateTime } from '../lib/format';
import { Card, Checksum, ConfirmDialog, DateTime, Field, Id, KeyValue, Modal, Notice, Spinner, StatusBadge, SyntheticBanner, statusText } from '../components/ui';
import { useToast } from '../components/Toast';
import { flatten } from '../lib/csv';
import { formatNumber } from '../lib/format';
import { num } from '../lib/result';
import { capabilityLabel } from '../lib/labels';
import { lazyRecord, t } from '../i18n/core';

/** metrics в MlModelRead — object без схемы; читаем известные ключи. */
const metric = (m: MlModelRead, ...keys: string[]) => {
  for (const k of keys) {
    const v = num(m.metrics[k]);
    if (v !== null) return v;
  }
  return null;
};

const RISK_TEXT: Record<string, string> = lazyRecord({
  low: () => t('ml.riskLow'),
  medium: () => t('ml.riskMedium'),
  high: () => t('ml.riskHigh'),
  critical: () => t('ml.riskCritical'),
});

// ---------- DatasetCreate: name (1..200), max_runs (4..1000, default 200) ----------
// Схема строится при открытии формы, чтобы сообщения следовали за языком интерфейса.
const makeDsSchema = () => z.object({
  name: z.string().trim().min(1, t('ml.nameRequired')).max(200),
  max_runs: z.string().trim().refine((v) => v === '' || (Number.isInteger(Number(v)) && Number(v) >= 4 && Number(v) <= 1000), t('ml.maxRunsRange')),
});
type DsForm = z.infer<ReturnType<typeof makeDsSchema>>;

function CreateDatasetForm({ onDone }: { onDone: (d: DatasetRead) => void }) {
  const create = useCreateDataset();
  const dsSchema = useMemo(makeDsSchema, []);
  const { register, handleSubmit, formState } = useForm<DsForm>({ resolver: zodResolver(dsSchema), defaultValues: { name: t('ml.defaultDatasetName'), max_runs: '200' } });
  return (
    <form
      className="form"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        const d = await create.mutateAsync({ name: v.name, ...(v.max_runs !== '' ? { max_runs: Number(v.max_runs) } : {}) }).catch(() => null);
        if (d) onDone(d);
      })}
    >
      <SyntheticBanner compact />
      <ErrorPanel error={create.error} compact />
      <Field label={t('ml.datasetName')} htmlFor="ds-name" error={formState.errors.name?.message}>
        <input id="ds-name" {...register('name')} autoFocus />
      </Field>
      <Field label={t('ml.maxRunsLabel')} htmlFor="ds-max" error={formState.errors.max_runs?.message} hint={t('ml.maxRunsHint')}>
        <input id="ds-max" inputMode="numeric" {...register('max_runs')} />
      </Field>
      <div className="form__actions">
        <button className="btn btn--primary" type="submit" disabled={create.isPending}>
          {create.isPending ? <Spinner inline label={t('ml.creating')} /> : t('ml.createDataset')}
        </button>
      </div>
    </form>
  );
}

// ---------- TrainCreate: dataset_id, name (1..200), alpha (0.0001..10000, default 1.0) ----------
const makeTrainSchema = () => z.object({
  dataset_id: z.string().min(1, t('ml.chooseDataset')),
  name: z.string().trim().min(1, t('ml.nameRequired')).max(200),
  alpha: z.string().trim().refine((v) => v === '' || (Number.isFinite(Number(v)) && Number(v) >= 0.0001 && Number(v) <= 10000), t('ml.alphaRange')),
});
type TrainValues = z.infer<ReturnType<typeof makeTrainSchema>>;

function TrainForm({ datasets, algorithm, onDone }: { datasets: DatasetRead[]; algorithm: string | null; onDone: () => void }) {
  const train = useTrainModel();
  const trainSchema = useMemo(makeTrainSchema, []);
  const { register, handleSubmit, formState } = useForm<TrainValues>({
    resolver: zodResolver(trainSchema),
    defaultValues: { dataset_id: datasets[0]?.id ?? '', name: t('ml.defaultModelName'), alpha: '1.0' },
  });
  return (
    <form
      className="form"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        const ok = await train
          .mutateAsync({ dataset_id: v.dataset_id, name: v.name, ...(v.alpha !== '' ? { alpha: Number(v.alpha) } : {}) })
          .then(() => true)
          .catch(() => false);
        if (ok) onDone();
      })}
    >
      <SyntheticBanner compact />
      <ErrorPanel error={train.error} compact />
      <Field label={t('ml.dataset')} htmlFor="t-ds" error={formState.errors.dataset_id?.message}>
        <select id="t-ds" {...register('dataset_id')}>
          <option value="">{t('ml.choose')}</option>
          {datasets.map((d) => <option key={d.id} value={d.id}>{t('ml.datasetOption', { name: d.name, ver: d.version_no, rows: d.row_count, status: statusText(d.validation_status) })}</option>)}
        </select>
      </Field>
      <Field label={t('ml.modelName')} htmlFor="t-name" error={formState.errors.name?.message}>
        <input id="t-name" {...register('name')} />
      </Field>
      <Field label={t('ml.alphaLabel')} htmlFor="t-alpha" error={formState.errors.alpha?.message} hint={t('ml.alphaHint')}>
        <input id="t-alpha" inputMode="decimal" {...register('alpha')} />
      </Field>
      <p className="small muted">{t('ml.algoNote', { algo: algorithm ?? '' })}</p>
      <div className="form__actions">
        <button className="btn btn--primary" type="submit" disabled={train.isPending}>
          {train.isPending ? <Spinner inline label={t('ml.training')} /> : t('ml.trainLocally')}
        </button>
      </div>
    </form>
  );
}

// ---------- inference ----------
function PredictPanel({ models }: { models: MlModelRead[] }) {
  const runs = useRuns();
  const labels = useLabels();
  const predict = usePredict();
  const published = models.filter((m) => m.status === 'published');
  const completed = (runs.data?.items ?? []).filter((r) => r.status === 'completed');
  const [modelId, setModelId] = useState('');
  const [runId, setRunId] = useState('');
  const { can } = useAuth();
  const p = predict.data;

  return (
    <Card title={t('ml.predictTitle')}>
      {!can('POST /api/v1/ml/models/{model_id}/predictions') ? (
        <Notice tone="warn">{t('ml.predictForbidden')}</Notice>
      ) : (
        <>
          <div className="form form--grid">
            <Field label={t('ml.publishedModel')} htmlFor="p-model" hint={!published.length ? t('ml.noPublished') : undefined}>
              <select id="p-model" value={modelId} onChange={(e) => { setModelId(e.target.value); predict.reset(); }}>
                <option value="">{t('ml.choose')}</option>
                {published.map((m) => <option key={m.id} value={m.id}>{m.name} · v{m.version_no} · {m.algorithm}</option>)}
              </select>
            </Field>
            <Field label={t('ml.runLabel', { status: statusText('completed') })} htmlFor="p-run">
              <select id="p-run" value={runId} onChange={(e) => { setRunId(e.target.value); predict.reset(); }}>
                <option value="">{runs.isLoading ? t('ml.loading') : t('ml.choose')}</option>
                {completed.map((r) => <option key={r.id} value={r.id}>{labels.run(r)} · {formatDateTime(r.created_at)}</option>)}
              </select>
            </Field>
          </div>
          <div className="form__actions">
            <button className="btn" type="button" disabled={!modelId || !runId || predict.isPending} onClick={() => predict.mutate({ modelId, runId })}>
              {predict.isPending ? <Spinner inline label={t('ml.calculating')} /> : t('ml.getPrediction')}
            </button>
          </div>
          <ErrorPanel error={predict.error} />
          {p && (
            <>
              <div className="prediction">
                <div>
                  <div className="stat__label">{t('ml.predictedImpact')}</div>
                  <div className="prediction__value">{formatNumber(p.predicted_impact_score)}</div>
                </div>
                <div>
                  <div className="stat__label">{t('ml.riskLevel')}</div>
                  <span className={`risk risk--${p.risk_band}`}>{p.risk_band}{RISK_TEXT[p.risk_band] ? ` · ${RISK_TEXT[p.risk_band]}` : ''}</span>
                </div>
                <div className="prediction__mark">{t('ml.syntheticMark')}</div>
              </div>
              <KeyValue
                items={[
                  [t('ml.checkStatus'), statusText(p.validation_status)],
                  [t('ml.featureChecksum'), <Checksum value={p.feature_checksum} />],
                  [t('ml.predictionChecksum'), <Checksum value={p.prediction_checksum} />],
                  [t('ml.created'), <DateTime value={p.created_at} />],
                ]}
              />
            </>
          )}
        </>
      )}
    </Card>
  );
}

/** Synthetic ML — блок страницы «Риски и реагирование». */
export function MlSection() {
  const caps = useMlCapabilities();
  const datasets = useMlDatasets();
  const models = useMlModels();
  const publish = usePublishMlModel();
  const { can } = useAuth();
  const toast = useToast();
  const [dsOpen, setDsOpen] = useState(false);
  const [trainOpen, setTrainOpen] = useState(false);
  const [toPublish, setToPublish] = useState<MlModelRead | null>(null);

  // ml-capabilities — object без схемы; backend отдаёт algorithm строкой
  const algorithm = typeof caps.data?.algorithm === 'string' ? caps.data.algorithm : null;
  const capRows = caps.data ? flatten(caps.data).filter(([k]) => k !== 'algorithm') : [];

  const dsCols: Column<DatasetRead>[] = [
    { key: 'name', header: t('ml.dataset'), render: (d) => d.name },
    { key: 'v', header: t('ml.version'), render: (d) => `v${d.version_no}` },
    { key: 'id', header: 'ID', render: (d) => <Id value={d.id} /> },
    { key: 'schema', header: t('ml.featureSchema'), render: (d) => <code>{d.feature_schema_version}</code> },
    { key: 'rows', header: t('ml.rowsCol'), align: 'right', render: (d) => formatNumber(d.row_count, 0) },
    { key: 'val', header: t('ml.validationCol'), render: (d) => <StatusBadge status={d.validation_status} /> },
    { key: 'checksum', header: t('ml.checksumCol'), render: (d) => <Checksum value={d.checksum} /> },
    { key: 'created', header: t('ml.created'), render: (d) => <DateTime value={d.created_at} /> },
    { key: 'syn', header: '', render: () => <span className="tag tag--synthetic nowrap">{t('ml.syntheticTag')}</span> },
  ];
  const mCols: Column<MlModelRead>[] = [
    { key: 'name', header: t('ml.modelCol'), render: (m) => `${m.name} · v${m.version_no}` },
    { key: 'alg', header: t('ml.algorithm'), render: (m) => <code className="nowrap">{m.algorithm}</code> },
    { key: 'status', header: t('ml.status'), render: (m) => <StatusBadge status={m.status} /> },
    { key: 'mae', header: 'MAE', align: 'right', render: (m) => formatNumber(metric(m, 'mae', 'MAE'), 4) },
    { key: 'rmse', header: 'RMSE', align: 'right', render: (m) => formatNumber(metric(m, 'rmse', 'RMSE'), 4) },
    { key: 'r2', header: 'R²', align: 'right', render: (m) => formatNumber(metric(m, 'r2', 'R2', 'r_squared'), 4) },
    { key: 'schema', header: t('ml.featureSchema'), render: (m) => <code>{m.feature_schema_version}</code> },
    { key: 'ds', header: t('ml.dataset'), render: (m) => <Id value={m.dataset_id} /> },
    { key: 'created', header: t('ml.trainedCol'), render: (m) => <DateTime value={m.created_at} /> },
    {
      key: 'act',
      header: '',
      render: (m) =>
        can('POST /api/v1/ml/models/{model_id}/publish') && m.status === 'draft' ? (
          <button type="button" className="btn btn--sm" onClick={() => setToPublish(m)}>{t('ml.publish')}</button>
        ) : null,
    },
  ];

  return (
    <>
      <h2 className="section-title" id="ml">{t('ml.mlSectionTitle')}</h2>
      <SyntheticBanner />

      <div className="grid-2">
        <Card title={t('ml.capabilities')}>
          {caps.isLoading ? (
            <Spinner />
          ) : caps.error ? (
            <ErrorPanel error={caps.error} onRetry={() => caps.refetch()} />
          ) : (
            <KeyValue
              items={[
                [t('ml.algorithm'), algorithm ? <code>{algorithm}</code> : '—'],
                ...capRows.map(([k, v]) => [<span key={k} title={k}>{capabilityLabel(k)}</span>, v === null || v === undefined ? '—' : v === true ? t('ml.yes') : v === false ? t('ml.no') : statusText(String(v))] as [ReactNode, ReactNode]),
              ]}
            />
          )}
        </Card>
        <PredictPanel models={models.data?.items ?? []} />
      </div>

      <Card title={t('ml.datasetsTitle')} actions={can('POST /api/v1/ml/datasets') && <button className="btn btn--sm" onClick={() => setDsOpen(true)}>{t('ml.createDataset')}</button>}>
        <DataTable tableClassName="table--compact" columns={dsCols} rows={datasets.data?.items} rowKey={(d) => d.id} loading={datasets.isFetching} error={datasets.error} onRetry={() => datasets.refetch()} empty={t('ml.noDatasets')} />
      </Card>

      <Card
        title={t('ml.mlModels')}
        actions={
          can('POST /api/v1/ml/models/train') && (
            <button className="btn btn--sm" disabled={!datasets.data?.items.length} title={!datasets.data?.items.length ? t('ml.firstCreateDataset') : undefined} onClick={() => setTrainOpen(true)}>
              {t('ml.trainModel')}
            </button>
          )
        }
      >
        <ErrorPanel error={publish.error} compact />
        <DataTable tableClassName="table--compact" columns={mCols} rows={models.data?.items} rowKey={(m) => m.id} loading={models.isFetching} error={models.error} onRetry={() => models.refetch()} empty={t('ml.noModels')} />
      </Card>

      <Modal open={dsOpen} title={t('ml.newSyntheticDataset')} onClose={() => setDsOpen(false)}>
        <CreateDatasetForm onDone={(d) => { setDsOpen(false); toast(t('ml.datasetCreated', { n: d.row_count })); }} />
      </Modal>
      <Modal open={trainOpen} title={t('ml.localTraining')} onClose={() => setTrainOpen(false)}>
        <TrainForm datasets={datasets.data?.items ?? []} algorithm={algorithm} onDone={() => { setTrainOpen(false); toast(t('ml.modelTrained')); }} />
      </Modal>
      <ConfirmDialog
        open={!!toPublish}
        title={t('ml.publishQ')}
        busy={publish.isPending}
        confirmLabel={t('ml.publish')}
        onCancel={() => setToPublish(null)}
        onConfirm={() => toPublish && publish.mutate(toPublish.id, { onSuccess: () => toast(t('ml.modelPublished')), onSettled: () => setToPublish(null) })}
      >
        <p>{t('ml.publishNote')}</p>
        {toPublish && (
          <KeyValue items={[[t('ml.algorithm'), toPublish.algorithm], ['R²', formatNumber(metric(toPublish, 'r2', 'R2', 'r_squared'), 4)], ['RMSE', formatNumber(metric(toPublish, 'rmse', 'RMSE'), 4)]]} />
        )}
      </ConfirmDialog>
    </>
  );
}
