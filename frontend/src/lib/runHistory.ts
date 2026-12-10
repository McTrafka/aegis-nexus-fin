// История запусков моделирования (Рабочая панель, /workspace/simulations): чистые функции.
// Данные — только RunRead и RiskRead из API; ущерба в RunRead нет, поэтому он не показывается.

import type { RiskRead, RunRead } from '../api/types';
import { t } from '../i18n/core';

/** Новые сверху; при равной дате порядок стабилен по id. */
export function sortRunsNewestFirst<T extends Pick<RunRead, 'id' | 'created_at'>>(runs: readonly T[] | undefined): T[] {
  return [...(runs ?? [])].sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : a.id.localeCompare(b.id)));
}

/** Риски, у которых source_run_id совпадает с запуском: runId → риски по коду. Риски без связи пропускаются. */
export function risksByRun(risks: readonly RiskRead[] | undefined): Map<string, RiskRead[]> {
  const out = new Map<string, RiskRead[]>();
  for (const r of risks ?? []) {
    if (!r.source_run_id) continue;
    const list = out.get(r.source_run_id);
    if (list) list.push(r);
    else out.set(r.source_run_id, [r]);
  }
  for (const list of out.values()) list.sort((a, b) => a.code.localeCompare(b.code));
  return out;
}

/** «Пошаговый» или «Монте-Карло, N повторов»; неизвестный режим — как есть. */
export function runModeText(run: Pick<RunRead, 'mode' | 'iteration_count'>): string {
  if (run.mode === 'deterministic') return t('sim.whModeStep');
  if (run.mode === 'monte_carlo') {
    return run.iteration_count ? t('sim.whModeMc', { n: run.iteration_count }) : t('sim.whModeMcNoN');
  }
  return run.mode;
}

/** Подпись набора мер: с мерами (название, если известно) или без мер. */
export function runControlsText(run: Pick<RunRead, 'control_set_id'>, controlSetName?: string | null): string {
  if (!run.control_set_id) return t('sim.whNoControls');
  return controlSetName ? t('sim.whWithControlsNamed', { name: controlSetName }) : t('sim.whWithControls');
}
