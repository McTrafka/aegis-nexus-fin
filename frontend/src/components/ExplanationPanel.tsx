// Экспериментальное AI-объяснение результата (issue #84, docs/llm_explain/DESIGN.md).
// Локальная модель только выбирает, какие факты результата назвать; каждое предложение составляет
// сервер из шаблона и значений фактов. Названия активов — недоверенные данные: модель их не получает,
// здесь они выводятся как обычный текст. Метка «AI · не проверено» обязательна.

import { useState } from 'react';
import type { ExplanationFact, ExplanationJobRead } from '../api/types';
import { useExplainCreate, useExplanationJob, useSimulationCapabilities } from '../api/queries';
import { explanationEnabled, explanationErrorText, explanationView, factSummary } from '../lib/explanation';
import { Card, Notice, Spinner } from './ui';
import { lazyRecord, t } from '../i18n/core';

const STATUS_TEXT: Record<string, string> = lazyRecord<string>({
  queued: () => t('sim.xpQueued'),
  running: () => t('sim.xpRunning'),
});

function AiBadge() {
  return <span className="badge badge--warn" title={t('sim.xpBadgeTitle')}>{t('sim.xpBadge')}</span>;
}

function FactRef({ id }: { id: string }) {
  return <a className="mono small fact-ref" href={`#fact-${id}`} data-testid="fact-ref">{id}</a>;
}

function Result({ data }: { data: ExplanationJobRead }) {
  const result = data.result!;
  const used = new Set(result.statements.flatMap((s) => s.fact_ids));
  const facts = result.facts.filter((f: ExplanationFact) => used.has(f.fact_id));
  return (
    <div data-testid="explain-result">
      <ol className="summary-list">
        {result.statements.map((s, i) => (
          <li key={i} data-testid="explain-statement">{s.text}</li>
        ))}
      </ol>
      {/* Идентификаторы и исходные числа — для аналитика; по умолчанию свёрнуто, чтобы основной текст читался без них. */}
      <details className="tech-details" data-testid="explain-analyst">
        <summary>{t('sim.xpAnalystSummary')}</summary>
        <p className="small muted">{t('sim.xpAnalystHint')}</p>
        <ul className="plain-list">
          {result.statements.map((s, i) => (
            <li key={i} className="small" data-testid="explain-statement-facts">
              {t('sim.xpStatementFacts', { n: i + 1 })}: {s.fact_ids.map((id, j) => <span key={id}>{j ? ', ' : ''}<FactRef id={id} /></span>)}
            </li>
          ))}
        </ul>
        <p className="small"><strong>{t('sim.xpFactsSummary')}</strong></p>
        <ul className="plain-list">
          {facts.map((f) => (
            <li key={f.fact_id} id={`fact-${f.fact_id}`} data-testid="fact-row"><span className="mono small">{f.fact_id}</span> {factSummary(f)}</li>
          ))}
        </ul>
      </details>
      <p className="small muted">
        {t('sim.xpNote')} {t('sim.xpModelLine', { model: result.llm_model, prompt: result.prompt_version })} <span className="mono">{result.facts_sha256.slice(0, 12)}</span>.
      </p>
    </div>
  );
}

/** hideWhenDisabled: рабочая панель не показывает карточку, если объяснение выключено на сервере (в консоли она остаётся). */
export function ExplanationPanel({ runId, hideWhenDisabled = false }: { runId: string; hideWhenDisabled?: boolean }) {
  const caps = useSimulationCapabilities();
  const create = useExplainCreate(runId);
  const [jobId, setJobId] = useState('');
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const job = useExplanationJob(runId, jobId, startedAt);
  const data = job.data;
  const view = explanationView({
    enabled: explanationEnabled(caps.data),
    creating: create.isPending,
    createError: create.error,
    jobId,
    status: data?.status,
    jobError: job.error,
    startedAt,
    now: job.dataUpdatedAt || job.errorUpdatedAt || Date.now(),
  });
  const waiting = view.kind === 'waiting';
  if (hideWhenDisabled && view.kind === 'disabled') return null;

  const start = () => {
    setJobId('');
    setStartedAt(Date.now());
    create.mutate(undefined, { onSuccess: (accepted) => setJobId(accepted.job_id) });
  };

  return (
    <Card title={<>{t('sim.xpTitle')} <AiBadge /></>}>
      <div data-testid="explain-panel" data-state={view.kind}>
        <p className="small muted">
          {t('sim.xpIntro')}
        </p>
        {view.kind === 'disabled' ? (
          <Notice tone="info"><span data-testid="explain-disabled">{t('sim.exErrDisabled')}</span></Notice>
        ) : (
          <button type="button" className="btn" onClick={start} disabled={waiting} data-testid="explain-button">
            {view.kind === 'idle' ? t('sim.xpExplain') : t('sim.xpExplainAgain')}
          </button>
        )}
        {view.kind === 'waiting' && (
          <div role="status" aria-live="polite" data-testid="explain-waiting">
            <Spinner inline label={view.status === 'queueing' ? t('sim.xpQueueing') : STATUS_TEXT[view.status]} />
            <span className="small muted"> {t('sim.xpCpuNote')}</span>
          </div>
        )}
        {(view.kind === 'lost' || view.kind === 'timeout') && (
          <Notice tone="warn"><span data-testid="explain-lost">{view.text}</span></Notice>
        )}
        {view.kind === 'failed' && (
          <Notice tone="error"><span data-testid="explain-error">{view.text || explanationErrorText(data?.error)}</span></Notice>
        )}
        {view.kind === 'succeeded' && data?.result && <Result data={data} />}
      </div>
    </Card>
  );
}
