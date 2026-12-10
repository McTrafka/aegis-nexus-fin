import { expect, test, type Page } from '@playwright/test';
import { B, CS, M, RISK, T, mockApi } from './mockApi';

// FIN-1.0 (контракт 0.23.0): вкладка «Финансы» результата, ALE риска, ROSI сравнения,
// формы финансовых параметров. Данные — синтетические, суммы в тенге.

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;
const text = async (pg: Page) => (await pg.evaluate<string>('document.body.innerText')).replace(/ /g, ' ');

test('результат: вкладка «Финансы» — детерминированный ущерб, названия сервисов, флаги и пометки', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto(`/console/simulation/runs/${B}`);
  await pg.getByRole('tab', { name: 'Финансы' }).click();
  const panel = pg.getByTestId('fin-panel');
  await expect(panel).toBeVisible();
  const body = await text(pg);
  expect(body).toContain('9 250 000 ₸');
  expect(body).toContain('9 250 000,00 ₸');
  expect(body).toContain('2 250 000,00 ₸');
  await expect(panel.getByText('Учёт и расчёты (ERP)')).toBeVisible();
  await expect(panel.getByText('Корпоративная почта')).toBeVisible();
  await expect(pg.getByTestId('fin-synthetic')).toBeVisible();
  await expect(panel.getByText('RTO превышен')).toBeVisible();
  await expect(panel.getByText('не восстановлен к концу сценария — ущерб посчитан до горизонта моделирования')).toBeVisible();
  await expect(panel.getByText('нет параметров').first()).toBeVisible();
  await expect(panel.getByText('потеря данных: не рассчитывается').first()).toBeVisible();
  await expect(pg.getByTestId('fin-notes')).toContainText('ущерб при условии, что исходные отказы произошли');
  expect(body).not.toMatch(UUID);
  expect(api.violations).toEqual([]);
});

test('результат: Монте-Карло — среднее и квантили, доли', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto(`/console/simulation/runs/${T}`);
  await pg.getByRole('tab', { name: 'Финансы' }).click();
  await expect(pg.getByText('Ущерб: среднее')).toBeVisible();
  const body = await text(pg);
  expect(body).toContain('P95');
  expect(body).toContain('8 млн ₸');
  expect(body).toContain('7 000 000,00 ₸');
  expect(body).toContain('40 %');
  expect(body).toContain('в 5 % итераций');
});

test('результат без финансового блока: понятное сообщение', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.goto(`/console/simulation/runs/${B}`);
  await pg.getByRole('tab', { name: 'Финансы' }).click();
  await expect(pg.getByTestId('fin-absent')).toContainText('расчёт выполнен до появления финансового модуля');
});

test('риск: ALE в реестре и карточке, источник частоты', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto(`/workspace/risks/${RISK.critical}`);
  await expect(pg.getByTestId('risk-ale')).toContainText('9 250 000');
  await expect(pg.getByTestId('risk-freq')).toContainText('по шкале вероятности');
  await expect(pg.getByTestId('risk-fin-notes')).toContainText('Остаточный ALE считается с тем же ущербом');
  await pg.goto(`/workspace/risks/${RISK.high}`);
  await expect(pg.getByTestId('risk-freq')).toContainText('0,3 раза в год');
  await expect(pg.getByTestId('risk-freq')).toContainText('введена в оценке');
  await expect(pg.getByTestId('risk-ale-reduction')).toContainText('1 850 000');
  await pg.goto('/workspace/risks?view=all');
  await expect(pg.getByTestId('risk-row-ale').first()).toBeVisible();
  await pg.goto('/console/risks');
  await expect(pg.getByRole('columnheader', { name: 'ALE, ₸ в год' })).toBeVisible();
  await expect(pg.getByTestId('risk-ale-cell').first()).toContainText('млн');
  expect(api.violations).toEqual([]);
});

test('консоль: форма оценки предзаполняется последней оценкой риска', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto('/console/risks');
  await pg.getByRole('row', { name: /RSK-002/ }).getByRole('button', { name: 'Оценить' }).click();
  const form = pg.getByTestId('assessment-form');
  await expect(form.getByLabel('Вероятность (1–5)', { exact: true })).toHaveValue('4');
  await expect(form.getByLabel('Влияние (1–5)', { exact: true })).toHaveValue('4');
  await expect(form.getByLabel('Остаточная вероятность (1–5)')).toHaveValue('3');
  await expect(form.getByLabel('Остаточное влияние (1–5)')).toHaveValue('4');
  await expect(form.getByLabel('Обоснование')).toHaveValue('');
  expect(api.violations).toEqual([]);
});

test('консоль: форма оценки отправляет годовые частоты', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto('/console/risks');
  await pg.getByRole('row', { name: /RSK-003/ }).getByRole('button', { name: 'Оценить' }).click();
  const form = pg.getByTestId('assessment-form');
  await form.getByLabel('Годовая частота', { exact: true }).fill('0,3');
  await form.getByLabel('Остаточная годовая частота').fill('0,1');
  await form.getByRole('button', { name: 'Сохранить оценку' }).click();
  // остаточная частота без остаточной вероятности — ошибка, запрос не ушёл
  await expect(form.getByText('Остаточная частота требует остаточной вероятности.')).toBeVisible();
  expect(api.assessBodies).toHaveLength(0);
  await form.getByLabel('Остаточная вероятность (1–5)').selectOption('2');
  await form.getByLabel('Остаточное влияние (1–5)').selectOption('2');
  await form.getByRole('button', { name: 'Сохранить оценку' }).click();
  await expect.poll(() => api.assessBodies.length).toBe(1);
  expect(api.assessBodies[0]).toMatchObject({ likelihood: 3, impact: 3, residual_likelihood: 2, residual_impact: 2, annual_frequency: '0.3', residual_annual_frequency: '0.1' });
  expect(api.violations).toEqual([]);
});

test('сравнение: экономика мер, ROSI, окупаемость; частота из риска и вручную', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto(`/console/simulation/compare?baseline=${B}&treated=${T}`);
  await expect(pg.getByTestId('econ')).toBeVisible();
  // по умолчанию — 1 событие в год: не окупается за первый год и не покрывает обслуживание
  await expect(pg.getByTestId('econ-rosi')).toContainText('-65');
  await expect(pg.getByTestId('econ-payback')).toContainText('5,33 года');
  await expect(pg.getByTestId('econ-notes')).toContainText('Частота не задана — принято 1 событие в год.');
  await pg.getByLabel('Частота события для ALE и ROSI').selectOption('manual');
  const freq = pg.getByLabel('Событий в год');
  await freq.fill('3');
  // частота применяется по Enter/blur, а не на каждое нажатие
  expect(api.comparisonBodies.some((b) => 'annual_frequency' in b)).toBe(false);
  await freq.press('Enter');
  await expect(pg.getByTestId('econ-rosi')).toContainText('5');
  await expect(pg.getByTestId('econ-payback')).toContainText('0,94 года');
  expect(api.comparisonBodies.at(-1)).toMatchObject({ annual_frequency: '3' });
  expect(api.comparisonBodies.at(-1)).not.toHaveProperty('risk_id');
  await pg.getByLabel('Частота события для ALE и ROSI').selectOption('risk');
  await pg.getByLabel('Риск', { exact: true }).selectOption({ index: 1 });
  await expect.poll(() => api.comparisonBodies.at(-1)).toHaveProperty('risk_id');
  expect(api.comparisonBodies.at(-1)).not.toHaveProperty('annual_frequency');
  expect(api.violations).toEqual([]);
});

test('сравнение: ошибка частоты (риск без оценки) не стирает основное сравнение', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true, riskNotAssessed: true });
  await pg.goto(`/console/simulation/compare?baseline=${B}&treated=${T}`);
  await expect(pg.getByTestId('econ')).toBeVisible();
  await pg.getByLabel('Частота события для ALE и ROSI').selectOption('risk');
  await pg.getByLabel('Риск', { exact: true }).selectOption({ index: 1 });
  await expect(pg.getByTestId('freq-error')).toBeVisible();
  await expect(pg.getByText('Относительное снижение')).toBeVisible();
  await expect(pg.getByRole('heading', { name: 'Вклад компонентов: без мер и с мерами защиты' })).toBeVisible();
  await expect(pg.getByTestId('econ')).toHaveCount(0);
  expect(api.comparisonBodies.some((b) => 'risk_id' in b)).toBe(true);
});

test('сравнение без финансового блока: пояснение', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.goto(`/console/simulation/compare?baseline=${B}&treated=${T}`);
  await expect(pg.getByTestId('econ-absent')).toBeVisible();
});

test('параметры сервисов: сохранение по строке с expected_row_version', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto(`/console/infrastructure/models/${M}`);
  await pg.getByRole('tab', { name: /Бизнес-сервисы/ }).click();
  const rows = pg.getByTestId('svc-fin-row');
  await expect(rows).toHaveCount(2);
  await expect(rows.first().getByLabel(/Потеря выручки/)).toHaveValue('1500000.00');
  await rows.first().getByLabel(/Потеря выручки/).fill('1 800 000,50');
  await rows.first().getByRole('button', { name: 'Сохранить' }).click();
  await expect.poll(() => api.finPuts.length).toBe(1);
  expect(api.finPuts[0].body).toMatchObject({ revenue_loss_per_hour_kzt: '1800000.50', incident_fixed_cost_kzt: '2000000.00', is_synthetic: true, expected_row_version: 3 });
  // вторая строка без параметров: создаётся с expected_row_version = null
  await rows.nth(1).getByLabel(/Штраф/).fill('100000');
  await rows.nth(1).getByRole('button', { name: 'Сохранить' }).click();
  await expect.poll(() => api.finPuts.length).toBe(2);
  expect(api.finPuts[1].body).toMatchObject({ rto_breach_penalty_kzt: '100000', revenue_loss_per_hour_kzt: null, expected_row_version: null });
  expect(api.violations).toEqual([]);
});

test('параметры сервисов: неверная сумма не отправляется, 409 — понятное сообщение', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true, finConflict: true });
  await pg.goto(`/console/infrastructure/models/${M}`);
  await pg.getByRole('tab', { name: /Бизнес-сервисы/ }).click();
  const row = pg.getByTestId('svc-fin-row').first();
  await row.getByLabel(/Потеря выручки/).fill('12.345');
  await row.getByRole('button', { name: 'Сохранить' }).click();
  await expect(row.getByText(/Сумма: неотрицательное число/)).toBeVisible();
  expect(api.finPuts).toHaveLength(0);
  await row.getByLabel(/Потеря выручки/).fill('2000000');
  await row.getByRole('button', { name: 'Сохранить' }).click();
  await expect(pg.getByTestId('fin-conflict')).toContainText('Данные изменил другой пользователь');
});

test('параметры сервисов: archived-модель и роль без права — только чтение', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true, financial: true, modelArchived: true });
  await pg.goto(`/console/infrastructure/models/${M}`);
  await pg.getByRole('tab', { name: /Бизнес-сервисы/ }).click();
  await expect(pg.getByText('Модель в архиве: финансовые параметры доступны только для чтения.')).toBeVisible();
  await expect(pg.getByTestId('svc-fin-row').first().getByLabel(/Потеря выручки/)).toBeDisabled();
  await expect(pg.getByRole('button', { name: 'Сохранить' })).toHaveCount(0);

  const pg2 = await pg.context().newPage();
  await mockApi(pg2, { loggedIn: true, financial: true, as: 'viewer-only' });
  await pg2.goto(`/console/infrastructure/models/${M}`);
  await pg2.getByRole('tab', { name: /Бизнес-сервисы/ }).click();
  await expect(pg2.getByTestId('svc-fin-row').first().getByLabel(/Потеря выручки/)).toBeDisabled();
  await expect(pg2.getByText('Нет права на правку финансовых параметров')).toBeVisible();
});

test('наборы мер: 409 — уведомление с кнопкой «Обновить»', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true, financial: true, finConflict: true });
  await pg.goto('/console/simulation/controls');
  const row = pg.getByTestId('cs-fin-row');
  await row.getByLabel(/Обслуживание/).fill('1');
  await row.getByRole('button', { name: 'Сохранить' }).click();
  const notice = pg.getByTestId('fin-conflict');
  await expect(notice).toContainText('Данные изменил другой пользователь');
  await notice.getByRole('button', { name: 'Обновить' }).click();
  await expect(notice).toHaveCount(0);
  await expect(pg.getByTestId('cs-fin-row').getByLabel(/Обслуживание/)).toHaveValue('3000000.00');
});

test('наборы мер: внедрение и обслуживание сохраняются', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto('/console/simulation/controls');
  const row = pg.getByTestId('cs-fin-row');
  await expect(row.getByLabel(/Внедрение/)).toHaveValue('12000000.00');
  await row.getByLabel(/Обслуживание/).fill('3500000');
  await row.getByRole('button', { name: 'Сохранить' }).click();
  await expect.poll(() => api.finPuts.length).toBe(1);
  expect(api.finPuts[0]).toMatchObject({ service: `control-set:${CS}`, body: { annual_maintenance_kzt: '3500000', implementation_cost_kzt: '12000000.00', expected_row_version: 1 } });
});

for (const w of [320, 390, 768, 1366]) {
  test(`финансовые экраны без горизонтальной прокрутки страницы на ${w} px`, async ({ page: pg }) => {
    await pg.setViewportSize({ width: w, height: 800 });
    await mockApi(pg, { loggedIn: true, financial: true });
    const visit = async (url: string, tab?: string | RegExp) => {
      await pg.goto(url);
      await pg.waitForLoadState('networkidle');
      if (tab) {
        await pg.getByRole('tab', { name: tab }).click();
        await pg.waitForLoadState('networkidle');
      }
      const o = await pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth');
      expect(o, `${w} ${url}`).toBe(0);
    };
    await visit(`/console/simulation/runs/${B}`, 'Финансы');
    await visit(`/console/simulation/runs/${T}`, 'Финансы');
    await visit(`/console/simulation/compare?baseline=${B}&treated=${T}`);
    await visit(`/workspace/risks/${RISK.high}`);
    await visit('/console/risks');
    await visit(`/console/infrastructure/models/${M}`, /Бизнес-сервисы/);
    await visit('/console/simulation/controls');
  });
}

test('1280 px: таблицы финансов помещаются без горизонтального переполнения', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1280, height: 800 });
  await mockApi(pg, { loggedIn: true, financial: true });
  const visit = async (url: string, tableSel: string, tab?: string | RegExp) => {
    await pg.goto(url);
    await pg.waitForLoadState('networkidle');
    if (tab) {
      await pg.getByRole('tab', { name: tab }).click();
      await pg.waitForLoadState('networkidle');
    }
    await expect(pg.locator(tableSel).first()).toBeVisible();
    const o = await pg.evaluate<{ page: number; tables: number[] }>(
      `({ page: document.documentElement.scrollWidth - document.documentElement.clientWidth, tables: Array.from(document.querySelectorAll('${tableSel}')).map((w) => w.scrollWidth - w.clientWidth) })`,
    );
    expect(o.page, `страница ${url}`).toBeLessThanOrEqual(0);
    expect(Math.max(0, ...o.tables), `таблица внутри контейнера ${url}`).toBeLessThanOrEqual(0);
  };
  await visit(`/console/infrastructure/models/${M}`, '.table-wrap:has([data-testid="svc-fin-table"])', /Бизнес-сервисы/);
  await visit(`/console/simulation/runs/${B}`, '[data-testid="fin-panel"] .table-wrap', 'Финансы');
  await visit('/console/risks', '.table-wrap:has([data-testid="risk-code"])');
});

// ---- Рабочая панель: финансовые данные FIN-1.0 ----

test('рабочая панель: результат запуска — финансы и экономика мер парного запуска', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto(`/workspace/simulations/${B}`);
  const panel = pg.getByTestId('fin-panel');
  await expect(panel).toBeVisible();
  await expect(panel.getByText('Учёт и расчёты (ERP)')).toBeVisible();
  await expect(pg.getByTestId('ws-economics')).toBeVisible();
  await expect(pg.getByTestId('econ')).toBeVisible();
  await expect(pg.getByTestId('econ-rosi')).toBeVisible();
  const body = await text(pg);
  expect(body).toContain('9 250 000');
  expect(body).not.toMatch(UUID);
  expect(api.violations).toEqual([]);
});

test('рабочая панель: Монте-Карло — квантили; запуск без финансов — «нет данных»', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto(`/workspace/simulations/${T}`);
  await expect(pg.getByTestId('fin-panel')).toBeVisible();
  expect(await text(pg)).toContain('P95');
  const pg2 = await pg.context().newPage();
  await mockApi(pg2, { loggedIn: true });
  await pg2.goto(`/workspace/simulations/${B}`);
  await expect(pg2.getByTestId('fin-absent')).toBeVisible();
});

test('рабочая панель: инфраструктура — параметры сервисов только для чтения', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto('/workspace/infrastructure');
  const table = pg.getByTestId('ws-svc-fin-table');
  await expect(table).toBeVisible();
  await expect(table.locator('input')).toHaveCount(0);
  await expect(pg.getByTestId('ws-svc-fin-edit')).toBeVisible();
  expect(await text(pg)).not.toMatch(UUID);
});

test('рабочая панель: обзор — денежная сводка по рискам', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto('/workspace');
  const card = pg.getByTestId('overview-money');
  await expect(card).toBeVisible();
  await expect(card).toContainText('ALE');
  await expect(card).toContainText('RSK-001');
});

test('рабочая панель, 1280 px: финансовые экраны без горизонтального переполнения', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1280, height: 800 });
  await mockApi(pg, { loggedIn: true, financial: true });
  for (const url of [`/workspace/simulations/${B}`, `/workspace/simulations/${T}`, '/workspace/infrastructure', '/workspace', '/console/risks']) {
    await pg.goto(url);
    await pg.waitForLoadState('networkidle');
    const o = await pg.evaluate<{ page: number; tables: number[] }>(
      "({ page: document.documentElement.scrollWidth - document.documentElement.clientWidth, tables: Array.from(document.querySelectorAll('.table-wrap')).map((w) => w.scrollWidth - w.clientWidth) })",
    );
    expect(o.page, `страница ${url}`).toBeLessThanOrEqual(0);
    expect(Math.max(0, ...o.tables), `таблицы ${url}`).toBeLessThanOrEqual(0);
  }
});

test('рабочая панель: без права сравнения — пустое состояние «нет права», без запросов сравнения', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true, as: 'viewer-only' });
  await pg.goto(`/workspace/simulations/${B}`);
  await expect(pg.getByTestId('fin-panel')).toBeVisible();
  await expect(pg.getByText('Экономика мер доступна ролям с правом сравнения запусков.')).toBeVisible();
  await expect(pg.getByTestId('ws-economics')).toHaveCount(0);
  expect(api.comparisonBodies).toEqual([]);
});

test('рабочая панель: пара не найдена — понятное пустое состояние, при неполной проверке — «среди последних»', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true, financial: true, runIdsOnly: [T] });
  await pg.goto(`/workspace/simulations/${T}`);
  await expect(pg.getByText('Экономика мер не рассчитана: нет парного запуска', { exact: false })).toBeVisible();
  await expect(pg.getByTestId('ws-economics')).toHaveCount(0);
  const pg2 = await pg.context().newPage();
  await mockApi(pg2, { loggedIn: true, financial: true, runIdsOnly: [T], runsTotal: 500 });
  await pg2.goto(`/workspace/simulations/${T}`);
  await expect(pg2.getByText('Среди последних 1 из 500 запусков', { exact: false }).first()).toBeVisible();
  await expect(pg2.getByText('нет парного запуска')).toHaveCount(0);
});

test('рабочая панель: роль без права правки модели не видит ссылку на консоль; 403 на параметры — нейтральное сообщение', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true, financial: true, as: 'viewer-only' });
  await pg.goto('/workspace/infrastructure');
  await expect(pg.getByTestId('ws-svc-fin-table')).toBeVisible();
  await expect(pg.getByTestId('ws-svc-fin-edit')).toHaveCount(0);
  const pg2 = await pg.context().newPage();
  await mockApi(pg2, { loggedIn: true, financial: true });
  await pg2.route(`**/api/v1/models/${M}/business-services/financials`, (route) =>
    route.fulfill({ status: 403, contentType: 'application/problem+json', body: JSON.stringify({ status: 403, title: 'Forbidden', code: 'auth.forbidden', detail: 'no' }) }));
  await pg2.goto('/workspace/infrastructure');
  await expect(pg2.getByText('Нет доступа к финансовым параметрам сервисов.')).toBeVisible();
  await expect(pg2.getByText('нет бизнес-сервисов', { exact: false })).toHaveCount(0);
});

test('рабочая панель: запросы сравнения — один при загрузке, +1 при выборе риска, ни одного при вводе до blur', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, financial: true });
  await pg.goto(`/workspace/simulations/${B}`);
  await expect(pg.getByTestId('econ')).toBeVisible();
  await pg.waitForLoadState('networkidle');
  expect(api.comparisonBodies.length).toBe(1);
  await pg.locator('#ws-freq-mode').selectOption('risk');
  await pg.locator('#ws-freq-risk').selectOption({ index: 1 });
  await expect.poll(() => api.comparisonBodies.length).toBe(2);
  expect(api.comparisonBodies[1]).toHaveProperty('risk_id');
  await pg.locator('#ws-freq-mode').selectOption('manual');
  await pg.locator('#ws-freq-manual').fill('0.5');
  await pg.waitForTimeout(500);
  expect(api.comparisonBodies.length).toBe(2);
  await pg.locator('#ws-freq-manual').blur();
  await expect.poll(() => api.comparisonBodies.length).toBe(3);
  expect(api.comparisonBodies[2]).toMatchObject({ annual_frequency: '0.5' });
});
