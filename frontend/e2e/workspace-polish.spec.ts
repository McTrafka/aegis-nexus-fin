import { expect, test, type Page } from '@playwright/test';
import { B, CS, mockApi, NEW_RUN, T, type MockOptions } from './mockApi';

// Рабочая панель: доработки для показа жюри — мгновенная смена страницы, мастер запуска
// (единственный вариант, видимые кнопки шага, «Оба запуска»), карточка результата, обзор «до → после»,
// крупная карта инфраструктуры. Скриншоты — test-results/ux-screens/polish-*.png.

const DIR = 'test-results/ux-screens';
const nav = (pg: Page) => pg.getByRole('navigation', { name: 'Разделы рабочей панели' });
const wizardTitle = (pg: Page) => pg.locator('.wizard .card__title');
const choice = (pg: Page, name: RegExp | string) => pg.locator('.wizard').getByRole('button', { name });
const next = (pg: Page) => pg.getByRole('button', { name: /^Далее/ });
const overflow = async (pg: Page) => Number(await pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth'));

async function open(pg: Page, url: string, opts: MockOptions = {}) {
  const mock = await mockApi(pg, { loggedIn: true, ...opts });
  await pg.goto(url);
  return mock;
}

for (const size of [{ width: 1440, height: 900 }, { width: 1280, height: 800 }]) {
  test(`1. Меню: страница меняется сразу, «не найдено» не залипает (${size.width})`, async ({ page: pg }) => {
    await pg.setViewportSize(size);
    await open(pg, '/workspace/no-such-page');
    await expect(pg.getByRole('heading', { level: 1, name: 'Страница не найдена' })).toBeVisible();
    await nav(pg).getByRole('link', { name: /^Новый запуск/ }).click();
    // 1.5 с: прежнее поведение держало старый экран 2–3 с
    await expect(pg.getByRole('heading', { level: 1, name: 'Новый запуск моделирования' })).toBeVisible({ timeout: 1500 });
    await expect(pg.getByRole('heading', { level: 1, name: 'Страница не найдена' })).toHaveCount(0);
    await nav(pg).getByRole('link', { name: /^Риски/ }).click();
    await expect(pg.getByRole('heading', { level: 1, name: 'Риски' })).toBeVisible({ timeout: 1500 });
    await expect(pg.getByRole('heading', { level: 1, name: 'Новый запуск моделирования' })).toHaveCount(0);
    expect(await overflow(pg)).toBeLessThanOrEqual(0);
  });
}

test('2. Мастер: единственная модель выбрана сама, «Далее» видно без прокрутки', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  await open(pg, '/workspace/simulations/new');
  await expect(wizardTitle(pg)).toHaveText('Шаг 1 из 5. Модель инфраструктуры');
  await expect(choice(pg, /^Core Banking · v3/)).toHaveAttribute('aria-pressed', 'true');
  await expect(next(pg)).toBeInViewport();
  await next(pg).click();
  // единственный сценарий выбран вместе с моделью, набор параметров — вместе со сценарием
  await expect(wizardTitle(pg)).toHaveText('Шаг 2 из 5. Сценарий атаки');
  await expect(next(pg)).toBeInViewport();
  await pg.screenshot({ path: `${DIR}/polish-wizard-step2-1440.png`, fullPage: false });
});

test('3. Мастер: «Оба запуска — для сравнения» отправляет два согласованных запроса', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  const { runBodies } = await open(pg, '/workspace/simulations/new', { financial: true });
  await next(pg).click();
  await choice(pg, /^Фишинг и компрометация/).click();
  await next(pg).click();
  await next(pg).click();
  await expect(wizardTitle(pg)).toHaveText('Шаг 4 из 5. Меры защиты');
  await expect(pg.getByTestId('kind-both')).toContainText('Оба запуска — для сравнения');
  await pg.getByTestId('kind-both').click();
  await expect(choice(pg, /^EDR \+ резервирование · v1/)).toHaveAttribute('aria-pressed', 'true');
  await pg.screenshot({ path: `${DIR}/polish-wizard-both-1440.png` });
  await next(pg).click();
  await expect(pg.locator('.wizard .kv')).toContainText('Оба запуска');
  await pg.getByRole('button', { name: 'Запустить оба расчёта' }).click();
  await expect(pg).toHaveURL(new RegExp(`/workspace/simulations/${NEW_RUN}$`));
  expect(runBodies).toHaveLength(2);
  const [baseline, treated] = runBodies as Array<Record<string, unknown>>;
  expect(baseline.control_set_id).toBeUndefined();
  expect(treated.control_set_id).toBe(CS);
  const { control_set_id: _c, ...treatedRest } = treated;
  expect(baseline).toEqual(treatedRest);
});

test('4. Результат: карточка AI скрыта, если выключена на сервере; хлебные крошки; деньги первыми', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  await mockApi(pg, { loggedIn: true, financial: true });
  await pg.route('**/api/v1/simulation-capabilities', (r) =>
    r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ modes: ['deterministic', 'monte_carlo'], max_iterations: 5000, max_steps: 100, llm_explanation: { enabled: false } }) }),
  );
  await pg.goto(`/workspace/simulations/${T}`);
  await expect(pg.getByRole('heading', { level: 1, name: 'Результат моделирования' })).toBeVisible();
  await expect(pg.getByRole('heading', { name: 'Краткий вывод' })).toBeVisible();
  await expect(pg.getByTestId('explain-panel')).toHaveCount(0);
  await expect(pg.getByText('AI-объяснение выключено на сервере')).toHaveCount(0);
  await expect(pg.getByRole('navigation', { name: 'Расположение' }).getByRole('listitem')).toHaveText(['Рабочая панель', 'Запуски', `Запуск ${T.slice(0, 8)}`]);
  const first = pg.locator('.summary-list li').first();
  await expect(first).toContainText('₸');
  await expect(pg.getByRole('heading', { name: 'Экономика мер' })).toHaveCount(1);
  await expect(pg.getByText('нет данных')).toHaveCount(0);
  await expect(pg.getByText('synthetic warning')).toHaveCount(0);
  await pg.screenshot({ path: `${DIR}/polish-run-1440.png`, fullPage: true });
  // в консоли карточка остаётся (с пояснением)
  await pg.goto(`/console/simulation/runs/${B}`);
  await expect(pg.getByRole('heading', { level: 1 }).first()).toBeVisible();
});

test('5. Обзор: риски «до мер → после мер»', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  await open(pg, '/workspace');
  await expect(pg.getByRole('heading', { level: 1, name: 'Обзор' })).toBeVisible();
  await expect(pg.locator('.kpi', { hasText: 'Критические риски' })).toContainText(/до мер \d+ → после мер \d+/);
  await pg.screenshot({ path: `${DIR}/polish-overview-1440.png`, fullPage: true });
  expect(await overflow(pg)).toBeLessThanOrEqual(0);
});

for (const size of [{ width: 1440, height: 900 }, { width: 1280, height: 800 }]) {
  test(`6. Инфраструктура: карта крупная, читаемая, без горизонтальной прокрутки (${size.width})`, async ({ page: pg }) => {
    await pg.setViewportSize(size);
    await open(pg, '/workspace/infrastructure');
    const svg = pg.locator('.topology svg').first();
    await expect(svg).toBeVisible();
    const box = (await svg.boundingBox())!;
    expect(box.width).toBeGreaterThan(450);
    expect(box.height).toBeGreaterThan(200);
    await expect(pg.getByTestId('topology-expand')).toBeVisible();
    await expect(pg.getByTestId('asset-passport')).toBeVisible();
    await pg.screenshot({ path: `${DIR}/polish-infra-${size.width}.png`, fullPage: true });
    expect(await overflow(pg)).toBeLessThanOrEqual(0);
  });
}
