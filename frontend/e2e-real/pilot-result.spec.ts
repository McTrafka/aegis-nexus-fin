import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Browser, type Page } from '@playwright/test';

// Issue #81 in a real browser against the real backend (scripts/run_pilot_chain_real_stack.sh):
// the runs come from scripts/pilot_chain_e2e.py (pilot-runs.json); nothing is mocked.
//  - deterministic run: labelled as a calculation on the condition that the initial failures happened
//    (wizard, Workspace result, console result, CSV export);
//  - Monte Carlo run: p05, p10 and the share of iterations without impact (Workspace, console, CSV);
//  - a result stored without the 0.18.0 fields (prepared by the runner): «нет данных», no estimate.
// Skipped where the pilot chain did not run (the approval E2E job uses the same directory layout).

const WORK = process.env.AEGIS_E2E_WORK ?? '';
const RUNS_FILE = join(WORK, 'pilot-runs.json');
const runs = existsSync(RUNS_FILE) ? JSON.parse(readFileSync(RUNS_FILE, 'utf-8')) as Record<string, string | number> : null;

test.skip(!runs, 'pilot-runs.json is written by scripts/pilot_chain_e2e.py (job "E2E · pilot chain on real backend")');

const DETERMINISTIC_PHRASE = 'при условии, что начальные отказы сценария произошли';

async function login(browser: Browser): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto('/login');
  await page.getByLabel('Логин').fill('pilot-analyst');
  await page.getByLabel('Пароль').fill(readFileSync(join(WORK, 'pilot-analyst.password'), 'utf-8').trim());
  await page.getByRole('button', { name: 'Войти' }).click();
  await expect(page).not.toHaveURL(/\/login/);
  return page;
}

function csvMetrics(text: string): Map<string, string> {
  const rows = text.trim().split('\n').slice(1).map((line) => line.split(','));
  return new Map(rows.map(([record, , metric, value]) => [`${record}.${metric}`, value ?? '']));
}

test('Monte Carlo: p05, p10 and the zero-impact share; older result: hidden in the workspace, «нет данных» in the console', async ({ browser }) => {
  const page = await login(browser);
  const n = Number(runs!.baseline_zero_impact_iterations);
  const total = Number(runs!.iterations);

  // Workspace result of the Monte Carlo baseline
  await page.goto(`/workspace/simulations/${runs!.monte_carlo_run}`);
  const shape = page.getByTestId('mc-shape');
  await expect(shape).toBeVisible({ timeout: 30_000 });
  await expect(shape).toContainText('Повторы без последствий');
  await expect(shape).toContainText(`(${n} из ${total})`);
  await expect(shape).toContainText('Лёгкий исход (p05)');
  await expect(shape).not.toContainText('нет данных');
  await expect(page.getByTestId('deterministic-semantics')).toHaveCount(0);

  // the same result in the technical console
  await page.goto(`/console/simulation/runs/${runs!.monte_carlo_run}`);
  await expect(page.getByText('Повторы без последствий')).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(`(${n} из ${total})`)).toBeVisible();
  await expect(page.locator('.stat__label', { hasText: /^p05$/ })).toBeVisible();
  await expect(page.locator('.stat__label', { hasText: /^p10$/ })).toBeVisible();

  // a result stored before 0.18.0 (no p05/p10, no zero-impact share): the workspace hides the
  // card without data, the console keeps «нет данных»
  await page.goto(`/workspace/simulations/${runs!.legacy_run}`);
  await expect(page.getByRole('heading', { name: 'Результат моделирования' })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText('Показатель последствий').first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId('mc-shape')).toHaveCount(0);
  await page.goto(`/console/simulation/runs/${runs!.legacy_run}`);
  await expect(page.getByText('Повторы без последствий')).toBeVisible({ timeout: 30_000 });
  await expect(page.locator('.stat__value', { hasText: /^нет данных$/ })).toHaveCount(3);

  // exports: the new rows for the new result, empty values for the older one
  const fresh = csvMetrics(await (await page.request.get(`/api/v1/simulation-runs/${runs!.monte_carlo_run}/export?format=csv`)).text());
  expect(fresh.get('metadata.export_schema_version')).toBe('1.1');
  expect(fresh.get('monte_carlo.zero_impact_share')).toBe(String(runs!.baseline_zero_impact_share));
  expect(fresh.get('monte_carlo.zero_impact_iterations')).toBe(String(n));
  expect(fresh.get('quantile.p05')).toBe('0.000000');
  const old = csvMetrics(await (await page.request.get(`/api/v1/simulation-runs/${runs!.legacy_run}/export?format=csv`)).text());
  expect(old.get('quantile.p05')).toBe('');
  expect(old.get('monte_carlo.zero_impact_share')).toBe('');
  expect(old.get('summary.execution_semantics')).toBe('sampled_iterations');
});

test('deterministic: labelled as conditional on the initial failures (wizard, result, console, export)', async ({ browser }) => {
  const page = await login(browser);

  await page.goto(`/workspace/simulations/${runs!.deterministic_run}`);
  await expect(page.getByTestId('deterministic-semantics')).toContainText(DETERMINISTIC_PHRASE, { timeout: 30_000 });
  await expect(page.getByTestId('deterministic-semantics')).toContainText('вероятность начального отказа не применяется');
  await expect(page.getByTestId('mc-shape')).toHaveCount(0);

  await page.goto(`/console/simulation/runs/${runs!.deterministic_run}`);
  await expect(page.getByTestId('deterministic-semantics')).toContainText(DETERMINISTIC_PHRASE, { timeout: 30_000 });
  await expect(page.getByText('Повторы без последствий')).toHaveCount(0);

  const query = new URLSearchParams({
    model: String(runs!.model_id), scenario: String(runs!.scenario_version_id),
    parameters: String(runs!.deterministic_parameter_set_id), kind: 'baseline', seed: '7',
  });
  await page.goto(`/workspace/simulations/new?${query}`);
  await expect(page.getByTestId('deterministic-semantics')).toContainText(DETERMINISTIC_PHRASE, { timeout: 30_000 });

  const csv = csvMetrics(await (await page.request.get(`/api/v1/simulation-runs/${runs!.deterministic_run}/export?format=csv`)).text());
  expect(csv.get('summary.execution_mode')).toBe('deterministic');
  expect(csv.get('summary.execution_semantics')).toBe('conditional_on_initial_failures');
});
