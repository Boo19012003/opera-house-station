import { distance } from './graph.js';

export function findPath(graph, start, goal, { hasTicket = false } = {}) {
  const source = graph.nodes.get(start), target = graph.nodes.get(goal);
  if (!source || !target || (start !== goal && source.floor_id === 'G' && target.floor_id === 'G')) return null;
  // Every arc costs at least scale * chord, so triangle inequality bounds the remaining cost.
  const estimate = id => graph.scale * distance(graph.nodes.get(id).point, target.point);
  const open = new Map([[start, estimate(start)]]);
  const costs = new Map([[start, 0]]), parents = new Map();
  while (open.size) {
    let current, best = Infinity;
    for (const [id, score] of open) {
      if (score < best) { current = id; best = score; }
    }
    if (current === goal) {
      const steps = [];
      for (let id = goal; id !== start;) {
        const { previous, arc } = parents.get(id);
        steps.push(arc);
        id = previous;
      }
      return { length: costs.get(goal), steps: steps.reverse() };
    }
    open.delete(current);
    for (const arc of graph.adjacency.get(current)) {
      if (arc.edge.edge_type === 'fare_gate' && arc.edge.gate_action === 'entry' && !hasTicket) continue;
      const cost = costs.get(current) + arc.edge.length_m;
      if (cost >= (costs.get(arc.to) ?? Infinity)) continue;
      costs.set(arc.to, cost);
      parents.set(arc.to, { previous: current, arc });
      open.set(arc.to, cost + estimate(arc.to));
    }
  }
  return null;
}
