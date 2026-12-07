import { expect, test } from '@playwright/test';
import { B, CS, IMPORTED_MODEL, M, ML, mockApi, NEW_RUN, PV, SV, T, XA, XS, XSV } from './mockApi';

// Сквозной сценарий по чек-листу приёмки и четырём страницам ТЗ v2.0 на production-сборке.

test('чек-лист приёмки: от входа до выхода', async ({ page: pg }) => {
  const { violations, seen } = await mockApi(pg);

  // вход
  await pg.goto('/console/simulation/runs');
  await expect(pg).toHaveURL(/\/login\?next=/);
  await pg.getByLabel('Логин').fill('a.kim');
  await pg.getByLabel('Пароль').fill('wrong');
  await pg.getByRole('button', { name: 'Войти' }).click();
  await expect(pg.getByText('Неверный логин или пароль')).toBeVisible();
  await pg.getByLabel('Пароль').fill('secret');
  await pg.getByRole('button', { name: 'Войти' }).click();
  await expect(pg.getByRole('heading', { name: 'Запуски моделирования' })).toBeVisible();

  // Обзор + health
  await pg.getByRole('navigation', { name: 'Переключение контура' }).getByRole('link', { name: 'Рабочая панель' }).click();
  await expect(pg.getByRole('heading', { name: 'Обзор', exact: true })).toBeVisible();
  await expect(pg.getByText('Сервер: доступен')).toBeVisible();
  await expect(pg.getByText(/Модель ждёт решения о публикации/)).toBeVisible();

  // Инфраструктура: карта, паспорт, зависимости
  await pg.getByRole('navigation', { name: 'Переключение контура' }).getByRole('link', { name: 'Техническая консоль' }).click();
  await pg.getByRole('navigation', { name: 'Разделы консоли' }).getByRole('link', { name: /^Инфраструктура и модели/ }).click();
  await expect(pg.getByRole('heading', { name: 'Инфраструктура компании' })).toBeVisible();
  await pg.getByRole('button', { name: /^ERP, Приложение/ }).click();
  await expect(pg.getByTestId('asset-name')).toHaveText('ERP');
  await expect(pg.getByText('Зависит от').first()).toBeVisible();

  // Модель и её состав
  await pg.goto(`/console/infrastructure/models/${M}`);
  await expect(pg.getByRole('heading', { name: 'Core Banking' })).toBeVisible();
  await expect(pg.getByRole('cell', { name: 'fw', exact: true })).toBeVisible();

  // справочники
  await pg.goto('/console/simulation/scenarios');
  await expect(pg.getByRole('cell', { name: 'Ransomware' })).toBeVisible();
  await pg.goto('/console/simulation/parameters');
  await expect(pg.getByRole('cell', { name: 'MC 200' })).toBeVisible();
  await pg.goto('/console/simulation/controls');
  await expect(pg.getByRole('cell', { name: 'EDR + резервирование' })).toBeVisible();

  // запуск моделирования (с мерами)
  await pg.goto(`/console/simulation?scenario=${SV}`);
  await pg.getByLabel('Набор параметров').selectOption(PV);
  await pg.getByLabel('Защитные контроли').selectOption(CS);
  await pg.getByLabel(/Повторов расчёта/).fill('200');
  await pg.getByRole('button', { name: 'Запустить моделирование' }).click();
  await expect(pg).toHaveURL(new RegExp(`/simulation/runs/${NEW_RUN}`));
  await expect(pg.getByText('этап: simulating')).toBeVisible();

  // результат + экспорт через backend
  await pg.goto(`/console/simulation/runs/${B}`);
  await expect(pg.getByText('Impact score').first()).toBeVisible();
  const dl = pg.waitForEvent('download');
  await pg.getByRole('button', { name: 'Экспорт CSV' }).click();
  expect((await dl).suggestedFilename()).toBe(`run-${B}.csv`);

  // повторный запуск / baseline-treated
  await pg.goto(`/console/simulation/compare?baseline=${B}&treated=${T}`);
  await expect(pg.getByText('Относительное снижение')).toBeVisible();
  await expect(pg.getByText('25,0 %').first()).toBeVisible();
  const dl2 = pg.waitForEvent('download');
  await pg.getByRole('button', { name: 'Экспорт JSON' }).click();
  expect((await dl2).suggestedFilename()).toBe('comparison.json');

  // Риски и реагирование → Synthetic ML: dataset → training → publish → inference
  await pg.getByRole('navigation', { name: 'Разделы консоли' }).getByRole('link', { name: /^Риски и реагирование/ }).click();
  await expect(pg.getByText('НЕ ДЛЯ РАБОЧИХ РЕШЕНИЙ', { exact: false }).first()).toBeVisible();
  await pg.getByRole('button', { name: 'Создать датасет' }).click();
  await pg.getByLabel(/Максимум запусков/).fill('100');
  await pg.getByRole('dialog').getByRole('button', { name: 'Создать датасет' }).click();
  await expect(pg.getByText(/Датасет создан/)).toBeVisible();
  await pg.getByRole('button', { name: 'Обучить модель' }).click();
  await pg.getByRole('dialog').getByRole('button', { name: 'Обучить локально' }).click();
  await expect(pg.getByText('Модель обучена')).toBeVisible();
  await pg.getByRole('button', { name: 'Опубликовать' }).click();
  await pg.getByRole('dialog').getByRole('button', { name: 'Опубликовать' }).click();
  await expect(pg.getByText('Модель опубликована')).toBeVisible();
  await pg.getByLabel('Опубликованная ML-модель').selectOption(ML);
  await pg.getByLabel(/Запуск моделирования/).selectOption(B);
  await pg.getByRole('button', { name: 'Получить прогноз' }).click();
  await expect(pg.getByText(/high · Высокий/)).toBeVisible();

  // Настройки
  await pg.getByRole('navigation', { name: 'Разделы консоли' }).getByRole('link', { name: /^Система/ }).click();
  await expect(pg.getByText('0.23.0-working').first()).toBeVisible();
  await expect(pg.getByText('работает', { exact: true }).first()).toBeVisible();
  await expect(pg.getByText('Максимум повторов расчёта')).toBeVisible();
  await pg.getByText('Технические значения').first().click();
  await expect(pg.getByText('max_iterations')).toBeVisible();

  // выход
  await pg.getByLabel(/^Пользователь/).click();
  await pg.getByRole('button', { name: 'Выйти' }).click();
  await expect(pg).toHaveURL(/\/login/);

  expect(violations).toEqual([]);
  for (const op of [
    'POST /api/v1/simulation-runs', 'POST /api/v1/ml/datasets', 'POST /api/v1/ml/models/train', 'POST /api/v1/ml/models/{model_id}/publish',
    'POST /api/v1/ml/models/{model_id}/predictions', 'POST /api/v1/simulation-comparisons', 'GET /api/v1/health/ready',
    'GET /api/v1/models/{model_id}/components', 'GET /api/v1/models/{model_id}/dependencies', 'GET /api/v1/simulation-runs/{run_id}/cascade-trace', 'POST /api/v1/auth/logout',
  ]) {
    expect(seen).toContain(op);
  }
});

test('409 показывает detail и correlation id', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.goto(`/console/infrastructure/models/${M}`);
  await pg.getByRole('button', { name: 'В архив' }).click();
  await pg.getByRole('dialog').getByRole('button', { name: 'В архив' }).click();
  await expect(pg.getByText('Model was modified')).toBeVisible();
  await pg.getByText('Технические сведения').click();
  await expect(pg.getByText('correlation_id: corr-409')).toBeVisible();
});

test('старые адреса 0.2.0 перенаправляются', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.goto(`/runs/${B}`);
  await expect(pg).toHaveURL(new RegExp(`/console/simulation/runs/${B}$`));
  await pg.goto('/ml');
  await expect(pg).toHaveURL(/\/console\/risks$/);
});

test('импорт: загрузка → проверка → предпросмотр → draft-модель', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true });
  await pg.goto('/console/infrastructure/import');
  await pg.locator('input[type=file]').setInputFiles({ name: 'infra.json', mimeType: 'application/json', buffer: Buffer.from('{"schema_version":"1.0"}') });
  await expect(pg.getByText('Формат: JSON')).toBeVisible();
  await pg.getByRole('button', { name: 'Загрузить' }).click();
  await expect(pg.getByText('Проверка ещё не выполнялась')).toBeVisible();
  await pg.getByRole('button', { name: 'Проверить', exact: true }).click();
  await expect(pg.getByText(/Пакет без ошибок — можно создать черновик модели/)).toBeVisible();
  await expect(pg.getByRole('cell', { name: 'component.capacity_missing' })).toBeVisible();
  const dl = pg.waitForEvent('download');
  await pg.getByRole('button', { name: /Скачать отчёт/ }).click();
  expect((await dl).suggestedFilename()).toMatch(/aegis-import-report-/);
  await pg.getByRole('button', { name: 'Создать черновик модели' }).click();
  await pg.getByRole('dialog').getByRole('button', { name: 'Создать' }).click();
  await expect(pg.getByRole('link', { name: 'Открыть модель' })).toBeVisible();
  expect(await pg.getByRole('link', { name: 'Открыть модель' }).getAttribute('href')).toBe(`/console/infrastructure/models/${IMPORTED_MODEL}`);
  expect(violations).toEqual([]);
});

test('AI-черновик: фоновая задача → проверка человеком → обычный импорт', async ({ page: pg }) => {
  const { violations, llmAccepted } = await mockApi(pg, { loggedIn: true });
  await pg.goto('/console/infrastructure/import');
  const generate = pg.getByRole('button', { name: 'Сгенерировать черновик' });
  await expect(generate).toBeDisabled();
  await pg.getByLabel('Описание инфраструктуры').fill('Платёжный шлюз зависит от процессинга. Процессинг использует базу данных.');
  await generate.click();
  await expect(pg.getByText(/Статус:/)).toBeVisible();
  await expect(pg.getByText(/Связи надёжны слабо/)).toBeVisible({ timeout: 15000 });
  await expect(pg.getByText('AI · не проверено').first()).toBeVisible();
  const upload = pg.getByRole('button', { name: 'Загрузить как импорт' });
  await expect(upload).toBeDisabled(); // без подтверждения проверки импорт невозможен
  await pg.getByRole('checkbox', { name: 'Оставить компонент БД процессинга' }).uncheck();
  await pg.getByRole('button', { name: 'Развернуть' }).first().click();
  await pg.getByLabel('Я проверил компоненты и направление каждой связи').check();
  await upload.click();
  await expect(pg.getByText('Проверка ещё не выполнялась')).toBeVisible();
  expect(llmAccepted).toEqual([{ import_id: 'abababab-abab-4bab-8bab-abababababab', components_kept: 2, dependencies_kept: 1, dependencies_removed: 1, dependencies_reversed: 1 }]);
  expect(violations).toEqual([]);
});

test('сценарий и parameter set: создание draft и публикация по ETag', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true });
  await pg.goto('/console/simulation/scenarios');
  await pg.getByRole('button', { name: /Новый сценарий/ }).click();
  const dlg = pg.getByRole('dialog');
  await dlg.getByLabel('Модель (published)').selectOption(M);
  await dlg.getByLabel('Название', { exact: true }).fill('Новый сценарий');
  await dlg.getByLabel('Компонент отказа 1').selectOption({ label: 'ERP (erp)' });
  await dlg.getByRole('button', { name: /Событие/ }).click();
  await dlg.getByLabel('Ключ события 1').fill('power-outage');
  await dlg.getByLabel('Название события 1').fill('Отключение питания');
  await dlg.getByLabel('Целевые компоненты 1').selectOption([{ label: 'База данных (db)' }, { label: 'ERP (erp)' }]);
  await dlg.getByRole('button', { name: 'Создать draft' }).click();
  await expect(pg.getByText('Сценарий: Новый сценарий')).toBeVisible();
  await pg.getByRole('button', { name: 'Опубликовать' }).click();
  await expect(pg.getByText('Опубликовано').first()).toBeVisible();

  await pg.goto('/console/simulation/parameters');
  await pg.getByRole('button', { name: /Новый набор параметров/ }).click();
  const d2 = pg.getByRole('dialog');
  await d2.getByLabel('Модель (published)').selectOption(M);
  await d2.getByLabel('Название', { exact: true }).fill('MC 500');
  await d2.getByLabel(/Повторов расчёта/).fill('500');
  await d2.getByRole('button', { name: 'Создать draft' }).click();
  await expect(pg.getByText('Набор параметров: MC 500')).toBeVisible();
  await pg.getByRole('button', { name: 'Опубликовать' }).click();
  await expect(pg.getByText('Опубликовано').first()).toBeVisible();
  expect(violations).toEqual([]);
});

test('защитный контроль и Control Set: создание и публикация', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true });
  await pg.goto('/console/simulation/controls');
  await pg.getByRole('button', { name: /Новая мера/ }).click();
  const d1 = pg.getByRole('dialog');
  await d1.getByLabel('Название', { exact: true }).fill('EDR');
  await d1.getByLabel('Тип контроля').fill('endpoint');
  await d1.getByRole('button', { name: 'Создать draft' }).click();
  await expect(pg.getByText('Защитный контроль: EDR')).toBeVisible();
  await pg.getByRole('button', { name: 'Опубликовать' }).click();
  await expect(pg.getByText('Опубликовано').first()).toBeVisible();

  await pg.getByRole('button', { name: /Новый набор мер/ }).click();
  const d2 = pg.getByRole('dialog');
  await d2.getByLabel('Модель (published)').selectOption(M);
  await d2.getByLabel('Название набора').fill('EDR set');
  await d2.getByRole('button', { name: /Эффект/ }).click();
  await d2.getByLabel('Цель эффекта 1').selectOption({ label: 'ERP (erp)' });
  await d2.getByLabel('Множитель 1').fill('0.4');
  await d2.getByRole('button', { name: 'Создать draft' }).click();
  await expect(pg.getByText('Набор мер: EDR set')).toBeVisible();
  await pg.getByRole('button', { name: 'Опубликовать' }).click();
  await expect(pg.getByText('Опубликовано').first()).toBeVisible();
  expect(violations).toEqual([]);
});

test('внешний датасет: карантин → проверка → находки → provenance → политика', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true });
  await pg.goto('/console/risks/datasets');
  await expect(pg.getByText('API-ключи и токены')).toBeVisible();
  await expect(pg.getByText('Реестр загрузок')).toBeVisible();
  await pg.locator('input[type=file]').setInputFiles({ name: 'customers.csv', mimeType: 'text/csv', buffer: Buffer.from('customer_id,email\n1,a@example.test\n') });
  await pg.getByRole('button', { name: 'Загрузить в карантин' }).click();
  await expect(pg).toHaveURL(new RegExp(`asset=${XA}`));
  await expect(pg.getByRole('heading', { name: 'Карантин' })).toBeVisible();
  await expect(pg.locator('.card').filter({ hasText: 'SHA-256' }).getByText('в карантине')).toBeVisible();

  await expect(pg.getByLabel('Название датасета')).toHaveValue('customers');
  // V14.6a.1: без target проверка запускается только после явного подтверждения.
  await expect(pg.getByText(/Без target-колонки версия не будет допущена к обучению/)).toBeVisible();
  await expect(pg.getByRole('button', { name: 'Запустить проверку' })).toBeDisabled();
  await pg.getByLabel('Запустить проверку без target-колонки').check();
  await pg.getByRole('button', { name: 'Запустить проверку' }).click();
  await expect(pg.getByText('на рассмотрении').first()).toBeVisible({ timeout: 15_000 });
  await pg.getByText('блокеров: 2').click();
  await expect(pg.getByText('Версия v1 · customers')).toBeVisible();
  await expect(pg.getByText('Не записано происхождение (provenance)')).toBeVisible();
  await expect(pg.getByText('Рассмотрение и утверждение')).toBeVisible();
  await expect(pg.getByText('Сначала устраните блокеры политики: 2.')).toBeVisible();

  await pg.getByRole('button', { name: 'Решение' }).first().click();
  const d = pg.getByRole('dialog');
  await expect(d.getByText(/только «ложное срабатывание»/)).toBeVisible();
  await d.getByLabel('Обоснование').fill('Синтетические тестовые токены');
  await d.getByRole('button', { name: 'Записать решение' }).click();
  await expect(pg.getByText('ложное срабатывание').first()).toBeVisible();

  await pg.getByLabel('Владелец источника').fill('Risk Office');
  await pg.getByLabel('Лицензия или условия использования').fill('internal use');
  await pg.getByRole('button', { name: 'Записать provenance' }).click();
  await expect(pg.getByText('Provenance записан').first()).toBeVisible();
  await expect(pg.getByText('блокеров нет')).toBeVisible();
  expect(violations).toEqual([]);
});

test('V14.5: реестр датасетов, фильтр и пагинация', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true, dataset: 'ready' });
  await pg.goto('/console/risks/datasets');
  await expect(pg.getByText('всего: 25')).toBeVisible();
  await expect(pg.getByText('customers.csv')).toBeVisible();
  await expect(pg.getByText('1–20 из 25')).toBeVisible();
  await pg.getByRole('button', { name: 'Вперёд →' }).click();
  await expect(pg).toHaveURL(/offset=20/);
  await expect(pg.getByText('incidents_2025.parquet')).toBeVisible();
  await expect(pg.getByRole('cell').filter({ hasText: 'утверждён' }).first()).toBeVisible();
  await pg.getByLabel('Статус', { exact: true }).selectOption('approved');
  await expect(pg).toHaveURL(/status=approved/);
  await expect(pg.getByText('всего: 5')).toBeVisible();
  await pg.getByText('incidents_2025.parquet').click();
  await expect(pg).toHaveURL(/asset=/);
  await expect(pg.getByRole('heading', { name: 'Карантин' })).toBeVisible();
  expect(violations).toEqual([]);
});

test('V14.5: отправка на рассмотрение и двухэтапное утверждение', async ({ page: pg }) => {
  const api = await mockApi(pg, { loggedIn: true, dataset: 'ready' });
  const openVersion = async () => {
    await pg.goto('/console/risks/datasets');
    await pg.getByText('customers.csv').click();
    await pg.getByText('approvable').first().click();
    await expect(pg.getByText('Рассмотрение и утверждение')).toBeVisible();
  };

  // a.kim — создатель версии: отправляет, но голосовать не может
  await openVersion();
  await expect(pg.getByText('Не отправлена на рассмотрение')).toBeVisible();
  await pg.getByRole('button', { name: 'Отправить на рассмотрение' }).click();
  await expect(pg.getByRole('dialog').getByText(/вы сами голосовать не сможете/)).toBeVisible();
  await pg.getByRole('dialog').getByRole('button', { name: 'Отправить' }).click();
  await expect(pg.getByText('Ожидает первого решения')).toBeVisible();
  await expect(pg.getByText(/Self-approval запрещён/)).toBeVisible();
  await expect(pg.getByRole('button', { name: 'Одобрить' })).toBeDisabled();

  // b.lee — первое одобрение
  api.as('b.lee');
  await openVersion();
  await pg.getByRole('button', { name: 'Одобрить' }).click();
  const d1 = pg.getByRole('dialog').filter({ hasText: 'Одобрить версию v1?' });
  await expect(d1.getByText(/Это первое одобрение/)).toBeVisible();
  await expect(d1.getByRole('button', { name: 'Одобрить' })).toBeDisabled();
  await d1.getByLabel('Обоснование').fill('Provenance и профиль проверены');
  await d1.getByRole('button', { name: 'Одобрить' }).click();
  await expect(pg.getByText(/ожидает второго независимого решения/).first()).toBeVisible();
  await expect(pg.getByText('1 из 2').first()).toBeVisible();
  await expect(pg.getByText(/Вы уже проголосовали/)).toBeVisible();

  // c.ng — второе независимое одобрение утверждает версию
  api.as('c.ng');
  await openVersion();
  await pg.getByRole('button', { name: 'Одобрить' }).click();
  const d2 = pg.getByRole('dialog').filter({ hasText: 'Одобрить версию v1?' });
  await expect(d2.getByText(/Это второе одобрение/)).toBeVisible();
  await d2.getByLabel('Обоснование').fill('Независимая проверка пройдена');
  await d2.getByRole('button', { name: 'Одобрить' }).click();
  await expect(pg.getByText('Утверждена двумя рецензентами')).toBeVisible();
  await expect(pg.getByText('2 из 2')).toBeVisible();
  expect(api.violations).toEqual([]);
});

test('V14.6a: feature mapping — допуск, предложенный черновик, continuous target, без обучения', async ({ page: pg }) => {
  const posted: unknown[] = [];
  pg.on('request', (r) => { if (r.method() === 'POST' && r.url().includes('/ml/external-training/') && r.url().endsWith('/mappings')) posted.push(r.postDataJSON()); });
  const { violations } = await mockApi(pg, { loggedIn: true, as: 'b.lee' });
  await pg.goto(`/console/risks/datasets?asset=${XS}&version=${XSV}`);
  await expect(pg.getByText('Feature mapping и допуск к обучению')).toBeVisible();
  await expect(pg.getByText('да — блокеров нет')).toBeVisible();
  await expect(pg.getByText(/Обучение на внешних данных в V14.6a отключено/)).toBeVisible();
  await expect(pg.getByText('Mapping ещё не создан')).toBeVisible();

  await pg.getByRole('button', { name: 'Создать mapping' }).click();
  const dialog = pg.getByRole('dialog').filter({ hasText: 'Новый feature mapping' });
  await expect(dialog.getByLabel('Роль impact_score')).toHaveValue('target');
  await expect(dialog.getByLabel('Вид target')).toHaveValue('continuous');
  await expect(dialog.getByLabel('Роль split_group_id')).toHaveValue('group');
  await expect(dialog.getByLabel('Роль run_id')).toHaveValue('identifier');
  await expect(dialog.getByLabel('Роль scenario_type_ru')).toHaveValue('ignore');
  await expect(dialog.getByLabel('Роль created_at')).toHaveValue('ignore');
  await dialog.getByRole('button', { name: 'Создать черновик' }).click();

  await expect(pg.getByText('Черновик').first()).toBeVisible();
  await expect(pg.getByRole('button', { name: 'Отправить на рассмотрение' })).toBeVisible();
  expect(posted).toHaveLength(1);
  const body = posted[0] as { target: unknown; split: { strategy: string; min_positive: unknown }; columns: { column: string; role: string }[] };
  expect(body.target).toEqual({ column: 'impact_score', kind: 'continuous', positive_label: null });
  expect(body.split.strategy).toBe('group');
  expect(body.split.min_positive).toBeNull();
  expect(Object.fromEntries(body.columns.map((c) => [c.column, c.role]))).toEqual({
    run_id: 'identifier', split_group_id: 'group', scenario_type: 'feature', scenario_type_ru: 'ignore', likelihood: 'feature', created_at: 'ignore', impact_score: 'target',
  });
  // обучения, моделей, inference и публикации для внешних данных нет
  await expect(pg.getByRole('button', { name: /обуч/i })).toHaveCount(0);
  expect(violations).toEqual([]);
});

test('V14.6b: подготовка данных — явно не обучение, worker выключен, постановка недоступна', async ({ page: pg }) => {
  const posted: string[] = [];
  pg.on('request', (r) => { if (r.method() === 'POST' && r.url().includes('/preparations')) posted.push(r.url()); });
  const { violations } = await mockApi(pg, { loggedIn: true, as: 'b.lee' });
  await pg.goto(`/console/risks/datasets?asset=${XS}&version=${XSV}`);
  await expect(pg.getByText('Подготовка данных (не обучение)')).toBeVisible();
  await expect(pg.getByText(/Модель не обучается, inference и публикация недоступны/)).toBeVisible();
  await expect(pg.getByText(/Worker подготовки отключён на сервере/)).toBeVisible();
  await expect(pg.getByText('Задач подготовки ещё не было')).toBeVisible();
  await expect(pg.getByRole('button', { name: 'Поставить задачу подготовки' })).toBeDisabled();
  await expect(pg.getByRole('button', { name: /обуч|inference|публик/i })).toHaveCount(0);
  expect(posted).toEqual([]);
  expect(violations).toEqual([]);
});

test('V14.6a.1: версия без target → «Новая версия с другой target-колонкой» (без повторной загрузки)', async ({ page: pg }) => {
  const posted: unknown[] = [];
  pg.on('request', (r) => { if (r.method() === 'POST' && r.url().endsWith('/reprofiling-jobs')) posted.push(r.postDataJSON()); });
  const { violations } = await mockApi(pg, { loggedIn: true, as: 'b.lee', scenarioTarget: null });
  await pg.goto(`/console/risks/datasets?asset=${XS}&version=${XSV}`);
  await expect(pg.getByText(/Версия профилирована без target-колонки/)).toBeVisible();
  await expect(pg.getByText('Mapping можно создать только для версии, допущенной к внешнему обучению')).toBeVisible();
  await expect(pg.getByRole('button', { name: 'Создать mapping' })).toHaveCount(0);

  await pg.getByRole('button', { name: 'Новая версия с другой target-колонкой' }).click();
  const dialog = pg.getByRole('dialog').filter({ hasText: 'Создать новую версию' });
  await expect(dialog.getByText(/Решения по находкам, provenance и одобрения не копируются/)).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Создать новую версию' })).toBeDisabled();
  await dialog.getByLabel('Target-колонка').selectOption('impact_score');
  await dialog.getByRole('button', { name: 'Создать новую версию' }).click();
  await expect(pg.getByText('Новая версия поставлена на проверку')).toBeVisible();
  await expect(pg.getByText('новая версия того же файла')).toBeVisible();
  expect(posted).toEqual([{ dataset_name: 'scenario_dataset', target_column: 'impact_score' }]);
  // загрузка файла не выполнялась; обучение не появилось
  await expect(pg.getByRole('button', { name: /обуч/i })).toHaveCount(0);
  expect(violations).toEqual([]);
});
