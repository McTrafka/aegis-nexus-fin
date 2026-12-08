// Форма новой оценки риска 5×5 с необязательными годовыми частотами (FIN-1.0, AssessmentCreate 0.23.0).

import { useState } from 'react';
import { useAssessRisk } from '../api/queries';
import type { AssessmentCreate } from '../api/types';
import { parseFrequencyInput } from '../lib/finance';
import { t } from '../i18n/core';
import { ErrorPanel } from './ErrorPanel';
import { useToast } from './Toast';
import { Field } from './ui';

const LEVELS = [1, 2, 3, 4, 5];

export function AssessmentForm({ riskId, onDone }: { riskId: string; onDone: () => void }) {
  const assess = useAssessRisk(riskId);
  const toast = useToast();
  const [likelihood, setLikelihood] = useState('3');
  const [impact, setImpact] = useState('3');
  const [resLikelihood, setResLikelihood] = useState('');
  const [resImpact, setResImpact] = useState('');
  const [rationale, setRationale] = useState('');
  const [freq, setFreq] = useState('');
  const [resFreq, setResFreq] = useState('');
  const [errors, setErrors] = useState<{ freq?: string; resFreq?: string; resImpact?: string }>({});

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const f = parseFrequencyInput(freq);
    const rf = parseFrequencyInput(resFreq);
    const next: typeof errors = {};
    if (!f.ok) next.freq = t('fin.errFrequency');
    if (!rf.ok) next.resFreq = t('fin.errFrequency');
    else if (rf.value !== null && !resLikelihood) next.resFreq = t('fin.errResidualNeedsLikelihood');
    if (!!resLikelihood !== !!resImpact) next.resImpact = t('fin.errResidualPair');
    setErrors(next);
    if (Object.keys(next).length || !f.ok || !rf.ok) return;
    const body: AssessmentCreate = {
      likelihood: Number(likelihood),
      impact: Number(impact),
      residual_likelihood: resLikelihood ? Number(resLikelihood) : null,
      residual_impact: resImpact ? Number(resImpact) : null,
      rationale: rationale.trim() || null,
      annual_frequency: f.value,
      residual_annual_frequency: rf.value,
    };
    assess.mutate(body, {
      onSuccess: () => {
        toast(t('fin.assessSaved'));
        onDone();
      },
    });
  };

  const select = (id: string, value: string, set: (v: string) => void, optional = false) => (
    <select id={id} value={value} onChange={(e) => set(e.target.value)}>
      {optional && <option value="">{t('fin.notSet')}</option>}
      {LEVELS.map((n) => <option key={n} value={n}>{n}</option>)}
    </select>
  );

  return (
    <form className="form form--grid" onSubmit={submit} noValidate data-testid="assessment-form">
      <Field label={t('fin.asLikelihood')} htmlFor="as-likelihood">{select('as-likelihood', likelihood, setLikelihood)}</Field>
      <Field label={t('fin.asImpact')} htmlFor="as-impact">{select('as-impact', impact, setImpact)}</Field>
      <Field label={t('fin.asResLikelihood')} htmlFor="as-res-likelihood">{select('as-res-likelihood', resLikelihood, setResLikelihood, true)}</Field>
      <Field label={t('fin.asResImpact')} htmlFor="as-res-impact" error={errors.resImpact}>{select('as-res-impact', resImpact, setResImpact, true)}</Field>
      <Field label={t('fin.asFrequency')} htmlFor="as-freq" hint={t('fin.asFrequencyHint')} error={errors.freq}>
        <input id="as-freq" inputMode="decimal" value={freq} onChange={(e) => setFreq(e.target.value)} aria-invalid={!!errors.freq} />
      </Field>
      <Field label={t('fin.asResFrequency')} htmlFor="as-res-freq" hint={t('fin.asResFrequencyHint')} error={errors.resFreq}>
        <input id="as-res-freq" inputMode="decimal" value={resFreq} onChange={(e) => setResFreq(e.target.value)} aria-invalid={!!errors.resFreq} />
      </Field>
      <Field label={t('fin.asRationale')} htmlFor="as-rationale">
        <textarea id="as-rationale" rows={3} maxLength={5000} value={rationale} onChange={(e) => setRationale(e.target.value)} />
      </Field>
      <ErrorPanel error={assess.error} compact />
      <div className="form__actions">
        <button type="button" className="btn" onClick={onDone}>{t('fin.cancel')}</button>
        <button type="submit" className="btn btn--primary" disabled={assess.isPending}>{t('fin.assessSave')}</button>
      </div>
    </form>
  );
}
