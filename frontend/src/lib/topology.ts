// Раскладка графа активов (компоненты + зависимости) по слоям сверху вниз.
// Слой = длина самого длинного пути от поставщиков (provider → dependent).
// Зон размещения в модели нет, поэтому группировка — по глубине зависимостей.

import { compareText } from '../i18n/core';

export interface TopoNodeIn {
  id: string;
  label: string;
  sub: string;
  critical: boolean;
}

export interface TopoEdgeIn {
  id: string;
  from: string; // provider
  to: string; // dependent
}

export interface TopoNode extends TopoNodeIn {
  x: number;
  y: number;
  layer: number;
}

export interface TopoLayout {
  nodes: TopoNode[];
  edges: Array<TopoEdgeIn & { x1: number; y1: number; x2: number; y2: number; d: string }>;
  width: number;
  height: number;
  hasCycle: boolean;
}

export const NODE_W = 176;
export const NODE_H = 56;
const GAP_X = 24;
const GAP_Y = 64;
const GAP_Y_CONT = 28; // между строками одного слоя
const PAD = 24;

/**
 * maxPerRow: слой с большим числом узлов переносится на несколько строк, чтобы схема не вытягивалась в одну
 * длинную ленту (в карточке её пришлось бы сжимать до нечитаемого размера).
 */
export function layoutTopology(nodesIn: TopoNodeIn[], edgesIn: TopoEdgeIn[], opts: { maxPerRow?: number } = {}): TopoLayout {
  const ids = new Set(nodesIn.map((n) => n.id));
  const edges = edgesIn.filter((e) => ids.has(e.from) && ids.has(e.to) && e.from !== e.to);
  const incoming = new Map<string, string[]>();
  for (const n of nodesIn) incoming.set(n.id, []);
  for (const e of edges) incoming.get(e.to)!.push(e.from);

  // Longest-path layering с защитой от циклов (итераций не больше числа узлов)
  const layer = new Map<string, number>(nodesIn.map((n) => [n.id, 0]));
  let hasCycle = false;
  for (let i = 0; i <= nodesIn.length; i++) {
    let changed = false;
    for (const e of edges) {
      const want = layer.get(e.from)! + 1;
      if (want > layer.get(e.to)!) {
        layer.set(e.to, want);
        changed = true;
      }
    }
    if (!changed) break;
    if (i === nodesIn.length) hasCycle = true;
  }
  if (hasCycle) {
    // При цикле ограничиваем глубину, чтобы схема оставалась читаемой
    for (const [k, v] of layer) layer.set(k, Math.min(v, nodesIn.length));
  }

  // Плотная нумерация слоёв
  const distinct = [...new Set(layer.values())].sort((a, b) => a - b);
  const dense = new Map(distinct.map((v, i) => [v, i]));
  const rows: TopoNodeIn[][] = distinct.map(() => []);
  for (const n of nodesIn) rows[dense.get(layer.get(n.id)!)!].push(n);
  // Внутри слоя: критические первыми, затем по имени — стабильный порядок
  for (const r of rows) r.sort((a, b) => Number(b.critical) - Number(a.critical) || compareText(a.label, b.label));

  const cap = opts.maxPerRow && opts.maxPerRow > 0 ? Math.floor(opts.maxPerRow) : Infinity;
  const lines: Array<{ nodes: TopoNodeIn[]; layer: number; cont: boolean }> = [];
  rows.forEach((r, li) => {
    for (let i = 0; i < r.length || i === 0; i += cap) lines.push({ nodes: r.slice(i, i + cap), layer: li, cont: i > 0 });
  });
  const rowY: number[] = [];
  let yy = PAD;
  lines.forEach((l, i) => {
    if (i > 0) yy += NODE_H + (l.cont ? GAP_Y_CONT : GAP_Y);
    rowY.push(yy);
  });
  const maxRow = Math.max(1, ...lines.map((l) => l.nodes.length));
  const width = PAD * 2 + maxRow * NODE_W + (maxRow - 1) * GAP_X;
  const height = PAD * 2 + (lines.length ? rowY[lines.length - 1] - PAD + NODE_H : 0);

  const pos = new Map<string, TopoNode>();
  // слой, перенесённый на несколько строк: колонки выровнены (общий x0), чтобы между ними были сквозные просветы
  const wrappedLayer = (li: number) => rows[li].length > cap;
  const info = new Map<string, { layer: number; col: number; first: boolean; last: boolean; x0: number }>();
  const layerFirstY = new Map<number, number>();
  const layerLastY = new Map<number, number>();
  lines.forEach((l, li) => {
    if (!layerFirstY.has(l.layer)) layerFirstY.set(l.layer, rowY[li]);
    layerLastY.set(l.layer, rowY[li]);
  });
  lines.forEach((l, li) => {
    const slots = wrappedLayer(l.layer) ? cap : l.nodes.length;
    const rowW = slots * NODE_W + (slots - 1) * GAP_X;
    const x0 = (width - rowW) / 2;
    l.nodes.forEach((n, i) => {
      pos.set(n.id, { ...n, layer: l.layer, x: x0 + i * (NODE_W + GAP_X), y: rowY[li] });
      info.set(n.id, { layer: l.layer, col: i, first: !l.cont, last: rowY[li] === layerLastY.get(l.layer), x0 });
    });
  });
  const gutter = (id: string) => info.get(id)!.x0 + info.get(id)!.col * (NODE_W + GAP_X) - GAP_X / 2;

  /** Путь ребра вниз: из нижней строки слоя-источника и в верхнюю строку слоя-приёмника идёт по просветам между колонками, не под плашками. */
  const downPath = (a: TopoNode, b: TopoNode, x1: number, y1: number, x2: number, y2: number): string => {
    const ia = info.get(a.id)!;
    const ib = info.get(b.id)!;
    let d = `M${x1},${y1}`;
    let px = x1;
    let py = y1;
    if (!ia.last) {
      const gx = gutter(a.id);
      const ym = y1 + GAP_Y_CONT / 2;
      py = layerLastY.get(ia.layer)! + NODE_H + GAP_Y / 2;
      d += ` L${x1},${ym} L${gx},${ym} L${gx},${py}`;
      px = gx;
    }
    let qx = x2;
    let qy = y2;
    let tail = '';
    if (!ib.first) {
      const gx = gutter(b.id);
      const ym = y2 - GAP_Y_CONT / 2;
      qx = gx;
      qy = layerFirstY.get(ib.layer)! - GAP_Y / 2;
      tail = ` L${gx},${ym} L${x2},${ym} L${x2},${y2}`;
    }
    const my = (py + qy) / 2;
    return `${d} C${px},${my} ${qx},${my} ${qx},${qy}${tail}`;
  };

  return {
    nodes: [...pos.values()],
    edges: edges.map((e) => {
      const a = pos.get(e.from)!;
      const b = pos.get(e.to)!;
      const down = b.y > a.y;
      const x1 = a.x + NODE_W / 2;
      const y1 = down ? a.y + NODE_H : a.y;
      const x2 = b.x + NODE_W / 2;
      const y2 = down ? b.y : b.y + NODE_H;
      const my = (y1 + y2) / 2;
      return { ...e, x1, y1, x2, y2, d: down ? downPath(a, b, x1, y1, x2, y2) : `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}` };
    }),
    width: Math.max(width, 320),
    height: Math.max(height, NODE_H + PAD * 2),
    hasCycle,
  };
}

/** «Зависит от» и «Влияет на» для выбранного актива (INF 03). */
export function directLinks<T extends { provider_id: string; dependent_id: string }>(assetId: string, deps: T[]) {
  return {
    dependsOn: deps.filter((d) => d.dependent_id === assetId),
    affects: deps.filter((d) => d.provider_id === assetId),
  };
}

/** Активы, которые пострадают при отказе выбранного (транзитивно по направлению зависимостей). */
export function impactedBy<T extends { provider_id: string; dependent_id: string }>(assetId: string, deps: T[]): Set<string> {
  const out = new Set<string>();
  const stack = [assetId];
  while (stack.length) {
    const cur = stack.pop()!;
    for (const d of deps) {
      if (d.provider_id === cur && !out.has(d.dependent_id) && d.dependent_id !== assetId) {
        out.add(d.dependent_id);
        stack.push(d.dependent_id);
      }
    }
  }
  return out;
}
