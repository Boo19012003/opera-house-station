import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { buildGraph, buildStationGraph } from '../src/network/graph.js';
import { findPath } from '../src/network/astar.js';
import { buildDestinations, findDestination, findRouteBetweenGroups } from '../src/network/destinations.js';

function node(id, floor, x, z) {
  return { type: 'Feature', properties: { node_id: id, floor_id: floor, z, connector_id: 'shared' },
    geometry: { type: 'Point', coordinates: [x, 0, z] } };
}
const a = node('A','B1',0,-8), b = node('B','B1',10,-8), c = node('C','B2',11,-16);
const isolated = node('D','B2',11,-16);
function edge(id, a, b, overrides = {}) {
  return { type: 'Feature', properties: { edge_id: id, from_node: a.properties.node_id, to_node: b.properties.node_id,
    from_floor: a.properties.floor_id, to_floor: b.properties.floor_id, edge_type: 'walk', length_m: 10,
    direction: 0, ...overrides },
    geometry: { type: 'LineString', coordinates: [a.geometry.coordinates,b.geometry.coordinates] } };
}
const graph = buildGraph([a,b,c,isolated], [
  edge('AB',a,b), edge('CB',c,b,{direction:-1}), edge('AC',a,c,{direction:1, length_m:24})
]);
test('same floor, zero distance and disconnected colocated node', () => {
  assert.equal(findPath(graph,'B','A').length,10);
  assert.equal(findPath(graph,'A','A').length,0);
  assert.equal(findPath(graph,'C','D'),null);
});
test('multi-floor path respects directed edges', () => {
  const result = findPath(graph,'A','C');
  assert.deepEqual(result.steps.map(s=>s.edge.edge_id),['AB','CB']);
  assert.equal(result.steps[1].reverse,true);
  assert.equal(findPath(graph,'C','A'),null);
});
test('scaled Euclidean bound preserves cheaper detour', () => {
  const far = node('F','B1',100,-8);
  const graph = buildGraph([a,b,far],[edge('AB',a,b),edge('AF',a,far,{length_m:1}),edge('FB',far,b,{length_m:1})]);
  assert.equal(findPath(graph,'A','B').length,2);
});
test('ambiguous IDs, invalid geometry, floor, height, direction and weight', () => {
  const bad = node('Z','B1',0,0);
  bad.properties.z = -8;
  const invalid = edge('off',a,b);
  invalid.geometry.coordinates = [[0,0,1], b.geometry.coordinates];
  const g = buildGraph([a,b,b,bad,c],[edge('missing',a,b),edge('dup',a,c),edge('dup',a,c),
    edge('direction',a,c,{direction:null}),edge('length',a,c,{length_m:0}),
    edge('floor',a,c,{to_floor:'B4'}),{...invalid,properties:{...invalid.properties,to_node:'C',to_floor:'B2'}}]);
  assert.equal(g.edges.length,0);
  assert.equal(g.nodes.size,2);
  assert.equal(g.issues.length,10);
});
test('ground travel excluded even with an underground detour', () => {
  const g = node('G1','G',0,0), h = node('G2','G',8,0);
  const graph = buildGraph([a,g,h],[edge('GH',g,h),edge('GA',g,a),edge('AH',a,h)]);
  assert.equal(graph.edges.length,2);
  assert.equal(findPath(graph,'G1','G2'),null);
});
test('entry gates require a ticket and exit gates follow their stored direction', () => {
  const exit = node('X', 'B1', 12, -8);
  const gateGraph = buildGraph([a, b, exit], [
    edge('entry', a, b, { edge_type: 'fare_gate', gate_action: 'entry', direction: 1 }),
    edge('exit', exit, b, { edge_type: 'fare_gate', gate_action: 'exit', direction: -1 }),
    edge('undirected', a, b, { edge_type: 'fare_gate', gate_action: 'entry' }),
    edge('unspecified', a, b, { edge_type: 'fare_gate', direction: 1 }),
  ]);
  assert.equal(gateGraph.edges.length, 2);
  assert.equal(findPath(gateGraph, 'A', 'B'), null);
  assert.equal(findPath(gateGraph, 'A', 'B', { hasTicket: true }).steps[0].edge.gate_action, 'entry');
  assert.equal(findPath(gateGraph, 'B', 'X').steps[0].edge.gate_action, 'exit');
  assert.equal(findPath(gateGraph, 'X', 'B', { hasTicket: true }), null);
});
test('partial export supplements only matching endpoints from wholly missing floors', () => {
  const b4Start = node('X', 'B4', 1, -28), b4End = node('Y', 'B4', 11, -28);
  const corridor = edge('XY', b4Start, b4End);
  const reference = [b4Start, b4End, b];
  const supplemented = buildStationGraph([a], [corridor, edge('AB', a, b)], reference);
  assert.equal(supplemented.supplementedCount, 2);
  assert.deepEqual(supplemented.edges.map(e => e.edge_id), ['XY']);
  assert.equal(findPath(supplemented, 'Y', 'X').length, 10);

  const conflict = edge('XY-contested', b4Start, node('Y', 'B4', 12, -28));
  const conflicting = buildStationGraph([a], [corridor, conflict], reference);
  assert.equal(conflicting.nodes.has('Y'), false);
  assert.equal(conflicting.edges.length, 0);
});

test('destination groups keep distinct access areas and omit technical nodes', () => {
  const features = JSON.parse(readFileSync(new URL('../../data/network_nodes.geojson', import.meta.url), 'utf8')).features;
  const { nodes } = buildGraph(features, []);
  const groups = [...buildDestinations(nodes).values()];
  assert.deepEqual(groups.filter(group => group.category === 'entrance').map(group => group.label),
    ['Lối số 2 · G', 'Lối số 3 · G', 'Lối số 4 · G', 'Lối số 5 · G']);
  assert.ok(groups.some(group => group.label === 'Nhà vệ sinh · B1 · Sau cổng vé'));
  assert.equal(groups.find(group => group.label === 'Ghế chờ · B1 · Trước cổng vé').nodeIds.length, 13);
  const benches = groups.filter(group => group.floor === 'B4' && group.label.startsWith('Ghế chờ'));
  assert.deepEqual(benches.map(group => group.nodeIds), [
    ['N_B4_0001', 'N_B4_0002', 'N_B4_0009'], ['N_B4_0003', 'N_B4_0005'],
  ]);
  assert.ok(groups.filter(group => group.label.startsWith('Sơ đồ nhà ga')).every(group => !group.nodeIds.length));
  assert.ok(groups.flatMap(group => group.nodeIds).every(id => !['junction', 'waypoint'].includes(nodes.get(id).node_type)));
});

test('group routing minimizes valid A* cost and applies wheelchair only when requested', () => {
  const near = node('near', 'B1', 1, -8);
  const accessible = node('accessible', 'B1', 4, -8);
  const unreachable = node('unreachable', 'B1', 0.5, -8);
  const groupGraph = buildGraph([a, near, accessible, unreachable], [
    edge('near', a, near, { length_m: 1, wheelchair: false }),
    edge('accessible', a, accessible, { length_m: 4, wheelchair: true }),
    edge('one-way', a, unreachable, { length_m: 0.5, direction: -1, wheelchair: true }),
  ]);
  const candidates = ['unreachable', 'accessible', 'near'];
  assert.equal(findDestination(groupGraph, 'A', candidates).nodeId, 'near');
  assert.equal(findDestination(groupGraph, 'A', candidates, { wheelchair: true }).nodeId, 'accessible');
  assert.equal(findDestination(groupGraph, 'A', ['near', 'unreachable'], { wheelchair: true }), null);
});

test('grouped departure and destination minimize cost across both groups', () => {
  const firstGoal = node('C', 'B1', 1, -8), secondGoal = node('D', 'B1', 7, -8);
  const groupGraph = buildGraph([a, b, firstGoal, secondGoal], [
    edge('gate', a, firstGoal, { length_m: 1, direction: 1, edge_type: 'fare_gate', gate_action: 'entry' }),
    edge('walk', a, secondGoal, { length_m: 2, direction: 1, wheelchair: false }),
    edge('accessible', b, secondGoal, { length_m: 3, direction: 1, wheelchair: true }),
    edge('reverse', b, firstGoal, { length_m: 0.5, direction: -1, wheelchair: true }),
  ]);
  const starts = ['B', 'A'], goals = ['C', 'D'];
  for (const [options, expected] of [
    [{}, ['A', 'D', 2]],
    [{ hasTicket: true }, ['A', 'C', 1]],
    [{ wheelchair: true }, ['B', 'D', 3]],
  ]) {
    const { startId, nodeId, length } = findRouteBetweenGroups(groupGraph, starts, goals, options);
    assert.deepEqual([startId, nodeId, length], expected);
  }
  assert.equal(findRouteBetweenGroups(groupGraph, ['B'], goals, { hasTicket: true }).startId, 'B');
});

test('real station layers build and all arcs respect the heuristic', () => {
  const layers = ['nodes','edges'].map(name => JSON.parse(readFileSync(
    new URL(`../../data/network_${name}.geojson`,import.meta.url),'utf8')).features);
  const reference = JSON.parse(readFileSync(
    new URL('../../gis/network_nodes_v1_normalized.geojson', import.meta.url), 'utf8')).features;
  const g = buildStationGraph(...layers, reference);
  assert.ok(g.edges.length);
  for (const [id, arcs] of g.adjacency) for (const arc of arcs) {
    const result = findPath(g,id,arc.to,{ hasTicket: true });
    assert.ok(result.length <= arc.edge.length_m);
  }
});
