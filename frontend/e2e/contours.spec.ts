import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import { B, M, mockApi, T, XS, XSV } from './mockApi';

// Рабочая панель (/workspace) и Техническая консоль (/console) в одном приложении:
// разные layout и навигация, переключение без потери сессии, старые адреса, роли, адаптивность.

const switcher = (pg: Page) => pg.getByRole('navigation', { name: 'Переключение контура' });
const wsNav = (pg: Page) => pg.getByRole('navigation', { name: 'Разделы рабочей панели' });
const consoleNav = (pg: Page) => pg.getByRole('navigation', { name: 'Разделы консоли' });
const crumbs = (pg: Page) => pg.getByRole('navigation', { name: 'Расположение' });
const shell = (pg: Page, c: 'workspace' | 'console') => pg.locator(`.shell[data-contour="${c}"]`);
const count = (seen: string[], op: string) => seen.filter((s) => s === op).length;

test('1. корень перенаправляет в рабочую панель', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.goto('/');
  await expect(pg).toHaveURL(/\/workspace$/);
  await expect(pg.getByRole('heading', { level: 1, name: 'Обзор' })).toBeVisible();
});

test('2. рабочая панель и консоль: разные layout и навигация', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true });
  await pg.goto('/workspace');
  await expect(shell(pg, 'workspace')).toBeVisible();
  await expect(pg.getByRole('link', { name: 'AEGIS NEXUS — Рабочая панель' })).toBeVisible();
  await expect(wsNav(pg).getByRole('link')).toHaveCount(4);
  await expect(wsNav(pg).getByRole('link', { name: /^Инфраструктура/ })).toHaveAttribute('href', '/workspace/infrastructure');
  await expect(wsNav(pg).getByRole('link', { name: /^Новый запуск/ })).toHaveAttribute('href', '/workspace/simulations/new');
  await expect(wsNav(pg).getByRole('link', { name: /^Риски\s*—\s*Оценки и меры реагирования$/ })).toHaveAttribute('href', '/workspace/risks');
  await expect(wsNav(pg).getByRole('link', { name: /^Обзор/ })).toHaveAttribute('aria-current', 'page');
  await expect(consoleNav(pg)).toHaveCount(0);
  await expect(crumbs(pg)).toHaveText('Рабочая панель');
  // пользователь, роль и статус сервера
  await expect(pg.getByLabel('Пользователь a.kim')).toBeVisible();
  await expect(pg.getByText('Администратор').first()).toBeVisible();
  await expect(pg.getByText('Сервер: доступен')).toBeVisible();
  // переходы обзора в консоль подписаны и ведут на /console
  await expect(pg.getByRole('link', { name: /Критические риски/ })).toHaveAttribute('href', '/console/risks');
  await expect(pg.getByRole('link', { name: /Критические риски/ })).toContainText('Открыть в консоли');
  await expect(pg.getByRole('link', { name: /Все запуски/ })).toContainText('Открыть в консоли');
  await expect(pg.locator('.workflow__step').first()).toBeVisible();
  // ссылки обзора: техническая консоль либо страницы самой рабочей панели (инфраструктура, запуск, риски, карточка риска)
  for (const link of await pg.locator('#main a[href^="/"]').all()) {
    expect(await link.getAttribute('href')).toMatch(/^\/console\/|^\/workspace\/infrastructure$|^\/workspace\/simulations\/new$|^\/workspace\/risks(\/[0-9a-f-]+)?$|^\/workspace\/simulations\/[0-9a-f-]+$/);
  }
  await expect(pg.locator('#main a[href="/workspace/simulations/new"]').first()).not.toContainText('Открыть в консоли');

  await pg.goto('/console');
  await expect(shell(pg, 'console')).toBeVisible();
  await expect(shell(pg, 'workspace')).toHaveCount(0);
  await expect(pg.getByRole('link', { name: 'AEGIS Console — Техническая консоль' })).toBeVisible();
  await expect(wsNav(pg)).toHaveCount(0);
  for (const name of ['Модули', 'Инфраструктура и модели', 'Моделирование', 'Риски и реагирование', 'Система']) {
    await expect(consoleNav(pg).getByRole('link', { name: new RegExp(`^${name}`) })).toBeVisible();
  }
  await expect(pg.getByRole('heading', { level: 1, name: 'AEGIS Console' })).toBeVisible();
  const modules = pg.getByRole('list', { name: 'Модули консоли' });
  for (const t of ['Инфраструктура и модели', 'Моделирование', 'Риски и реагирование', 'Данные и ML', 'Система']) {
    await expect(modules.getByRole('heading', { level: 2, name: t })).toBeVisible();
  }

  // хлебные крошки учитывают контур, раздел и подраздел
  await consoleNav(pg).getByRole('link', { name: /^Моделирование/ }).click();
  await pg.getByRole('navigation', { name: 'Подразделы: моделирование атак' }).getByRole('link', { name: 'Запуски', exact: true }).click();
  await expect(pg).toHaveURL(/\/console\/simulation\/runs$/);
  await expect(crumbs(pg).getByRole('listitem')).toHaveText(['Техническая консоль', 'Моделирование', 'Запуски']);
  await expect(consoleNav(pg).getByRole('link', { name: /^Моделирование/ })).toHaveClass(/nav-link--active/);
  expect(violations).toEqual([]);
});

test('3. переключение контуров не сбрасывает сессию', async ({ page: pg }) => {
  const { seen } = await mockApi(pg, { loggedIn: true });
  await pg.goto('/workspace');
  await expect(pg.getByRole('heading', { level: 1, name: 'Обзор' })).toBeVisible();
  await expect(switcher(pg).getByRole('link', { name: 'Рабочая панель' })).toHaveAttribute('aria-current', 'true');
  // метка в window исчезла бы при перезагрузке страницы
  await pg.evaluate('window.__aegisMarker = 42');
  const meBefore = count(seen, 'GET /api/v1/auth/me');

  await switcher(pg).getByRole('link', { name: 'Техническая консоль' }).click();
  await expect(pg).toHaveURL(/\/console$/);
  await expect(switcher(pg).getByRole('link', { name: 'Техническая консоль' })).toHaveAttribute('aria-current', 'true');
  await expect(switcher(pg).getByRole('link', { name: 'Рабочая панель' })).not.toHaveAttribute('aria-current', /.*/);
  await consoleNav(pg).getByRole('link', { name: /^Моделирование/ }).click();
  await expect(pg).toHaveURL(/\/console\/simulation$/);

  await switcher(pg).getByRole('link', { name: 'Рабочая панель' }).click();
  await expect(pg).toHaveURL(/\/workspace$/);
  await expect(pg.getByRole('heading', { level: 1, name: 'Обзор' })).toBeVisible();
  expect(await pg.evaluate('window.__aegisMarker')).toBe(42);
  expect(count(seen, 'GET /api/v1/auth/me')).toBe(meBefore);
  expect(seen).not.toContain('POST /api/v1/auth/logout');
  expect(seen).not.toContain('POST /api/v1/auth/login');
  await expect(pg.getByLabel('Пользователь a.kim')).toBeVisible();
});

test('4. старые адреса открывают нужные страницы консоли', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  for (const [from, to, heading] of [
    ['/infrastructure', '/console/infrastructure', 'Инфраструктура компании'],
    ['/simulation', '/console/simulation', 'Моделирование кибератак'],
    ['/simulation/runs', '/console/simulation/runs', 'Запуски моделирования'],
    ['/runs', '/console/simulation/runs', 'Запуски моделирования'],
    ['/risks', '/console/risks', 'Риски и реагирование'],
    ['/ml', '/console/risks', 'Риски и реагирование'],
    ['/settings', '/console/settings', 'Настройки'],
    ['/models', '/console/infrastructure/models', null],
    ['/compare', '/console/simulation/compare', null],
    ['/scenarios', '/console/simulation/scenarios', null],
    ['/parameters', '/console/simulation/parameters', null],
    ['/controls', '/console/simulation/controls', null],
    ['/runs/new', '/console/simulation', 'Моделирование кибератак'],
  ] as const) {
    await pg.goto(from);
    await expect(pg, from).toHaveURL(new RegExp(`${to}$`));
    await expect(shell(pg, 'console')).toBeVisible();
    await expect(pg.getByRole('heading', { level: 1, ...(heading ? { name: heading } : {}) })).toBeVisible();
  }
});

test('5. ID, вложенный путь и query string сохраняются', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.goto(`/simulation/compare?baseline=${B}&treated=${T}`);
  await expect(pg).toHaveURL(new RegExp(`/console/simulation/compare\\?baseline=${B}&treated=${T}$`));
  await expect(pg.getByText('Относительное снижение')).toBeVisible();

  await pg.goto(`/runs/${B}?from=old`);
  await expect(pg).toHaveURL(new RegExp(`/console/simulation/runs/${B}\\?from=old$`));
  await expect(crumbs(pg).getByRole('link', { name: 'Запуски' })).toHaveAttribute('href', '/console/simulation/runs');

  await pg.goto(`/models/${M}`);
  await expect(pg).toHaveURL(new RegExp(`/console/infrastructure/models/${M}$`));

  await pg.goto(`/risks/datasets?asset=${XS}&version=${XSV}`);
  await expect(pg).toHaveURL(new RegExp(`/console/risks/datasets\\?asset=${XS}&version=${XSV}$`));

  // анонимный пользователь: после входа — канонический адрес консоли
  await pg.context().clearCookies();
  const page2 = await pg.context().newPage();
  await mockApi(page2);
  await page2.goto(`/runs/${B}?from=old`);
  await expect(page2).toHaveURL(/\/login\?next=/);
  expect(new URL(page2.url()).searchParams.get('next')).toBe(`/console/simulation/runs/${B}?from=old`);
});

test('6. администратор, моделирование и наблюдатель видят разрешённые разделы', async ({ page: pg }) => {
  const expected: Record<string, { nav: string[]; modules: string[]; hidden: string[] }> = {
    'a.kim': {
      nav: ['Модули', 'Инфраструктура и модели', 'Моделирование', 'Риски и реагирование', 'Система'],
      modules: ['Инфраструктура и модели', 'Моделирование', 'Риски и реагирование', 'Данные и ML', 'Система'],
      hidden: [],
    },
    'modeler-only': {
      nav: ['Модули', 'Инфраструктура и модели', 'Риски и реагирование', 'Система'],
      modules: ['Инфраструктура и модели', 'Риски и реагирование', 'Система'],
      hidden: ['Новый запуск', 'Внешние данные'],
    },
    'viewer-only': {
      nav: ['Модули', 'Инфраструктура и модели', 'Моделирование', 'Риски и реагирование', 'Система'],
      modules: ['Инфраструктура и модели', 'Моделирование', 'Риски и реагирование', 'Данные и ML', 'Система'],
      hidden: ['Импорт инфраструктуры', 'Сравнение с мерами защиты'],
    },
  };
  for (const [who, exp] of Object.entries(expected)) {
    const page = await pg.context().newPage();
    await mockApi(page, { loggedIn: true, as: who as 'a.kim' });
    await page.goto('/console');
    await expect(page.getByLabel(`Пользователь ${who}`)).toBeVisible();
    await expect(consoleNav(page).getByRole('link').locator('.nav-link__label')).toHaveText(exp.nav);
    await expect(page.getByRole('list', { name: 'Модули консоли' }).getByRole('heading', { level: 2 })).toHaveText(exp.modules);
    for (const h of exp.hidden) await expect(page.locator('#main').getByRole('link', { name: h })).toHaveCount(0);
    // переключатель доступен всем трём ролям
    await expect(switcher(page).getByRole('link')).toHaveCount(2);
    await page.close();
  }
});

test('7. прямой URL не обходит RBAC backend: сервер отвечает 403, раздел скрыт', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true, as: 'modeler-only' });
  let runRequests = 0;
  await pg.route((u) => u.pathname === '/api/v1/simulation-runs', (r) => {
    runRequests++;
    return r.fulfill({
      status: 403,
      contentType: 'application/problem+json',
      body: JSON.stringify({ status: 403, title: 'Forbidden', detail: 'Missing permission run:read', correlation_id: 'corr-403' }),
    });
  });
  await pg.goto('/console/simulation/runs');
  await expect(shell(pg, 'console')).toBeVisible();
  await expect(consoleNav(pg).getByRole('link', { name: /^Моделирование/ })).toHaveCount(0);
  await expect(pg.getByText('У вашей роли нет разрешения на эту операцию').first()).toBeVisible();
  await expect(pg.locator('#main').getByText(B.slice(0, 8))).toHaveCount(0);
  expect(runRequests).toBeGreaterThan(0);
});

for (const vp of [
  { width: 1440, height: 900 },
  { width: 1366, height: 768 },
  { width: 1024, height: 768 },
  { width: 390, height: 844 },
]) {
  test(`8. без горизонтального переполнения на ${vp.width}×${vp.height}, все пункты досягаемы`, async ({ page: pg }) => {
    await pg.setViewportSize(vp);
    await mockApi(pg, { loggedIn: true });
    for (const url of ['/workspace', '/console', '/console/simulation/runs', `/console/simulation/runs/${B}`, '/console/risks/datasets']) {
      await pg.goto(url);
      await expect(pg.getByRole('heading', { level: 1 }).first()).toBeVisible();
      await pg.waitForLoadState('networkidle');
      // e2e компилируется без DOM-типов — выражение передаётся строкой
      const overflow = Number(await pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth'));
      expect(overflow, url).toBeLessThanOrEqual(0);
      const nav = url === '/workspace' ? wsNav(pg) : consoleNav(pg);
      const items = [...(await switcher(pg).getByRole('link').all()), ...(await nav.getByRole('link').all())];
      // рабочая панель: переключатель (2) + Обзор, Инфраструктура, Новый запуск, История запусков, Риски
      expect(items.length).toBe(7);
      for (const l of items) {
        await l.scrollIntoViewIfNeeded();
        await expect(l).toBeInViewport();
      }
    }
  });
}

test('8a. подсказки графиков не расширяют страницу на 390×844 (ни активные, ни скрытые)', async ({ page: pg }) => {
  // Recharts держит tooltip в DOM и после ухода курсора (visibility: hidden), а при любом
  // перерендере заполняет его содержимым — скрытый блок шире графика давал горизонтальный скролл.
  await pg.setViewportSize({ width: 390, height: 844 });
  await mockApi(pg, { loggedIn: true });
  await pg.goto(`/console/simulation/runs/${B}`);
  await expect(pg.getByRole('heading', { level: 1 }).first()).toBeVisible();
  const overflow = async () => Number(await pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth'));
  const charts = pg.locator('figure.chart');
  await expect(charts.first()).toBeVisible();
  for (const fig of await charts.all()) {
    await fig.scrollIntoViewIfNeeded();
    const box = await fig.boundingBox();
    if (!box) continue;
    await pg.mouse.move(box.x + box.width / 2, box.y + box.height / 3);
    const label = await fig.getAttribute('aria-label');
    expect(await overflow(), `активная подсказка: ${label}`).toBeLessThanOrEqual(0);
    await pg.mouse.move(1, 1);
    expect(await overflow(), `скрытая подсказка: ${label}`).toBeLessThanOrEqual(0);
  }
});

test('9. клавиатура: skip-link, переключатель и разделы', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.goto('/workspace');
  await expect(pg.getByRole('heading', { level: 1, name: 'Обзор' })).toBeVisible();
  await pg.keyboard.press('Tab');
  const skip = pg.getByRole('link', { name: 'К содержимому' });
  await expect(skip).toBeFocused();
  await pg.keyboard.press('Enter');
  await expect(pg.locator('#main')).toBeFocused();

  // порядок: бренд → переключатель → разделы
  await pg.reload();
  await expect(pg.getByRole('heading', { level: 1, name: 'Обзор' })).toBeVisible();
  for (const name of ['К содержимому', 'AEGIS NEXUS — Рабочая панель', 'Рабочая панель', 'Техническая консоль']) {
    await pg.keyboard.press('Tab');
    await expect(pg.getByRole('link', { name, exact: true }).first()).toBeFocused();
  }
  await pg.keyboard.press('Enter');
  await expect(pg).toHaveURL(/\/console$/);
  await consoleNav(pg).getByRole('link', { name: /^Риски и реагирование/ }).focus();
  await pg.keyboard.press('Enter');
  await expect(pg).toHaveURL(/\/console\/risks$/);
  await expect(crumbs(pg).getByRole('listitem')).toHaveText(['Техническая консоль', 'Риски и реагирование']);
  // после смены маршрута фокус переходит на главный заголовок страницы (Shell)
  await expect(pg.locator('#main h1')).toBeFocused();
  // порядок разделов консоли с клавиатуры: Shift+Tab с «Риски и реагирование» ведёт на «Моделирование»
  await consoleNav(pg).getByRole('link', { name: /^Риски и реагирование/ }).focus();
  await pg.keyboard.press('Shift+Tab');
  await expect(consoleNav(pg).getByRole('link', { name: /^Моделирование/ })).toBeFocused();
});

test('10. production bundle не содержит mock-данных', () => {
  // сборка для e2e — та же, что выкладывается (webServer: npm run build); проверка — скриптом CI
  const out = execFileSync(process.execPath, [fileURLToPath(new URL('../scripts/check-dist-no-mocks.mjs', import.meta.url))], { encoding: 'utf8' });
  expect(out).toMatch(/dist чист/);
});

const fullPath = (pg: Page) => {
  const u = new URL(pg.url());
  return u.pathname + u.search + u.hash;
};

test('11. hash сохраняется через вход: старый URL → canonical → /login?next → исходный адрес', async ({ page: pg }) => {
  await mockApi(pg); // анонимный пользователь
  const canonical = `/console/simulation/compare?baseline=${B}&treated=${T}#delta`;
  await pg.goto(`/simulation/compare?baseline=${B}&treated=${T}#delta`);
  await expect(pg).toHaveURL(/\/login\?next=/);
  // next — канонический адрес консоли вместе с query и hash
  expect(new URL(pg.url()).searchParams.get('next')).toBe(canonical);
  await pg.getByLabel('Логин').fill('a.kim');
  await pg.getByLabel('Пароль').fill('secret');
  await pg.getByRole('button', { name: 'Войти' }).click();
  await expect.poll(() => fullPath(pg)).toBe(canonical);
  await expect(shell(pg, 'console')).toBeVisible();
});

test('12. пользователь без ролей: выход в рабочую панель есть всегда (прямой /console и старый URL)', async ({ page: pg }) => {
  // По матрице backend GET /models и GET /simulation-capabilities разрешены любому вошедшему
  // пользователю (permissions = []), поэтому даже без ролей у него есть разделы консоли
  // «Инфраструктура» и «Система». Случай «ни одного раздела консоли» проверяется unit-тестом
  // компонентов (src/components/contourSwitch.test.ts) — permissions backend не меняются.
  await mockApi(pg, { loggedIn: true, as: 'roleless-user' });

  await pg.goto('/workspace');
  await expect(shell(pg, 'workspace')).toBeVisible();
  await expect(switcher(pg).getByRole('link', { name: 'Рабочая панель' })).toHaveAttribute('aria-current', 'true');

  // прямой /console: видимая ссылка «Рабочая панель» ведёт на /workspace
  await pg.goto('/console');
  await expect(shell(pg, 'console')).toBeVisible();
  const back = switcher(pg).getByRole('link', { name: 'Рабочая панель' });
  await expect(back).toBeVisible();
  await expect(back).toHaveAttribute('href', '/workspace');
  await back.click();
  await expect(pg).toHaveURL(/\/workspace$/);

  // старый адрес → консоль (query и hash сохранены) → выход в рабочую панель остаётся
  await pg.goto('/risks?view=all#top');
  await expect.poll(() => fullPath(pg)).toBe('/console/risks?view=all#top');
  const back2 = switcher(pg).getByRole('link', { name: 'Рабочая панель' });
  await expect(back2).toBeVisible();
  await back2.click();
  await expect(pg).toHaveURL(/\/workspace$/);
});
