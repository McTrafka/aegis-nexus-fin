import { expect, test } from '@playwright/test';
import { mockApi } from './mockApi';

// Приёмка frontend 0.6.0: фактические production-значения backend не дают ложных предупреждений.
// /health/ready → { status: ready, database: available }; /api-contract → 1.0 · frozen;
// frontend собран по OpenAPI 0.23.0-working. Скриншоты — в test-results/ux-screens/ (артефакт CI).

const DIR = 'test-results/ux-screens';

test('приёмка 0.6.0: sidebar показывает «Сервер: доступен»', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true });
  await pg.goto('/workspace');
  await expect(pg.getByRole('heading', { level: 1, name: 'Обзор' })).toBeVisible();
  await expect(pg.getByText('Сервер: доступен')).toBeVisible();
  await expect(pg.getByText('Сервер: требует внимания')).toHaveCount(0);
  await expect(pg.locator('.api-health .dot--ok')).toBeVisible();
  await pg.waitForLoadState('networkidle');
  await pg.screenshot({ path: `${DIR}/acceptance-0-6-0-workspace.png` });
  expect(violations).toEqual([]);
});

test('приёмка 0.6.0: Настройки без ложного «Обновите frontend», версии видимы', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true });
  await pg.goto('/console/settings');
  await expect(pg.getByRole('heading', { level: 1, name: 'Настройки' })).toBeVisible();
  await expect(pg.getByText('Сервер: доступен')).toBeVisible();
  const system = pg.locator('section.card').filter({ has: pg.getByRole('heading', { name: 'Система' }) });
  await expect(system.getByText('1.0 · заморожено')).toBeVisible();
  await expect(system.getByText('0.23.0-working')).toBeVisible();
  await expect(system.getByText('доступно')).toBeVisible();
  await expect(pg.getByText(/Обновите frontend/)).toHaveCount(0);
  await expect(system.locator('.notice')).toHaveCount(0);
  await pg.waitForLoadState('networkidle');
  await pg.screenshot({ path: `${DIR}/acceptance-0-6-0-settings.png`, fullPage: true });
  expect(violations).toEqual([]);
});
