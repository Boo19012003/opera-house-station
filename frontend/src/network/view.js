import * as THREE from 'three';
import { floors } from './graph.js';
import { buildDestinations, destinationCategories, findRouteBetweenGroups } from './destinations.js';

const ui = id => document.getElementById(id);
const movement = { stairs: 'thang bộ', escalator: 'thang cuốn', elevator: 'thang máy', ramp: 'đường dốc' };
const position = ([x, y, z]) => new THREE.Vector3(x, z + 0.12, -y);

export function networkView({ world, camera, canvas, showRoute, clearRoute, updateLevels }) {
  let graph;
  let visibleLevels = new Set();
  let destinations = new Map(), destinationByNode = new Map();
  const pickedNodes = new Map(), resolvedNodes = new Map();
  const overlay = new THREE.Group(), markers = new Map();
  const ends = ['start', 'poi'];
  const pick = ui('pick');
  const ticket = ui('has-ticket');

  function fillSelection(end, floor, value = '') {
    const select = ui(end);
    select.replaceChildren(new Option(end === 'start' ? 'Chọn vị trí đang đứng' : 'Chọn điểm đến', ''));
    for (const [category, heading] of Object.entries(destinationCategories)) {
      const group = document.createElement('optgroup');
      group.label = heading;
      for (const [id, destination] of destinations) {
        if (destination.category !== category || (floor && destination.floor !== floor)) continue;
        const available = destination.nodeIds.length > 0;
        const option = new Option(available ? destination.label : `${destination.label} (chưa có chỉ dẫn)`, id);
        option.disabled = !available;
        group.append(option);
      }
      if (group.children.length) select.append(group);
    }
    select.value = value;
  }
  function candidatesFor(end) {
    const picked = pickedNodes.get(end);
    return picked ? [picked] : destinations.get(ui(end).value)?.nodeIds ?? [];
  }
  function selectedMarker(end) {
    const candidates = candidatesFor(end);
    return resolvedNodes.get(end) ?? (candidates.length === 1 ? candidates[0] : '');
  }
  function describeChoice(end, nodeId) {
    const group = destinations.get(ui(end).value);
    if (group.nodeIds.length <= 1) return '';
    const name = graph.nodes.get(nodeId).name?.trim();
    if (!name) return group.label;
    const sameName = group.nodeIds.filter(id => graph.nodes.get(id).name?.trim() === name);
    return sameName.length > 1 ? `${name} (${sameName.indexOf(nodeId) + 1})` : name;
  }
  function refreshMarkers() {
    const [start, goal] = ends.map(selectedMarker);
    for (const [id, marker] of markers) {
      const selected = id === start || id === goal;
      const canPick = Boolean(pick.value) && destinationByNode.has(id);
      marker.visible = visibleLevels.has(marker.userData.floor) && (selected || canPick);
      marker.material.color.set(id === start ? 0x008348 : id === goal ? 0xc62644 : 0x246397);
      marker.scale.setScalar(selected ? 2 : 1);
      marker.renderOrder = selected ? 18 : 4;
    }
  }
  function changed() {
    resolvedNodes.clear();
    clearRoute();
    refreshMarkers();
    ui('route').disabled = ends.some(end => !candidatesFor(end).length);
    ui('result').textContent = 'Chọn vị trí đang đứng và điểm đến rồi bấm Tìm đường.';
  }
  for (const end of ends) {
    ui(end).onchange = () => { pickedNodes.delete(end); changed(); };
    ui(end + '-level').onchange = () => {
      pickedNodes.delete(end);
      fillSelection(end, ui(end + '-level').value);
      changed();
    };
  }
  pick.onchange = refreshMarkers;
  ticket.onchange = changed;
  ui('reset').onclick = () => {
    for (const id of ends) ui(id).value = '';
    pickedNodes.clear();
    pick.value = '';
    changed();
  };
  ui('route').onclick = () => {
    pick.value = '';
    changed();
    const [startIds, destinationIds] = ends.map(candidatesFor);
    const path = findRouteBetweenGroups(graph, startIds, destinationIds, { hasTicket: ticket.checked });
    if (!path) {
      ui('result').textContent = !ticket.checked && findRouteBetweenGroups(graph, startIds, destinationIds, { hasTicket: true })
        ? 'Tuyến này đi qua cổng vào. Chọn “Đã có vé vào ga” để xem đường đi.'
        : 'Không có đường đi giữa hai vị trí đã chọn.';
      return;
    }
    resolvedNodes.set('start', path.startId);
    resolvedNodes.set('poi', path.nodeId);
    refreshMarkers();
    const levels = [graph.nodes.get(path.startId).floor_id], instructions = [];
    const segments = path.steps.map(({ edge, reverse, to }) => {
      if (edge.edge_type === 'fare_gate') {
        instructions.push(edge.gate_action === 'entry' ? 'qua cổng vé vào' : 'qua cổng vé ra');
      }
      const floor = graph.nodes.get(to).floor_id;
      if (floor !== levels.at(-1)) {
        instructions.push(movement[edge.edge_type] ?? edge.edge_type);
        levels.push(floor);
      }
      return { levels: edge.levels, coordinates: reverse ? [...edge.coordinates].reverse() : edge.coordinates };
    });
    for (const input of ui('level-options').querySelectorAll('input')) {
      if (levels.includes(input.value)) input.checked = true;
    }
    showRoute(segments);
    const startName = describeChoice('start', path.startId), goalName = describeChoice('poi', path.nodeId);
    const chosen = [startName && `Xuất phát từ ${startName}`, goalName && `Đến ${goalName}`].filter(Boolean);
    ui('result').textContent = [...chosen, `${path.length.toFixed(3)} m`, levels.join(' → '),
      instructions.join(' → ') || 'Cùng tầng'].join(' · ');
  };

  let down;
  canvas.addEventListener('pointerdown', e => { down = [e.clientX, e.clientY]; });
  canvas.addEventListener('pointerup', e => {
    const end = pick.value;
    if (!end || !down || Math.hypot(e.clientX-down[0], e.clientY-down[1]) > 4) return;
    const rect = canvas.getBoundingClientRect(), ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(2*(e.clientX-rect.left)/rect.width-1, 1-2*(e.clientY-rect.top)/rect.height), camera);
    const available = [...markers.values()].filter(m => m.visible && destinationByNode.has(m.userData.id));
    const hit = ray.intersectObjects(available, false)[0];
    if (!hit) return;
    const id = hit.object.userData.id, floor = graph.nodes.get(id).floor_id;
    ui(end + '-level').value = floor;
    pickedNodes.set(end, id);
    fillSelection(end, floor, destinationByNode.get(id));
    pick.value = '';
    changed();
  });

  return {
    clear() {
      // resetWorld disposes the attached geometry and materials before this call.
      overlay.clear();
      markers.clear();
      graph = null;
      destinations.clear();
      destinationByNode.clear();
      pickedNodes.clear();
      resolvedNodes.clear();
      pick.value = '';
      for (const id of ends) {
        ui(id).replaceChildren();
        ui(id + '-level').replaceChildren();
      }
      ui('route').disabled = true;
      ui('network-status').textContent = '';
    },
    load(data) {
      graph = data;
      destinations = buildDestinations(data.nodes);
      destinationByNode = new Map([...destinations].flatMap(([id, group]) =>
        group.nodeIds.map(nodeId => [nodeId, id])));
      world.add(overlay);
      const sphere = new THREE.SphereGeometry(0.55, 10, 8);
      for (const n of graph.nodes.values()) {
        const marker = new THREE.Mesh(sphere, new THREE.MeshBasicMaterial({ depthTest: false, depthWrite: false, transparent: true }));
        marker.position.copy(position(n.point));
        marker.userData = { id: n.node_id, floor: n.floor_id };
        overlay.add(marker);
        markers.set(n.node_id, marker);
      }
      const destinationFloors = new Set([...destinations.values()].map(group => group.floor));
      for (const end of ends) {
        ui(end + '-level').replaceChildren(new Option('Tất cả các tầng', ''),
          ...floors.filter(floor => destinationFloors.has(floor)).map(floor => new Option(floor, floor)));
        fillSelection(end, '');
      }
      changed();
      const routeFloors = new Set(graph.edges.flatMap(edge => edge.levels));
      const floorsWithoutEdges = floors.filter(floor => !routeFloors.has(floor));
      const details = [];
      if (routeFloors.size) details.push(`Có cạnh chỉ dẫn tại ${floors.filter(floor => routeFloors.has(floor)).join(', ')}.`);
      if (floorsWithoutEdges.length) details.push(`Chưa có cạnh chỉ dẫn tại ${floorsWithoutEdges.join(', ')}.`);
      if (graph.supplementedCount) details.push(`${graph.supplementedCount} nút đầu mút khớp với lớp tham chiếu QGIS.`);
      ui('network-status').textContent = [
        `${graph.nodes.size} nút · ${graph.edges.length} cạnh hợp lệ.`, ...details, ...graph.issues,
      ].join('\n');
      updateLevels();
    },
    filter(visible) {
      visibleLevels = visible;
      refreshMarkers();
    },
  };
}
