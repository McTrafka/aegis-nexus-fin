// Рабочая панель: «Новый запуск моделирования» (/workspace/simulations/new).
//
// Пошаговый мастер поверх тех же операций, что и техническая форма консоли:
// GET /models, GET /scenarios, GET /parameter-sets, GET /control-sets, POST /simulation-runs.
// Правила совместимости и тело запроса — общая чистая логика src/lib/simulationLaunch.ts.

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { newIdempotencyKey } from '../api/http';
import { isApiError } from '../api/problem';
import { useAllComponents, useControlSetEffects, useControlSets, useCreateRun, useModels, useParameterSets, useProtectiveControls, useScenarioVersion, useScenarios } from '../api/queries';
import type { ControlSetRead, ModelRead, ParameterSetRead, ScenarioVersionRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { rolesAllowed } from '../auth/rbac';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, EmptyState, KeyValue, Notice, PageHeader, Spinner } from '../components/ui';
import { useToast } from '../components/Toast';
import { roleLabel } from '../lib/labels';
import { clearLaunchDraft, loadLaunchDraft, saveLaunchDraft } from '../lib/launchDraftStorage';
import { t } from '../i18n/core';
import {
  bodyFingerprint,
  buildRunCreate,
  buildRunPair,
  controlSetsFor,
  hasPrefill,
  initialDraft,
  isPublishedModel,
  iterationLimit,
  launchErrorInfo,
  modelBlocker,
  parameterSetsFor,
  scenariosFor,
  validateDraft,
  type LaunchCatalog,
  type LaunchDraft,
  type LaunchField,
  type RunKind,
} from '../lib/simulationLaunch';
import { ROUTES, workspaceUrl } from '../routes';
import { deterministicNote, deterministicTitle, monteCarloNote } from '../lib/executionSemantics';
import { localizeData } from '../i18n/demoData';

type StepId = 'model' | 'scenario' | 'parameters' | 'measures' | 'confirm';

const STEPS: Array<{ id: StepId; title: string; question: string; fields: LaunchField[] }> = [
  { id: 'model', get title() { return t('sim.nsStepModel'); }, get question() { return t('sim.nsStepModelQ'); }, fields: ['model'] },
  { id: 'scenario', get title() { return t('sim.nsStepScenario'); }, get question() { return t('sim.nsStepScenarioQ'); }, fields: ['scenario'] },
  { id: 'parameters', get title() { return t('sim.nsStepParams'); }, get question() { return t('sim.nsStepParamsQ'); }, fields: ['parameterSet', 'seed', 'iterations'] },
  { id: 'measures', get title() { return t('sim.nsStepMeasures'); }, get question() { return t('sim.nsStepMeasuresQ'); }, fields: ['controlSet'] },
  { id: 'confirm', get title() { return t('sim.nsStepConfirm'); }, get question() { return t('sim.nsStepConfirmQ'); }, fields: ['model', 'scenario', 'parameterSet', 'controlSet', 'seed', 'iterations'] },
];

const MODE_TEXT: Record<string, { title: string; text: string }> = {
  deterministic: { get title() { return t('sim.nsModeDet'); }, get text() { return deterministicNote(); } },
  monte_carlo: { get title() { return t('sim.nsModeMc'); }, get text() { return `${monteCarloNote()} ${t('sim.nsMcExtra')}`; } },
};

const safeNote = () => t('sim.nsSafeNote');

const ToConsole = () => <span className="to-console">{t('sim.ovToConsole')}</span>;

function Choice({ pressed, disabled, onClick, title, meta, note, testId }: {
  pressed: boolean;
  disabled?: boolean;
  onClick: () => void;
  title: ReactNode;
  meta?: ReactNode;
  note?: ReactNode;
  testId?: string;
}) {
  return (
    <button type="button" className="choice" aria-pressed={pressed} disabled={disabled} onClick={onClick} data-testid={testId}>
      <span className="choice__mark" aria-hidden="true">{pressed ? <Icon name="check" size={16} /> : null}</span>
      <span className="choice__body">
        <span className="choice__title">{title}</span>
        {meta && <span className="choice__meta">{meta}</span>}
        {note && <span className="choice__note">{note}</span>}
      </span>
    </button>
  );
}

/** С каких активов начинается атака сценария (0.22.0); без права на состав — названия не показываются. */
function ScenarioStart({ scenario, names }: { scenario: ScenarioVersionRead; names: ReadonlyMap<string, string> }) {
  const detail = useScenarioVersion(scenario.scenario_id, scenario.version_id);
  if (detail.isLoading || detail.error || !detail.data) return null;
  const starts = detail.data.seeds.map((s) => {
    const p = s.initial_failure_probability === null ? null : Number(s.initial_failure_probability);
    const state = s.initial_state === 'failed' ? t('sim.nsFailed') : t('sim.nsDegraded');
    return `${names.get(s.component_id) ?? t('sim.nsModelAsset')} (${state}${p !== null && p < 1 ? `, ${t('sim.nsProb', { p: Math.round(p * 100) })}` : ''})`;
  });
  const shocks = detail.data.common_cause_events.length;
  if (!starts.length && !shocks) return null;
  return (
    <span data-testid="scenario-start">
      {t('sim.nsStartsWith')} {starts.join('; ') || '—'}
      {shocks ? ` · ${t('sim.nsCommonCause', { n: shocks })}` : ''}
    </span>
  );
}

/** Какие меры входят в набор и на какие активы действуют (0.22.0). */
function ControlSetMeasures({ controlSet, names }: { controlSet: ControlSetRead; names: ReadonlyMap<string, string> }) {
  const effects = useControlSetEffects(controlSet.id);
  const controls = useProtectiveControls();
  if (!effects.data) return <>{t('sim.nsEffects', { n: controlSet.effect_count })}</>;
  const controlName = new Map((controls.data?.items ?? []).map((c) => [c.id, localizeData(c.name)] as const));
  const byControl = new Map<string, string[]>();
  for (const e of effects.data.items) {
    const key = controlName.get(e.protective_control_id) ?? t('sim.nsMeasure');
    const target = e.target_type === 'component' ? names.get(e.target_id) ?? t('sim.nsModelAsset') : e.target_type === 'dependency' ? t('sim.nsLinkModel') : t('sim.nsRedGroup');
    byControl.set(key, [...(byControl.get(key) ?? []), target]);
  }
  return (
    <span data-testid="control-set-measures">
      {[...byControl].map(([name, targets]) => `${name} → ${targets.join(', ')}`).join('; ')}
    </span>
  );
}

function SourceError({ name, error, onRetry }: { name: string; error: unknown; onRetry: () => void }) {
  return (
    <div className="source-error" role="alert">
      <strong>{t('sim.nsLoadFail', { name })}</strong>
      <ErrorPanel error={error} compact />
      <button type="button" className="btn btn--sm" onClick={onRetry}>{t('sim.nsRetry')}</button>
    </div>
  );
}

function NoLaunchAccess() {
  const roles = rolesAllowed('POST /api/v1/simulation-runs').map(roleLabel).join(', ');
  return (
    <>
      <PageHeader title={t('sim.nsTitle')} subtitle={t('sim.nsSubtitleNo')} />
      <Card>
        <Notice tone="warn">
          {t('sim.nsNoAccess', { roles: roles || '—' })}
        </Notice>
        <p className="small muted">{safeNote()}</p>
        <Link to={ROUTES.workspace} className="btn">{t('sim.nsBackOverview')}</Link>
      </Card>
    </>
  );
}

export function NewSimulationPage() {
  const { can } = useAuth();
  if (!can('POST /api/v1/simulation-runs')) return <NoLaunchAccess />;
  return <LaunchWizard />;
}

function LaunchWizard() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const toast = useToast();
  const models = useModels();
  const scenarios = useScenarios();
  const parameterSets = useParameterSets();
  const controlSets = useControlSets();
  const create = useCreateRun();

  // Черновик из sessionStorage восстанавливается, если страницу не открыли по ссылке с предзаполнением.
  const [stored] = useState(() => (hasPrefill(params) || params.get('model') ? null : loadLaunchDraft(STEPS.map((x) => x.id))));
  const [draft, setDraft] = useState<LaunchDraft>(() => stored?.draft ?? initialDraft(params));
  const [step, setStep] = useState<StepId>(() => (stored?.step as StepId | undefined) ?? 'model');
  const [touched, setTouched] = useState(false);
  const [pairPartial, setPairPartial] = useState(false);
  useEffect(() => {
    saveLaunchDraft({ step, draft });
  }, [step, draft]);
  const idem = useRef<{ fp: string; key: string } | null>(null);
  // режим «оба запуска»: у запуска без мер свой ключ и своё тело; уже созданный не пересоздаётся при повторе
  const idemBase = useRef<{ fp: string; key: string; runId?: string } | null>(null);
  const prefillApplied = useRef(false);

  const loaded = !!(models.data && scenarios.data && parameterSets.data && controlSets.data);
  const catalog: LaunchCatalog = useMemo(
    () => ({
      models: models.data?.items ?? [],
      scenarios: scenarios.data?.items ?? [],
      parameterSets: parameterSets.data?.items ?? [],
      controlSets: controlSets.data?.items ?? [],
    }),
    [models.data, scenarios.data, parameterSets.data, controlSets.data],
  );
  const issues = useMemo(() => (loaded ? validateDraft(draft, catalog) : {}), [loaded, draft, catalog]);
  // в выборе — только опубликованные модели (на остальных запуск невозможен); выбранная по ссылке остаётся видна
  const launchable = catalog.models.filter((m) => isPublishedModel(m) || m.id === draft.modelId);
  const hiddenModels = catalog.models.length - launchable.length;
  // названия активов выбранной модели — для начала атаки и целей мер
  const modelComponents = useAllComponents(draft.modelId || null, !!draft.modelId);
  const componentNames = useMemo(() => new Map((modelComponents.data?.items ?? []).map((c) => [c.id, localizeData(c.name)] as const)), [modelComponents.data]);

  // Предзаполнение (повтор или сопоставимый запуск): сразу к первому шагу с проблемой или к проверке
  useEffect(() => {
    if (!loaded || prefillApplied.current || !hasPrefill(params)) return;
    prefillApplied.current = true;
    const first = STEPS.find((s) => s.id !== 'confirm' && s.fields.some((f) => issues[f]));
    setStep(first ? first.id : 'confirm');
    setTouched(true);
  }, [loaded, params, issues]);

  // единственный вариант выбирать незачем: единственная доступная модель выбирается сама
  // (сценарий и набор параметров, если он один, подставляются в chooseModel/chooseScenario)
  const soleModel = launchable.filter((m) => !modelBlocker(m, catalog.scenarios, catalog.models));
  useEffect(() => {
    if (!loaded || draft.modelId || soleModel.length !== 1) return;
    const m = soleModel[0];
    const sc = scenariosFor(m.id, catalog.scenarios, catalog.models);
    const only = sc.length === 1 ? sc[0] : undefined;
    const ps = only ? parameterSetsFor(only, catalog.parameterSets) : [];
    setDraft((d) => (d.modelId ? d : { ...d, modelId: m.id, scenarioVersionId: only?.version_id ?? '', parameterSetId: ps.length === 1 ? ps[0].id : '' }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, draft.modelId, soleModel.length, soleModel[0]?.id]);

  const model = catalog.models.find((m) => m.id === draft.modelId);
  const scenario = catalog.scenarios.find((s) => s.version_id === draft.scenarioVersionId);
  const parameterSet = catalog.parameterSets.find((p) => p.id === draft.parameterSetId);
  const controlSet = catalog.controlSets.find((c) => c.id === draft.controlSetId);
  const scenarioOptions = scenariosFor(draft.modelId, catalog.scenarios, catalog.models);
  const psOptions = parameterSetsFor(scenario, catalog.parameterSets);
  const csOptions = controlSetsFor(scenario, catalog.controlSets);
  const limit = iterationLimit(parameterSet);

  const update = (patch: Partial<LaunchDraft>) => {
    setPairPartial(false);
    setDraft((d) => ({ ...d, ...patch }));
  };
  const chooseModel = (m: ModelRead) => {
    if (m.id === draft.modelId) return;
    const sc = scenariosFor(m.id, catalog.scenarios, catalog.models);
    update({ modelId: m.id, scenarioVersionId: sc.length === 1 ? sc[0].version_id : '', parameterSetId: '', controlSetId: '', iterations: '' });
  };
  const chooseScenario = (s: ScenarioVersionRead) => {
    if (s.version_id === draft.scenarioVersionId) return;
    const ps = parameterSetsFor(s, catalog.parameterSets);
    const cs = controlSetsFor(s, catalog.controlSets);
    update({
      scenarioVersionId: s.version_id,
      parameterSetId: ps.some((p) => p.id === draft.parameterSetId) ? draft.parameterSetId : ps.length === 1 ? ps[0].id : '',
      controlSetId: cs.some((c) => c.id === draft.controlSetId) ? draft.controlSetId : '',
    });
  };
  const chooseParameterSet = (p: ParameterSetRead) => update({ parameterSetId: p.id, iterations: p.mode === 'monte_carlo' ? draft.iterations : '' });
  const chooseKind = (kind: RunKind) => update({ kind, controlSetId: kind !== 'baseline' ? (draft.controlSetId || (csOptions.length === 1 ? csOptions[0].id : '')) : '' });
  const chooseControlSet = (c: ControlSetRead) => update({ kind: draft.kind === 'both' ? 'both' : 'treated', controlSetId: c.id });

  const stepIndex = STEPS.findIndex((s) => s.id === step);
  const stepDef = STEPS[stepIndex];
  const stepIssues = stepDef.fields.filter((f) => issues[f]);
  const stepOk = loaded && stepIssues.length === 0;
  const reachable = (i: number) => i <= stepIndex || STEPS.slice(0, i).every((s) => s.fields.every((f) => !issues[f]));
  const go = (id: StepId) => {
    setTouched(false);
    setStep(id);
    window.scrollTo?.({ top: 0 });
  };
  const next = () => {
    if (!stepOk) {
      setTouched(true);
      return;
    }
    go(STEPS[stepIndex + 1].id);
  };

  const body = loaded ? buildRunCreate(draft, catalog) : null;
  const pairBody = loaded ? buildRunPair(draft, catalog) : null;
  const submitKeyed = async (ref: typeof idem, b: NonNullable<typeof body>) => {
    const fp = bodyFingerprint(b);
    if (!ref.current || ref.current.fp !== fp) ref.current = { fp, key: newIdempotencyKey() };
    return create.mutateAsync({ body: b, idempotencyKey: ref.current.key });
  };
  const pairBusy = useRef(false);
  const launchPair = async () => {
    if (!pairBody) {
      setTouched(true);
      return;
    }
    // защита от второго нажатия в промежутке между двумя запросами
    if (pairBusy.current) return;
    pairBusy.current = true;
    setPairPartial(false);
    try {
      const fpB = bodyFingerprint(pairBody.baseline);
      if (!idemBase.current || idemBase.current.fp !== fpB) idemBase.current = { fp: fpB, key: newIdempotencyKey() };
      // сначала запуск без мер, затем с мерами; повтор после сбоя второго использует тот же ключ первого
      if (!idemBase.current.runId) {
        const base = await create.mutateAsync({ body: pairBody.baseline, idempotencyKey: idemBase.current.key });
        idemBase.current.runId = base.run_id;
      }
      let treatedRun;
      try {
        treatedRun = await submitKeyed(idem, pairBody.treated);
      } catch (e) {
        if (isApiError(e) && e.code === 'idempotency.conflict') idem.current = null;
        setPairPartial(true);
        return;
      }
      idem.current = null;
      idemBase.current = null;
      clearLaunchDraft();
      toast(t('sim.nsToastPair'));
      // страница результата запуска с мерами сама находит пару и показывает экономику
      navigate(workspaceUrl.run(treatedRun.run_id));
    } catch (e) {
      if (isApiError(e) && e.code === 'idempotency.conflict') idemBase.current = null;
    } finally {
      pairBusy.current = false;
    }
  };
  const launch = async () => {
    if (draft.kind === 'both') return launchPair();
    if (!body) {
      setTouched(true);
      return;
    }
    const fp = bodyFingerprint(body);
    if (!idem.current || idem.current.fp !== fp) idem.current = { fp, key: newIdempotencyKey() };
    try {
      const accepted = await create.mutateAsync({ body, idempotencyKey: idem.current.key });
      idem.current = null;
      clearLaunchDraft();
      toast(t('sim.nsToast'));
      navigate(workspaceUrl.run(accepted.run_id));
    } catch (e) {
      // ключ уже использован для другого тела — следующий запуск получит новый
      if (isApiError(e) && e.code === 'idempotency.conflict') idem.current = null;
    }
  };
  const refetchAll = () => {
    models.refetch();
    scenarios.refetch();
    parameterSets.refetch();
    controlSets.refetch();
  };

  const sources = [
    { name: t('sim.nsSrcModels'), q: models },
    { name: t('sim.nsSrcScenarios'), q: scenarios },
    { name: t('sim.nsSrcParams'), q: parameterSets },
    { name: t('sim.nsSrcControlSets'), q: controlSets },
  ];
  const failedSources = sources.filter((s) => s.q.error && !s.q.data);
  const loading = sources.some((s) => s.q.isLoading);
  const err = create.error;
  const errInfo = err ? (isApiError(err) ? launchErrorInfo(err.status, err.code) : launchErrorInfo(0)) : null;
  const show = (f: LaunchField) => (touched ? issues[f] : undefined);

  return (
    <>
      <PageHeader
        title={t('sim.nsTitle')}
        subtitle={t('sim.nsSubtitle')}
      />
      <Notice tone="ok">
        <strong>{t('sim.nsSafeBold')}</strong> {safeNote()}
      </Notice>

      <ol className="stepper" aria-label={t('sim.nsStepsAria')}>
        {STEPS.map((s, i) => {
          const state = i === stepIndex ? 'current' : i < stepIndex ? 'done' : 'todo';
          return (
            <li key={s.id} className={`stepper__item stepper__item--${state}`} aria-current={state === 'current' ? 'step' : undefined}>
              <button
                type="button"
                className="stepper__btn"
                aria-label={t('sim.nsStepAria', { n: i + 1, title: s.title })}
                disabled={i === stepIndex || !reachable(i) || !loaded}
                onClick={() => go(s.id)}
              >
                <span className="stepper__num" aria-hidden="true">{state === 'done' ? <Icon name="check" size={14} /> : i + 1}</span>
                <span className="stepper__text">
                  <span className="stepper__title">{s.title}</span>
                  <span className="stepper__q">{s.question}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>

      {failedSources.map((s) => (
        <SourceError key={s.name} name={s.name} error={s.q.error} onRetry={() => s.q.refetch()} />
      ))}

      <Card title={t('sim.nsCardTitle', { n: stepIndex + 1, total: STEPS.length, title: stepDef.title })} className="wizard">
        {loading && !loaded ? (
          <Spinner label={t('sim.nsLoading')} />
        ) : !loaded ? (
          <EmptyState>{t('sim.nsNoData')}</EmptyState>
        ) : step === 'model' ? (
          <section aria-label={t('sim.nsModelAria')}>
            <p className="wizard__lead">{t('sim.nsModelLead')}</p>
            {hiddenModels > 0 && (
              <p className="small muted" data-testid="hidden-models">{t('sim.nsHiddenModels', { n: hiddenModels })}</p>
            )}
            {launchable.length ? (
              <div className="choices">
                {launchable.map((m) => {
                  const blocker = modelBlocker(m, catalog.scenarios, catalog.models);
                  return (
                    <Choice
                      key={m.id}
                      pressed={m.id === draft.modelId}
                      disabled={!!blocker}
                      onClick={() => chooseModel(m)}
                      title={`${localizeData(m.name)} · v${m.version_no}`}
                      meta={localizeData(m.description) ?? undefined}
                      note={blocker ?? t('sim.nsScenCount', { n: scenariosFor(m.id, catalog.scenarios, catalog.models).length })}
                    />
                  );
                })}
              </div>
            ) : (
              <EmptyState>
                {t('sim.nsNoModels')} <Link to={ROUTES.models}>{t('sim.nsModelsLink')} <ToConsole /></Link>
              </EmptyState>
            )}
            {show('model') && <div className="field__error">{issues.model}</div>}
          </section>
        ) : step === 'scenario' ? (
          <section aria-label={t('sim.nsScenAria')}>
            <p className="wizard__lead">{t('sim.nsScenLead', { name: localizeData(model?.name) ?? '' })}</p>
            {scenarioOptions.length ? (
              <div className="choices">
                {scenarioOptions.map((s) => (
                  <Choice key={s.version_id} pressed={s.version_id === draft.scenarioVersionId} onClick={() => chooseScenario(s)} title={`${localizeData(s.name)} · v${s.version_no}`} meta={localizeData(s.description) ?? undefined} note={<ScenarioStart scenario={s} names={componentNames} />} />
                ))}
              </div>
            ) : (
              <EmptyState>{t('sim.nsNoScen')}</EmptyState>
            )}
            {show('scenario') && <div className="field__error">{issues.scenario}</div>}
          </section>
        ) : step === 'parameters' ? (
          <section aria-label={t('sim.nsStepParams')}>
            <p className="wizard__lead">{t('sim.nsParamsLead')}</p>
            {psOptions.length ? (
              <div className="choices">
                {psOptions.map((p) => {
                  const mt = MODE_TEXT[p.mode];
                  return (
                    <Choice
                      key={p.id}
                      pressed={p.id === draft.parameterSetId}
                      onClick={() => chooseParameterSet(p)}
                      title={`${localizeData(p.name)} · v${p.version_no}`}
                      meta={`${mt?.title ?? p.mode} · ${t('sim.nsMetaSteps', { n: p.max_steps })} · ${t('sim.nsMetaStep', { n: p.step_duration_minutes })}${p.mode === 'monte_carlo' && p.monte_carlo_iterations ? ` · ${t('sim.nsMetaIter', { n: p.monte_carlo_iterations })}` : ''}`}
                      note={mt?.text}
                    />
                  );
                })}
              </div>
            ) : (
              <EmptyState>{t('sim.nsNoPs')}</EmptyState>
            )}
            {show('parameterSet') && <div className="field__error">{issues.parameterSet}</div>}

            <div className="wizard__fields">
              <div className={`field ${show('seed') ? 'field--error' : ''}`}>
                <label htmlFor="ws-seed">{t('sim.rdSeed')}</label>
                <input id="ws-seed" inputMode="numeric" value={draft.seed} onChange={(e) => update({ seed: e.target.value })} aria-invalid={!!show('seed')} aria-describedby="ws-seed-hint" />
                <span id="ws-seed-hint" className="field__hint">
                  {t('sim.nsSeedHint')}
                </span>
                {show('seed') && <span className="field__error">{issues.seed}</span>}
              </div>
              {parameterSet?.mode === 'monte_carlo' && (
                <div className={`field ${show('iterations') ? 'field--error' : ''}`}>
                  <label htmlFor="ws-iter">{t('sim.nsIterLabel')}</label>
                  <input
                    id="ws-iter"
                    inputMode="numeric"
                    value={draft.iterations}
                    placeholder={parameterSet.monte_carlo_iterations ? t('sim.nsIterPh', { n: parameterSet.monte_carlo_iterations }) : t('sim.nsIterPhPlain')}
                    onChange={(e) => update({ iterations: e.target.value })}
                    aria-invalid={!!show('iterations')}
                    aria-describedby="ws-iter-hint"
                  />
                  <span id="ws-iter-hint" className="field__hint">
                    {t('sim.nsIterHint', { limit: limit ?? '—' })}
                  </span>
                  {show('iterations') && <span className="field__error">{issues.iterations}</span>}
                </div>
              )}
              <p className="small muted">
                {t('sim.nsStepNote')}
              </p>
            </div>
          </section>
        ) : step === 'measures' ? (
          <section aria-label={t('sim.nsStepMeasures')}>
            <p className="wizard__lead">
              {t('sim.nsMeasLead1')} <strong>{t('sim.nsWithout')}</strong> {t('sim.nsMeasLead2')}{' '}
              <strong>{t('sim.nsWith')}</strong> {t('sim.nsMeasLead3')}
            </p>
            <div className="choices choices--three">
              <Choice
                pressed={draft.kind === 'baseline'}
                onClick={() => chooseKind('baseline')}
                title={t('sim.nsKindBase')}
                note={t('sim.nsKindBaseNote')}
                testId="kind-baseline"
              />
              <Choice
                pressed={draft.kind === 'treated'}
                disabled={!csOptions.length}
                onClick={() => chooseKind('treated')}
                title={t('sim.nsKindTreated')}
                note={csOptions.length ? t('sim.nsKindTreatedNote') : t('sim.nsKindTreatedNone')}
                testId="kind-treated"
              />
              <Choice
                pressed={draft.kind === 'both'}
                disabled={!csOptions.length}
                onClick={() => chooseKind('both')}
                title={t('sim.nsKindBoth')}
                note={csOptions.length ? t('sim.nsKindBothNote') : t('sim.nsKindTreatedNone')}
                testId="kind-both"
              />
            </div>
            {draft.kind !== 'baseline' && (
              <>
                <h3 className="wizard__sub">{t('sim.nsCsTitle')}</h3>
                <div className="choices">
                  {csOptions.map((c) => (
                    <Choice key={c.id} pressed={c.id === draft.controlSetId} onClick={() => chooseControlSet(c)} title={`${localizeData(c.name)} · v${c.version_no}`} meta={<ControlSetMeasures controlSet={c} names={componentNames} />} />
                  ))}
                </div>
              </>
            )}
            {show('controlSet') && <div className="field__error">{issues.controlSet}</div>}
          </section>
        ) : (
          <section aria-label={t('sim.nsConfirmAria')}>
            <p className="wizard__lead">{t('sim.nsConfirmLead')}</p>
            <KeyValue
              items={[
                [t('sim.nsStepModel'), model ? `${localizeData(model.name)} · v${model.version_no}` : '—'],
                [t('sim.nsStepScenario'), scenario ? `${localizeData(scenario.name)} · v${scenario.version_no}` : '—'],
                [t('sim.rdParamSet'), parameterSet ? `${localizeData(parameterSet.name)} · v${parameterSet.version_no} · ${MODE_TEXT[parameterSet.mode]?.title ?? parameterSet.mode}` : '—'],
                [t('sim.nsStepMeasures'), draft.kind === 'baseline' ? t('sim.nsKindBase') : controlSet ? t(draft.kind === 'both' ? 'sim.nsBothCs' : 'sim.nsWithCs', { name: localizeData(controlSet.name), version: controlSet.version_no }) : '—'],
                [t('sim.rdSeed'), <span className="mono">{draft.seed.trim()}</span>],
                ...(parameterSet?.mode === 'monte_carlo'
                  ? [[t('sim.nsIterLabel'), draft.iterations.trim() || t('sim.nsAsInSet', { n: parameterSet.monte_carlo_iterations ?? '—' })] as [ReactNode, ReactNode]]
                  : []),
              ]}
            />
            {Object.keys(issues).length > 0 && (
              <Notice tone="warn">
                {t('sim.nsFixBefore')}
                <ul>{Object.values(issues).map((m, i) => <li key={i}>{m}</li>)}</ul>
              </Notice>
            )}
            {parameterSet?.mode === 'deterministic' && (
              <div data-testid="deterministic-semantics"><Notice tone="info"><strong>{deterministicTitle()}.</strong> {deterministicNote()}</Notice></div>
            )}
            <Notice tone="info">{safeNote()} {t('sim.nsSafeExtra')}</Notice>
            {body && (
              <details className="tech-details">
                <summary>{draft.kind === 'both' ? t('sim.nsWhatSentPair') : t('sim.nsWhatSent')}</summary>
                <pre className="mono small">{JSON.stringify(pairBody ?? body, null, 2)}</pre>
              </details>
            )}
            {pairPartial && <Notice tone="warn"><span data-testid="pair-partial-launch">{t('sim.nsPairPartial')}</span></Notice>}
            {errInfo && (
              <div className="launch-error" role="alert">
                <Notice tone="error">
                  <strong>{errInfo.title}.</strong> {errInfo.advice}
                </Notice>
                <ErrorPanel error={err} compact />
                {!errInfo.retryable && (isApiError(err) && (err.status === 404 || err.status === 409)) && (
                  <button type="button" className="btn btn--sm" onClick={refetchAll}>{t('sim.nsRefresh')}</button>
                )}
              </div>
            )}
          </section>
        )}

        {loaded && (
          <div className="wizard__nav">
            {stepIndex > 0 && (
              <button type="button" className="btn" onClick={() => go(STEPS[stepIndex - 1].id)} disabled={create.isPending}>
                {t('sim.nsBack')}
              </button>
            )}
            {step !== 'confirm' ? (
              <button type="button" className="btn btn--primary" onClick={next}>
                {t('sim.nsNext')} <Icon name="chevronRight" size={16} />
              </button>
            ) : (
              <button type="button" className="btn btn--primary" onClick={launch} disabled={!body || create.isPending}>
                {create.isPending ? <Spinner inline label={t('sim.nsCreating')} /> : <><Icon name="play" /> {draft.kind === 'both' ? t('sim.nsLaunchPair') : t('sim.spLaunch')}</>}
              </button>
            )}
          </div>
        )}
        {touched && !stepOk && loaded && step !== 'confirm' && <p className="small muted" role="status">{t('sim.nsPick')}</p>}
      </Card>
    </>
  );
}
