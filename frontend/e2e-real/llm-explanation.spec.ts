import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test } from '@playwright/test';

// Issue #84 in a real browser against the real backend (scripts/run_llm_explain_real_stack.sh). The
// answer comes from a deterministic Ollama stub (scripts/ollama_explain_stub.py) with a 3 s delay:
// this checks the UI states, labels and fact links, NOT the quality of a model.
// Skipped where the explanation stack did not run.

const WORK = process.env.AEGIS_E2E_WORK ?? '';
const RUNS_FILE = join(WORK, 'explain-runs.json');
const runs = existsSync(RUNS_FILE) ? (JSON.parse(readFileSync(RUNS_FILE, 'utf-8')) as { run_id: string; injection: string }) : null;

test.skip(!runs, 'explain-runs.json is written by scripts/llm_explain_e2e.py (job "E2E · LLM explanation on real backend")');

test('AI explanation: waiting state, «AI · не проверено», server sentences with fact links', async ({ page }) => {
  await page.goto('/login');
  await page.getByLabel('Логин').fill('explain-analyst');
  await page.getByLabel('Пароль').fill(readFileSync(join(WORK, 'explain-analyst.password'), 'utf-8').trim());
  await page.getByRole('button', { name: 'Войти' }).click();
  await expect(page).not.toHaveURL(/\/login/);

  await page.goto(`/workspace/simulations/${runs!.run_id}`);
  const panel = page.getByTestId('explain-panel');
  await expect(panel).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText('AI · не проверено').first()).toBeVisible();

  await page.getByTestId('explain-button').click();
  const waiting = page.getByTestId('explain-waiting');
  await expect(waiting).toBeVisible();
  await expect(waiting).toHaveAttribute('role', 'status');
  await expect(page.getByTestId('explain-button')).toBeDisabled();

  const result = page.getByTestId('explain-result');
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(waiting).toHaveCount(0);
  const statements = page.getByTestId('explain-statement');
  expect(await statements.count()).toBeGreaterThanOrEqual(3);
  await expect(statements.first()).toContainText('оценка тяжести последствий');
  // the manager text carries no analyst jargon and no fact ids; those live in the collapsed analyst block
  for (let i = 0; i < (await statements.count()); i++) {
    await expect(statements.nth(i)).not.toContainText(/impact score|p90|p95|Monte Carlo|итерац|F-[A-Z]/);
  }
  const analyst = page.getByTestId('explain-analyst');
  await expect(analyst).toBeVisible();
  expect(await analyst.evaluate((el) => (el as HTMLDetailsElement).open)).toBe(false);
  await analyst.locator('summary').click();

  // every fact link points at a listed fact
  const refs = page.getByTestId('fact-ref');
  const count = await refs.count();
  expect(count).toBeGreaterThanOrEqual(3);
  for (let i = 0; i < count; i++) {
    const href = await refs.nth(i).getAttribute('href');
    expect(href).toMatch(/^#fact-F-[A-Z0-9-]+$/);
    await expect(page.locator(href!)).toHaveCount(1);
  }
  await refs.first().click();
  await expect(page).toHaveURL(/#fact-F-/);

  // the injected asset name is shown as plain text inside a server sentence, nothing else
  const assetStatement = statements.filter({ hasText: `Актив «${runs!.injection}»` });
  await expect(assetStatement).toHaveCount(1);
  await expect(assetStatement).toContainText('(высокой критичности)');
  await expect(result).toContainText('модель только выбрала, какие факты назвать');
});
