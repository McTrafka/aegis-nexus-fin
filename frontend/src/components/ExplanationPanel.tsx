// Экспериментальное AI-объяснение результата (issue #84, docs/llm_explain/DESIGN.md).
// Локальная модель только выбирает, какие факты результата назвать; каждое предложение составляет
// сервер из шаблона и значений фактов. Названия активов — недоверенные данные: модель их не получает,
// здесь они выводятся как обычный текст. Метка «AI · не проверено» обязательна.

import { useState } from 'react';
import type { ExplanationFact, ExplanationJobRead } from '../api/types';
import { useExplainCreate, useExplanationJob, useSimulationCapabilities } from '../api/queries';
import { explanationEnabled, explanationErrorText, explanationView, factSummary } from '../lib/explanation';
import { Card, Notice, Spinner } from './ui';

const STATUS_TEXT: Record<string, string> = {
  queued: 'Задача в очереди.',
  running: 'Локальная модель выбирает главное в результате.',
};

function AiBadge() {
  return <span className="badge badge--warn" title="Выбор пунктов сделан моделью и не проверен человеком">AI · не проверено</span>;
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
          <li key={i} data-testid="explain-statement">
            {s.text} <span className="muted small">— факты: {s.fact_ids.map((id, j) => <span key={id}>{j ? ', ' : ''}<FactRef id={id} /></span>)}</span>
          </li>
        ))}
      </ol>
      <details className="tech-details" open>
        <summary>Факты, на которые ссылается объяснение</summary>
        <ul className="plain-list">
          {facts.map((f) => (
            <li key={f.fact_id} id={`fact-${f.fact_id}`} data-testid="fact-row"><span className="mono small">{f.fact_id}</span> {factSummary(f)}</li>
          ))}
        </ul>
      </details>
      <p className="small muted">
        Предложения составил сервер из фактов результата; модель только выбрала, какие факты назвать, и этот выбор не
        проверен человеком. Модель: {result.llm_model} · {result.prompt_version} · факты sha256 <span className="mono">{result.facts_sha256.slice(0, 12)}</span>.
      </p>
    </div>
  );
}

export function ExplanationPanel({ runId }: { runId: string }) {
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

  const start = () => {
    setJobId('');
    setStartedAt(Date.now());
    create.mutate(undefined, { onSuccess: (accepted) => setJobId(accepted.job_id) });
  };

  return (
    <Card title={<>Объяснение результата <AiBadge /></>}>
      <div data-testid="explain-panel" data-state={view.kind}>
        <p className="small muted">
          Экспериментально. Локальная модель (без внешних сервисов) выбирает главные факты этого результата; тексты
          формирует сервер. Это не анализ причин и не рекомендация.
        </p>
        {view.kind === 'disabled' ? (
          <Notice tone="info"><span data-testid="explain-disabled">AI-объяснение выключено на сервере.</span></Notice>
        ) : (
          <button type="button" className="btn" onClick={start} disabled={waiting} data-testid="explain-button">
            {view.kind === 'idle' ? 'Объяснить результат' : 'Объяснить заново'}
          </button>
        )}
        {view.kind === 'waiting' && (
          <div role="status" aria-live="polite" data-testid="explain-waiting">
            <Spinner inline label={view.status === 'queueing' ? 'Постановка в очередь…' : STATUS_TEXT[view.status]} />
            <span className="small muted"> На CPU это может занять несколько минут; страницу можно не закрывать.</span>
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
