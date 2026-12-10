import { describe, expect, it } from 'vitest';
import { CONSOLE_ROUTES, consoleUrl, contourForPath, LEGACY_ROUTE_PATTERNS, legacyRedirect, matchesRoute, ROUTES, WORKSPACE_ROUTES, workspaceUrl } from './routes';

const ID = '44444444-4444-4444-8444-444444444441';

describe('контур по адресу', () => {
  it('рабочая панель и консоль', () => {
    expect(contourForPath('/workspace')).toBe('workspace');
    expect(contourForPath('/workspace/runs/new')).toBe('workspace');
    expect(contourForPath('/console')).toBe('console');
    expect(contourForPath(`/console/simulation/runs/${ID}`)).toBe('console');
    expect(contourForPath('/console/settings')).toBe('console');
  });

  it('похожие префиксы и адреса вне контуров не путаются', () => {
    expect(contourForPath('/consoles')).toBeNull();
    expect(contourForPath('/workspaces')).toBeNull();
    expect(contourForPath('/')).toBeNull();
    expect(contourForPath('/login')).toBeNull();
    expect(contourForPath('/simulation/runs')).toBeNull();
  });
});

describe('старые адреса → консоль', () => {
  const cases: Array<[string, string]> = [
    ['/infrastructure', '/console/infrastructure'],
    ['/infrastructure/models', '/console/infrastructure/models'],
    [`/infrastructure/models/${ID}`, `/console/infrastructure/models/${ID}`],
    ['/infrastructure/import', '/console/infrastructure/import'],
    ['/simulation', '/console/simulation'],
    ['/simulation/runs', '/console/simulation/runs'],
    [`/simulation/runs/${ID}`, `/console/simulation/runs/${ID}`],
    ['/simulation/compare', '/console/simulation/compare'],
    ['/simulation/scenarios', '/console/simulation/scenarios'],
    ['/simulation/parameters', '/console/simulation/parameters'],
    ['/simulation/controls', '/console/simulation/controls'],
    ['/risks', '/console/risks'],
    ['/risks/datasets', '/console/risks/datasets'],
    ['/settings', '/console/settings'],
    ['/models', '/console/infrastructure/models'],
    [`/models/${ID}`, `/console/infrastructure/models/${ID}`],
    ['/runs', '/console/simulation/runs'],
    ['/runs/new', '/console/simulation'],
    [`/runs/${ID}`, `/console/simulation/runs/${ID}`],
    ['/compare', '/console/simulation/compare'],
    ['/scenarios', '/console/simulation/scenarios'],
    ['/parameters', '/console/simulation/parameters'],
    ['/controls', '/console/simulation/controls'],
    ['/ml', '/console/risks'],
  ];

  it.each(cases)('%s → %s', (from, to) => {
    expect(legacyRedirect(from)).toBe(to);
    // новый адрес обслуживается консолью
    expect(matchesRoute(to, CONSOLE_ROUTES)).toBe(true);
  });

  it('сохраняет ID, вложенный путь, query string и hash', () => {
    expect(legacyRedirect(`/simulation/compare`, `?baseline=${ID}&treated=b`, '#delta')).toBe(`/console/simulation/compare?baseline=${ID}&treated=b#delta`);
    expect(legacyRedirect(`/runs/${ID}`, '?tab=metrics')).toBe(`/console/simulation/runs/${ID}?tab=metrics`);
    expect(legacyRedirect(`/models/${ID}`, '?x=1&y=%D0%B0')).toBe(`/console/infrastructure/models/${ID}?x=1&y=%D0%B0`);
    expect(legacyRedirect('/risks/datasets', `?asset=${ID}&version=v&offset=20`)).toBe(`/console/risks/datasets?asset=${ID}&version=v&offset=20`);
    expect(legacyRedirect('/simulation', `?scenario=${ID}`)).toBe(`/console/simulation?scenario=${ID}`);
    // неизвестный вложенный путь переносится как есть — консоль покажет «страница не найдена»
    expect(legacyRedirect('/infrastructure/models/a/b')).toBe('/console/infrastructure/models/a/b');
  });

  it('не трогает новые и чужие адреса', () => {
    for (const p of ['/', '/workspace', '/console', '/console/risks', '/login', '/riskssss', '/models-x', '/runs/a/b', '/mlx']) expect(legacyRedirect(p)).toBeNull();
  });

  it('каждый перехватываемый роутером старый шаблон даёт перенаправление', () => {
    for (const p of LEGACY_ROUTE_PATTERNS) {
      const sample = p.replace(':id', ID).replace('/*', '/x');
      expect(legacyRedirect(sample), p).not.toBeNull();
    }
  });
});

describe('канонические маршруты', () => {
  it('рабочая панель: обзор, сценарий запуска моделирования и риски; консоль — технические страницы', () => {
    expect(WORKSPACE_ROUTES).toEqual(['/workspace', '/workspace/infrastructure', '/workspace/infrastructure/dependencies', '/workspace/simulations', '/workspace/simulations/new', '/workspace/simulations/:runId', '/workspace/risks', '/workspace/risks/:riskId']);
    expect(matchesRoute('/workspace/infrastructure?model=m&asset=a', WORKSPACE_ROUTES)).toBe(true);
    expect(workspaceUrl.infrastructure()).toBe('/workspace/infrastructure');
    expect(workspaceUrl.infrastructure('a b')).toBe('/workspace/infrastructure?model=a+b');
    expect(legacyRedirect('/workspace/infrastructure')).toBeNull();
    expect(matchesRoute('/workspace/infrastructure/dependencies?model=m&asset=a', WORKSPACE_ROUTES)).toBe(true);
    expect(workspaceUrl.dependencies()).toBe('/workspace/infrastructure/dependencies');
    expect(workspaceUrl.dependencies('m', 'a')).toBe('/workspace/infrastructure/dependencies?model=m&asset=a');
    expect(workspaceUrl.dependencies(null, 'a')).toBe('/workspace/infrastructure/dependencies');
    expect(legacyRedirect('/workspace/infrastructure/dependencies')).toBeNull();
    expect(matchesRoute(`/workspace/risks/${ID}`, WORKSPACE_ROUTES)).toBe(true);
    expect(matchesRoute('/workspace/risks?view=all', WORKSPACE_ROUTES)).toBe(true);
    expect(workspaceUrl.risk('a b')).toBe('/workspace/risks/a%20b');
    expect(workspaceUrl.risks()).toBe('/workspace/risks');
    expect(workspaceUrl.risks('attention')).toBe('/workspace/risks?view=attention');
    // технический реестр рисков остаётся в консоли
    expect(ROUTES.risks).toBe('/console/risks');
    expect(CONSOLE_ROUTES).toContain('/console/risks');
    expect(matchesRoute('/workspace/simulations', WORKSPACE_ROUTES)).toBe(true);
    expect(contourForPath('/workspace/simulations')).toBe('workspace');
    expect(legacyRedirect('/workspace/simulations')).toBeNull();
    expect(matchesRoute('/workspace/simulations/new', WORKSPACE_ROUTES)).toBe(true);
    expect(matchesRoute(`/workspace/simulations/${ID}?x=1`, WORKSPACE_ROUTES)).toBe(true);
    expect(contourForPath('/workspace/simulations/new')).toBe('workspace');
    expect(workspaceUrl.run('a b')).toBe('/workspace/simulations/a%20b');
    expect(workspaceUrl.newRun()).toBe('/workspace/simulations/new');
    expect(workspaceUrl.newRun(new URLSearchParams({ kind: 'treated' }))).toBe('/workspace/simulations/new?kind=treated');
    expect(legacyRedirect('/workspace/simulations/new')).toBeNull();
    expect(CONSOLE_ROUTES).toContain('/console');
    for (const p of CONSOLE_ROUTES) expect(p.startsWith('/console')).toBe(true);
    expect(CONSOLE_ROUTES).toHaveLength(Object.keys(ROUTES).length - WORKSPACE_ROUTES.length);
  });

  it('адреса с параметрами строятся по шаблонам консоли', () => {
    expect(consoleUrl.run(ID)).toBe(`/console/simulation/runs/${ID}`);
    expect(consoleUrl.model(ID)).toBe(`/console/infrastructure/models/${ID}`);
    expect(consoleUrl.compare()).toBe('/console/simulation/compare');
    expect(consoleUrl.compare({ baseline: 'a', treated: 'b' })).toBe('/console/simulation/compare?baseline=a&treated=b');
    for (const u of [consoleUrl.run(ID), consoleUrl.model(ID), consoleUrl.compare({ baseline: 'a', treated: 'b' })]) expect(matchesRoute(u, CONSOLE_ROUTES)).toBe(true);
  });
});
