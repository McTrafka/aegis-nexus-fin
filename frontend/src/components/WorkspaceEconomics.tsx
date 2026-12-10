// Рабочая панель: «Экономика мер» для пары запусков без мер / с мерами (FIN-1.0 §5).
// Запрос сравнения — тот же useComparison, что и на странице сравнения: кэшируется react-query,
// частота события применяется по blur/Enter, а не на каждое нажатие (запрос пишет запись аудита).

import { useEffect, useState } from 'react';
import { useComparison, useRisks, useRuns } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';
import { parseFrequencyInput, type ComparisonFinancial } from '../lib/finance';
import { sortRisksByScenario, riskMatchesScenario } from '../lib/riskRunLink';
import { ComparisonEconomics } from './ComparisonEconomics';
import { ErrorPanel } from './ErrorPanel';
import { Card, Field, Notice, Spinner } from './ui';

export function WorkspaceEconomics({ baselineId, treatedId, modelId, scenarioVersionId, deterministicPair = false }: { baselineId: string; treatedId: string; modelId?: string; scenarioVersionId?: string; deterministicPair?: boolean }) {
  const { can } = useAuth();
  const [mode, setMode] = useState<'default' | 'risk' | 'manual'>('default');
  const [riskId, setRiskId] = useState('');
  const [manualFreq, setManualFreq] = useState('');
  const [applied, setApplied] = useState('');
  const canRisks = can('GET /api/v1/risks');
  const risks = useRisks(canRisks);
  const manual = parseFrequencyInput(manualFreq);
  const manualInvalid = mode === 'manual' && !manual.ok;
  const apply = () => setApplied(manual.ok && manual.value ? manual.value : '');
  const extra = mode === 'risk' && riskId ? { risk_id: riskId } : mode === 'manual' && applied ? { annual_frequency: applied } : {};
  const hasExtra = 'risk_id' in extra || 'annual_frequency' in extra;
  const base = useComparison(baselineId, treatedId);
  const econ = useComparison(baselineId, treatedId, extra);
  const failed = hasExtra && !!econ.error;
  const financial = failed ? undefined : ((econ.data ?? base.data) as { financial?: ComparisonFinancial | null } | undefined)?.financial;
  const runs = useRuns(0, canRisks);
  const scenarioIds = new Set(scenarioVersionId ? [scenarioVersionId] : []);
  const modelRisks = sortRisksByScenario((risks.data?.items ?? []).filter((x) => !!modelId && x.model_id === modelId), scenarioIds, runs.data?.items);
  const pickedRisk = modelRisks.find((x) => x.id === riskId);
  const otherScenario = mode === 'risk' && !!pickedRisk && !riskMatchesScenario(pickedRisk, scenarioIds, runs.data?.items);
  useEffect(() => { setRiskId(''); }, [baselineId, treatedId, modelId]);

  return (
    <div data-testid="ws-economics">
      <Card title={t('fin.econTitle')}>
      <p className="small muted">{t('fin.wsEconPairNote')}</p>
      <div className="form form--grid" data-testid="ws-freq-controls">
        <Field label={t('fin.cmpFreqMode')} htmlFor="ws-freq-mode" hint={t('fin.cmpFreqModeHint')}>
          <select id="ws-freq-mode" value={mode} onChange={(e) => setMode(e.target.value as typeof mode)}>
            <option value="default">{t('fin.cmpFreqDefault')}</option>
            {canRisks && <option value="risk">{t('fin.cmpFreqFromRisk')}</option>}
            <option value="manual">{t('fin.cmpFreqManual')}</option>
          </select>
        </Field>
        {mode === 'risk' && (
          <Field label={t('fin.cmpRisk')} htmlFor="ws-freq-risk" hint={!modelRisks.length && !risks.isLoading ? t('fin.cmpNoRisks') : undefined}>
            <select id="ws-freq-risk" value={riskId} onChange={(e) => setRiskId(e.target.value)}>
              <option value="">{t('sim.gChoose')}</option>
              {modelRisks.map((x) => <option key={x.id} value={x.id}>{`${x.code} — ${localizeData(x.title)}`}</option>)}
            </select>
            {otherScenario && <p className="small muted" role="alert" data-testid="risk-other-scenario">{t('fin.cmpRiskOtherScenario')}</p>}
          </Field>
        )}
        {mode === 'manual' && (
          <Field label={t('fin.cmpFreqValue')} htmlFor="ws-freq-manual" error={manualInvalid ? t('fin.errFrequency') : undefined}>
            <input id="ws-freq-manual" inputMode="decimal" value={manualFreq} onChange={(e) => setManualFreq(e.target.value)} onBlur={apply} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); apply(); } }} aria-invalid={manualInvalid} />
          </Field>
        )}
      </div>
      {hasExtra && econ.error && <ErrorPanel error={econ.error} compact onRetry={() => econ.refetch()} />}
      </Card>
      {base.error && !hasExtra ? (
        <ErrorPanel error={base.error} compact onRetry={() => base.refetch()} />
      ) : base.isLoading || (hasExtra && econ.isLoading && !econ.data) ? (
        <Spinner inline label={t('sim.srComparing')} />
      ) : failed ? null : (
        <ComparisonEconomics financial={financial} title={null} deterministicPair={deterministicPair} />
      )}
    </div>
  );
}

export function WorkspaceEconomicsEmpty({ reason, checked, total }: { reason: 'no-right' | 'no-pair' | 'partial'; checked?: number; total?: number | null }) {
  const text = reason === 'no-right' ? t('fin.wsEconNoRight') : reason === 'partial' ? t('sim.srPartial', { checked: checked ?? 0, total: total ?? '—' }) : t('fin.wsEconNoPair');
  return <Notice tone="info">{text}</Notice>;
}
