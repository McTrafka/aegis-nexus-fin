import { describe, expect, it } from 'vitest';
import { readyState } from './health';
import { ApiError } from '../api/problem';
import { csvCell, toCsv } from './csv';
import { shortChecksum, shortId } from './format';
import { can, knownOperations, userRoles } from '../auth/rbac';
import spec from '../../contract/openapi-0.23.0-working.json';

describe('csv', () => {
  it('экранирует кавычки, запятые и переводы строк', () => {
    expect(csvCell('a,"b"\nc')).toBe('"a,""b""\nc"');
  });
  it('нейтрализует formula injection', () => {
    expect(csvCell('=HYPERLINK("x")')).toBe(`"'=HYPERLINK(""x"")"`);
    expect(csvCell('@SUM(A1)')).toBe("'@SUM(A1)");
  });
  it('оставляет отрицательные числа числами', () => {
    expect(csvCell(-1.5)).toBe('-1.5');
  });
  it('toCsv добавляет BOM и CRLF', () => {
    const out = toCsv(['a', 'b'], [[1, null]]);
    expect(out.startsWith('﻿a,b\r\n1,')).toBe(true);
  });
});

describe('format', () => {
  it('сокращает UUID', () => expect(shortId('123e4567-e89b-12d3-a456-426614174000')).toBe('123e4567…'));
  it('сокращает checksum', () => expect(shortChecksum('sha256:' + 'a'.repeat(64))).toBe('aaaaaaaaaaaa…aaaa'));
});

describe('rbac (зеркало backend)', () => {
  const u = (...roles: Array<'Admin' | 'Modeler' | 'Analyst' | 'Viewer'>) => ({ id: '1', username: 'u', roles });
  it('роли из UserSummary.roles в каноническом порядке', () => {
    expect(userRoles(u('Viewer', 'Admin', 'Analyst'))).toEqual(['Admin', 'Analyst', 'Viewer']);
  });
  it('Viewer читает и экспортирует, но не запускает симуляции', () => {
    expect(can(u('Viewer'), 'POST /api/v1/simulation-runs')).toBe(false);
    expect(can(u('Viewer'), 'GET /api/v1/simulation-runs/{run_id}/export')).toBe(true);
  });
  it('Modeler редактирует модели и импортирует, но не запускает симуляции', () => {
    expect(can(u('Modeler'), 'POST /api/v1/models')).toBe(true);
    expect(can(u('Modeler'), 'POST /api/v1/imports')).toBe(true);
    expect(can(u('Modeler'), 'POST /api/v1/simulation-runs')).toBe(false);
  });
  it('Analyst запускает симуляции и ведёт сценарии, но не меняет модели', () => {
    expect(can(u('Analyst'), 'POST /api/v1/simulation-runs')).toBe(true);
    expect(can(u('Analyst'), 'POST /api/v1/scenarios')).toBe(true);
    expect(can(u('Analyst'), 'POST /api/v1/models')).toBe(false);
  });
  it('публикация модели — только Admin', () => {
    expect(can(u('Modeler'), 'POST /api/v1/models/{model_id}/publish')).toBe(false);
    expect(can(u('Admin'), 'POST /api/v1/models/{model_id}/publish')).toBe(true);
  });
  it('без пользователя — ничего', () => expect(can(null, 'GET /api/v1/risks')).toBe(false));
  it('операции без требований — только аутентификация', () => expect(can(u('Viewer'), 'GET /api/v1/models')).toBe(true));
  it('матрица операций совпадает с OpenAPI', () => {
    const contract = spec as unknown as { paths: Record<string, Record<string, unknown>> };
    const ops = Object.entries(contract.paths).flatMap(([p, o]) =>
      Object.keys(o).filter((m) => ['get', 'post', 'put', 'patch', 'delete'].includes(m)).map((m) => `${m.toUpperCase()} ${p}`),
    );
    expect([...ops].sort()).toEqual([...knownOperations()].sort());
  });
});

describe('readyState (/health/ready)', () => {
  const ok = (data: { status: string; database: string }) => readyState({ isLoading: false, error: null, data });
  it('официальный ответ backend ready + available → ok', () => {
    expect(ok({ status: 'ready', database: 'available' })).toEqual({ tone: 'ok', text: 'готово' });
  });
  it('401 — предупреждение о сессии, а не падение API', () => {
    expect(readyState({ isLoading: false, error: new ApiError(401, {}) })).toEqual({ tone: 'warn', text: 'нет сессии' });
  });
  it('503 (БД недоступна) → error', () => {
    expect(readyState({ isLoading: false, error: new ApiError(503, { code: 'service.not_ready' }) })).toEqual({ tone: 'error', text: 'недоступно' });
  });
  it('сетевая ошибка → error', () => {
    expect(readyState({ isLoading: false, error: new TypeError('Failed to fetch') }).tone).toBe('error');
  });
  it('неизвестное состояние → warn', () => {
    expect(ok({ status: 'not_ready', database: 'error' }).tone).toBe('warn');
    expect(ok({ status: 'ready', database: 'unavailable' }).tone).toBe('warn');
    expect(ok({ status: 'ready', database: 'ok' }).tone).toBe('warn');
    expect(ok({ status: 'degraded', database: 'available' }).tone).toBe('warn');
    expect(ok({ status: '', database: '' }).tone).toBe('warn');
  });
  it('загрузка → muted', () => {
    expect(readyState({ isLoading: true, error: null }).tone).toBe('muted');
  });
});
