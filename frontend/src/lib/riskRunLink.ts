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

/** Риск связан с запуском того же сценария (scenario_version_id), что и сравниваемые запуски. */
export function riskMatchesScenario(
  risk: Pick<RiskRead, 'source_run_id'>,
  scenarioVersionIds: ReadonlySet<string>,
  runs: readonly Pick<RunRead, 'id' | 'scenario_version_id'>[] | undefined,
): boolean {
  if (!risk.source_run_id) return false;
  const run = (runs ?? []).find((r) => r.id === risk.source_run_id);
  return !!run && scenarioVersionIds.has(run.scenario_version_id);
}

/** Риски для выбора частоты в сравнении: сначала относящиеся к тому же сценарию, затем остальные (порядок внутри групп сохраняется). */
export function sortRisksByScenario<T extends Pick<RiskRead, 'source_run_id'>>(
  risks: readonly T[],
  scenarioVersionIds: ReadonlySet<string>,
  runs: readonly Pick<RunRead, 'id' | 'scenario_version_id'>[] | undefined,
): T[] {
  const same = (r: T) => riskMatchesScenario(r, scenarioVersionIds, runs);
  return [...risks.filter(same), ...risks.filter((r) => !same(r))];
}
