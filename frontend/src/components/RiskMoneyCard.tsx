// Обзор: денежная сводка по оценённым рискам (суммарный ALE и риск с наибольшим ALE).
// Источник — уже загруженный список рисков (поле financial.ale_kzt), новых запросов нет.

import { Link } from 'react-router';
import type { RiskRead } from '../api/types';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';
import { formatKzt, formatKztCompact } from '../lib/finance';
import { ROUTES } from '../routes';
import { Card, EmptyState, Stat } from './ui';

export function summarizeAle(risks: readonly RiskRead[]): { total: number; count: number; top: RiskRead | null } {
  let total = 0;
  let count = 0;
  let top: RiskRead | null = null;
  let topVal = -Infinity;
  for (const r of risks) {
    const raw = r.financial?.ale_kzt;
    if (raw == null || raw === '') continue;
    const v = Number(raw);
    if (!Number.isFinite(v)) continue;
    total += v;
    count += 1;
    if (v > topVal) { topVal = v; top = r; }
  }
  return { total, count, top };
}

export function RiskMoneyCard({ risks, total, canOpen }: { risks: readonly RiskRead[]; total?: number; canOpen: boolean }) {
  const s = summarizeAle(risks);
  const partial = total !== undefined && total > risks.length;
  return (
    <Card title={t('fin.ovMoneyTitle')} actions={canOpen ? <Link to={ROUTES.workspaceRisks} className="btn btn--sm btn--ghost">{t('fin.ovMoneyLink')}</Link> : undefined}>
      <div data-testid="overview-money">
        {s.count === 0 || !s.top ? (
          <EmptyState>{t('fin.ovMoneyNone')}</EmptyState>
        ) : (
          <>
            <div className="stats-grid">
              <Stat label={t('fin.ovMoneyTotal')} value={formatKztCompact(s.total.toFixed(2))} hint={formatKzt(s.total.toFixed(2))} tone="accent" />
              <Stat label={t('fin.ovMoneyTop')} value={formatKztCompact(s.top.financial?.ale_kzt)} hint={`${s.top.code} — ${localizeData(s.top.title)}`} tone="warn" />
            </div>
            <p className="small muted">{t('fin.ovMoneyNote', { n: s.count })}</p>
            {partial && <p className="small muted" data-testid="overview-money-partial">{t('fin.ovMoneyPartial', { n: risks.length, total })}</p>}
            <p className="small muted">{t('fin.ovMoneyOverlap')}</p>
          </>
        )}
      </div>
    </Card>
  );
}
