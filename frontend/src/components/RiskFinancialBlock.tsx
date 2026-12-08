// ALE риска (FIN-1.0 §4): ущерб события, частота, ALE до и после мер, снижение. Данные считает сервер.

import type { ReactNode } from 'react';
import { formatFrequency, formatKzt, noteText, riskFrequencySource, type RiskFinancial } from '../lib/finance';
import { t } from '../i18n/core';
import { Card, KeyValue } from './ui';

/** Частота с пометкой источника: «0,3 раза в год (по шкале вероятности)». */
export function FrequencyWithSource({ value, source }: { value: string | null | undefined; source: RiskFinancial['annual_frequency_source'] }) {
  if (value == null) return <>{t('fin.noData')}</>;
  const src = riskFrequencySource(source);
  return <>{formatFrequency(value)}{src && <span className="muted small"> ({src})</span>}</>;
}

/** Блок «Финансовая оценка» на карточке риска. */
export function RiskFinancialBlock({ financial }: { financial: RiskFinancial | null | undefined }) {
  const rows: Array<[ReactNode, ReactNode]> = financial
    ? [
        [t('fin.riskSingleLoss'), <span data-testid="risk-sle">{formatKzt(financial.single_loss_kzt)}</span>],
        [t('fin.riskFrequency'), <span data-testid="risk-freq"><FrequencyWithSource value={financial.annual_frequency} source={financial.annual_frequency_source} /></span>],
        [t('fin.riskAle'), <strong data-testid="risk-ale">{formatKzt(financial.ale_kzt)}</strong>],
        [t('fin.riskResidualFrequency'), <FrequencyWithSource value={financial.residual_annual_frequency} source={financial.residual_annual_frequency_source} />],
        [t('fin.riskResidualAle'), <span data-testid="risk-residual-ale">{formatKzt(financial.residual_ale_kzt)}</span>],
        [t('fin.riskAleReduction'), <strong data-testid="risk-ale-reduction">{formatKzt(financial.ale_reduction_kzt)}</strong>],
      ]
    : [];
  const notes = financial?.notes ?? [];
  return (
    <Card title={t('fin.riskTitle')}>
      {financial ? <KeyValue items={rows} /> : <p className="muted">{t('fin.riskNoFinancial')}</p>}
      {notes.length > 0 && (
        <ul className="plain-list small muted" data-testid="risk-fin-notes">
          {notes.map((n) => (
            <li key={n}>{noteText(n)}</li>
          ))}
        </ul>
      )}
    </Card>
  );
}
