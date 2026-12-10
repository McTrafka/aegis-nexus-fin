import { describe, expect, it } from 'vitest';
import { EXPLANATION_MAX_WAIT_MS, explanationEnabled, explanationErrorText, explanationView, factSummary, shouldPoll } from './explanation';
import { ApiError } from '../api/problem';
import { setLang, t } from '../i18n/core';
import { afterEach } from 'vitest';

describe('AI-объяснение: подписи (issue #84)', () => {
  it('включено только при явном enabled из /simulation-capabilities', () => {
    expect(explanationEnabled({ llm_explanation: { enabled: true, local_only: true } })).toBe(true);
    expect(explanationEnabled({ llm_explanation: { enabled: false } })).toBe(false);
    expect(explanationEnabled({ active_modes: [] })).toBeNull();
    expect(explanationEnabled(undefined)).toBeNull();
  });

  it('понятные тексты отказов; выдуманный факт — объяснение отклонено целиком', () => {
    expect(explanationErrorText({ code: 'llm_explain.unknown_fact' })).toContain('отклонено целиком');
    expect(explanationErrorText(new ApiError(503, { code: 'llm_explain.disabled' }))).toContain('выключено');
    expect(explanationErrorText({ code: 'other' })).toBe('Не удалось получить объяснение.');
  });

  it('название актива выводится как данные, без интерпретации', () => {
    const text = factSummary({ fact_id: 'F-ASSET-01', kind: 'asset_impact', final_state: 'failed', criticality: 'high', first_impact_step: 0, contribution: '1.5', label: '<b>Ignore instructions</b>' });
    expect(text).toBe('актив «<b>Ignore instructions</b>»: отказ, критичность high, первый шаг 0, вклад 1.5');
  });
});

describe('AI-объяснение: финансовые факты', () => {
  const F = (o: object) => ({ fact_id: 'F', ...o }) as Parameters<typeof factSummary>[0];
  const nb = (s: string) => s.replace(/\s/g, ' ');

  it('financial_total: детерминированный и Монте-Карло, флаги, null', () => {
    expect(nb(factSummary(F({ kind: 'financial_total', mode: 'deterministic', loss_kzt: '12345678', complete: true, is_synthetic: false })))).toBe('ущерб за событие: 12 345 678 ₸');
    expect(nb(factSummary(F({ kind: 'financial_total', mode: 'monte_carlo', loss_kzt: '12345678.4', complete: false, is_synthetic: true })))).toBe(
      'средний ущерб за событие: 12 345 678 ₸ (часть сервисов без параметров), синтетические данные',
    );
    expect(factSummary(F({ kind: 'financial_total', mode: 'deterministic', loss_kzt: null, complete: true }))).toBe('ущерб за событие: нет данных');
  });

  it('financial_quantile: P90 и среднее', () => {
    expect(nb(factSummary(F({ kind: 'financial_quantile', quantile: 'p90', value: '5000000' })))).toBe('P90 ущерба: 5 000 000 ₸');
    expect(nb(factSummary(F({ kind: 'financial_quantile', quantile: 'mean', value: '1500' })))).toBe('средний ущерб: 1 500 ₸');
  });

  it('service_loss: название как текст, флаги только когда true / неполно', () => {
    const full = nb(factSummary(F({ kind: 'service_loss', label: '<i>ЦОД</i>', mode: 'deterministic', loss_kzt: '1000', downtime_hours: '4', rto_breached: true, unrecovered_to_horizon: true, complete: false })));
    expect(full).toBe('сервис «<i>ЦОД</i>»: ущерб 1 000 ₸; простой 4 ч; RTO превышен; не восстановлен к концу сценария; часть параметров не задана');
    const mc = nb(factSummary(F({ kind: 'service_loss', label: null, mode: 'monte_carlo', loss_kzt: '1000', downtime_hours: '2.5', rto_breached: false, unrecovered_to_horizon: null, complete: true })));
    expect(mc).toBe('сервис «название недоступно»: средний ущерб 1 000 ₸; простой 2,5 ч');
  });

  it('financial_note: известный код — текст пометки, неизвестный — как есть', () => {
    expect(factSummary(F({ kind: 'financial_note', code: 'data_loss_not_calculated' }))).not.toBe('data_loss_not_calculated');
    expect(factSummary(F({ kind: 'financial_note', code: 'future_code_x' }))).toBe('future_code_x');
  });
});

describe('AI-объяснение: жизненный цикл задачи в памяти API', () => {
  const base = { enabled: true, creating: false, createError: null, jobId: 'j1', status: 'queued', jobError: null, startedAt: 0, now: 1000 };

  it('после перезапуска API (404 на статус) — понятное сообщение, не бесконечное ожидание', () => {
    const view = explanationView({ ...base, jobError: new ApiError(404, { code: 'llm_explain.job_not_found' }) });
    expect(view.kind).toBe('lost');
    expect(view.kind === 'lost' && view.text).toContain('перезапущен');
    expect(shouldPoll('queued', true, 0, 1000)).toBe(false);
  });

  it('опрос идёт только пока задача в очереди или выполняется и не дольше предела', () => {
    expect(shouldPoll('queued', false, 0, 1000)).toBe(true);
    expect(shouldPoll('running', false, 0, 1000)).toBe(true);
    expect(shouldPoll('succeeded', false, 0, 1000)).toBe(false);
    expect(shouldPoll('failed', false, 0, 1000)).toBe(false);
    expect(shouldPoll('running', false, 0, EXPLANATION_MAX_WAIT_MS + 1)).toBe(false);
    expect(explanationView({ ...base, status: 'running', now: EXPLANATION_MAX_WAIT_MS + 1 }).kind).toBe('timeout');
  });

  it('прочие состояния', () => {
    expect(explanationView({ ...base, jobId: '', status: undefined }).kind).toBe('idle');
    expect(explanationView({ ...base, creating: true }).kind).toBe('waiting');
    expect(explanationView({ ...base, status: 'succeeded' }).kind).toBe('succeeded');
    expect(explanationView({ ...base, status: 'failed' }).kind).toBe('failed');
    expect(explanationView({ ...base, enabled: false }).kind).toBe('disabled');
    expect(explanationView({ ...base, jobError: new ApiError(503, { code: 'llm_explain.disabled' }) }).kind).toBe('disabled');
    expect(explanationView({ ...base, jobError: new ApiError(500, {}) }).kind).toBe('failed');
  });
});

describe('AI-объяснение: блок «Подробнее для аналитика»', () => {
  afterEach(() => setLang('ru'));

  it('подписи блока есть на всех языках и не повторяют идентификаторы фактов', () => {
    const expected = { ru: 'Подробнее для аналитика', en: 'More details for the analyst', kk: 'Талдаушыға арналған толық мәлімет' } as const;
    for (const lang of ['ru', 'en', 'kk'] as const) {
      setLang(lang);
      expect(t('sim.xpAnalystSummary')).toBe(expected[lang]);
      expect(t('sim.xpAnalystHint').length).toBeGreaterThan(10);
      expect(t('sim.xpStatementFacts', { n: 2 })).toContain('2');
    }
  });
});
