// Информационная архитектура: две независимые декларации навигации — Рабочая панель
// (WORKSPACE_NAV) и Техническая консоль (CONSOLE_NAV). Общие только типы и функции
// RBAC-фильтрации. Адреса берутся из src/routes.ts.
//
// `requires` — операции API, хотя бы одна из которых должна быть разрешена роли
// (по матрице backend, contract/permissions.json, через can(...)). Если роль не может
// прочитать данные раздела, ссылка на него не показывается; прямой URL по-прежнему
// защищён сервером (HTTP 403).

import type { Operation } from './auth/rbac';
import type { IconName } from './components/Icon';
import { t } from './i18n/core';
import { contourForPath, ROUTES, type Contour } from './routes';

export interface NavItem {
  to: string;
  label: string;
  end?: boolean;
  requires?: Operation[];
}

export interface NavSection {
  id: string;
  to: string;
  label: string;
  /** Назначение раздела одной фразой — показывается под названием. */
  description: string;
  icon: IconName;
  end?: boolean;
  requires?: Operation[];
  items?: NavItem[];
}

/** Рабочая панель: только реально работающие страницы (обзор, инфраструктура, запуск моделирования, риски). */
export const WORKSPACE_NAV: NavSection[] = [
  {
    id: 'overview',
    to: ROUTES.workspace,
    get label() { return t('common.navOverview'); },
    get description() { return t('common.navOverviewDesc'); },
    icon: 'home',
    end: true,
  },
  {
    id: 'infrastructure',
    to: ROUTES.workspaceInfrastructure,
    get label() { return t('common.navInfra'); },
    get description() { return t('common.navInfraDesc'); },
    icon: 'layers',
    // список моделей доступен любой роли; состав опубликованной модели — по объектным правилам backend
    requires: ['GET /api/v1/models'],
  },
  {
    id: 'new-run',
    to: ROUTES.workspaceNewRun,
    get label() { return t('common.navNewRun'); },
    get description() { return t('common.navNewRunDesc'); },
    icon: 'play',
    end: true,
    // раздел — мастер запуска; без права на запуск ссылка не показывается (страница объясняет почему)
    requires: ['POST /api/v1/simulation-runs'],
  },
  {
    id: 'runs',
    to: ROUTES.workspaceRuns,
    get label() { return t('common.navRunHistory'); },
    get description() { return t('common.navRunHistoryDesc'); },
    icon: 'clock',
    end: true,
    // история запусков читает GET /simulation-runs; без права ссылка не показывается
    requires: ['GET /api/v1/simulation-runs'],
  },
  {
    id: 'risks',
    to: ROUTES.workspaceRisks,
    get label() { return t('common.navRisks'); },
    get description() { return t('common.navRisksDesc'); },
    icon: 'shield',
    // список и карточка читают реестр рисков; без права чтения ссылка не показывается
    requires: ['GET /api/v1/risks'],
  },
];

/** Техническая консоль: существующие технические страницы. */
export const CONSOLE_NAV: NavSection[] = [
  {
    id: 'home',
    to: ROUTES.console,
    get label() { return t('common.navModules'); },
    get description() { return t('common.navModulesDesc'); },
    icon: 'building',
    end: true,
  },
  {
    id: 'assets',
    to: ROUTES.infrastructure,
    get label() { return t('common.navInfraModels'); },
    get description() { return t('common.navInfraModelsDesc'); },
    icon: 'layers',
    requires: ['GET /api/v1/models'],
    items: [
      { to: ROUTES.infrastructure, get label() { return t('common.navAssetMap'); }, end: true, requires: ['GET /api/v1/models'] },
      { to: ROUTES.models, get label() { return t('common.navModels'); }, requires: ['GET /api/v1/models'] },
      { to: ROUTES.import, get label() { return t('common.navImport'); }, requires: ['POST /api/v1/imports'] },
    ],
  },
  {
    id: 'simulation',
    to: ROUTES.simulation,
    get label() { return t('common.navSimulation'); },
    get description() { return t('common.navSimulationDesc'); },
    icon: 'target',
    requires: ['GET /api/v1/scenarios', 'GET /api/v1/simulation-runs'],
    items: [
      { to: ROUTES.simulation, get label() { return t('common.navNewRun'); }, end: true, requires: ['GET /api/v1/scenarios'] },
      { to: ROUTES.runs, get label() { return t('common.navRuns'); }, requires: ['GET /api/v1/simulation-runs'] },
      { to: ROUTES.compare, get label() { return t('common.navCompare'); }, requires: ['POST /api/v1/simulation-comparisons'] },
      { to: ROUTES.scenarios, get label() { return t('common.navScenarios'); }, requires: ['GET /api/v1/scenarios'] },
      { to: ROUTES.parameters, get label() { return t('common.navParameters'); }, requires: ['GET /api/v1/parameter-sets'] },
      { to: ROUTES.controls, get label() { return t('common.navControls'); }, requires: ['GET /api/v1/control-sets'] },
    ],
  },
  {
    id: 'risks',
    to: ROUTES.risks,
    get label() { return t('common.navRisksTreatment'); },
    get description() { return t('common.navRisksTreatmentDesc'); },
    icon: 'shield',
    requires: ['GET /api/v1/risks', 'GET /api/v1/ml/external-datasets/uploads'],
    items: [
      { to: ROUTES.risks, get label() { return t('common.navRiskRegister'); }, end: true, requires: ['GET /api/v1/risks'] },
      { to: ROUTES.datasets, get label() { return t('common.navExternalData'); }, requires: ['GET /api/v1/ml/external-datasets/uploads'] },
    ],
  },
  {
    id: 'settings',
    to: ROUTES.settings,
    get label() { return t('common.navSystem'); },
    get description() { return t('common.navSystemDesc'); },
    icon: 'settings',
    requires: ['GET /api/v1/simulation-capabilities'],
  },
];

export interface ConsoleModule {
  id: 'assets' | 'simulation' | 'risks' | 'data' | 'system';
  title: string;
  description: string;
  icon: IconName;
  items: NavItem[];
}

/**
 * Пункт консоли по адресу — модули каталога ссылаются только на существующие пункты CONSOLE_NAV.
 * Подпись вычисляется при обращении (геттер), чтобы следовать выбранному языку.
 */
function consoleItem(to: string, label?: () => string): NavItem {
  for (const s of CONSOLE_NAV) {
    const item = s.items?.find((i) => i.to === to);
    const hit = item ?? (s.to === to && !s.items ? s : undefined);
    if (hit) {
      const out: NavItem = {
        to: hit.to,
        get label() {
          return label ? label() : hit.label;
        },
        requires: hit.requires,
      };
      if (item?.end !== undefined) out.end = item.end;
      return out;
    }
  }
  throw new Error(`console nav item not found: ${to}`);
}

/** Каталог главной страницы консоли: модули по задачам, без пересечений, покрывает все страницы. */
export const CONSOLE_MODULES: ConsoleModule[] = [
  {
    id: 'assets',
    get title() { return t('common.navInfraModels'); },
    get description() { return t('common.modInfraDesc'); },
    icon: 'layers',
    items: [consoleItem(ROUTES.infrastructure), consoleItem(ROUTES.models), consoleItem(ROUTES.import, () => t('common.navImportInfra'))],
  },
  {
    id: 'simulation',
    get title() { return t('common.navSimulation'); },
    get description() { return t('common.modSimDesc'); },
    icon: 'target',
    items: [ROUTES.simulation, ROUTES.runs, ROUTES.compare, ROUTES.scenarios, ROUTES.parameters, ROUTES.controls].map((to) => consoleItem(to)),
  },
  {
    id: 'risks',
    get title() { return t('common.navRisksTreatment'); },
    get description() { return t('common.modRisksDesc'); },
    icon: 'shield',
    items: [consoleItem(ROUTES.risks)],
  },
  {
    id: 'data',
    get title() { return t('common.modDataTitle'); },
    get description() { return t('common.modDataDesc'); },
    icon: 'database',
    items: [consoleItem(ROUTES.datasets, () => t('common.navExternalData'))],
  },
  {
    id: 'system',
    get title() { return t('common.navSystem'); },
    get description() { return t('common.modSystemDesc'); },
    icon: 'settings',
    items: [consoleItem(ROUTES.settings, () => t('common.navSystemSettings'))],
  },
];

type Can = (op: Operation) => boolean;

/** Доступно ли роли: без `requires` — всем аутентифицированным, иначе хотя бы одна операция. */
export function allowed(item: { requires?: Operation[] }, can: Can): boolean {
  return !item.requires?.length || item.requires.some((op) => can(op));
}

export function visibleSections(sections: NavSection[], can: Can): NavSection[] {
  return sections.filter((s) => allowed(s, can));
}

export function visibleItems(section: NavSection, can: Can): NavItem[] {
  return (section.items ?? []).filter((i) => allowed(i, can));
}

/** Модули каталога консоли с разрешёнными подразделами; модуль без доступных подразделов скрыт. */
export function visibleModules(can: Can): ConsoleModule[] {
  return CONSOLE_MODULES.map((m) => ({ ...m, items: m.items.filter((i) => allowed(i, can)) })).filter((m) => m.items.length > 0);
}

/** Переход в консоль показывается, только если роли доступен хотя бы один её раздел (кроме каталога). */
export function consoleAvailable(can: Can): boolean {
  return visibleSections(CONSOLE_NAV, can).some((s) => s.id !== 'home');
}

export const CONTOUR: Record<Contour, { title: string; label: string; home: string; nav: NavSection[] }> = {
  workspace: { title: 'AEGIS NEXUS', get label() { return t('common.contourWorkspace'); }, home: ROUTES.workspace, nav: WORKSPACE_NAV },
  console: { title: 'AEGIS Console', get label() { return t('common.contourConsole'); }, home: ROUTES.console, nav: CONSOLE_NAV },
};

const under = (pathname: string, to: string) => pathname === to || pathname.startsWith(`${to}/`);

/** Раздел для пути в навигации контура (самый длинный совпадающий префикс). */
export function sectionForPath(sections: NavSection[], pathname: string): NavSection | undefined {
  return sections.filter((s) => (s.end ? pathname === s.to : under(pathname, s.to))).sort((a, b) => b.to.length - a.to.length)[0];
}

export interface Crumb {
  label: string;
  to?: string;
  /** Промежуточная крошка без ссылки (раздела-списка в этом контуре нет): не отмечается как текущая страница. */
  plain?: boolean;
  /** Крошка-уточнение (конкретный запуск): в заголовок вкладки не входит, он берёт её из detail. */
  detail?: boolean;
}

const WORKSPACE_RUN_PATH = /^\/workspace\/simulations\/([^/]+)$/;

/**
 * Хлебные крошки: контур → раздел → подраздел. Крошка текущей страницы — без ссылки; на
 * вложенной странице (например, карточке запуска) последняя крошка ведёт к списку.
 * Подраздел, совпадающий с адресом раздела, не повторяется.
 */
export function breadcrumbs(pathname: string, opts: { runsHref?: string | null } = {}): Crumb[] {
  const contour = contourForPath(pathname);
  if (!contour) return [];
  const c = CONTOUR[contour];
  const out: Crumb[] = [{ label: c.label, to: c.home }];
  const sec = sectionForPath(c.nav, pathname);
  if (sec && sec.to !== c.home) {
    out.push({ label: sec.label, to: sec.to });
    const item = (sec.items ?? [])
      .filter((i) => i.to !== sec.to && under(pathname, i.to))
      .sort((a, b) => b.to.length - a.to.length)[0];
    if (item) out.push({ label: item.label, to: item.to });
  }
  // карточка запуска: Рабочая панель › Запуски › Запуск <id> (runsHref — история запусков рабочей панели, если она доступна)
  const run = WORKSPACE_RUN_PATH.exec(pathname);
  if (run && run[1] !== 'new') {
    out.push(opts.runsHref ? { label: t('common.crumbRuns'), to: opts.runsHref } : { label: t('common.crumbRuns'), plain: true });
    out.push({ label: t('common.runTitle', { id: run[1].slice(0, 8) }), detail: true });
  }
  return out.map((c) => (c.to === pathname ? { label: c.label } : c));
}

/** Раздел консоли по id — источник подразделов для навигации внутри технических страниц. */
export function section(id: string): NavSection {
  const s = CONSOLE_NAV.find((x) => x.id === id);
  if (!s) throw new Error(`console section not found: ${id}`);
  return s;
}

export const APP_TITLE = 'AEGIS NEXUS';

/** Заголовок вкладки: «<Раздел> · AEGIS NEXUS»; для вложенных страниц — «<Подраздел> · <Раздел> · …». */
export function pageTitle(pathname: string, detail?: string | null): string {
  const crumbs = breadcrumbs(pathname);
  if (!crumbs.length) return APP_TITLE;
  const shown = crumbs.filter((c) => !c.plain && !c.detail);
  const labels = shown.length > 1 ? shown.slice(1) : shown;
  const base = `${[...labels].reverse().map((c) => c.label).join(' · ')} · ${APP_TITLE}`;
  return detail ? `${detail} · ${base}` : base;
}
