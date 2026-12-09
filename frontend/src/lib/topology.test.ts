import { describe, expect, it } from 'vitest';
import { directLinks, impactedBy, layoutTopology, NODE_H, NODE_W } from './topology';

const n = (id: string, critical = false) => ({ id, label: id, sub: 't', critical });

describe('layoutTopology', () => {
  it('поставщики выше зависимых, слои по самому длинному пути', () => {
    const l = layoutTopology([n('fw'), n('ad'), n('erp', true), n('db')], [
      { id: '1', from: 'fw', to: 'ad' },
      { id: '2', from: 'ad', to: 'erp' },
      { id: '3', from: 'db', to: 'erp' },
      { id: '4', from: 'fw', to: 'erp' },
    ]);
    const layer = Object.fromEntries(l.nodes.map((x) => [x.id, x.layer]));
    expect(layer).toEqual({ fw: 0, db: 0, ad: 1, erp: 2 });
    expect(l.hasCycle).toBe(false);
    const e = l.edges.find((x) => x.id === '2')!;
    expect(e.y2 > e.y1).toBe(true);
  });

  it('цикл не зависает и помечается', () => {
    const l = layoutTopology([n('a'), n('b')], [{ id: '1', from: 'a', to: 'b' }, { id: '2', from: 'b', to: 'a' }]);
    expect(l.hasCycle).toBe(true);
    expect(l.nodes.length).toBe(2);
  });

  it('рёбра к неизвестным узлам и петли отбрасываются', () => {
    const l = layoutTopology([n('a')], [{ id: '1', from: 'a', to: 'x' }, { id: '2', from: 'a', to: 'a' }]);
    expect(l.edges.length).toBe(0);
    expect(l.height >= NODE_H).toBe(true);
  });

  it('критические активы первыми в слое', () => {
    const l = layoutTopology([n('b'), n('a'), n('z', true)], []);
    expect(l.nodes.sort((x, y) => x.x - y.x).map((x) => x.id)).toEqual(['z', 'a', 'b']);
  });
});

describe('перенос слоя на несколько строк (maxPerRow)', () => {
  it('широкий слой не вытягивается в одну ленту', () => {
    const nodes = Array.from({ length: 13 }, (_, i) => n(`n${i}`));
    const wide = layoutTopology(nodes, []);
    const wrapped = layoutTopology(nodes, [], { maxPerRow: 6 });
    expect(wrapped.width).toBeLessThan(wide.width / 2);
    expect(new Set(wrapped.nodes.map((x) => x.y)).size).toBe(3);
    expect(wrapped.nodes).toHaveLength(13);
    expect(wrapped.height).toBeGreaterThan(wide.height);
  });
  it('связи между слоями сохраняются при переносе', () => {
    const nodes = [n('a'), n('b'), n('c'), n('d'), n('e')];
    const l = layoutTopology(nodes, [{ id: '1', from: 'a', to: 'e' }], { maxPerRow: 2 });
    expect(l.edges).toHaveLength(1);
    expect(l.nodes.find((x) => x.id === 'e')!.y).toBeGreaterThan(l.nodes.find((x) => x.id === 'a')!.y);
  });
});

describe('рёбра при переносе слоёв', () => {
  it('ни один прямой отрезок ребра не проходит под плашками', () => {
    const ids = Array.from({ length: 14 }, (_, i) => `p${i}`);
    const nodes = [...ids.map((id) => n(id)), ...Array.from({ length: 10 }, (_, i) => n(`c${i}`))];
    const edges = [
      { id: 'e1', from: 'p0', to: 'c0' }, { id: 'e2', from: 'p1', to: 'c9' }, { id: 'e3', from: 'p2', to: 'c5' },
      { id: 'e4', from: 'p13', to: 'c8' }, { id: 'e5', from: 'p12', to: 'c1' }, { id: 'e6', from: 'p0', to: 'c8' },
    ];
    const l = layoutTopology(nodes, edges, { maxPerRow: 5 });
    for (const e of l.edges) {
      const m = e.d.match(/[ML][\d.-]+,[\d.-]+/g)!.map((t) => t.slice(1).split(',').map(Number));
      for (let i = 1; i < m.length; i++) {
        // только отрезки L (прямые): между M/L и L; кривую C пропускаем
        const seg = e.d.indexOf(`L${m[i][0]},${m[i][1]}`);
        if (seg < 0) continue;
        const [x1, y1] = m[i - 1];
        const [x2, y2] = m[i];
        for (const node of l.nodes) {
          const hit = Math.max(Math.min(x1, x2), node.x) < Math.min(Math.max(x1, x2), node.x + NODE_W) && Math.max(Math.min(y1, y2), node.y) < Math.min(Math.max(y1, y2), node.y + NODE_H);
          // начало/конец ребра касаются своих плашек по границе — это не пересечение
          expect(hit, `${e.id} через ${node.id}`).toBe(false);
        }
      }
    }
  });
});

describe('связи актива', () => {
  const deps = [
    { provider_id: 'db', dependent_id: 'erp' },
    { provider_id: 'ad', dependent_id: 'erp' },
    { provider_id: 'erp', dependent_id: 'portal' },
    { provider_id: 'portal', dependent_id: 'mobile' },
  ];
  it('зависит от / влияет на', () => {
    const r = directLinks('erp', deps);
    expect(r.dependsOn.map((d) => d.provider_id)).toEqual(['db', 'ad']);
    expect(r.affects.map((d) => d.dependent_id)).toEqual(['portal']);
  });
  it('последствия отказа — транзитивно', () => {
    expect([...impactedBy('db', deps)].sort()).toEqual(['erp', 'mobile', 'portal']);
  });
});
