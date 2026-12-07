// Карточка «Система» на странице Настроек: версии контракта показываются информационно,
// без ложного требования обновить frontend (приёмка frontend 0.6.0).
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { OPENAPI_VERSION } from '../api/contractVersion';
import { readyState } from '../lib/health';
import { SystemCard } from './SettingsPage';

// Фактические production-значения сервера (API 0.16.2-working).
const PROD = {
  ready: { status: 'ready', database: 'available' },
  contract: { version: '1.0', status: 'frozen' },
  version: '0.16.2-working',
};

function render(frontendOpenapi = OPENAPI_VERSION) {
  return renderToStaticMarkup(
    createElement(SystemCard, {
      ready: readyState({ isLoading: false, error: null, data: PROD.ready }),
      live: 'alive',
      database: PROD.ready.database,
      backendVersion: PROD.version,
      backendContract: PROD.contract,
      frontendOpenapi,
      usedOperations: 1,
    }),
  );
}

describe('Настройки → Система', () => {
  it('контракт backend 1.0 · заморожено и OpenAPI frontend 0.23.0-working: без «Обновите frontend»', () => {
    expect(OPENAPI_VERSION).toBe('0.23.0-working');
    const html = render();
    expect(html).not.toContain('Обновите frontend');
    expect(html).not.toContain('notice--warn');
  });

  it('обе версии видимы как информационные значения', () => {
    const html = render();
    expect(html).toContain('1.0 · заморожено');
    expect(html).toContain('0.23.0-working');
    expect(html).toContain('Контракт API backend');
    expect(html).toContain('OpenAPI сборки frontend');
  });

  it('ready + available отображается как ok, БД — зелёный бейдж', () => {
    const html = render();
    expect(html).toContain('health-value--ok');
    expect(html).toContain('badge--ok" title="available">доступно<');
  });
});
