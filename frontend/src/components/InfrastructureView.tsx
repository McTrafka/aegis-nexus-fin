// Общий вид цифровой модели инфраструктуры: одна и та же карта зависимостей, паспорт актива и
// показатели в Рабочей панели и в Технической консоли. Консоль добавляет к ним только средства
// управления моделью (выбор черновиков, добавление актива, таблицы), но не другое содержание.

import { useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react';
import { Link } from 'react-router';
import { useComponentProvenance } from '../api/queries';
import type { BusinessServiceRead, ComponentRead, DependencyRead, RiskRead, ScenarioVersionDetail } from '../api/types';
import { assetSources } from '../lib/infrastructureDataset';
import { assetPassport, assetTypeLabel, assetsWord, infraSummary, type LinkedAsset } from '../lib/infrastructureView';
import { BAND_LABEL, CRITICALITY_LABEL, label, labelCap } from '../lib/labels';
import { workspaceUrl } from '../routes';
import { t } from '../i18n/core';
import { impactedBy, layoutTopology, NODE_H, NODE_W } from '../lib/topology';
import { Kpi } from './blocks';
import { Icon, type IconName } from './Icon';
import { DateTime, EmptyState, KeyValue, Notice, Spinner, StatusBadge } from './ui';
import { localizeData } from '../i18n/demoData';

/** Порог отображения: до 500 активов (ТЗ 12) — дальше нужна фильтрация. */
const MAX_NODES = 500;
const INLINE_PER_ROW = 6; // в карточке на всю ширину: строка не длиннее, чем помещается в читаемом масштабе
const EXPANDED_PER_ROW = 14;
const ZOOM_MIN = 0.4;
const ZOOM_MAX = 2.5;
const ZOOM_STEP = 0.2;

export function typeIcon(type: string): IconName {
  const s = type.toLowerCase();
  if (/(db|data|база|sql|storage)/.test(s)) return 'database';
  if (/(firewall|fw|waf|network|net|vpn|router|switch|balancer|gateway|сеть)/.test(s)) return 'network';
  if (/(mail|почт|smtp)/.test(s)) return 'mail';
  if (/(cloud|облак|backup|резерв)/.test(s)) return 'cloud';
  if (/(directory|identity|ad|iam|idp)/.test(s)) return 'user';
  if (/(pki|cert)/.test(s)) return 'lock';
  if (/(power|ups|питан)/.test(s)) return 'bolt';
  if (/(server|host|vm|hypervisor|сервер)/.test(s)) return 'server';
  if (/(external|внеш)/.test(s)) return 'globe';
  return 'monitor';
}

const typeOf = (c: ComponentRead) => assetTypeLabel(c.component_type);
const trunc = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

/** Показатели модели: одинаковые в Рабочей панели и в консоли. */
export function InfraKpis({
  components,
  deps,
  totals,
  loadingAssets,
  loadingLinks,
  services,
}: {
  components: ComponentRead[];
  deps: DependencyRead[];
  totals: { components?: number; dependencies?: number };
  loadingAssets: boolean;
  loadingLinks: boolean;
  /** Бизнес-сервисы модели (0.22.0); undefined — нет данных или права. */
  services?: { count: number; loading: boolean };
}) {
  const summary = infraSummary(components, deps, totals);
  const assetsReady = totals.components !== undefined;
  const linksReady = totals.dependencies !== undefined;
  return (
    <div className="kpis kpis--fit" data-testid="infra-kpis">
      <Kpi icon="layers" label={t('infra.ivKpiAssets')} value={assetsReady ? summary.assets : undefined} loading={loadingAssets} hint={summary.partialAssets ? t('infra.ivHintOnMapFirst', { n: components.length }) : undefined} />
      <Kpi icon="alert" label={t('infra.ivKpiCritical')} tone="coral" value={assetsReady ? summary.critical : undefined} loading={loadingAssets} hint={summary.partialAssets ? t('infra.ivHintAmongFirst', { n: components.length }) : undefined} />
      <Kpi icon="network" label={t('infra.ivKpiLinks')} tone="steel" value={linksReady ? summary.links : undefined} loading={loadingLinks} hint={summary.partialLinks ? t('infra.ivHintOnMapFirst', { n: deps.length }) : undefined} />
      {services && <Kpi icon="building" label={t('infra.ivServices')} tone="steel" value={services.loading ? undefined : services.count} loading={services.loading} />}
    </div>
  );
}

function TopologySvg({
  components,
  deps,
  selected,
  onSelect,
  expanded,
  zoom,
}: {
  components: ComponentRead[];
  deps: DependencyRead[];
  selected: string | null;
  onSelect: (id: string) => void;
  expanded: boolean;
  zoom: number;
}) {
  const layout = useMemo(
    () =>
      layoutTopology(
        components.map((c) => ({ id: c.id, label: localizeData(c.name), sub: typeOf(c), critical: c.criticality === 'critical' })),
        deps.map((d) => ({ id: d.id, from: d.provider_id, to: d.dependent_id })),
        { maxPerRow: expanded ? EXPANDED_PER_ROW : INLINE_PER_ROW },
      ),
    [components, deps, expanded],
  );
  const hl = useMemo(() => (selected ? impactedBy(selected, deps) : new Set<string>()), [selected, deps]);
  const key = (e: KeyboardEvent, id: string) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      onSelect(id);
    }
  };
  const marker = expanded ? 'arrow-x' : 'arrow';
  // В карточке схема вписывается в ширину; в развёрнутом виде — в масштабе, с прокруткой.
  const size = expanded ? { width: layout.width * zoom, height: layout.height * zoom } : {};
  // в карточке схема не увеличивается больше чем в 1,15 раза: маленькая модель не превращается в огромные плашки
  const style = expanded ? undefined : ({ '--topo-max': `${Math.round(layout.width * 1.15)}px` } as CSSProperties);
  return (
    <svg {...size} style={style} viewBox={`0 0 ${layout.width} ${layout.height}`} data-testid={expanded ? 'topology-expanded-svg' : undefined}>
      <defs>
        <marker id={marker} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0 10 5 0 10z" fill="rgba(143,201,232,0.6)" />
        </marker>
      </defs>
      {layout.edges.map((e) => {
        const on = selected !== null && (e.from === selected || hl.has(e.from)) && hl.has(e.to);
        const my = (e.y1 + e.y2) / 2;
        return (
          <path
            key={e.id}
            className={`topo-edge ${on ? 'topo-edge--hl' : ''}`}
            d={`M${e.x1},${e.y1} C${e.x1},${my} ${e.x2},${my} ${e.x2},${e.y2}`}
            markerEnd={`url(#${marker})`}
          />
        );
      })}
      {layout.nodes.map((n) => (
        <g
          key={n.id}
          className={`topo-node ${n.critical ? 'topo-node--critical' : ''} ${selected === n.id ? 'topo-node--selected' : ''} ${hl.has(n.id) ? 'topo-node--impacted' : ''}`}
          transform={`translate(${n.x},${n.y})`}
          tabIndex={0}
          role="button"
          aria-pressed={selected === n.id}
          aria-label={`${n.label}, ${n.sub}${n.critical ? `, ${t('infra.ivCriticalWord')}` : ''}`}
          onClick={() => onSelect(n.id)}
          onKeyDown={(e) => key(e, n.id)}
        >
          <title>{`${n.label} — ${n.sub}${n.critical ? `, ${t('infra.ivCriticalWord')}` : ''}`}</title>
          <rect width={NODE_W} height={NODE_H} rx={10} />
          <text x={12} y={23}>{trunc(n.label, 22)}</text>
          <text x={12} y={41} className="topo-node__sub">{trunc(n.sub, n.critical ? 13 : 24)}</text>
          {n.critical && <text x={NODE_W - 10} y={41} textAnchor="end" className="topo-crit">{t('infra.ivCritShort')}</text>}
        </g>
      ))}
    </svg>
  );
}

/** Карта зависимостей (только чтение) с развёрнутым полноэкранным видом и масштабом. */
export function Topology({
  components,
  deps,
  selected,
  onSelect,
}: {
  components: ComponentRead[];
  deps: DependencyRead[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const [onlyCritical, setOnlyCritical] = useState(components.length > 120);
  const [expanded, setExpanded] = useState(false);
  const [zoom, setZoom] = useState(1);
  const dialog = useRef<HTMLDialogElement>(null);
  const viewport = useRef<HTMLDivElement>(null);

  const visible = useMemo(() => {
    if (!onlyCritical) return components.slice(0, MAX_NODES);
    // Критические активы и их прямые соседи
    const crit = new Set(components.filter((c) => c.criticality === 'critical').map((c) => c.id));
    const keep = new Set(crit);
    for (const d of deps) {
      if (crit.has(d.provider_id)) keep.add(d.dependent_id);
      if (crit.has(d.dependent_id)) keep.add(d.provider_id);
    }
    return components.filter((c) => keep.has(c.id)).slice(0, MAX_NODES);
  }, [components, deps, onlyCritical]);

  const layoutWidth = useMemo(
    () => layoutTopology(visible.map((c) => ({ id: c.id, label: localizeData(c.name), sub: '', critical: false })), deps.map((d) => ({ id: d.id, from: d.provider_id, to: d.dependent_id })), { maxPerRow: EXPANDED_PER_ROW }),
    [visible, deps],
  );

  const fit = () => {
    const w = viewport.current?.clientWidth ?? 0;
    if (w > 0) setZoom(Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.floor(((w - 16) / layoutWidth.width) * 10) / 10)));
  };

  useEffect(() => {
    const d = dialog.current;
    if (!d) return;
    if (expanded && !d.open) {
      d.showModal();
      fit();
    }
    if (!expanded && d.open) d.close();
  }, [expanded]);

  if (!components.length) return <EmptyState>{t('infra.ivNoAssets')}</EmptyState>;

  const selectedAsset = selected ? components.find((c) => c.id === selected) : undefined;
  const impacted = selected ? impactedBy(selected, deps).size : 0;
  const zoomBy = (delta: number) => setZoom((z) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round((z + delta) * 10) / 10)));

  const filter = (
    <label className="check">
      <input type="checkbox" checked={onlyCritical} onChange={(e) => setOnlyCritical(e.target.checked)} />
      {t('infra.ivOnlyCritical')}
    </label>
  );
  const legend = (
    <span className="topo-legend">
      <span>{t('infra.ivLegendDirection')}</span>
      <span><span className="neg">●</span> {t('infra.ivLegendCritical')}</span>
      <span><span className="pos">━</span> {t('infra.ivLegendImpact')}</span>
      {layoutWidth.hasCycle && <span className="neg">{t('infra.ivLegendCycle')}</span>}
      {components.length > MAX_NODES && <span>{t('infra.ivLegendShownFirst', { max: MAX_NODES, total: components.length })}</span>}
    </span>
  );

  return (
    <>
      <div className="toolbar">
        {filter}
        {legend}
        <button type="button" className="btn btn--sm btn--ghost topo-expand" onClick={() => setExpanded(true)} data-testid="topology-expand">
          <Icon name="scale" size={16} /> {t('infra.ivExpandMap')}
        </button>
      </div>
      <div className="topology" role="group" aria-label={t('infra.ivMapGroup')}>
        <TopologySvg components={visible} deps={deps} selected={selected} onSelect={onSelect} expanded={false} zoom={1} />
      </div>

      <dialog
        ref={dialog}
        className="topo-full"
        aria-label={t('infra.ivMapExpandedAria')}
        onClose={() => setExpanded(false)}
        data-testid="topology-expanded"
      >
        {expanded && (
          <div className="topo-full__body">
            <div className="topo-full__bar">
              <strong className="topo-full__title">{t('infra.ivMapTitle')}</strong>
              {filter}
              <span className="topo-full__zoom" role="group" aria-label={t('infra.ivZoom')}>
                <button type="button" className="btn btn--sm btn--ghost" onClick={() => zoomBy(-ZOOM_STEP)} disabled={zoom <= ZOOM_MIN} aria-label={t('infra.ivZoomOut')}>−</button>
                <span className="mono small" aria-live="polite">{Math.round(zoom * 100)} %</span>
                <button type="button" className="btn btn--sm btn--ghost" onClick={() => zoomBy(ZOOM_STEP)} disabled={zoom >= ZOOM_MAX} aria-label={t('infra.ivZoomIn')}>+</button>
                <button type="button" className="btn btn--sm btn--ghost" onClick={fit}>{t('infra.ivFitWidth')}</button>
                <button type="button" className="btn btn--sm btn--ghost" onClick={() => setZoom(1)}>100 %</button>
              </span>
              <button type="button" className="btn btn--sm btn--primary topo-full__close" onClick={() => setExpanded(false)} data-testid="topology-collapse">
                {t('infra.ivCollapse')}
              </button>
            </div>
            <div className="topo-full__info">
              {legend}
              {selectedAsset && (
                <span className="small" data-testid="topology-expanded-selected">
                  {t('infra.ivSelected')} <strong>{localizeData(selectedAsset.name)}</strong> · {typeOf(selectedAsset)} · {t('infra.ivImpactedCount', { n: impacted })}
                </span>
              )}
            </div>
            <div className="topo-full__viewport" ref={viewport}>
              <TopologySvg components={visible} deps={deps} selected={selected} onSelect={onSelect} expanded zoom={zoom} />
            </div>
          </div>
        )}
      </dialog>
    </>
  );
}

function LinkedList({ items, empty, onSelect }: { items: LinkedAsset[]; empty: string; onSelect: (id: string) => void }) {
  if (!items.length) return <p className="muted small">{empty}</p>;
  return (
    <ul className="linked-assets">
      {items.map((a, i) => (
        <li key={`${a.id ?? 'x'}-${i}`}>
          {a.id ? (
            <button type="button" className="linklike" onClick={() => onSelect(a.id!)}>{localizeData(a.name)}</button>
          ) : (
            <span className="muted">{localizeData(a.name)}</span>
          )}
          <span className="muted small"> — {a.relation}</span>
        </li>
      ))}
    </ul>
  );
}

/** «Источник» паспорта актива (0.20.0): откуда взяты данные актива. */
function AssetSource({ asset }: { asset: ComponentRead }) {
  const provenance = useComponentProvenance(asset.model_id, asset.id);
  const sources = assetSources(provenance.data?.items);
  return (
    <div data-testid="asset-source">
      <h3 className="ws-passport__h">{t('infra.ivSource')}</h3>
      {provenance.isLoading ? (
        <Spinner inline label={t('infra.ivSourceLoading')} />
      ) : provenance.error ? (
        <p className="muted small">{t('infra.ivSourceUnavailable')}</p>
      ) : !sources.length ? (
        <p className="muted small">{t('infra.ivSourceNone')}</p>
      ) : (
        <ul className="linked-assets">
          {sources.map((s, i) => (
            <li key={i} data-testid={s.fromDataset ? 'asset-source-dataset' : 'asset-source-other'}>
              {s.label}
              <span className="muted small"> — {s.verified}, <DateTime value={s.observedAt} /></span>
              {s.sha256 && (
                <div className="muted small">
                  {t('infra.ivChecksum')} <span className="mono" title={s.sha256} data-testid="asset-source-sha">{s.shortSha}</span>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Паспорт актива: одинаковый в Рабочей панели и в консоли. */
export function AssetPassport({
  asset,
  onSelect,
  deps,
  byId,
  services,
  risks,
  scenarios,
  canLaunch,
}: {
  asset: ComponentRead | null;
  onSelect: (id: string) => void;
  deps: DependencyRead[];
  byId: Map<string, ComponentRead>;
  /** Бизнес-сервисы модели (0.22.0); undefined — не загружены или недоступны роли. */
  services?: readonly BusinessServiceRead[];
  /** Риски реестра; undefined — недоступны роли. */
  risks?: readonly RiskRead[];
  /** Опубликованные сценарии модели с составом (0.22.0); undefined — недоступны роли. */
  scenarios?: readonly ScenarioVersionDetail[];
  /** Можно ли запускать моделирование (ссылка на мастер с выбранным сценарием). */
  canLaunch?: boolean;
}) {
  if (!asset) return <EmptyState>{t('infra.ivPickAsset')}</EmptyState>;
  const p = assetPassport(asset, deps, byId);
  return (
    <div className="ws-passport" data-testid="asset-passport">
      <div className="passport__head">
        <span className="passport__icon"><Icon name={typeIcon(asset.component_type)} size={30} /></span>
        <div>
          <div className="passport__name" data-testid="asset-name">{p.name}</div>
          {p.type !== p.name && <div className="muted">{p.type}</div>}
        </div>
      </div>
      <KeyValue
        items={[
          [t('infra.ivCriticality'), <StatusBadge status={asset.criticality} label={labelCap(CRITICALITY_LABEL, asset.criticality)} />],
          [t('infra.ivDependsOn'), `${p.dependsOn.length ? assetsWord(p.dependsOn.length) : t('infra.ivDependsOnNobody')}`],
          [t('infra.ivDependents'), `${p.dependents.length ? assetsWord(p.dependents.length) : t('infra.ivDependentsNobody')}`],
          ...(p.capacity !== null ? [[t('infra.ivCapacity'), p.capacity] as [string, string]] : []),
        ]}
      />
      <Notice tone={p.impacted.length ? (p.critical ? 'warn' : 'info') : 'ok'}>
        <span data-testid="asset-impact">{p.impactText}</span>
      </Notice>
      <h3 className="ws-passport__h">{t('infra.ivDependsOnH')}</h3>
      <LinkedList items={p.dependsOn} empty={t('infra.ivDependsOnEmpty')} onSelect={onSelect} />
      <h3 className="ws-passport__h">{t('infra.ivDependentsH')}</h3>
      <LinkedList items={p.dependents} empty={t('infra.ivDependentsEmpty')} onSelect={onSelect} />
      {services && <AssetServices assetId={asset.id} services={services} />}
      {scenarios && <AssetScenarios asset={asset} scenarios={scenarios} canLaunch={!!canLaunch} />}
      {risks && <AssetRisks assetId={asset.id} risks={risks} />}
      <AssetSource asset={asset} />
    </div>
  );
}

/** Бизнес-сервисы, в которые входит актив (0.22.0): обязательный актив — без него сервис не работает. */
function AssetServices({ assetId, services }: { assetId: string; services: readonly BusinessServiceRead[] }) {
  const own = services
    .map((s) => ({ s, link: s.components.find((c) => c.component_id === assetId) }))
    .filter((x): x is { s: BusinessServiceRead; link: BusinessServiceRead['components'][number] } => !!x.link);
  return (
    <div data-testid="asset-services">
      <h3 className="ws-passport__h">{t('infra.ivServices')}</h3>
      {own.length ? (
        <ul className="linked-assets">
          {own.map(({ s, link }) => (
            <li key={s.id}>
              {localizeData(s.name)}
              <span className="muted small"> — {t(link.mandatory ? 'infra.ivSvcMandatory' : 'infra.ivSvcAuxiliary', { crit: label(CRITICALITY_LABEL, s.criticality) })}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted small">{t('infra.ivSvcNone')}</p>
      )}
    </div>
  );
}

/** Сценарии атак, которые начинаются с актива: из паспорта можно сразу перейти к запуску. */
function AssetScenarios({ asset, scenarios, canLaunch }: { asset: ComponentRead; scenarios: readonly ScenarioVersionDetail[]; canLaunch: boolean }) {
  const own = scenarios.filter((s) => s.seeds.some((x) => x.component_id === asset.id) || s.common_cause_events.some((e) => e.target_component_ids.includes(asset.id)));
  return (
    <div data-testid="asset-scenarios">
      <h3 className="ws-passport__h">{t('infra.ivScenariosH')}</h3>
      {own.length ? (
        <ul className="linked-assets">
          {own.map((s) => (
            <li key={s.version_id}>
              {canLaunch ? (
                <Link to={workspaceUrl.newRun(new URLSearchParams({ model: asset.model_id, scenario: s.version_id }))} title={t('infra.ivScenarioOpen')}>{localizeData(s.name)}</Link>
              ) : (
                localizeData(s.name)
              )}
              <span className="muted small"> — {s.seeds.some((x) => x.component_id === asset.id) ? t('infra.ivScenarioSeed') : t('infra.ivScenarioCommon')}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted small">{t('infra.ivScenariosNone')}</p>
      )}
    </div>
  );
}

/** Риски реестра, связанные с активом: переход в карточку риска. */
function AssetRisks({ assetId, risks }: { assetId: string; risks: readonly RiskRead[] }) {
  const own = risks.filter((r) => r.asset_ids.includes(assetId));
  return (
    <div data-testid="asset-risks">
      <h3 className="ws-passport__h">{t('infra.ivRisksH')}</h3>
      {own.length ? (
        <ul className="linked-assets">
          {own.map((r) => {
            const band = r.latest_residual_band ?? r.latest_inherent_band;
            return (
              <li key={r.id}>
                <Link to={workspaceUrl.risk(r.id)}>{localizeData(r.title)}</Link>
                <span className="muted small"> — {band ? t('infra.ivRiskLevel', { band: label(BAND_LABEL, band) }) : t('infra.ivRiskUnassessed')}</span>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="muted small">{t('infra.ivRisksNone')}</p>
      )}
    </div>
  );
}

/** Подсказка над картой зависимостей (функция: текст зависит от языка). */
export const mapHint = () => t('infra.ivMapHint');
