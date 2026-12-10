import type { ReactNode } from 'react';
import { createBrowserRouter, Navigate, Outlet, RouterProvider, useLocation } from 'react-router';
import { AuthProvider, useAuth } from './auth/AuthProvider';
import { SubNav } from './components/blocks';
import { ConsoleLayout } from './layouts/ConsoleLayout';
import { WorkspaceLayout } from './layouts/WorkspaceLayout';
import { LEGACY_ROUTE_PATTERNS, legacyRedirect, ROUTES } from './routes';
import type { NavItem } from './navigation';
import { Spinner } from './components/ui';
import { ToastProvider } from './components/Toast';
import { LoginPage } from './pages/LoginPage';
import { OverviewPage } from './pages/OverviewPage';
import { WorkspaceInfrastructurePage } from './pages/WorkspaceInfrastructurePage';
import { WorkspaceDependenciesPage } from './pages/WorkspaceDependenciesPage';
import { NewSimulationPage } from './pages/NewSimulationPage';
import { SimulationRunPage } from './pages/SimulationRunPage';
import { WorkspaceRisksPage } from './pages/WorkspaceRisksPage';
import { WorkspaceRunsPage } from './pages/WorkspaceRunsPage';
import { WorkspaceRiskPage } from './pages/WorkspaceRiskPage';
import { ConsoleHomePage } from './pages/ConsoleHomePage';
import { INFRA_NAV, InfrastructurePage } from './pages/InfrastructurePage';
import { ModelsPage } from './pages/ModelsPage';
import { ModelDetailPage } from './pages/ModelDetailPage';
import { ImportPage } from './pages/ImportPage';
import { SIM_NAV, SimulationPage } from './pages/SimulationPage';
import { RunsPage } from './pages/RunsPage';
import { RunDetailPage } from './pages/RunDetailPage';
import { ComparePage } from './pages/ComparePage';
import { ParameterSetsPage, ScenariosPage } from './pages/CatalogPage';
import { ControlsPage } from './pages/ControlsPage';
import { RISK_NAV, RisksPage } from './pages/RisksPage';
import { ExternalDatasetsPage } from './pages/ExternalDatasetsPage';
import { SettingsPage } from './pages/SettingsPage';
import { NotFoundPage } from './pages/NotFoundPage';
import { t, useLang, type MsgKey } from './i18n/core';

function RequireAuth() {
  const { state } = useAuth();
  const loc = useLocation();
  if (state === 'loading') {
    return (
      <div className="fullscreen-center">
        <Spinner label={t('shell.sessionCheck')} />
      </div>
    );
  }
  if (state === 'anonymous') {
    // полный адрес, включая hash: после входа пользователь возвращается ровно туда, куда шёл
    const next = encodeURIComponent(loc.pathname + loc.search + loc.hash);
    return <Navigate to={`/login?next=${next}`} replace />;
  }
  return <Outlet />;
}

function Root() {
  // Смена языка перемонтирует страницы: тексты, вычисленные при рендере, обновляются,
  // а сессия (AuthProvider) и кэш запросов сохраняются.
  const lang = useLang();
  return (
    <AuthProvider>
      <ToastProvider>
        <Outlet key={lang} />
      </ToastProvider>
    </AuthProvider>
  );
}

/** Подстраница раздела: подразделы сверху, затем содержимое. */
function Section({ nav, labelKey, children }: { nav: NavItem[]; labelKey: MsgKey; children: ReactNode }) {
  return (
    <>
      <SubNav items={nav} label={t(labelKey)} />
      {children}
    </>
  );
}
const infra = (el: ReactNode) => <Section nav={INFRA_NAV} labelKey="shell.subnavInfra">{el}</Section>;
const risk = (el: ReactNode) => <Section nav={RISK_NAV} labelKey="shell.subnavRisk">{el}</Section>;
const sim = (el: ReactNode) => <Section nav={SIM_NAV} labelKey="shell.subnavSim">{el}</Section>;

/** Старые адреса (до разделения на контуры) → консоль; ID, вложенный путь, query и hash сохраняются. */
function LegacyRedirect() {
  const loc = useLocation();
  return <Navigate to={legacyRedirect(loc.pathname, loc.search, loc.hash) ?? ROUTES.workspace} replace />;
}

const router = createBrowserRouter([
  {
    element: <Root />,
    children: [
      { path: '/login', element: <LoginPage /> },
      // старые адреса перенаправляются до проверки сессии: next= после входа — уже канонический
      ...LEGACY_ROUTE_PATTERNS.map((path) => ({ path, element: <LegacyRedirect /> })),
      {
        element: <RequireAuth />,
        children: [
          { index: true, element: <Navigate to={ROUTES.workspace} replace /> },
          {
            element: <WorkspaceLayout />,
            children: [
              { path: ROUTES.workspace, element: <OverviewPage /> },
              { path: ROUTES.workspaceInfrastructure, element: <WorkspaceInfrastructurePage /> },
              { path: ROUTES.workspaceDependencies, element: <WorkspaceDependenciesPage /> },
              { path: ROUTES.workspaceRuns, element: <WorkspaceRunsPage /> },
              { path: ROUTES.workspaceNewRun, element: <NewSimulationPage /> },
              { path: ROUTES.workspaceRun, element: <SimulationRunPage /> },
              { path: ROUTES.workspaceRisks, element: <WorkspaceRisksPage /> },
              { path: ROUTES.workspaceRisk, element: <WorkspaceRiskPage /> },
              // будущие сценарии рабочей панели; пока — честное «нет такой страницы»
              { path: `${ROUTES.workspace}/*`, element: <NotFoundPage /> },
              { path: '*', element: <NotFoundPage /> },
            ],
          },
          {
            element: <ConsoleLayout />,
            children: [
              { path: ROUTES.console, element: <ConsoleHomePage /> },
              { path: ROUTES.infrastructure, element: <InfrastructurePage /> },
              { path: ROUTES.models, element: infra(<ModelsPage />) },
              { path: ROUTES.model, element: infra(<ModelDetailPage />) },
              { path: ROUTES.import, element: infra(<ImportPage />) },
              { path: ROUTES.simulation, element: <SimulationPage /> },
              { path: ROUTES.runs, element: sim(<RunsPage />) },
              { path: ROUTES.run, element: sim(<RunDetailPage />) },
              { path: ROUTES.compare, element: sim(<ComparePage />) },
              { path: ROUTES.scenarios, element: sim(<ScenariosPage />) },
              { path: ROUTES.parameters, element: sim(<ParameterSetsPage />) },
              { path: ROUTES.controls, element: sim(<ControlsPage />) },
              { path: ROUTES.risks, element: risk(<RisksPage />) },
              { path: ROUTES.datasets, element: risk(<ExternalDatasetsPage />) },
              { path: ROUTES.settings, element: <SettingsPage /> },
              { path: `${ROUTES.console}/*`, element: <NotFoundPage /> },
            ],
          },
        ],
      },
    ],
  },
]);

export function App() {
  return <RouterProvider router={router} />;
}
