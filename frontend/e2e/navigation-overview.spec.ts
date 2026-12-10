import { expect, test, type Page, type Route } from '@playwright/test';
import { B, M, mockApi, RISK } from './mockApi';

// Presentation & UX Readiness: навигация консоли (назначение разделов, роли, старые адреса)
// и обзор рабочей панели (только серверные данные, внимание, рабочий путь, ошибки и пустота).

const sidebar = (pg: Page) => pg.getByRole('navigation', { name: 'Разделы рабочей панели' });
const consoleNav = (pg: Page) => pg.getByRole('navigation', { name: 'Разделы консоли' });

test('навигация консоли объясняет разделы и ведёт к ним с клавиатуры', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true });
  await pg.goto('/console');
  const nav = consoleNav(pg);
  for (const [name, desc] of [
    ['Модули', 'Каталог консоли'],
    ['Инфраструктура и модели', 'Карта, модели, импорт'],
    ['Моделирование', 'Сценарии, запуски, сравнение'],
    ['Риски и реагирование', 'Реестр рисков, данные для ML'],
    ['Система', 'Состояние, версии, доступ'],
  ]) {
    await expect(nav.getByRole('link', { name: new RegExp(`^${name}\\s*—\\s*${desc}$`) })).toBeVisible();
  }
  await expect(nav.getByRole('link', { name: /^Модули/ })).toHaveAttribute('aria-current', 'page');

  // skip-link → основное содержимое
  await pg.keyboard.press('Tab');
  await expect(pg.getByRole('link', { name: 'К содержимому' })).toBeFocused();

  // переход по разделу с клавиатуры; верхняя строка показывает контур и раздел
  await nav.getByRole('link', { name: /^Моделирование/ }).focus();
  await pg.keyboard.press('Enter');
  await expect(pg).toHaveURL(/\/console\/simulation$/);
  await expect(pg.getByRole('navigation', { name: 'Расположение' }).getByRole('listitem')).toHaveText(['Техническая консоль', 'Моделирование']);
  const sub = pg.getByRole('navigation', { name: 'Подразделы: моделирование атак' });
  for (const l of ['Новый запуск', 'Запуски', 'Сравнение с мерами защиты', 'Сценарии', 'Параметры моделирования', 'Меры защиты']) {
    await expect(sub.getByRole('link', { name: l, exact: true })).toBeVisible();
  }
  await sub.getByRole('link', { name: 'Запуски', exact: true }).click();
  await expect(pg).toHaveURL(/\/console\/simulation\/runs$/);
  await expect(nav.getByRole('link', { name: /^Моделирование/ })).toHaveClass(/nav-link--active/);
  expect(violations).toEqual([]);
});

test('старые адреса продолжают работать', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  for (const [from, to] of [
    ['/models', /\/console\/infrastructure\/models$/],
    [`/models/${M}`, new RegExp(`/console/infrastructure/models/${M}$`)],
    ['/runs', /\/console\/simulation\/runs$/],
    [`/runs/${B}`, new RegExp(`/console/simulation/runs/${B}$`)],
    ['/runs/new', /\/console\/simulation$/],
    ['/compare', /\/console\/simulation\/compare$/],
    ['/scenarios', /\/console\/simulation\/scenarios$/],
    ['/parameters', /\/console\/simulation\/parameters$/],
    ['/controls', /\/console\/simulation\/controls$/],
    ['/ml', /\/console\/risks$/],
  ] as const) {
    await pg.goto(from);
    await expect(pg).toHaveURL(to);
  }
});

test('обзор: серверные данные, внимание и рабочий путь (администратор)', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true });
  await pg.goto('/workspace');
  await expect(pg.getByRole('heading', { level: 1, name: 'Обзор' })).toBeVisible();
  await expect(pg.getByText(/моделирует кибератаки на цифровой модели/)).toBeVisible();

  // KPI из сводки рисков, журнала запусков и реестра моделей
  await expect(pg.getByRole('link', { name: /Критические риски после мер\s*1/ })).toHaveAttribute('href', '/console/risks');
  await expect(pg.getByRole('link', { name: /Открытые меры реагирования\s*3/ })).toContainText('просрочено: 1');
  await expect(pg.getByRole('link', { name: /Запуски моделирования\s*3/ })).toContainText('с ошибкой: 1');
  await expect(pg.getByRole('link', { name: /Опубликованные модели\s*1/ })).toContainText('на проверке: 1');

  // требует внимания: критический риск без мер — первым
  const attention = pg.locator('section.card', { hasText: 'Требует внимания' });
  const rows = attention.locator('.attention__row');
  await expect(rows).toHaveCount(5);
  await expect(rows.first()).toContainText('RSK-001 · Остановка платежей при шифровании ERP');
  await expect(rows.first()).toContainText('Критично');
  await expect(attention).toContainText('Просрочены меры реагирования: 1');
  await expect(attention).toContainText('Моделирование завершилось ошибкой: Ransomware · v2');
  await expect(attention).toContainText('RSK-003 · Утечка клиентских данных через почту');
  await expect(attention).toContainText('Модель ждёт решения о публикации: Филиальная сеть · v1');
  // риск открывается в карточке Рабочей панели (не в консоли)
  await expect(rows.first()).not.toContainText('Открыть в консоли');
  await expect(rows.first()).toHaveAttribute('href', `/workspace/risks/${RISK.critical}`);
  await rows.first().click();
  await expect(pg).toHaveURL(new RegExp(`/workspace/risks/${RISK.critical}$`));
  await expect(pg.getByRole('heading', { level: 1, name: 'RSK-001 · Остановка платежей при шифровании ERP' })).toBeVisible();
  await pg.goBack();

  // рабочий путь: 5 шагов, все подтверждены данными сервера
  const steps = pg.locator('.workflow__step');
  await expect(steps).toHaveCount(5);
  await expect(pg.locator('.workflow__step--done')).toHaveCount(5);
  await expect(steps.nth(2)).toContainText('Завершено: 2 запуска');
  await expect(steps.nth(4)).toContainText('В реестре: 5 рисков · открытых мер: 3');

  // уровни рисков и последние запуски
  await expect(pg.getByRole('list', { name: 'Распределение рисков по текущему уровню' })).toContainText('не оценены');
  await expect(pg.locator('.runs-mini__row')).toHaveCount(3);

  // никаких внутренних кодов требований, версий API и «нет в API» на основном экране
  const main = pg.locator('#main');
  await expect(main).not.toContainText('нет в API');
  await expect(main).not.toContainText(/OVR \d|API 0\.\d|0\.13\.0/);
  await expect(main).not.toContainText(/Уровень защищённости|Индекс киберустойчивости/);
  expect(violations).toEqual([]);
});

test('обзор и навигация для наблюдателя: без недоступных действий', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true, as: 'viewer-only' });
  await pg.goto('/workspace');
  await expect(pg.getByText('Наблюдатель').first()).toBeVisible();
  const compare = pg.locator('.workflow__step').nth(3);
  await expect(compare).toContainText('Недоступно вашей роли');
  await expect(compare).toContainText('Выполняют: Администратор, Аналитик рисков');
  await expect(compare.getByRole('link')).toHaveCount(0);

  await pg.goto('/console/infrastructure');
  const sub = pg.getByRole('navigation', { name: 'Подразделы: активы и модели' });
  await expect(sub.getByRole('link', { name: 'Модели инфраструктуры' })).toBeVisible();
  await expect(sub.getByRole('link', { name: 'Импорт' })).toHaveCount(0);
});

test('обзор для роли моделирования: нет запросов, запрещённых роли', async ({ page: pg }) => {
  const { seen } = await mockApi(pg, { loggedIn: true, as: 'modeler-only' });
  await pg.goto('/workspace');
  await expect(pg.getByRole('heading', { level: 1, name: 'Обзор' })).toBeVisible();
  await pg.waitForLoadState('networkidle');
  // обзор, инфраструктура и риски (чтение моделей и реестра рисков разрешено), без нового запуска
  await expect(sidebar(pg).getByRole('link')).toHaveCount(3);
  await expect(sidebar(pg).getByRole('link', { name: /^Инфраструктура/ })).toBeVisible();
  await expect(sidebar(pg).getByRole('link', { name: /^Риски/ })).toBeVisible();
  await expect(pg.getByRole('heading', { name: 'Последние запуски' })).toHaveCount(0);
  await expect(pg.getByRole('link', { name: /Запуски моделирования/ })).toHaveCount(0);
  for (const op of ['GET /api/v1/simulation-runs', 'GET /api/v1/scenarios', 'GET /api/v1/control-sets']) expect(seen).not.toContain(op);
  // заметка о данных называет только реально запрошенные источники
  await pg.getByText('Какие данные показаны на этой странице').click();
  const note = pg.locator('.sources-note');
  await expect(note).toContainText('реестр рисков, сводка рисков, модели инфраструктуры');
  for (const t of ['журнал запусков', 'сценарии', 'наборы мер']) await expect(note).not.toContainText(t);
  expect(seen).toContain('GET /api/v1/risk-dashboard');
});

test('обзор: ошибка источника объясняется, остальные блоки работают', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.route((u) => u.pathname === '/api/v1/risk-dashboard', (r) =>
    r.fulfill({ status: 503, contentType: 'application/problem+json', body: JSON.stringify({ status: 503, title: 'Service Unavailable', correlation_id: 'corr-503' }) }),
  );
  await pg.goto('/workspace');
  const bands = pg.locator('section.card', { hasText: 'Риски по уровню' });
  // запрос повторяется дважды с паузой (src/main.tsx) — ждём дольше обычного
  await expect(bands.getByRole('alert')).toBeVisible({ timeout: 15_000 });
  await expect(bands.getByRole('button', { name: 'Повторить' })).toBeVisible();
  await expect(pg.getByRole('link', { name: /Опубликованные модели\s*1/ })).toBeVisible();
  await expect(pg.locator('.attention__row').first()).toContainText('RSK-001');
});

const fail503 = (r: Route) =>
  r.fulfill({ status: 503, contentType: 'application/problem+json', body: JSON.stringify({ status: 503, title: 'Service Unavailable', correlation_id: 'corr-503' }) });

test('обзор: отказ сценариев — шаг называет источник, повтор восстанавливает, остальное работает', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  const scenariosOnly = (u: URL) => u.pathname === '/api/v1/scenarios';
  await pg.route(scenariosOnly, fail503);
  await pg.goto('/workspace');
  const step = pg.locator('.workflow__step').nth(1);
  // запрос повторяется дважды с паузой (src/main.tsx) — после окончательной ошибки нет «Загрузка…»
  await expect(step).toContainText('Не удалось загрузить: сценарии', { timeout: 15_000 });
  await expect(step).toContainText('Нет данных');
  await expect(step).not.toContainText('Загрузка…');
  // остальные блоки обзора работают
  await expect(pg.getByRole('link', { name: /Критические риски после мер\s*1/ })).toBeVisible();
  await expect(pg.locator('.attention__row').first()).toContainText('RSK-001');
  await expect(pg.locator('.workflow__step').nth(0)).toContainText('Выполнено');
  await expect(pg.locator('.workflow__step').nth(3)).toContainText('Выполнено');
  // повторная попытка
  await pg.unroute(scenariosOnly);
  await step.getByRole('button', { name: 'Повторить' }).click();
  await expect(step).toContainText('Готово к запуску: 4 сценария');
  await expect(step).toContainText('Выполнено');
});

test('обзор: отказ наборов мер защиты — сравнение по запускам остаётся, источник назван', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.route((u) => u.pathname === '/api/v1/control-sets', fail503);
  await pg.goto('/workspace');
  const step = pg.locator('.workflow__step').nth(3);
  await expect(step).toContainText('Не удалось загрузить: наборы мер защиты', { timeout: 15_000 });
  await expect(step).toContainText('Есть сопоставимая пара запусков');
  await expect(step).toContainText('Выполнено');
  await expect(step.getByRole('button', { name: 'Повторить' })).toBeVisible();
  await expect(step.getByRole('link', { name: /Открыть сравнение/ })).toHaveAttribute('href', /^\/console\/simulation\/compare\?baseline=.+&treated=.+/);
});

test('обзор: пустой реестр рисков — понятное пустое состояние', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.route((u) => u.pathname === '/api/v1/risk-dashboard', (r) =>
    r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ total: 0, by_band: {}, by_status: {}, open_actions: 0, overdue_actions: 0 }) }),
  );
  await pg.route((u) => u.pathname === '/api/v1/risks', (r) =>
    r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0, limit: 200, offset: 0 }) }),
  );
  await pg.goto('/workspace');
  await expect(pg.getByText('Риски ещё не зарегистрированы.')).toBeVisible();
  const riskStep = pg.locator('.workflow__step').nth(4);
  await expect(riskStep).toContainText('Реестр рисков пуст');
  await expect(riskStep).toContainText('Следующий шаг');
  await expect(riskStep.getByRole('link', { name: /Реестр рисков/ })).toHaveAttribute('href', '/console/risks');
});

for (const vp of [
  { width: 1440, height: 900 },
  { width: 1366, height: 768 },
  { width: 1024, height: 768 },
  { width: 390, height: 844 },
]) {
  test(`обзор без горизонтальной прокрутки на ${vp.width}×${vp.height}`, async ({ page: pg }) => {
    await pg.setViewportSize(vp);
    await mockApi(pg, { loggedIn: true });
    await pg.goto('/workspace');
    await expect(pg.locator('.workflow__step')).toHaveCount(5);
    // e2e компилируется без DOM-типов — выражение передаётся строкой
    const overflow = Number(await pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth'));
    expect(overflow).toBeLessThanOrEqual(0);
    // рабочая панель администратора: обзор, инфраструктура, новый запуск, история запусков и риски, переключатель контуров
    await expect(sidebar(pg).getByRole('link')).toHaveCount(5);
    await expect(pg.getByRole('navigation', { name: 'Переключение контура' }).getByRole('link')).toHaveCount(2);
  });
}
