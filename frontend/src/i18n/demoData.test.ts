import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it } from 'vitest';
import { setLang } from './core';
import { demoKeys, localizeData, localizeDataIn, normalizeDemoKey } from './demoData';
import { DataTable } from '../components/DataTable';
import { columns as riskColumns } from '../pages/RisksPage';
import type { RiskRead } from '../api/types';
import { serviceLabel } from '../lib/names';
import { normalizeResult } from '../lib/result';

afterEach(() => setLang('ru'));

/** Фикстура: все различные демо-тексты со стенда; строки `вид,текст`, без заголовка. */
function readFixture(): Array<{ kind: string; text: string }> {
  const raw = readFileSync(join(__dirname, 'demoData.fixture.csv'), 'utf8').replace(/^﻿/, '');
  return raw
    .split(/\r?\n/)
    .filter((l) => l.trim())
    .map((line) => {
      const comma = line.indexOf(',');
      let text = line.slice(comma + 1);
      if (text.startsWith('"') && text.endsWith('"')) text = text.slice(1, -1).replace(/""/g, '"');
      return { kind: line.slice(0, comma), text };
    });
}

const CYRILLIC = /[А-Яа-яЁё]/;
const rows = readFixture();
const KK_SAME = new Set(['SMS-провайдер', 'Биллинг']);
const cyr = rows.filter((r) => CYRILLIC.test(r.text));

describe('демо-данные: словарь', () => {
  it('фикстура прочитана целиком (83 строки, 80 с кириллицей)', () => {
    expect(rows).toHaveLength(83);
    expect(cyr).toHaveLength(80);
  });

  it.each(cyr.map((r) => [r.kind, r.text] as const))('%s: есть непустые ru/en/kk перевод «%s»', (_kind, text) => {
    const ru = localizeDataIn('ru', text);
    const en = localizeDataIn('en', text);
    const kk = localizeDataIn('kk', text);
    expect(ru).toBe(text);
    expect(en).not.toBe(text);
    // казахская форма совпадает с русской только у заимствованных слов
    if (!KK_SAME.has(text)) expect(kk).not.toBe(text);
    expect(en.trim()).not.toBe('');
    expect(kk.trim()).not.toBe('');
    // английский текст не содержит кириллицы (коды и латиница сохраняются)
    expect(CYRILLIC.test(en)).toBe(false);
  });

  it('описания рисков: и старый (строчные аббревиатуры), и исправленный русский текст дают один перевод', () => {
    const fixed = (scn: string) => rows.find((r) => r.kind === 'risk' && r.text.includes(`«${scn}»`))!.text;
    for (const [bad, good] of [
      ['Демо: отказ электропитания цод', 'Демо: отказ электропитания ЦОД'],
      ['Демо: шифровальщик в субд ядра', 'Демо: шифровальщик в СУБД ядра'],
    ]) {
      const oldText = fixed(bad);
      const newText = fixed(good);
      expect(newText).toBe(oldText.replace(bad, good));
      for (const lang of ['en', 'kk'] as const) {
        const tr = localizeDataIn(lang, newText);
        expect(tr).toBe(localizeDataIn(lang, oldText));
        expect(tr).not.toBe(newText);
      }
      expect(localizeDataIn('en', newText)).not.toMatch(/(dc|dbms)/);
    }
  });

  it('в словаре нет лишних ключей: каждый ключ есть в фикстуре', () => {
    const fixture = new Set(cyr.map((r) => normalizeDemoKey(r.text)));
    expect(demoKeys().filter((k) => !fixture.has(k))).toEqual([]);
    expect(demoKeys()).toHaveLength(fixture.size);
  });

  it('коды и сокращения сохраняются', () => {
    const model = 'Синтетическая демонстрационная модель AEGIS-DEMO-INFRA-1.0. Не описывает реальную организацию. Веса, вероятности распространения, задержки, RTO/RPO и составы групп резервирования — допущения для демонстрации, а не измерения.';
    expect(localizeDataIn('en', model)).toContain('AEGIS-DEMO-INFRA-1.0');
    expect(localizeDataIn('kk', model)).toContain('RTO/RPO');
    expect(localizeDataIn('en', 'СУБД биллинга')).toBe('Billing DBMS');
    expect(localizeDataIn('en', 'Электропитание ЦОД (ИБП)')).toContain('Data centre');
    expect(localizeDataIn('kk', 'Электропитание ЦОД (ИБП)')).toContain('ДОД');
  });
});

describe('localizeData', () => {
  it('RU возвращает вход без изменений', () => {
    for (const r of rows) expect(localizeData(r.text)).toBe(r.text);
    expect(localizeData('Любой текст пользователя')).toBe('Любой текст пользователя');
  });

  it('неизвестный текст проходит как есть на любом языке', () => {
    for (const lang of ['en', 'kk'] as const) {
      setLang(lang);
      expect(localizeData('Мой собственный риск')).toBe('Мой собственный риск');
      expect(localizeData('Billing')).toBe('Billing');
      expect(localizeData('')).toBe('');
    }
  });

  it('null и undefined возвращаются как есть', () => {
    setLang('en');
    expect(localizeData(null)).toBeNull();
    expect(localizeData(undefined)).toBeUndefined();
  });

  it('смена языка меняет результат', () => {
    const text = 'Платёжный сервис';
    expect(localizeData(text)).toBe(text);
    setLang('en');
    expect(localizeData(text)).toBe('Payment service');
    setLang('kk');
    expect(localizeData(text)).toBe('Төлем сервисі');
    setLang('ru');
    expect(localizeData(text)).toBe(text);
  });

  it('ключ нормализуется: пробелы по краям и повторы не мешают', () => {
    setLang('en');
    expect(localizeData('  Платёжный   сервис \n')).toBe('Payment service');
  });
});

describe('показ демо-данных в интерфейсе', () => {
  const risk = {
    id: 'r1',
    code: 'DEMO-R03',
    title: 'Отказ электропитания ЦОД останавливает большую часть контура',
    category: 'operational',
    status: 'open',
    latest_inherent_score: null,
    latest_residual_score: null,
    open_action_count: 0,
    action_count: 0,
  } as unknown as RiskRead;

  const render = () =>
    renderToStaticMarkup(createElement(DataTable<RiskRead>, { columns: riskColumns(), rows: [risk], rowKey: (r) => r.id }));

  it('название демо-риска в таблице: RU как в базе, EN переведено, код DEMO-R03 цел', () => {
    expect(render()).toContain(risk.title);
    setLang('en');
    const html = render();
    expect(html).toContain('Data centre power failure halts most of the environment');
    expect(html).toContain('DEMO-R03');
    expect(html).not.toContain('Отказ электропитания ЦОД');
    setLang('kk');
    expect(render()).toContain('ДОД электр қоректенуінің істен шығуы');
  });

  it('риск, созданный пользователем, остаётся как введён', () => {
    setLang('en');
    const own = { ...risk, title: 'Утечка данных из CRM' } as RiskRead;
    const html = renderToStaticMarkup(createElement(DataTable<RiskRead>, { columns: riskColumns(), rows: [own], rowKey: (r) => r.id }));
    expect(html).toContain('Утечка данных из CRM');
  });

  it('название сервиса из каталога модели и из результата переводится', () => {
    setLang('en');
    const id = '3f2a9c1e-1111-4222-8333-444455556666';
    expect(serviceLabel({ id, name: id }, new Map([[id, 'Онлайн-платежи клиентов']]))).toBe('Customer online payments');
    expect(serviceLabel({ id, name: 'Выставление счетов' })).toBe('Invoicing');
    expect(serviceLabel({ id, name: 'Свой сервис' })).toBe('Свой сервис');
    const res = normalizeResult({ components: [{ id: 'c1', name: 'Платёжный сервис' }], services: [{ id: 's1', name: 'Личный кабинет клиента' }] });
    expect(res.components[0].name).toBe('Payment service');
    expect(res.services[0].name).toBe('Customer account area');
  });
});

describe('формы и запросы не получают перевод', () => {
  function sources(dir: string): string[] {
    return readdirSync(dir).flatMap((f) => {
      const p = join(dir, f);
      if (statSync(p).isDirectory()) return sources(p);
      return /\.(ts|tsx)$/.test(f) && !/\.test\./.test(f) ? [p] : [];
    });
  }
  const FORBIDDEN = /defaultValues|useState|useForm|\.mutate|mutateAsync|etag|JSON\.stringify|\bvalue=\{[^}]*localizeData|\bbody\b/;

  it('localizeData не встречается рядом с начальными значениями форм, value=, телом и мутациями запросов', () => {
    const offenders: string[] = [];
    for (const file of sources(join(__dirname, '..'))) {
      if (file.endsWith('demoData.ts')) continue;
      readFileSync(file, 'utf8')
        .split(/\r?\n/)
        .forEach((line, i) => {
          if (line.includes('localizeData(') && FORBIDDEN.test(line)) offenders.push(`${file}:${i + 1}: ${line.trim()}`);
        });
    }
    expect(offenders).toEqual([]);
  });

  it('формы редактирования модели берут исходный русский текст из данных', () => {
    const src = readFileSync(join(__dirname, '..', 'pages', 'ModelDetailPage.tsx'), 'utf8');
    expect(src).toMatch(/defaultValues: \{ name: model\.name, description: model\.description \?\? '' \}/);
  });
});
