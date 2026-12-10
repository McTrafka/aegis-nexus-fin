import { describe, expect, it } from 'vitest';
import type { UserSummary } from './api/types';
import { can, type Operation } from './auth/rbac';
import {
  breadcrumbs,
  CONSOLE_MODULES,
  CONSOLE_NAV,
  consoleAvailable,
  section,
  sectionForPath,
  visibleItems,
  visibleModules,
  visibleSections,
  WORKSPACE_NAV,
} from './navigation';
import { CONSOLE_ROUTES, matchesRoute, WORKSPACE_ROUTES } from './routes';

type Role = UserSummary['roles'][number];
const user = (role: Role): UserSummary => ({ id: '00000000-0000-4000-8000-000000000001', username: 'u', roles: [role] });
const canAs = (role: Role) => (op: Operation) => can(user(role), op);
const links = (nav: typeof CONSOLE_NAV) => nav.flatMap((s) => [s.to, ...(s.items ?? []).map((i) => i.to)]);
const ids = (role: Role) => visibleSections(CONSOLE_NAV, canAs(role)).map((s) => s.id);
const moduleIds = (role: Role) => visibleModules(canAs(role)).map((m) => m.id);

describe('две независимые навигации', () => {
  it('рабочая панель: обзор, новый запуск моделирования и риски, без будущих и пустых разделов', () => {
    expect(WORKSPACE_NAV.map((s) => s.label)).toEqual(['Обзор', 'Инфраструктура', 'Новый запуск', 'История запусков', 'Риски']);
    expect(WORKSPACE_NAV.find((s) => s.id === 'infrastructure')).toMatchObject({ to: '/workspace/infrastructure', description: 'Цифровая модель и связи' });
    expect(WORKSPACE_NAV.find((s) => s.id === 'risks')).toMatchObject({ to: '/workspace/risks', description: 'Оценки и меры реагирования' });
    expect(WORKSPACE_NAV.every((s) => !s.items?.length)).toBe(true);
  });

  it('ссылки рабочей панели ведут только на работающие страницы рабочей панели', () => {
    for (const p of links(WORKSPACE_NAV)) expect(matchesRoute(p, WORKSPACE_ROUTES), p).toBe(true);
  });

  it('консоль: каталог и пять технических разделов', () => {
    expect(CONSOLE_NAV.map((s) => s.label)).toEqual(['Модули', 'Инфраструктура и модели', 'Моделирование', 'Риски и реагирование', 'Система']);
    for (const s of CONSOLE_NAV) expect(s.description.length).toBeGreaterThan(5);
    for (const p of links(CONSOLE_NAV)) expect(matchesRoute(p, CONSOLE_ROUTES), p).toBe(true);
  });

  it('декларации не пересекаются', () => {
    expect(WORKSPACE_NAV).not.toBe(CONSOLE_NAV);
    const ws = new Set(links(WORKSPACE_NAV));
    for (const p of links(CONSOLE_NAV)) expect(ws.has(p)).toBe(false);
  });

  it('каталог консоли: пять модулей, каждая страница консоли ровно в одном модуле', () => {
    expect(CONSOLE_MODULES.map((m) => m.title)).toEqual(['Инфраструктура и модели', 'Моделирование', 'Риски и реагирование', 'Данные и ML', 'Система']);
    const inModules = CONSOLE_MODULES.flatMap((m) => m.items.map((i) => i.to));
    expect(new Set(inModules).size).toBe(inModules.length);
    const pages = new Set(links(CONSOLE_NAV.filter((s) => s.id !== 'home')));
    expect(new Set(inModules)).toEqual(pages);
  });

  it('подразделы технических страниц берутся из консоли', () => {
    expect(section('simulation').items?.[0].to).toBe('/console/simulation');
    expect(() => section('overview')).toThrow();
  });
});

describe('фильтрация по правам (матрица backend через can)', () => {
  it('администратор видит все разделы, подразделы и модули', () => {
    const c = canAs('Admin');
    expect(visibleSections(CONSOLE_NAV, c)).toHaveLength(CONSOLE_NAV.length);
    for (const s of CONSOLE_NAV) expect(visibleItems(s, c)).toHaveLength(s.items?.length ?? 0);
    expect(moduleIds('Admin')).toEqual(['assets', 'simulation', 'risks', 'data', 'system']);
    expect(visibleSections(WORKSPACE_NAV, c).map((s) => s.id)).toEqual(['overview', 'infrastructure', 'new-run', 'runs', 'risks']);
  });

  it('рабочая панель: «Новый запуск» — только ролям с правом POST /simulation-runs, «Риски» — с правом чтения рисков', () => {
    expect(visibleSections(WORKSPACE_NAV, canAs('Analyst')).map((s) => s.id)).toEqual(['overview', 'infrastructure', 'new-run', 'runs', 'risks']);
    expect(visibleSections(WORKSPACE_NAV, canAs('Viewer')).map((s) => s.id)).toEqual(['overview', 'infrastructure', 'runs', 'risks']);
    expect(visibleSections(WORKSPACE_NAV, canAs('Modeler')).map((s) => s.id)).toEqual(['overview', 'infrastructure', 'risks']);
    // пользователь без ролей: ни инфраструктуры, ни рисков
    expect(visibleSections(WORKSPACE_NAV, () => false).map((s) => s.id)).toEqual(['overview']);
  });

  it('роль моделирования: инфраструктура, риски, система; без моделирования атак и данных ML', () => {
    expect(ids('Modeler')).toEqual(['home', 'assets', 'risks', 'settings']);
    expect(visibleItems(section('risks'), canAs('Modeler')).map((i) => i.to)).toEqual(['/console/risks']);
    expect(visibleItems(section('assets'), canAs('Modeler')).map((i) => i.to)).toContain('/console/infrastructure/import');
    expect(moduleIds('Modeler')).toEqual(['assets', 'risks', 'system']);
  });

  it('наблюдатель: без импорта и сравнения (нет прав на операции)', () => {
    const c = canAs('Viewer');
    expect(ids('Viewer')).toEqual(['home', 'assets', 'simulation', 'risks', 'settings']);
    expect(visibleItems(section('assets'), c).map((i) => i.to)).not.toContain('/console/infrastructure/import');
    const sim = visibleItems(section('simulation'), c).map((i) => i.to);
    expect(sim).not.toContain('/console/simulation/compare');
    expect(sim).toContain('/console/simulation/runs');
    const assets = visibleModules(c).find((m) => m.id === 'assets')!;
    expect(assets.items.map((i) => i.to)).toEqual(['/console/infrastructure', '/console/infrastructure/models']);
    expect(moduleIds('Viewer')).toEqual(['assets', 'simulation', 'risks', 'data', 'system']);
  });

  it('аналитик рисков: моделирование, риски и данные ML; без импорта инфраструктуры', () => {
    const c = canAs('Analyst');
    expect(ids('Analyst')).toEqual(['home', 'assets', 'simulation', 'risks', 'settings']);
    expect(visibleItems(section('assets'), c).map((i) => i.to)).not.toContain('/console/infrastructure/import');
    expect(visibleItems(section('simulation'), c).map((i) => i.to)).toContain('/console/simulation/compare');
  });

  it('переход в консоль скрыт, если роли недоступен ни один раздел консоли', () => {
    expect(consoleAvailable(() => false)).toBe(false);
    expect(visibleModules(() => false)).toEqual([]);
    for (const r of ['Admin', 'Modeler', 'Analyst', 'Viewer'] as Role[]) expect(consoleAvailable(canAs(r))).toBe(true);
  });

  it('пользователь без ролей видит только разделы, которые backend разрешает любой сессии', () => {
    const none = (op: Operation) => can({ id: 'x', username: 'x', roles: [] }, op);
    expect(visibleSections(CONSOLE_NAV, none).map((s) => s.id)).toEqual(['home', 'assets', 'settings']);
  });
});

describe('раздел и хлебные крошки по адресу', () => {
  it('раздел — самый длинный совпадающий префикс внутри контура', () => {
    expect(sectionForPath(WORKSPACE_NAV, '/workspace')?.id).toBe('overview');
    expect(sectionForPath(CONSOLE_NAV, '/console')?.id).toBe('home');
    expect(sectionForPath(CONSOLE_NAV, '/console/infrastructure/models/abc')?.id).toBe('assets');
    expect(sectionForPath(CONSOLE_NAV, '/console/simulation/runs/abc')?.id).toBe('simulation');
    expect(sectionForPath(CONSOLE_NAV, '/console/risks/datasets')?.id).toBe('risks');
    expect(sectionForPath(CONSOLE_NAV, '/console/unknown')).toBeUndefined();
  });

  it('учитывают контур, раздел и подраздел', () => {
    expect(breadcrumbs('/workspace')).toEqual([{ label: 'Рабочая панель' }]);
    expect(breadcrumbs('/workspace/simulations/new')).toEqual([{ label: 'Рабочая панель', to: '/workspace' }, { label: 'Новый запуск' }]);
    expect(breadcrumbs('/workspace/simulations/abc12345-0000')).toEqual([
      { label: 'Рабочая панель', to: '/workspace' },
      { label: 'Запуски', plain: true },
      { label: 'Запуск abc12345', detail: true },
    ]);
    expect(breadcrumbs('/workspace/simulations/abc12345-0000', { runsHref: '/console/simulation/runs' })[1]).toEqual({ label: 'Запуски', to: '/console/simulation/runs' });
    expect(breadcrumbs('/workspace/simulations')).toEqual([{ label: 'Рабочая панель', to: '/workspace' }, { label: 'История запусков' }]);
    expect(breadcrumbs('/workspace/simulations/abc12345-0000', { runsHref: '/workspace/simulations' })[1]).toEqual({ label: 'Запуски', to: '/workspace/simulations' });
    expect(breadcrumbs('/console')).toEqual([{ label: 'Техническая консоль' }]);
    expect(breadcrumbs('/console/simulation')).toEqual([{ label: 'Техническая консоль', to: '/console' }, { label: 'Моделирование' }]);
    expect(breadcrumbs('/console/simulation/runs')).toEqual([
      { label: 'Техническая консоль', to: '/console' },
      { label: 'Моделирование', to: '/console/simulation' },
      { label: 'Запуски' },
    ]);
    // вложенная страница: последняя крошка ведёт к списку
    expect(breadcrumbs('/console/simulation/runs/abc').at(-1)).toEqual({ label: 'Запуски', to: '/console/simulation/runs' });
    expect(breadcrumbs('/console/settings')).toEqual([{ label: 'Техническая консоль', to: '/console' }, { label: 'Система' }]);
    expect(breadcrumbs('/console/nope')).toEqual([{ label: 'Техническая консоль', to: '/console' }]);
    expect(breadcrumbs('/login')).toEqual([]);
  });
});
