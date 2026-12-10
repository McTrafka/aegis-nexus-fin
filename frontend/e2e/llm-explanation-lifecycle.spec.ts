import { expect, test, type Route } from '@playwright/test';
import { B, mockApi } from './mockApi';

// Issue #84: an explanation job lives in the memory of one API process. After an API restart its
// status answers 404 (llm_explain.job_not_found): the panel must say so, stop polling and let the
// user ask again - no endless waiting. Mocked API (the real-backend restart is checked by
// scripts/run_llm_explain_real_stack.sh, phases restart-start / restart-check).

const JOB1 = 'efefefef-efef-4fef-8fef-efefefefef01';
const JOB2 = 'efefefef-efef-4fef-8fef-efefefefef02';
const T0 = '2026-11-28T08:00:00Z';
const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: status >= 400 ? 'application/problem+json' : 'application/json', body: JSON.stringify(body) });

test('after an API restart the lost job is reported and a new request succeeds', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true });
  let posts = 0;
  const polls: Record<string, number> = { [JOB1]: 0, [JOB2]: 0 };
  await pg.route((u) => u.pathname === `/api/v1/simulation-runs/${B}/explanations`, (route) => {
    posts += 1;
    const job = posts === 1 ? JOB1 : JOB2;
    return json(route, { job_id: job, status: 'queued', status_url: `/api/v1/simulation-runs/${B}/explanations/${job}` }, 202);
  });
  await pg.route((u) => u.pathname.startsWith(`/api/v1/simulation-runs/${B}/explanations/`), (route) => {
    const job = route.request().url().split('/').pop()!;
    polls[job] += 1;
    if (job === JOB1) {
      // first poll: still queued; afterwards the API was restarted and the job is gone
      return polls[job] === 1
        ? json(route, { job_id: job, run_id: B, status: 'queued', ai_generated: true, created_at: T0 })
        : json(route, { status: 404, code: 'llm_explain.job_not_found', title: 'Explanation job not found', detail: 'gone' }, 404);
    }
    return json(route, {
      job_id: job, run_id: B, status: 'succeeded', ai_generated: true, created_at: T0, finished_at: T0,
      result: {
        ai_generated: true, verified: false, llm_model: 'local', prompt_version: 'explain-prompt-1.2', facts_sha256: 'a'.repeat(64),
        facts: [{ fact_id: 'F-IMPACT', kind: 'impact_score', value: '80.000000' }],
        statements: [{ template: 'overall_impact', fact_ids: ['F-IMPACT'], text: 'Общая оценка тяжести последствий — 80 по шкале от 0 до 100.' }],
      },
    });
  });

  await pg.goto(`/workspace/simulations/${B}`);
  const panel = pg.getByTestId('explain-panel');
  await expect(panel).toBeVisible();
  await pg.getByTestId('explain-button').click();
  await expect(pg.getByTestId('explain-waiting')).toBeVisible();

  // the job is lost: clear message, no waiting, the button is usable again
  await expect(pg.getByTestId('explain-lost')).toContainText('перезапущен', { timeout: 15_000 });
  await expect(pg.getByTestId('explain-waiting')).toHaveCount(0);
  await expect(pg.getByTestId('explain-button')).toBeEnabled();
  await expect(panel).toHaveAttribute('data-state', 'lost');
  const pollsAfterLoss = polls[JOB1];
  await pg.waitForTimeout(5000);
  expect(polls[JOB1]).toBe(pollsAfterLoss); // polling stopped

  // ask again
  await pg.getByTestId('explain-button').click();
  await expect(pg.getByTestId('explain-result')).toBeVisible({ timeout: 15_000 });
  await expect(pg.getByTestId('explain-statement')).toHaveText('Общая оценка тяжести последствий — 80 по шкале от 0 до 100.');
  // fact ids and raw values are in the analyst block, collapsed by default
  const analyst = pg.getByTestId('explain-analyst');
  await expect(analyst).toBeVisible();
  await expect(analyst).not.toHaveAttribute('open', '');
  await expect(pg.getByTestId('fact-row')).toBeHidden();
  await analyst.locator('summary').click();
  await expect(pg.getByTestId('fact-row')).toContainText('F-IMPACT');
  await expect(pg.getByTestId('explain-statement')).not.toContainText('F-IMPACT');
  await expect(pg.getByTestId('explain-lost')).toHaveCount(0);
  expect(posts).toBe(2);
  expect(violations).toEqual([]);
});
