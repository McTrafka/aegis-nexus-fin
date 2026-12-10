// «Экономика мер» в сравнении запусков (FIN-1.0 §5): снижение ущерба, ALE до/после, затраты, ROSI, окупаемость.

import {
  comparisonFrequencySource,
  formatFrequency,
  formatKzt,
  formatKztCompact,
  formatPayback,
  formatRosiPercent,
  noteText,
  type ComparisonFinancial,
} from '../lib/finance';
import { t } from '../i18n/core';
import { Card, KeyValue, Notice, Stat } from './ui';

/** title: null — без заголовка карточки (рабочая панель уже вывела «Экономика мер» над настройками). */
export function ComparisonEconomics({ financial, title = t('fin.econTitle'), deterministicPair = false }: { financial: ComparisonFinancial | null | undefined; title?: string | null; deterministicPair?: boolean }) {
  if (!financial) {
    return (
      <div data-testid="econ-absent">
        <Notice tone="info">{t('fin.econAbsent')}</Notice>
      </div>
    );
  }
  const f = financial;
  // Пошаговая пара: меры не меняют исход, ROSI и «не окупается» не являются выводом — скрываем, оставляя пояснение.
  const notes = (f.notes ?? []).filter((n) => !deterministicPair || n !== 'not_paying_back');
  return (
    <Card title={title ?? undefined}>
      <div data-testid="econ">
        {deterministicPair && <Notice tone="warn"><span data-testid="econ-det-note">{t('fin.econDetPairNote')}</span></Notice>}
        <div className="stats-grid">
          <Stat label={t('fin.econLossReduction')} value={formatKztCompact(f.loss_reduction_kzt)} hint={formatKzt(f.loss_reduction_kzt)} tone="accent" />
          <Stat label={t('fin.econAleBefore')} value={formatKztCompact(f.baseline_ale_kzt)} hint={formatKzt(f.baseline_ale_kzt)} />
          <Stat label={t('fin.econAleAfter')} value={formatKztCompact(f.treated_ale_kzt)} hint={formatKzt(f.treated_ale_kzt)} />
          <Stat label={t('fin.econAleReduction')} value={formatKztCompact(f.ale_reduction_kzt)} hint={formatKzt(f.ale_reduction_kzt)} tone="ok" />
          <Stat label={t('fin.econFirstYearCost')} value={formatKztCompact(f.first_year_cost_kzt)} hint={formatKzt(f.first_year_cost_kzt)} />
          {!deterministicPair && <Stat label="ROSI" value={<span data-testid="econ-rosi">{formatRosiPercent(f.rosi_percent)}</span>} tone={f.rosi_percent == null ? 'warn' : Number(f.rosi_percent) >= 0 ? 'ok' : 'error'} />}
          {!deterministicPair && <Stat label={t('fin.econPayback')} value={<span data-testid="econ-payback">{formatPayback(f.payback_years, f.pays_back)}</span>} tone={f.pays_back === false ? 'warn' : undefined} />}
        </div>
        <KeyValue
          items={[
            [t('fin.econBaselineLoss'), formatKzt(f.baseline_loss_kzt)],
            [t('fin.econTreatedLoss'), formatKzt(f.treated_loss_kzt)],
            [t('fin.econFrequency'), <>{formatFrequency(f.annual_frequency)} <span className="muted small">({comparisonFrequencySource(f.annual_frequency_source)})</span></>],
            [t('fin.econImplementation'), formatKzt(f.implementation_cost_kzt)],
            [t('fin.econMaintenance'), formatKzt(f.annual_maintenance_kzt)],
          ]}
        />
        {notes.length > 0 && (
          <ul className="plain-list small muted" data-testid="econ-notes">
            {notes.map((n) => (
              <li key={n}>{noteText(n)}</li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
