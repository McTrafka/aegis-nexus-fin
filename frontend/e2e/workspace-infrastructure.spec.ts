import { expect, test, type Page, type Route } from '@playwright/test';
import { DATASET_SOURCE_SHA, M, mockApi, type MockOptions, type MockUser } from './mockApi';

// Рабочая панель: цифровая модель инфраструктуры (/workspace/infrastructure) — главный экран.
// Обзор → «Открыть цифровую модель», карта и паспорт актива, последствия отказа, запуск
// моделирования для выбранной модели, загрузка инфраструктуры через консоль, роли, загрузка,
// ошибки и пустые состояния, отсутствие изменяющих запросов, мобильная навигация 390 px.
// Скриншоты — test-results/ux-screens/infra-*.png (артефакт CI ux-screens).

const DIR = 'test-results/ux-screens';
const MUTATING = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;
const URL_ = '/workspace/infrastructure';
const nav = (pg: Page) => pg.getByRole('navigation', { name: 'Разделы рабочей панели' });
const passport = (pg: Page) => pg.getByTestId('asset-passport');
const node = (pg: Page, name: string) => pg.getByRole('group', { name: 'Схема зависимостей активов' }).getByRole('button', { name: new RegExp(`^${name},`) });
const overflow = async (pg: Page) => Number(await pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth'));
const visibleMain = async (pg: Page) => String(await pg.evaluate("document.querySelector('#main').innerText"));

async function open(pg: Page, url: string, opts: MockOptions & { as?: MockUser } = {}, before?: (pg: Page) => Promise<void>) {
  const mock = await mockApi(pg, { loggedIn: true, ...opts });
  if (before) await before(pg);
  const requests: string[] = [];
  pg.on('request', (r) => {
    const u = new URL(r.url());
    if (u.pathname.startsWith('/api/')) requests.push(`${r.method()} ${u.pathname}`);
  });
  await pg.goto(url);
  return { ...mock, requests, mutating: () => requests.filter((r) => MUTATING.has(r.split(' ')[0])) };
}

const problem = (status: number) => (r: Route) =>
  r.fulfill({ status, contentType: 'application/problem+json', body: JSON.stringify({ status, title: status === 403 ? 'Permission denied' : 'Service Unavailable', code: status === 403 ? 'auth.forbidden' : 'service.unavailable', correlation_id: `corr-${status}` }) });

test('1. Обзор → «Открыть цифровую модель» → карта, паспорт и последствия отказа', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  const { mutating, violations, requests } = await open(pg, '/workspace');
  // навигация Рабочей панели: Обзор → Инфраструктура → Новый запуск → Риски
  await expect(nav(pg).getByRole('link').locator('.nav-link__label')).toHaveText(['Обзор', 'Инфраструктура', 'Новый запуск', 'История запусков', 'Риски']);
  // основное действие обзора — открыть цифровую модель; «Новый запуск» — второстепенное
  const primary = pg.getByTestId('overview-open-model');
  await expect(primary).toHaveText(/Открыть цифровую модель/);
  await expect(primary).toHaveClass(/btn--accent/);
  await expect(pg.locator('.page-header__actions').getByRole('link', { name: /Новый запуск/ })).not.toHaveClass(/btn--accent/);
  await primary.click();
  await expect(pg).toHaveURL(/\/workspace\/infrastructure$/);
  await expect(pg.getByRole('heading', { level: 1, name: 'Цифровая модель инфраструктуры' })).toBeVisible();
  await expect(nav(pg).getByRole('link', { name: /^Инфраструктура/ })).toHaveClass(/nav-link--active/);
  await expect(pg.getByRole('navigation', { name: 'Расположение' }).getByRole('listitem')).toHaveText(['Рабочая панель', 'Инфраструктура']);

  // только опубликованные модели
  const select = pg.getByLabel('Модель');
  await expect(select.locator('option')).toHaveText(['Core Banking · v3']);
  // сводка: 8 активов, 4 критических, 8 связей
  const kpis = pg.getByTestId('infra-kpis');
  await expect(kpis).toContainText('Активы');
  await expect(kpis.locator('.kpi').nth(0)).toContainText('8');
  await expect(kpis.locator('.kpi').nth(1)).toContainText('4');
  await expect(kpis.locator('.kpi').nth(2)).toContainText('8');

  // по умолчанию — критический актив с наибольшими последствиями
  await expect(pg.getByTestId('asset-name')).toHaveText('Межсетевой экран');
  await expect(node(pg, 'Межсетевой экран')).toHaveAttribute('aria-pressed', 'true');
  await expect(pg.getByTestId('asset-impact')).toHaveText(/^Потенциально затрагиваемых активов: 5\. /);
  await expect(passport(pg)).toContainText('Критический');
  await pg.screenshot({ path: `${DIR}/infra-1440.png`, fullPage: true });

  // выбор актива на карте
  await node(pg, 'ERP').click();
  await expect(pg).toHaveURL(/asset=/);
  await expect(pg.getByTestId('asset-name')).toHaveText('ERP');
  await expect(passport(pg)).toContainText('Приложение');
  await expect(passport(pg).locator('.linked-assets').first()).toContainText('Active Directory — управление и доступ');
  await expect(passport(pg).locator('.linked-assets').first()).toContainText('База данных — получает данные');
  await expect(pg.getByTestId('asset-impact')).toContainText('не распространяется');
  // переход по связи из паспорта
  await passport(pg).getByRole('button', { name: 'Active Directory' }).click();
  await expect(pg.getByTestId('asset-name')).toHaveText('Active Directory');
  await expect(pg.getByTestId('asset-impact')).toHaveText('Потенциально затрагиваемых активов: 2. По связям зависимостей, без учёта вероятностей и сценария: Почтовый шлюз, ERP.');
  // клавиатура: актив выбирается Enter
  await node(pg, 'База данных').focus();
  await pg.keyboard.press('Enter');
  await expect(pg.getByTestId('asset-name')).toHaveText('База данных');
  await pg.evaluate('window.scrollTo(0, 0)');
  await pg.screenshot({ path: `${DIR}/infra-asset-1440.png`, fullPage: true });

  // пользовательская страница: без редактирования, заглушек «нет в API», UUID и административных деталей
  const text = await visibleMain(pg);
  expect(text).not.toMatch(UUID);
  for (const s of ['Добавить актив', 'Управление моделью', 'Нет в паспорте', 'нет в API', 'API 0.13', 'Без владельца', 'Требуют проверки', 'draft', 'validating', 'Ключ']) {
    expect(text, s).not.toContain(s);
  }
  await expect(pg.locator('#main form, #main input:not([type="checkbox"]), #main textarea')).toHaveCount(0);
  // запросы: только чтение моделей, состава и связей
  expect(requests.filter((r) => r.includes(M))).toEqual(expect.arrayContaining([`GET /api/v1/models/${M}/components`, `GET /api/v1/models/${M}/dependencies`]));
  expect(mutating()).toEqual([]);
  expect(violations).toEqual([]);
});

test('1a. Паспорт актива показывает источник: внешний набор и sha256 файла (issue #83)', async ({ page: pg }) => {
  const { mutating, violations, requests } = await open(pg, URL_);
  await node(pg, 'База данных').click();
  await expect(pg.getByTestId('asset-name')).toHaveText('База данных');
  const source = pg.getByTestId('asset-source');
  await expect(source.getByTestId('asset-source-dataset')).toContainText('Внешний набор данных, проверенный для модели инфраструктуры');
  await expect(source.getByTestId('asset-source-dataset')).toContainText('проверено');
  await expect(source.getByTestId('asset-source-sha')).toHaveText(`${DATASET_SOURCE_SHA.slice(0, 8)}…${DATASET_SOURCE_SHA.slice(-4)}`);
  await expect(source.getByTestId('asset-source-sha')).toHaveAttribute('title', DATASET_SOURCE_SHA);
  await node(pg, 'ERP').click();
  await expect(pg.getByTestId('asset-name')).toHaveText('ERP');
  await expect(source.getByTestId('asset-source-other')).toContainText('ручной ввод');
  await expect(source.getByTestId('asset-source-dataset')).toHaveCount(0);
  expect(await visibleMain(pg)).not.toMatch(UUID);
  expect(requests.some((r) => r.endsWith('/provenance'))).toBe(true);
  expect(mutating()).toEqual([]);
  expect(violations).toEqual([]);
});

test('2. «Запустить моделирование» открывает мастер с выбранной моделью; «Загрузить инфраструктуру» — импорт консоли', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  const { mutating } = await open(pg, URL_);
  const imp = pg.getByTestId('infra-import');
  await expect(imp).toHaveText(/Загрузить инфраструктуру/);
  await expect(imp).toHaveAttribute('href', '/console/infrastructure/import');
  const launch = pg.getByTestId('infra-launch');
  await expect(launch).toHaveAttribute('href', `/workspace/simulations/new?model=${M}`);
  await launch.click();
  await expect(pg).toHaveURL(new RegExp(`/workspace/simulations/new\\?model=${M}$`));
  await expect(pg.locator('.wizard').getByRole('button', { name: /^Core Banking · v3/ })).toHaveAttribute('aria-pressed', 'true');
  // назад и в импорт: та же сессия, страница консоли
  await pg.goBack();
  await pg.getByTestId('infra-import').click();
  await expect(pg).toHaveURL(/\/console\/infrastructure\/import$/);
  await expect(pg.locator('.shell[data-contour="console"]')).toBeVisible();
  expect(mutating()).toEqual([]);
});

test.describe('3. роли', () => {
  const cases: Array<{ as: MockUser; launch: boolean; imp: boolean }> = [
    { as: 'analyst-only', launch: true, imp: false },
    { as: 'modeler-only', launch: false, imp: true },
    { as: 'viewer-only', launch: false, imp: false },
  ];
  for (const c of cases) {
    test(`${c.as}: карта доступна, запуск ${c.launch ? 'есть' : 'нет'}, загрузка ${c.imp ? 'есть' : 'нет'}`, async ({ page: pg }) => {
      await pg.setViewportSize({ width: 1440, height: 900 });
      const { mutating, violations } = await open(pg, URL_, { as: c.as });
      await expect(nav(pg).getByRole('link', { name: /^Инфраструктура/ })).toBeVisible();
      await expect(pg.getByTestId('asset-name')).toHaveText('Межсетевой экран');
      await expect(pg.getByTestId('infra-launch')).toHaveCount(c.launch ? 1 : 0);
      await expect(pg.getByTestId('infra-import')).toHaveCount(c.imp ? 1 : 0);
      if (c.as === 'viewer-only') await pg.screenshot({ path: `${DIR}/infra-viewer-1440.png`, fullPage: true });
      expect(mutating()).toEqual([]);
      expect(violations).toEqual([]);
    });
  }

  test('без ролей: страница объясняет, состав не запрашивается, действий нет', async ({ page: pg }) => {
    // список моделей по матрице backend доступен любому вошедшему (GET /models без прав), поэтому
    // пункт навигации есть; прочитать модель роль не может — страница объясняет это без запросов состава
    const { requests, mutating } = await open(pg, URL_, { as: 'roleless-user' });
    await expect(pg.getByText(/Модели инфраструктуры недоступны вашей роли/)).toBeVisible();
    await expect(pg.getByTestId('infra-launch')).toHaveCount(0);
    await expect(pg.getByTestId('infra-import')).toHaveCount(0);
    expect(requests.filter((r) => r.includes('/components') || r.includes('/dependencies'))).toEqual([]);
    expect(mutating()).toEqual([]);
  });
});

test('4. загрузка: понятное состояние, затем данные', async ({ page: pg }) => {
  let release: () => void = () => {};
  const gate = new Promise<void>((r) => { release = r; });
  await open(pg, URL_, {}, async (p) => {
    await p.route((u) => u.pathname === `/api/v1/models/${M}/components`, async (route) => { await gate; await route.fallback(); });
  });
  await expect(pg.getByText('Загрузка активов и связей…')).toBeVisible();
  release();
  await expect(pg.getByTestId('asset-name')).toHaveText('Межсетевой экран');
});

test('5. ошибка состава: источник назван, «Повторить» загружает карту', async ({ page: pg }) => {
  let failing = true;
  await open(pg, URL_, {}, async (p) => {
    await p.route((u) => u.pathname === `/api/v1/models/${M}/components`, (route) => (failing ? problem(503)(route) : route.fallback()));
  });
  const err = pg.getByTestId('infra-error');
  await expect(err).toContainText('Не удалось загрузить активы модели');
  await expect(err).toContainText('corr-503');
  await pg.screenshot({ path: `${DIR}/infra-error-1440.png`, fullPage: true });
  failing = false;
  await err.getByRole('button', { name: 'Повторить' }).click();
  await expect(pg.getByTestId('asset-name')).toHaveText('Межсетевой экран');
});

test('6. 403 на связи: «недоступно роли», а не сбой', async ({ page: pg }) => {
  await open(pg, URL_, {}, async (p) => {
    await p.route((u) => u.pathname === `/api/v1/models/${M}/dependencies`, problem(403));
  });
  await expect(pg.getByText('Состав модели недоступен вашей роли.')).toBeVisible();
  await expect(pg.getByTestId('infra-error')).toHaveCount(0);
});

test('7. ошибка списка моделей и пустой список', async ({ page: pg }) => {
  await open(pg, URL_, {}, async (p) => {
    await p.route((u) => u.pathname === '/api/v1/models', problem(503));
  });
  await expect(pg.getByRole('button', { name: 'Повторить' })).toBeVisible();
  await expect(pg.getByTestId('asset-passport')).toHaveCount(0);

  const pg2 = await pg.context().newPage();
  await mockApi(pg2, { loggedIn: true });
  await pg2.route((u) => u.pathname === '/api/v1/models', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0 }) }));
  await pg2.goto(URL_);
  await expect(pg2.getByTestId('infra-empty')).toContainText('Опубликованной модели инфраструктуры пока нет');
  await expect(pg2.getByTestId('infra-empty')).toContainText('Загрузите инфраструктуру в Технической консоли');
  await expect(pg2.getByTestId('infra-launch')).toHaveCount(0);
  await pg2.screenshot({ path: `${DIR}/infra-empty-1440.png`, fullPage: true });
});

test('8. мобильные 390×844: все пять пунктов навигации видны целиком, без прокрутки', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 390, height: 844 });
  await open(pg, '/workspace');
  const links = nav(pg).getByRole('link');
  await expect(links).toHaveCount(5);
  const box = await nav(pg).evaluate((n) => ({ sw: n.scrollWidth, cw: n.clientWidth }));
  expect(box.sw).toBeLessThanOrEqual(box.cw);
  for (const l of await links.all()) {
    await expect(l).toBeVisible();
    const b = (await l.boundingBox())!;
    expect(b.x).toBeGreaterThanOrEqual(0);
    expect(b.x + b.width).toBeLessThanOrEqual(390);
    // подпись целиком и в одну строку: не обрезана многоточием и не перенесена посреди слова
    const label = await l.locator('.nav-link__label').evaluate((e) => {
      // e2e компилируется без DOM-типов: getComputedStyle берётся из globalThis с явным типом
      const cs = (globalThis as unknown as { getComputedStyle: (x: unknown) => { lineHeight: string; fontSize: string } }).getComputedStyle(e);
      const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.3;
      return { clipped: e.scrollWidth > e.clientWidth + 1, lines: Math.round(e.getBoundingClientRect().height / lh) };
    });
    expect(label, await l.innerText()).toEqual({ clipped: false, lines: 1 });
  }
  expect(await overflow(pg)).toBeLessThanOrEqual(0);
  await pg.screenshot({ path: `${DIR}/infra-nav-390.png`, fullPage: false });

  await nav(pg).getByRole('link', { name: /^Инфраструктура/ }).click();
  await expect(pg.getByTestId('asset-name')).toHaveText('Межсетевой экран');
  expect(await overflow(pg)).toBeLessThanOrEqual(0);
  await pg.screenshot({ path: `${DIR}/infra-390.png`, fullPage: true });
});

test('9. адаптивность 1440/1366/1024: без горизонтальной прокрутки', async ({ page: pg }) => {
  await open(pg, URL_);
  for (const [w, h] of [[1440, 900], [1366, 768], [1024, 768]]) {
    await pg.setViewportSize({ width: w, height: h });
    await expect(pg.getByTestId('asset-name')).toBeVisible();
    expect(await overflow(pg), `${w}`).toBeLessThanOrEqual(0);
  }
});
