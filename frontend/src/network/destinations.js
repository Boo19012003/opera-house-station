import { findPath } from './astar.js';

export const destinationCategories = {
  entrance: 'Lối ra/vào (G)',
  gate: 'Khu vực chức năng',
  facility: 'Tiện ích hành khách',
  transfer: 'Chuyển tầng',
};

const facilityNames = {
  toilet: 'Nhà vệ sinh',
  ticket_machine: 'Máy bán vé',
  water_vending: 'Máy bán nước',
  assistance_room: 'Phòng hỗ trợ hành khách',
  bench: 'Ghế chờ',
  charging: 'Trạm thông tin và sạc pin',
  trash_bin: 'Thùng rác',
  digital_information: 'Màn hình thông tin',
  station_map: 'Sơ đồ nhà ga',
};
const transferNames = { elevator: 'Thang máy', stairs: 'Cầu thang bộ', escalator: 'Thang cuốn' };
const beforeGates = 'Trước cổng vé', afterGates = 'Sau cổng vé';

// Each row is one access area. The POI names alone do not identify the area.
const facilityAreas = [
  ['B1', beforeGates, {
    ticket_machine: ['0049', '0015', '0071'],
    water_vending: ['0014', '0023', '0025'],
    assistance_room: ['0018', '0021'],
    bench: ['0001', '0002', '0003', '0004', '0005', '0006', '0007', '0008', '0009', '0010', '0011', '0012', '0013'],
    charging: ['0020'],
  }],
  ['B1', afterGates, { toilet: ['0024'] }],
  ['B2', 'Hành lang trái', {
    bench: ['0001'], charging: ['0003'], trash_bin: ['0004'], digital_information: ['0002'], station_map: [],
  }],
  ['B2', 'Hành lang phải', {
    bench: ['0005'], charging: ['0007'], trash_bin: ['0008'], digital_information: ['0006'], station_map: [],
  }],
  ['B4', 'Sân ga trái', { bench: ['0001', '0002', '0009'], trash_bin: ['0004'] }],
  ['B4', 'Sân ga phải', { bench: ['0003', '0005'], charging: ['0007'], trash_bin: ['0008'], digital_information: ['0006'] }],
];

const entrances = [
  ['Lối số 2', ['stairs'], ['0005']],
  ['Lối số 3', ['stairs'], ['0004']],
  ['Lối số 4', ['stairs', 'elevator'], ['0001', '0002']],
  ['Lối số 5', ['stairs'], ['0003']],
];
const gates = [
  ['Cổng soát vé vào', 'Sảnh trái', '0034'],
  ['Cổng soát vé ra', 'Sảnh trái', '0060'],
  ['Cổng soát vé vào', 'Sảnh phải', '0062'],
  ['Cổng soát vé ra', 'Sảnh phải', '0061'],
];
const transfers = [
  ['G', 'elevator', 'Lối số 4', ['0002']],
  ['B1', 'elevator', `${beforeGates}, lối số 4`, ['0026']],
  ['B1', 'elevator', `${afterGates}, EV1`, ['0072']],
  ['B1', 'stairs', `${beforeGates}, lối số 2`, ['0016']],
  ['B1', 'stairs', `${beforeGates}, lối số 3`, ['0017']],
  ['B1', 'stairs', `${beforeGates}, lối số 4`, ['0022']],
  ['B1', 'stairs', `${beforeGates}, lối số 5`, ['0019']],
  ['B1', 'stairs', `${afterGates}, sảnh trái`, ['0066']],
  ['B1', 'stairs', `${afterGates}, sảnh phải`, ['0070']],
  ['B2', 'elevator', 'EV1', ['0011']],
  ['B2', 'stairs', 'Hành lang trái, nối B1', ['0012']],
  ['B2', 'stairs', 'Hành lang phải, nối B1', ['0014']],
  ['B2', 'stairs', 'Hành lang trái, nối B4', ['0032']],
  ['B2', 'stairs', 'Hành lang phải, nối B4', ['0031']],
  ['B2', 'escalator', 'Hành lang trái, nối B1', ['0013']],
  ['B2', 'escalator', 'Hành lang phải, nối B1', ['0015']],
  ['B2', 'escalator', 'Hành lang trái, nối B4', ['0029']],
  ['B2', 'escalator', 'Hành lang phải, nối B4', ['0030']],
  ['B4', 'elevator', 'EV1', ['0010']],
  ['B4', 'stairs', 'Sân ga trái', ['0011']],
  ['B4', 'stairs', 'Sân ga phải', ['0013']],
  ['B4', 'escalator', 'Sân ga trái', ['0012']],
  ['B4', 'escalator', 'Sân ga phải', ['0014']],
];

export function buildDestinations(nodes) {
  const groups = new Map();
  function add(category, floor, types, label, area, ids) {
    const nodeIds = ids.map(id => `N_${floor}_${id}`).filter(id => {
      const node = nodes.get(id);
      return node?.floor_id === floor && types.includes(node.node_type);
    });
    // The B2 station maps have POI geometry but no node in the routing layers.
    if (!nodeIds.length && !types.includes('station_map')) return;
    const id = JSON.stringify([category, floor, label, area]);
    groups.set(id, { category, floor, label: [label, floor, area].filter(Boolean).join(' · '), nodeIds });
  }
  for (const [label, types, ids] of entrances) add('entrance', 'G', types, label, '', ids);
  for (const [label, area, id] of gates) add('gate', 'B1', ['fare_gate'], label, area, [id]);
  for (const [floor, area, facilities] of facilityAreas) {
    for (const [type, ids] of Object.entries(facilities)) add('facility', floor, [type], facilityNames[type], area, ids);
  }
  for (const [floor, type, area, ids] of transfers) add('transfer', floor, [type], transferNames[type], area, ids);
  return groups;
}

export function findRouteBetweenGroups(graph, startIds, destinationIds, { hasTicket = false, wheelchair = false } = {}) {
  const network = wheelchair ? {
    ...graph,
    adjacency: new Map([...graph.adjacency].map(([id, arcs]) => [id, arcs.filter(arc => arc.edge.wheelchair === true)])),
  } : graph;
  let best = null;
  for (const startId of startIds) {
    for (const nodeId of destinationIds) {
      const path = findPath(network, startId, nodeId, { hasTicket });
      if (path && (!best || path.length < best.length)) best = { ...path, startId, nodeId };
    }
  }
  return best;
}

export function findDestination(graph, start, nodeIds, options) {
  const route = findRouteBetweenGroups(graph, [start], nodeIds, options);
  return route && { length: route.length, steps: route.steps, nodeId: route.nodeId };
}
