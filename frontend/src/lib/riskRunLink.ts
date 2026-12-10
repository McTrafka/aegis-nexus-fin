// Связь «риск ↔ запуск моделирования»: какие запуски/риски можно предложить в выборе (чистые функции).
// Сервер остаётся арбитром: чужой или невалидный запуск даёт 422 risk.run_invalid.

import type { RiskRead, RunRead } from '../api/types';

/** Завершённые запуски; если у риска задана модель — только этой модели. Новые сверху. */
export function eligibleRuns(runs: readonly RunRead[] | undefined, modelId: string | null | undefined): RunRead[] {
  return (runs ?? [])
    .filter((r) => r.status === 'completed' && (!modelId || r.model_id === modelId))
    .sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0));
}

/** Риски, к которым можно привязать запуск: без модели или той же модели; уже привязанные к нему — исключены. */
export function eligibleRisks(risks: readonly RiskRead[] | undefined, run: Pick<RunRead, 'id' | 'model_id'>): RiskRead[] {
  return (risks ?? [])
    .filter((r) => r.source_run_id !== run.id && (!r.model_id || r.model_id === run.model_id))
    .sort((a, b) => a.code.localeCompare(b.code));
}

/** Тело PATCH для смены связи: UUID запуска или null (снять связь). */
export function linkBody(runId: string | null): { source_run_id: string | null } {
  return { source_run_id: runId };
}
