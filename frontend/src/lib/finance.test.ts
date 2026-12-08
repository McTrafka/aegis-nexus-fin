import { afterEach, describe, expect, it } from 'vitest';
import { setLang } from '../i18n/core';
import {
  extractFinancial,
  formatFrequency,
  formatKzt,
  formatKztCompact,
  formatPayback,
  formatRosiPercent,
  knownNoteCodes,
  noteText,
  parseAmountInput,
  parseFrequencyInput,
} from './finance';
import { MESSAGES } from '../i18n/messages';

afterEach(() => setLang('ru'));
const NB = ' ';

describe('formatKzt', () => {
  it('groups with non-breaking spaces and puts ₸ after the number', () => {
    expect(formatKzt('9250000.00')).toBe(`9${NB}250${NB}000${NB}₸`);
    expect(formatKzt(9250000)).toBe(`9${NB}250${NB}000${NB}₸`);
  });
  it('shows kopecks in the table form with a decimal comma', () => {
    expect(formatKzt('9250000.5', { kopecks: true })).toBe(`9${NB}250${NB}000,50${NB}₸`);
    expect(formatKzt('1500', { kopecks: true })).toBe(`1${NB}500,00${NB}₸`);
  });
  it('rounds half up without float errors', () => {
    expect(formatKzt('0.5')).toBe(`1${NB}₸`);
    expect(formatKzt('2.4999')).toBe(`2${NB}₸`);
    expect(formatKzt('999999.99')).toBe(`1${NB}000${NB}000${NB}₸`);
  });
  it('keeps precision beyond Number range', () => {
    expect(formatKzt('999999999999999.99', { kopecks: true })).toBe(`999${NB}999${NB}999${NB}999${NB}999,99${NB}₸`);
  });
  it('null and garbage are "no data"', () => {
    expect(formatKzt(null)).toBe('нет данных');
    expect(formatKzt(undefined)).toBe('нет данных');
    expect(formatKzt('abc')).toBe('нет данных');
  });
  it('zero stays zero', () => {
    expect(formatKzt('0.00')).toBe(`0${NB}₸`);
    expect(formatKzt('-0.001', { kopecks: true })).toBe(`0,00${NB}₸`);
  });
  it('follows the interface language', () => {
    setLang('en');
    expect(formatKzt('9250000')).toBe(`9,250,000${NB}₸`);
    expect(formatKzt(null)).toBe('no data');
  });
});

describe('formatKztCompact', () => {
  it('abbreviates millions and billions', () => {
    expect(formatKztCompact('12400000')).toBe(`12,4${NB}млн${NB}₸`);
    expect(formatKztCompact('12000000')).toBe(`12${NB}млн${NB}₸`);
    expect(formatKztCompact('3250000000')).toBe(`3,3${NB}млрд${NB}₸`);
  });
  it('small sums are full', () => {
    expect(formatKztCompact('999999')).toBe(`999${NB}999${NB}₸`);
    expect(formatKztCompact(null)).toBe('нет данных');
  });
});

describe('formatFrequency / ROSI / payback', () => {
  it('uses Russian plural forms', () => {
    expect(formatFrequency('0.3')).toBe('0,3 раза в год');
    expect(formatFrequency('1')).toBe('1 раз в год');
    expect(formatFrequency('3.0000')).toBe('3 раза в год');
    expect(formatFrequency('10')).toBe('10 раз в год');
    expect(formatFrequency(null)).toBe('нет данных');
  });
  it('english forms', () => {
    setLang('en');
    expect(formatFrequency('1')).toBe('1 time a year');
    expect(formatFrequency('0.3')).toBe('0.3 times a year');
  });
  it('rosi percent', () => {
    expect(formatRosiPercent('125.00')).toBe(`125${NB}%`);
    expect(formatRosiPercent('-12.5')).toBe(`-12,5${NB}%`);
    expect(formatRosiPercent(null)).toBe('нет данных');
  });
  it('payback', () => {
    expect(formatPayback('1.8', true)).toBe('1,8 года');
    expect(formatPayback('1', true)).toBe('1 год');
    expect(formatPayback('5', true)).toBe('5 лет');
    expect(formatPayback(null, false)).toBe('не окупается');
    expect(formatPayback(null, undefined)).toBe('нет данных');
  });
});

describe('inputs', () => {
  it('parses amounts per the contract pattern', () => {
    expect(parseAmountInput('')).toEqual({ ok: true, value: null });
    expect(parseAmountInput('1 500 000,5')).toEqual({ ok: true, value: '1500000.5' });
    expect(parseAmountInput('12.345').ok).toBe(false);
    expect(parseAmountInput('-5').ok).toBe(false);
    expect(parseAmountInput('1234567890123456').ok).toBe(false);
  });
  it('parses frequencies in 0..1000', () => {
    expect(parseFrequencyInput('0,3')).toEqual({ ok: true, value: '0.3' });
    expect(parseFrequencyInput('1000')).toEqual({ ok: true, value: '1000' });
    expect(parseFrequencyInput('1001').ok).toBe(false);
    expect(parseFrequencyInput('0.12345').ok).toBe(false);
    expect(parseFrequencyInput('')).toEqual({ ok: true, value: null });
  });
});

describe('notes', () => {
  it('every spec code has text in all languages', () => {
    for (const code of knownNoteCodes()) expect(noteText(code)).not.toBe(code);
    expect(knownNoteCodes()).toHaveLength(16);
    for (const lang of ['ru', 'en', 'kk'] as const) expect(Object.keys(MESSAGES.fin[lang]).length).toBeGreaterThan(100);
  });
  it('unknown server code is shown as is', () => {
    expect(noteText('brand_new_note')).toBe('brand_new_note');
  });
});

describe('extractFinancial', () => {
  it('returns null for old results', () => {
    expect(extractFinancial({ impact_score: '1' })).toBeNull();
    expect(extractFinancial({ financial: null })).toBeNull();
    expect(extractFinancial(undefined)).toBeNull();
  });
  it('returns the block when it looks valid', () => {
    const f = { method_version: 'FIN-1.0', services: [], total: { services_calculated: 0 } };
    expect(extractFinancial({ financial: f })).toBe(f);
  });
});

describe('formatKztCompact rounding carry', () => {
  it('carries into the next unit instead of "1000 млн"', () => {
    expect(formatKztCompact('999960000')).toBe(`1${NB}млрд${NB}₸`);
    expect(formatKztCompact('999949999')).toBe(`999,9${NB}млн${NB}₸`);
  });
});
