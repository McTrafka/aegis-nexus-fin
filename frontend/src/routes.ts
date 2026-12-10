// Адреса приложения: два контура в одном SPA.
//
//  - Рабочая панель (Workspace) — /workspace/*: понятные сценарии для пользователей и презентации.
//  - Техническая консоль (Console) — /console/*: существующие технические страницы.
//
// Канонические шаблоны маршрутов объявлены здесь и используются роутером (src/App.tsx),
// навигацией и ссылками обзора — одна декларация, без расхождений. Старые адреса (до
// разделения на контуры) переводятся функцией legacyRedirect с сохранением ID, вложенного
// пути, query string и hash.

import { matchPath } from 'react-router';

export const ROUTES = {
  workspace: '/workspace',
  workspaceInfrastructure: '/workspace/infrastructure',
  workspaceDependencies: '/workspace/infrastructure/dependencies',
  workspaceRuns: '/workspace/simulations',
  workspaceNewRun: '/workspace/simulations/new',
  workspaceRun: '/workspace/simulations/:runId',
  workspaceRisks: '/workspace/risks',
  workspaceRisk: '/workspace/risks/:riskId',
  console: '/console',
  infrastructure: '/console/infrastructure',
  models: '/console/infrastructure/models',
  model: '/console/infrastructure/models/:id',
  import: '/console/infrastructure/import',
  simulation: '/console/simulation',
  runs: '/console/simulation/runs',
  run: '/console/simulation/runs/:id',
  compare: '/console/simulation/compare',
  scenarios: '/console/simulation/scenarios',
  parameters: '/console/simulation/parameters',
  controls: '/console/simulation/controls',
  risks: '/console/risks',
  datasets: '/console/risks/datasets',
  settings: '/console/settings',
} as const;

/** Шаблоны, которые обслуживает Рабочая панель (только работающие страницы). */
export const WORKSPACE_ROUTES: readonly string[] = [
  ROUTES.workspace,
  ROUTES.workspaceInfrastructure,
  ROUTES.workspaceDependencies,
  ROUTES.workspaceRuns,
  ROUTES.workspaceNewRun,
  ROUTES.workspaceRun,
  ROUTES.workspaceRisks,
  ROUTES.workspaceRisk,
];

/** Конкретные адреса Рабочей панели с параметрами. */
export const workspaceUrl = {
  infrastructure: (model?: string | null) => (model ? `${ROUTES.workspaceInfrastructure}?${new URLSearchParams({ model })}` : ROUTES.workspaceInfrastructure),
  /** Актив на карте модели: откроется паспорт актива. */
  asset: (model: string, asset: string) => `${ROUTES.workspaceInfrastructure}?${new URLSearchParams({ model, asset })}`,
  /** Обозреватель зависимостей критичных активов; model/asset сохраняют выбор в адресе. */
  dependencies: (model?: string | null, asset?: string | null) => {
    const q = new URLSearchParams();
    if (model) q.set('model', model);
    if (model && asset) q.set('asset', asset);
    return q.size ? `${ROUTES.workspaceDependencies}?${q}` : ROUTES.workspaceDependencies;
  },
  newRun: (params?: URLSearchParams) => (params && [...params.keys()].length ? `${ROUTES.workspaceNewRun}?${params}` : ROUTES.workspaceNewRun),
  run: (id: string) => `/workspace/simulations/${encodeURIComponent(id)}`,
  risks: (view?: string) => (view ? `${ROUTES.workspaceRisks}?${new URLSearchParams({ view })}` : ROUTES.workspaceRisks),
  risk: (id: string) => `/workspace/risks/${encodeURIComponent(id)}`,
};

/** Шаблоны технической консоли. */
export const CONSOLE_ROUTES: readonly string[] = Object.values(ROUTES).filter((p) => p === ROUTES.console || p.startsWith(`${ROUTES.console}/`));

/** Конкретные адреса консоли с параметрами. */
export const consoleUrl = {
  model: (id: string) => `${ROUTES.models}/${encodeURIComponent(id)}`,
  run: (id: string) => `${ROUTES.runs}/${encodeURIComponent(id)}`,
  importJob: (id: string) => `${ROUTES.import}?${new URLSearchParams({ import: id })}`,
  compare: (pair?: { baseline: string; treated: string }) =>
    pair ? `${ROUTES.compare}?${new URLSearchParams({ baseline: pair.baseline, treated: pair.treated })}` : ROUTES.compare,
};

/** Совпадает ли адрес (без query/hash) с одним из шаблонов. */
export function matchesRoute(url: string, patterns: readonly string[]): boolean {
  const pathname = url.split(/[?#]/, 1)[0];
  return patterns.some((p) => matchPath({ path: p, end: true }, pathname) !== null);
}

export type Contour = 'workspace' | 'console';

const under = (pathname: string, root: string) => pathname === root || pathname.startsWith(`${root}/`);

/** Контур по адресу; `null` — адрес вне обоих контуров (вход, старые адреса, неизвестные). */
export function contourForPath(pathname: string): Contour | null {
  if (under(pathname, ROUTES.console)) return 'console';
  if (under(pathname, ROUTES.workspace)) return 'workspace';
  return null;
}

// Старые адреса → консоль. Префиксы разделов переносятся целиком (с вложенным путём и ID);
// короткие адреса 0.2.0 — по отдельной таблице.
const LEGACY_PREFIXES = ['/infrastructure', '/simulation', '/risks', '/settings'] as const;

const LEGACY_SHORT: Array<{ from: string; to: (id?: string) => string }> = [
  { from: '/models', to: () => ROUTES.models },
  { from: '/models/:id', to: (id) => `${ROUTES.models}/${id}` },
  { from: '/runs', to: () => ROUTES.runs },
  { from: '/runs/new', to: () => ROUTES.simulation },
  { from: '/runs/:id', to: (id) => `${ROUTES.runs}/${id}` },
  { from: '/compare', to: () => ROUTES.compare },
  { from: '/scenarios', to: () => ROUTES.scenarios },
  { from: '/parameters', to: () => ROUTES.parameters },
  { from: '/controls', to: () => ROUTES.controls },
  // ML-функции работают в разделе рисков (внешние датасеты); адрес /ml вёл на раздел рисков
  { from: '/ml', to: () => ROUTES.risks },
];

/** Адреса, которые роутер должен перехватывать как старые (шаблоны react-router). */
export const LEGACY_ROUTE_PATTERNS: readonly string[] = [
  ...LEGACY_PREFIXES.flatMap((p) => [p, `${p}/*`]),
  ...LEGACY_SHORT.map((r) => r.from),
];

/**
 * Новый адрес для старого; `null` — адрес не старый. ID и вложенный путь сохраняются
 * без изменений (сегменты уже закодированы в URL), query string и hash — тоже.
 */
export function legacyRedirect(pathname: string, search = '', hash = ''): string | null {
  const tail = `${search}${hash}`;
  for (const p of LEGACY_PREFIXES) {
    if (under(pathname, p)) return `${ROUTES.console}${pathname}${tail}`;
  }
  // /runs/new — раньше /runs/:id
  const ordered = [...LEGACY_SHORT].sort((a, b) => Number(b.from.endsWith('/new')) - Number(a.from.endsWith('/new')));
  for (const r of ordered) {
    const m = matchPath({ path: r.from, end: true }, pathname);
    if (m) return `${r.to(m.params.id)}${tail}`;
  }
  return null;
}
