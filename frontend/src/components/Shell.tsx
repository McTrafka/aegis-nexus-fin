// Общий каркас обоих контуров: статус сервера, пользователь и роль, переключатель контуров,
// хлебные крошки. Навигация и бренд задаются отдельными layout (WorkspaceLayout, ConsoleLayout).

import { Suspense, useEffect, useRef } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router';
import { useAuth } from '../auth/AuthProvider';
import { useReady, useVersion } from '../api/queries';
import { readyState } from '../lib/health';
import { roleLabel } from '../lib/labels';
import { breadcrumbs, consoleAvailable, CONTOUR, pageTitle, visibleSections, type NavSection } from '../navigation';
import { ROUTES, type Contour } from '../routes';
import { useTitleDetailValue } from '../lib/titleDetail';
import { FlushLink, FlushNavLink } from './FlushLink';
import { Icon } from './Icon';
import { Spinner } from './ui';
import { LangSwitch } from './LangSwitch';
import { t } from '../i18n/core';

/** Состояние сервера понятными словами; технические детали — в подсказке. */
const SERVER_TEXT = {
  ok: () => t('shell.ok'),
  warn: () => t('shell.serverWarn'),
  error: () => t('shell.serverError'),
  muted: () => t('shell.serverChecking'),
} as const;

function ServerHealth() {
  const ready = useReady();
  const version = useVersion();
  const st = readyState(ready);
  const tech = [`API: ${st.text}`, ready.data ? `database: ${ready.data.database}` : '', version.data ? `backend ${version.data.version}` : '']
    .filter(Boolean)
    .join(' · ');
  return (
    <div className="api-health" title={tech}>
      <span className={`dot dot--${st.tone}`} aria-hidden="true" />
      <span>{t('shell.server', { state: SERVER_TEXT[st.tone]() })}</span>
    </div>
  );
}

function initials(name: string) {
  const parts = name.split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || '?';
}

function UserMenu() {
  const { user, roles, logout } = useAuth();
  const navigate = useNavigate();
  const name = user?.username || t('shell.user');
  const roleText = roles.length ? roles.map(roleLabel).join(', ') : t('shell.noRole');
  return (
    <details className="user-menu">
      <summary aria-label={t('shell.userAria', { name })}>
        <span className="user-menu__who" aria-hidden="true">
          <span className="user-menu__login">{name}</span>
          <span className="user-menu__role">{roleText}</span>
        </span>
        <span className="avatar" aria-hidden="true">{initials(name)}</span>
        <Icon name="chevronDown" size={18} />
      </summary>
      <div className="user-menu__panel">
        <div>
          <div className="user-menu__name">{name}</div>
          <div className="muted small">{roleText}</div>
        </div>
        <button
          type="button"
          className="btn btn--block"
          onClick={async () => {
            await logout().catch(() => undefined);
            navigate('/login', { replace: true });
          }}
        >
          {t('shell.logout')}
        </button>
      </div>
    </details>
  );
}

/**
 * Явный переключатель контуров. Переход — клиентский (без перезагрузки), поэтому сессия и кэш
 * запросов сохраняются. Если роли недоступен ни один раздел консоли, ссылки «Техническая консоль»
 * нет; при этом «Рабочая панель» остаётся всегда — в том числе когда пользователь попал в консоль
 * по закладке, старому или прямому адресу, — чтобы у него был видимый выход.
 */
export function ContourSwitch({ current }: { current: Contour }) {
  const { can } = useAuth();
  const consoleOk = consoleAvailable(can);
  const contours = (['workspace', 'console'] as const).filter((c) => c === 'workspace' || consoleOk || c === current);
  return (
    <nav className="contour-switch" aria-label={t('shell.contourSwitch')}>
      {contours.map((c) => {
        const cls = `contour-switch__link ${c === current ? 'contour-switch__link--current' : ''}`;
        const body = (
          <>
            <Icon name={c === 'workspace' ? 'home' : 'cpu'} size={18} />
            <span>{CONTOUR[c].label}</span>
          </>
        );
        // консоль без доступных разделов — только отметка текущего контура, не ссылка
        if (c === 'console' && !consoleOk) {
          return (
            <span key={c} className={cls} aria-current="true">
              {body}
            </span>
          );
        }
        return (
          <FlushLink key={c} to={CONTOUR[c].home} className={cls} aria-current={c === current ? 'true' : undefined}>
            {body}
          </FlushLink>
        );
      })}
    </nav>
  );
}

function Breadcrumbs() {
  const { pathname } = useLocation();
  const { can } = useAuth();
  // список запусков живёт в консоли: ссылка на него — только если роли консоль и журнал доступны
  const runsHref = consoleAvailable(can) && can('GET /api/v1/simulation-runs') ? ROUTES.runs : null;
  const crumbs = breadcrumbs(pathname, { runsHref });
  if (!crumbs.length) return null;
  return (
    <nav className="crumbs" aria-label={t('shell.breadcrumbs')}>
      <ol>
        {crumbs.map((c, i) => (
          <li key={`${i}-${c.label}`}>
            {c.to ? <FlushLink to={c.to}>{c.label}</FlushLink> : c.plain ? <span>{c.label}</span> : <span aria-current="page">{c.label}</span>}
          </li>
        ))}
      </ol>
    </nav>
  );
}

/** Каркас контура: бренд, переключатель, навигация, статус сервера, верхняя строка, содержимое. */
export function Shell({ contour, nav, navLabel }: { contour: Contour; nav: NavSection[]; navLabel: string }) {
  const { can } = useAuth();
  const sections = visibleSections(nav, can);
  const c = CONTOUR[contour];
  const { pathname } = useLocation();
  const firstRender = useRef(true);
  // Заголовок вкладки по маршруту; после смены маршрута фокус — на главный заголовок страницы.
  const detail = useTitleDetailValue();
  useEffect(() => {
    document.title = pageTitle(pathname, detail);
  }, [pathname, detail]);
  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    const raf = requestAnimationFrame(() => {
      const h1 = document.querySelector<HTMLElement>('#main h1');
      if (h1) {
        h1.tabIndex = -1;
        h1.focus({ preventScroll: false });
      }
    });
    return () => cancelAnimationFrame(raf);
  }, [pathname]);
  return (
    <div className={`shell shell--${contour}`} data-contour={contour}>
      <a
        href="#main"
        className="skip-link"
        onClick={(e) => {
          // фокус переносится явно: hash-переход в SPA не гарантирует фокус на <main>
          e.preventDefault();
          document.getElementById('main')?.focus();
        }}
      >
        {t('shell.skipToContent')}
      </a>
      <aside className="sidebar" aria-label={t('shell.sidebarNav', { contour: c.label.toLowerCase() })}>
        <FlushLink to={c.home} className="brand" aria-label={`${c.title} — ${c.label}`}>
          <img src="/favicon.svg" alt="" width={36} height={36} />
          <span aria-hidden="true">
            <span className="brand__name">{c.title}</span>
            <span className="brand__sub">{c.label}</span>
          </span>
        </FlushLink>
        <ContourSwitch current={contour} />
        <nav className="nav" aria-label={navLabel}>
          {sections.map((n) => (
            <FlushNavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => `nav-link ${isActive ? 'nav-link--active' : ''}`}>
              <Icon name={n.icon} size={22} />
              <span className="nav-link__text">
                <span className="nav-link__label">{n.label}</span>
                <span className="nav-link__desc"><span className="sr-only"> — </span>{n.description}</span>
              </span>
            </FlushNavLink>
          ))}
        </nav>
        <div className="sidebar__foot">
          <ServerHealth />
        </div>
      </aside>
      <div className="main-col">
        <header className="topbar">
          <div className="topbar__context">
            <Breadcrumbs />
          </div>
          <div className="topbar__actions">
            <LangSwitch />
            <UserMenu />
          </div>
        </header>
        <main id="main" className="content" tabIndex={-1}>
          {/* flushSync у ссылок меню: страница меняется сразу, а не в фоновом переходе React,
              который при частых обновлениях держал прежний экран (или «не найдено») 2–3 с. */}
          <Suspense fallback={<Spinner label={t('shell.pageLoading')} />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  );
}
