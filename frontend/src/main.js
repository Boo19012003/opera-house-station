import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Line2 } from 'three/addons/lines/Line2.js';
import { LineGeometry } from 'three/addons/lines/LineGeometry.js';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import './style.css';
import escalatorIds from '@station-data/escalator-ids.json';
import b1Routes from '@station-data/b1-ticket-routes.json';
import stationRoutes from '@station-data/station-routes.json';
import facilityStyles from '@station-data/b1-facilities.json';
import canopyStyles from '@station-data/ground-canopies.json';
import entranceStyles from '@station-data/ground-entrance-parts.json';
import b2ConnectorLayers from '@station-data/b1-b2-connectors.json';
import b2EntityStyles from '@station-data/b2-entities.json';
import b4EntityStyles from '@station-data/b4-entities.json';
import elevatorLayers from '@station-data/elevator-parts.json';
import { entranceCanopy } from './entrance-canopy.js';
import { findPreviewRoutes, stationRoutesMatchScene } from './station-routes.js';

const ui = (id) => document.getElementById(id);
const host = ui('canvas');
const scene = new THREE.Scene();
scene.background = new THREE.Color(0xf2f6fa);
const camera = new THREE.PerspectiveCamera(50, 1, 0.1, 10000);
camera.position.set(26, 30, 43);
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
host.appendChild(renderer.domElement);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.addEventListener('change', () => {
  // Compensate for the shorter pan distance per pixel when zoomed in.
  const closePanDistance = 50;
  const maxPanSpeed = 4;
  controls.panSpeed = THREE.MathUtils.clamp(closePanDistance / controls.getDistance(), 1, maxPanSpeed);
});
scene.add(new THREE.HemisphereLight(0xffffff, 0xb5c7d5, 3));
const directional = new THREE.DirectionalLight(0xffffff, 2.1);
directional.position.set(12, 26, 6);
scene.add(directional);
const world = new THREE.Group();
scene.add(world);
const obstacleColors = { RAILING: 0x65528b, STAIR_FOOTPRINT: 0x087f83 };
const escalatorColor = 0x304bb3;
const escalatorObstacleIds = new Set(escalatorIds);
const b2ConnectorColors = Object.assign({}, ...Object.values(b2ConnectorLayers));
const b2B4ConnectorColors = {
  ...b2ConnectorLayers['b2_b4_stairs.geojson'],
  ...b2ConnectorLayers['b2_b4_escalators.geojson'],
};
const elevatorStyles = Object.assign({}, ...Object.values(elevatorLayers));
const obstacleStyles = {
  FLOOR_SLAB: { color: 0x9ba7af, opacity: 1 },
  ENTRANCE_DECORATION: { color: 0xe4b846 },
  ELEVATOR_SHAFT: { color: 0x7ba9b4, opacity: 0.32 },
  ELEVATOR_FRAME: { color: 0x7ba9b4, opacity: 0.55 },
  ELEVATOR_DOOR: { color: 0x245765, opacity: 1 },
  ELEVATOR_CABIN: { color: 0x62818c, opacity: 0.78 },
  FARE_GATE_BODY: { color: 0x879cae, opacity: 1 },
  FARE_GATE_ENTRY: { color: 0x22c55e, opacity: 1, unlit: true },
  FARE_GATE_EXIT: { color: 0xef4444, opacity: 1, unlit: true },
  TICKET_MACHINE: { color: 0x6e889c, opacity: 1 },
  FACILITY: { color: 0x879cae, opacity: 1 },
};
const frontPanels = {
  ticket_machine: [
    [0, 0.69, 0.78, 0.46, 0.005, 0x263b4e],
    [0, 0.75, 0.62, 0.24, 0.010, 0x55bfca],
    [0, 0.81, 0.43, 0.022, 0.013, 0xa7e7e8],
    [0.18, 0.54, 0.19, 0.085, 0.010, 0x879ba9],
    [0.18, 0.54, 0.12, 0.018, 0.013, 0x273949],
    [0, 0.38, 0.44, 0.09, 0.005, 0x263b4e],
    [0, 0.38, 0.34, 0.025, 0.010, 0x152330],
  ],
  vending_machine: [
    [-0.10, 0.65, 0.64, 0.53, 0.005, 0x233a4a],
    [-0.10, 0.66, 0.56, 0.45, 0.010, 0x789cad],
    [-0.10, 0.77, 0.55, 0.018, 0.013, 0xc8e1e9],
    [-0.10, 0.65, 0.55, 0.018, 0.013, 0xc8e1e9],
    [-0.10, 0.53, 0.55, 0.018, 0.013, 0xc8e1e9],
    [0.31, 0.62, 0.13, 0.13, 0.005, 0x263b4e],
    [-0.06, 0.22, 0.55, 0.11, 0.005, 0x202d35],
  ],
  information_charging: [
    [0, 0.72, 0.72, 0.36, 0.005, 0x20384b],
    [0, 0.74, 0.59, 0.28, 0.010, 0x70c5db],
    [0, 0.48, 0.56, 0.075, 0.005, 0xbacbd2],
    [-0.15, 0.48, 0.09, 0.02, 0.010, 0x263b4e],
    [0, 0.48, 0.09, 0.02, 0.010, 0x263b4e],
    [0.15, 0.48, 0.09, 0.02, 0.010, 0x263b4e],
  ],
  reverse_vending: [
    [0, 0.65, 0.77, 0.50, 0.005, 0x214b49],
    [0.18, 0.78, 0.29, 0.14, 0.010, 0x8fd3bd],
    [-0.11, 0.61, 0.39, 0.18, 0.010, 0x779b96],
    [-0.11, 0.61, 0.31, 0.13, 0.013, 0x172d33],
    [0, 0.24, 0.63, 0.15, 0.005, 0x2d6a65],
  ],
};
const elevatorShafts = new THREE.Group();
const b1B2Connectors = new THREE.Group();
const b2B4Connectors = new THREE.Group();
const routeLines = new THREE.Group();
const routeStrokeMaterials = [
  { color: 0xa454ff, linewidth: 22, opacity: 0.16 },
  { color: 0x8b39f5, linewidth: 14, opacity: 0.30 },
  { color: 0x42107b, linewidth: 8, opacity: 1 },
  { color: 0xc078ff, linewidth: 5, opacity: 1 },
].map(stroke => new LineMaterial({ ...stroke, transparent: true, depthTest: false, depthWrite: false }));
const levelGroups = new Map();
let nodeLevels = new Map();
let stationLoad = 0;
let routeRequest = 0;
const SUPPORT_PREFIX = 'B1_SUPPORT_INFORMATION_';
const DESTINATION_LABELS = {
  INFORMATION: 'Hỗ trợ', TICKET_MACHINE: 'Mua vé', VENDING_MACHINE: 'Mua nước',
  RECYCLING: 'Thu đổi chai, lon', TOILET: 'Nhà vệ sinh', ENTRANCE: 'Lối vào / ra',
  FARE_GATE: 'Cổng soát vé', ELEVATOR: 'Thang máy', PLATFORM: 'Sân ga', OTHER: 'Tiện ích khác',
  WAITING_BENCH: 'Ghế chờ', CHARGING: 'Sạc pin', TRASH_BIN: 'Thùng rác', STATION_MAP: 'Sơ đồ nhà ga',
  WATER_VENDING: 'Máy bán nước', PHONE_CHARGING: 'Sạc điện thoại', DIGITAL_INFORMATION: 'Màn hình thông tin',
  INFORMATION_CHARGING: 'Thông tin và sạc pin', RESTROOM: 'Nhà vệ sinh', ASSISTANCE_ROOM: 'Phòng hỗ trợ hành khách',
  ENTRANCE_ACCESS: 'Lối vào', ELEVATOR_ACCESS: 'Thang máy', STAIR_ACCESS: 'Cầu thang', ESCALATORS_ACCESS: 'Thang cuốn',
};
const MOVEMENT_LABELS = {
  WALK: 'Đi bộ', ELEVATOR: 'Đi thang máy', STAIRS: 'Đi thang bộ', ESCALATOR: 'Đi thang cuốn',
  RAMP: 'Đi theo dốc', GATE: 'Qua cổng soát vé', DOOR: 'Qua cửa', ENTRANCE: 'Qua lối vào / ra',
};
let b1RoutePreview = null;
let stationRoutePreview = null;
let stationDestinations = [];
let stationPaths = null;
let startOptions = [];
let startLabelOf = item => item.name ?? item.code ?? item.id;

function resize() {
  const w = host.clientWidth, h = host.clientHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(host);
resize();
(function animate() { requestAnimationFrame(animate); controls.update(); renderer.render(scene, camera); })();

const routePanel = ui('route-panel');
const routePanelHeader = ui('route-panel-header');
const routePanelToggle = ui('toggle-route-panel');
routePanelToggle.addEventListener('click', () => {
  const expanded = routePanel.hidden;
  routePanel.hidden = !expanded;
  const label = expanded ? 'Ẩn bảng tìm đường' : 'Hiện bảng tìm đường';
  routePanelToggle.setAttribute('aria-expanded', String(expanded));
  routePanelToggle.setAttribute('aria-label', label);
  routePanelToggle.title = label;
  const container = expanded ? routePanelHeader : host.parentElement;
  container.append(routePanelToggle);
  routePanelToggle.focus({ preventScroll: true });
});

function shapeOf(geometry) {
  // Geometry polygon is in local GIS XY (metres), not geographic coordinates.
  const shape = new THREE.Shape();
  const ring = geometry.coordinates[0];
  ring.forEach(([x, y], i) => i ? shape.lineTo(x, y) : shape.moveTo(x, y));
  shape.closePath();
  for (const inner of geometry.coordinates.slice(1)) {
    const hole = new THREE.Path();
    inner.forEach(([x, y], i) => i ? hole.lineTo(x, y) : hole.moveTo(x, y));
    hole.closePath(); shape.holes.push(hole);
  }
  return shape;
}
function meshFromPolygon(geometry, z, height = 0, color = 0x76b2d6, opacity = height > 0 ? 0.65 : 0.52, unlit = false, openEnds = false) {
  const shape = shapeOf(geometry);
  const geometry3d = height > 0
    ? new THREE.ExtrudeGeometry(shape, { depth: height, bevelEnabled: false })
    : new THREE.ShapeGeometry(shape);
  if (openEnds) {
    // ExtrudeGeometry assigns the side faces to its second material group.
    const sides = geometry3d.groups.find(group => group.materialIndex === 1);
    if (sides) geometry3d.setDrawRange(sides.start, sides.count);
  }
  const options = { color, side: THREE.DoubleSide, transparent: opacity < 1, opacity };
  const material = unlit
    ? new THREE.MeshBasicMaterial(options)
    : new THREE.MeshStandardMaterial({ ...options, roughness: 0.9 });
  const mesh = new THREE.Mesh(geometry3d, material);
  // GIS (x,y,z) -> Three.js (x,z,-y).
  mesh.rotation.x = -Math.PI / 2; mesh.position.y = z;
  return mesh;
}
function cabinetFace({ geometry, base_z_m, height_m }, panels) {
  // The import puts the front edge first in the counterclockwise footprint.
  const [[ax, ay], [bx, by]] = geometry.coordinates[0];
  const width = Math.hypot(bx - ax, by - ay);
  const face = new THREE.Group();
  face.position.set((ax + bx) / 2, base_z_m, -(ay + by) / 2);
  face.rotation.y = Math.atan2(by - ay, bx - ax);

  function panel(x, y, w, h, offset, color) {
    const geometry = new THREE.PlaneGeometry(w * width, h * height_m);
    const material = new THREE.MeshBasicMaterial({ color });
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.set(x * width, y * height_m, offset);
    face.add(mesh);
  }
  for (const args of panels) panel(...args);
  return face;
}
function entranceSign({ geometry, base_z_m, height_m }, style) {
  const ring = geometry.coordinates[0];
  const [a, b] = ring.slice(style.label_edge, style.label_edge + 2);
  const x = (a[0] + b[0]) / 2;
  const y = (a[1] + b[1]) / 2;
  const corners = ring.slice(0, -1);
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const width = Math.hypot(dx, dy);
  const outward = corners.reduce((sum, [px, py]) => sum + (x - px) * dy - (y - py) * dx, 0);
  const angle = Math.atan2(dy, dx) + (outward < 0 ? Math.PI : 0);

  const canvas = document.createElement('canvas');
  canvas.width = 768;
  canvas.height = 192;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = style.color;
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.font = 'bold 52px sans-serif';
  ctx.fillStyle = style.text_color;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  const lines = style.label.split(' / ');
  lines.forEach((line, i) => {
    ctx.fillText(line, canvas.width / 2, canvas.height * (i + 1) / (lines.length + 1), canvas.width * 0.94);
  });
  const map = new THREE.CanvasTexture(canvas);
  map.colorSpace = THREE.SRGBColorSpace;
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width, height_m), new THREE.MeshBasicMaterial({ map }));
  mesh.position.set(x + 0.002 * Math.sin(angle), base_z_m + height_m / 2, -y + 0.002 * Math.cos(angle));
  mesh.rotation.y = angle;
  return mesh;
}
function meshFromSurface(geometry, color) {
  const rings = geometry.coordinates.map(ring => ring.slice(0, -1));
  const [outline, ...holes] = rings.map(ring => ring.map(([x, y]) => new THREE.Vector2(x, y)));
  const faces = THREE.ShapeUtils.triangulateShape(outline, holes);
  const points = rings.flat().map(([x, y, z]) => new THREE.Vector3(x, z, -y));
  const surface = new THREE.BufferGeometry().setFromPoints(points);
  surface.setIndex(faces.flat());
  surface.computeVertexNormals();
  return new THREE.Mesh(surface, new THREE.MeshStandardMaterial({ color, side: THREE.DoubleSide, roughness: 0.9 }));
}
function resetWorld() {
  clearRoute();
  const resources = new Set();
  world.traverse(object => {
    if (object.geometry) resources.add(object.geometry);
    const materials = Array.isArray(object.material) ? object.material : [object.material];
    for (const material of materials) {
      if (!material) continue;
      if (material.map) resources.add(material.map);
      resources.add(material);
    }
  });
  for (const resource of resources) resource.dispose();
  world.clear();
  levelGroups.clear();
  nodeLevels = new Map();
  elevatorShafts.clear();
  b1B2Connectors.clear();
  b2B4Connectors.clear();
  world.add(elevatorShafts, b1B2Connectors, b2B4Connectors, routeLines);
  ui('facility-legend').replaceChildren();
}
function clearRoute() {
  const geometries = new Set(routeLines.children.map(line => line.geometry));
  for (const geometry of geometries) geometry.dispose();
  routeLines.clear();
}
function resetRoute() {
  routeRequest++;
  clearRoute();
  ui('result').textContent = 'Chọn vị trí xuất phát và loại điểm đến.';
}
function updateLevels() {
  const options = Array.from(ui('level-options').querySelectorAll('input'));
  const visible = new Set(options.filter(input => input.checked).map(input => input.value));
  const all = ui('all-levels');
  ui('level-filter').disabled = options.length === 0;
  all.checked = options.length > 0 && visible.size === options.length;
  all.indeterminate = visible.size > 0 && !all.checked;
  for (const [code, group] of levelGroups) group.visible = visible.has(code);
  b1B2Connectors.visible = visible.has('B1') || visible.has('B2');
  b2B4Connectors.visible = visible.has('B2') || visible.has('B4');
  for (const object of [...elevatorShafts.children, ...routeLines.children]) {
    object.visible = object.userData.levels.every(code => visible.has(code));
  }
}
function setAllLevels(checked) {
  for (const input of ui('level-options').querySelectorAll('input')) input.checked = checked;
  updateLevels();
}

async function requestJSON(url, options) {
  const response = await fetch(`/api${url}`, { cache: 'no-store', ...options, redirect: 'error' });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try { const payload = await response.json(); detail = payload.detail || detail; } catch { /* no body */ }
    const error = new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    error.status = response.status;
    throw error;
  }
  return response.json();
}
function fillSelect(el, data, labelOf) {
  el.replaceChildren();
  for (const item of data) { const opt = document.createElement('option'); opt.value = item.id; opt.textContent = labelOf(item); el.appendChild(opt); }
}
function orderStartsByLevel(starts) {
  const levelOrder = new Map(['G', 'B1', 'B2', 'B4'].map((level, index) => [level, index]));
  return [...starts].sort((a, b) =>
    (levelOrder.get(a.level_code) ?? levelOrder.size) - (levelOrder.get(b.level_code) ?? levelOrder.size)
    || (a.name ?? a.code ?? '').localeCompare(b.name ?? b.code ?? '', 'vi')
    || a.id.localeCompare(b.id, 'vi'));
}
function updateStartPositions() {
  const level = ui('start-level').value;
  const previous = ui('start').value;
  const starts = startOptions.filter(start => start.level_code === level);
  fillSelect(ui('start'), [{ id: '', label: 'Chọn vị trí đang đứng' }, ...starts],
    item => item.label ?? startLabelOf(item));
  if (starts.some(start => start.id === previous)) ui('start').value = previous;
  ui('start').disabled = !level || !starts.length;
}
function fillStartControls(starts, labelOf) {
  startOptions = orderStartsByLevel(starts);
  startLabelOf = labelOf;
  const levels = [...new Set(startOptions.map(start => start.level_code))];
  const labels = { G: 'G · Mặt đất', B1: 'B1', B2: 'B2', B4: 'B4' };
  fillSelect(ui('start-level'), [{ id: '', label: 'Chọn tầng đang đứng' },
    ...levels.map(level => ({ id: level, label: labels[level] ?? level }))], item => item.label);
  ui('start-level').disabled = !levels.length;
  updateStartPositions();
}
function fillDestinationCategories(destinations) {
  const categories = new Map();
  for (const item of destinations) {
    categories.set(item.category, DESTINATION_LABELS[item.category] ?? item.category_name ?? item.category);
  }
  const select = ui('poi');
  const previous = select.value;
  const items = Array.from(categories, ([id, label]) => ({ id, label }));
  items.sort((a, b) => a.label.localeCompare(b.label, 'vi'));
  fillSelect(select, [{ id: '', label: 'Chọn loại điểm đến' }, ...items], item => item.label);
  if (categories.has(previous)) select.value = previous;
  select.disabled = !items.length;
  ui('route').disabled = !select.value || !ui('start').value;
}
function b1RoutesMatchScene(data) {
  const floor = data.levels.find(level => level.code === 'B1');
  const publicSpace = data.spaces.find(space => space.level_id === floor?.id && space.code === 'B1_PUBLIC_SCREENSHOT435'
    && space.fare_zone === 'PUBLIC' && space.operational_status === 'OPEN');
  if (floor?.floor_z_m == null || !publicSpace) return false;
  const z = floor.floor_z_m;
  const coordinates = geometry => geometry.coordinates.map(ring => ring.map(point => point.map(v => Math.floor(v * 1_000_000 + 0.5))));
  const obstacles = data.obstacles.filter(o => o.level_id === floor.id
    && o.base_z_m < z + 1.5 && o.base_z_m + o.height_m > z + 0.01
    && elevatorStyles[o.id]?.blocks_walkable !== false
    && o.obstacle_type !== 'FARE_GATE_ENTRY' && o.obstacle_type !== 'FARE_GATE_EXIT' && o.obstacle_type !== 'FLOOR_SLAB')
    .sort((a, b) => a.id.localeCompare(b.id)).map(o => [o.id, coordinates(o.geometry)]);
  const supportAreas = data.spaces.filter(space => space.level_id === floor.id && space.code.startsWith(SUPPORT_PREFIX)
    && space.fare_zone === 'STAFF' && space.operational_status !== 'CLOSED')
    .sort((a, b) => (a.code > b.code) - (a.code < b.code)).map(space => [space.code, coordinates(space.geometry)]);
  return JSON.stringify([coordinates(publicSpace.geometry), obstacles, supportAreas]) === JSON.stringify(b1Routes.layout);
}

function updatePreviewDestinations() {
  if (!b1RoutePreview) return;
  const choices = b1RoutePreview.routes[ui('start').value] ?? {};
  fillDestinationCategories(b1RoutePreview.destinations.filter(p => Object.hasOwn(choices, p.id)));
}

function updateStationDestinations() {
  if (!stationRoutePreview) return;
  stationPaths = findPreviewRoutes(stationRoutePreview, ui('start').value, ui('profile').value, ui('ticket').checked);
  const reachable = stationRoutePreview.destinations.filter(p => stationPaths.distances.has(p.id));
  stationDestinations = reachable;
  fillDestinationCategories(stationDestinations);
}

async function loadStation() {
  const code = ui('station').value;
  const load = ++stationLoad;
  b1RoutePreview = null;
  stationRoutePreview = null;
  stationDestinations = [];
  stationPaths = null;
  resetWorld(); ui('result').textContent = 'Đang đọc dữ liệu nhà ga...';
  startOptions = [];
  ui('start-level').replaceChildren();
  ui('start-level').disabled = true;
  ui('start').replaceChildren();
  ui('start').disabled = true;
  fillDestinationCategories([]);
  ui('level-options').replaceChildren();
  updateLevels();
  try {
    const [data, nodes, pois] = await Promise.all([
      requestJSON(`/stations/${code}/scene`), requestJSON(`/stations/${code}/nodes`), requestJSON(`/stations/${code}/pois`)
    ]);
    if (load !== stationLoad) return;
    nodeLevels = new Map(nodes.map(node => [node.id, node.level_code]));
    const floorById = new Map();
    const modeledLevelIds = new Set([...data.spaces, ...data.obstacles].map(feature => feature.level_id));
    const hasB2B4Connectors = data.obstacles.some(obstacle => Object.hasOwn(b2B4ConnectorColors, obstacle.id));
    for (const l of data.levels) {
      floorById.set(l.id, l);
      const group = new THREE.Group();
      levelGroups.set(l.code, group);
      world.add(group);
      if (!modeledLevelIds.has(l.id) && !(l.code === 'B4' && hasB2B4Connectors)) continue;
      const label = document.createElement('label');
      label.className = 'level-option';
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.value = l.code;
      input.checked = true;
      label.append(input, l.code === 'G' ? 'G · Mặt đất' : l.code);
      ui('level-options').append(label);
    }
    const previewLevels = new Set();
    const slabLevels = new Set(data.obstacles.filter(o => o.obstacle_type === 'FLOOR_SLAB').map(o => o.level_id));
    const hasB2Entities = data.obstacles.some(o => Object.hasOwn(b2EntityStyles, o.id));
    for (const space of data.spaces) {
      const l = floorById.get(space.level_id); if (!l) continue;
      if (hasB2Entities && l.code === 'B2') continue;
      // Preview unsurveyed 2D zones at temporary Z=0; never persist this
      // elevation to PostGIS or enable routing for unverified levels.
      const previewZ = l.floor_z_m == null ? 0 : l.floor_z_m;
      if (l.floor_z_m == null) previewLevels.add(l.code);
      const isGround = l.code === 'G';
      const isRestroom = space.code === 'B1_UNPAID_003' || space.code.startsWith('B1_UNPAID_003_PART_');
      const fareZoneColor = space.fare_zone === 'PAID' ? 0x7dbaa1 : 0x80aedd;
      const isSupport = space.code.startsWith(SUPPORT_PREFIX);
      const zoneColor = isSupport ? 0xb184ca : (isRestroom ? 0xd9aa57 : fareZoneColor);
      const shade = isGround ? 0xa6b4be : zoneColor;
      const opacity = isGround ? 0.32 : undefined;
      // Keep the walkable-area overlay just above the slab top to avoid overlapping render surfaces.
      const overlayZ = previewZ + (isSupport ? 0.015 : slabLevels.has(l.id) ? 0.005 : 0);
      levelGroups.get(l.code).add(meshFromPolygon(space.geometry, overlayZ, 0, shade, opacity));
    }
    const facilities = new Map();
    for (const obstacle of data.obstacles) {
      const l = floorById.get(obstacle.level_id); if (!l) continue;
      const style = obstacleStyles[obstacle.obstacle_type];
      const facility = obstacle.obstacle_type === 'FACILITY' ? facilityStyles[obstacle.id] : undefined;
      const canopy = obstacle.obstacle_type === 'ENTRANCE_CANOPY' ? canopyStyles[obstacle.id] : undefined;
      const entrance = entranceStyles[obstacle.id];
      const b2ConnectorColor = b2ConnectorColors[obstacle.id];
      const entity = b2EntityStyles[obstacle.id] ?? b4EntityStyles[obstacle.id];
      const elevator = elevatorStyles[obstacle.id];
      const isElevatorShaft = obstacle.obstacle_type === 'ELEVATOR_SHAFT';
      if (canopy) {
        levelGroups.get(l.code).add(entranceCanopy(obstacle, canopy));
        continue;
      }
      const shade = elevator?.color ?? entity?.color ?? b2ConnectorColor ?? (escalatorObstacleIds.has(obstacle.id)
        ? escalatorColor
        : (entrance?.color ?? facility?.color ?? style?.color ?? obstacleColors[obstacle.obstacle_type] ?? 0x697d90));
      const mesh = obstacle.surface_geometry
        ? meshFromSurface(obstacle.surface_geometry, shade)
        : meshFromPolygon(obstacle.geometry, obstacle.base_z_m,
          entity?.render_mode === 'surface' ? 0 : obstacle.height_m, shade,
          elevator?.opacity ?? entity?.opacity ?? entrance?.opacity ?? style?.opacity, style?.unlit, isElevatorShaft);
      // Shared landings meet the floors at the same Z as the walkable overlays.
      if (b2ConnectorColor && obstacle.surface_geometry) mesh.position.y = 0.008;
      mesh.position.y += entity?.display_offset_m ?? 0;
      const group = Object.hasOwn(b2B4ConnectorColors, obstacle.id) ? b2B4Connectors
        : b2ConnectorColor ? b1B2Connectors
        : isElevatorShaft ? elevatorShafts : levelGroups.get(l.code);
      group.add(mesh);
      if (group === elevatorShafts) {
        const top = obstacle.base_z_m + obstacle.height_m;
        const upper = data.levels.find(level => level.floor_z_m != null && Math.abs(level.floor_z_m - top) < 1e-6);
        mesh.userData.levels = upper ? [l.code, upper.code] : [l.code];
      }
      if (entrance?.label) group.add(entranceSign(obstacle, entrance));
      const cabinetKind = obstacle.obstacle_type === 'TICKET_MACHINE' ? 'ticket_machine' : facility?.kind;
      if (Object.hasOwn(frontPanels, cabinetKind)) group.add(cabinetFace(obstacle, frontPanels[cabinetKind]));
      if (facility) facilities.set(facility.kind, facility);
    }
    for (const { color, name } of facilities.values()) {
      const swatch = document.createElement('span');
      swatch.className = 'swatch';
      swatch.style.backgroundColor = color;
      ui('facility-legend').append(' · ', swatch, ` ${name}`);
    }
    const showStationPreview = code === 'OPERA_HOUSE' && !nodes.length
      && stationRoutesMatchScene(stationRoutes, data);
    const showPreview = !showStationPreview && code === 'OPERA_HOUSE' && !nodes.length && b1RoutesMatchScene(data);
    ui('ticket').disabled = showPreview;
    if (showStationPreview) {
      stationRoutePreview = stationRoutes;
      fillStartControls(stationRoutePreview.starts, start => `${start.name}`);
      updateStationDestinations();
    } else if (showPreview) {
      b1RoutePreview = { ...b1Routes, z: data.levels.find(level => level.code === 'B1').floor_z_m };
      fillStartControls(b1RoutePreview.starts, start => start.name);
      updatePreviewDestinations();
    } else {
      fillStartControls(nodes, n => `${n.code} — ${n.level_code}`);
      fillDestinationCategories(pois);
    }
    updateLevels();
    // Frame every polygon (including B1 if there are no routing nodes yet).
    // Bounding box in Three.js world space is computed from the loaded meshes.
    const bounds = new THREE.Box3().setFromObject(world);
    if (!bounds.isEmpty()) {
      const center = bounds.getCenter(new THREE.Vector3());
      const dim = bounds.getSize(new THREE.Vector3());
      const maxDim = Math.max(dim.x, dim.y, dim.z, 20);
      const radius = maxDim / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2));
      controls.target.copy(center);
      camera.position.copy(center).add(new THREE.Vector3(radius * 0.52, radius * 0.64, radius * 0.78));
      camera.updateProjectionMatrix(); controls.update();
    }
    const geometryNote = previewLevels.size ? ` Cao độ ${[...previewLevels].join(', ')} chưa xác minh, đang hiển thị tạm tại Z=0.` : '';
    ui('result').textContent = showStationPreview
      ? 'Tuyến sơ bộ giữa G, B1, B2 và B4 theo mô hình 3D. Chọn vị trí xuất phát và loại tiện ích.'
      : showPreview
      ? 'Chọn chân thang và loại điểm đến để xem tuyến đi bộ sơ bộ trên B1.'
      : pois.length
      ? `Có ${nodes.length} nút và ${pois.length} POI. Đang nhập dữ liệu nhà ga.${geometryNote}`
      : `Đã tải ${data.spaces.length} vùng đi bộ, ${nodes.length} nút. Chưa có POI; chưa thể dẫn đường.${geometryNote}`;
  } catch (err) {
    if (load === stationLoad) ui('result').textContent = `Lỗi: ${err.message}`;
  }
}
function showRoute(segments) {
  clearRoute();
  for (const segment of segments) {
    const points = segment.coordinates.filter((point, i, path) =>
      i === 0 || point.some((coordinate, axis) => coordinate !== path[i - 1][axis]));
    if (points.length < 2) continue;
    const geometry = new LineGeometry().setPositions(points.flatMap(([x, y, z]) => [x, z + 0.12, -y]));
    routeStrokeMaterials.forEach((material, index) => {
      const line = new Line2(geometry, material);
      line.renderOrder = 10 + index;
      line.userData.levels = segment.levels;
      routeLines.add(line);
    });
  }
  updateLevels();
}

async function findRoute() {
  const start = ui('start').value, category = ui('poi').value;
  if (!start || !category) { ui('result').textContent = 'Chọn vị trí xuất phát và loại điểm đến.'; return; }
  clearRoute();
  const attempt = ++routeRequest;
  if (stationRoutePreview) {
    const candidates = stationDestinations.filter(destination => destination.category === category)
      .sort((a, b) => stationPaths.distances.get(a.id) - stationPaths.distances.get(b.id));
    const nearest = candidates[0];
    if (!nearest) { ui('result').textContent = 'Không có điểm đến phù hợp từ vị trí này.'; return; }
    const segments = stationPaths.segmentsTo(nearest.id);
    const routeLevels = new Set(segments.flatMap(segment => segment.levels));
    for (const input of ui('level-options').querySelectorAll('input')) {
      if (routeLevels.has(input.value)) input.checked = true;
    }
    showRoute(segments.filter(segment => segment.coordinates.length > 1));
    const summary = segments.map(segment => MOVEMENT_LABELS[segment.kind])
      .filter((move, i, moves) => i === 0 || move !== moves[i - 1]).join(' → ');
    ui('result').textContent = `Điểm gần nhất: ${nearest.name} (${nearest.level_code}) · ${stationPaths.distances.get(nearest.id).toFixed(1)} m · ${summary || 'Đã tới điểm đến'}. Tuyến sơ bộ.`;
    return;
  }
  if (b1RoutePreview) {
    const choices = b1RoutePreview.routes[start] ?? {};
    const candidates = b1RoutePreview.destinations.filter(p => p.category === category && Object.hasOwn(choices, p.id));
    candidates.sort((a, b) => choices[a.id].distance_m - choices[b.id].distance_m || a.id.localeCompare(b.id));
    const nearest = candidates[0];
    if (!nearest) { ui('result').textContent = 'Không có điểm đến phù hợp trên tuyến xem trước B1.'; return; }
    const route = choices[nearest.id];
    const { z } = b1RoutePreview;
    showRoute([{ coordinates: route.xy.map(([x, y]) => [x, y, z]), levels: ['B1'] }]);
    ui('result').textContent = `Điểm gần nhất: ${nearest.name} (B1) · ${route.distance_m.toFixed(1)} m · Tuyến đi bộ sơ bộ.`;
    return;
  }
  const load = stationLoad;
  ui('result').textContent = 'Đang tìm điểm đến gần nhất...';
  try {
    const path = await requestJSON(`/stations/${ui('station').value}/route`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ start_node_id: start, destination_category: category, profile: ui('profile').value,
        has_valid_ticket: ui('ticket').checked })
    });
    if (load !== stationLoad || attempt !== routeRequest) return;
    showRoute(path.segments.map(segment => ({
      coordinates: segment.coordinates,
      levels: [nodeLevels.get(segment.from_node_id), nodeLevels.get(segment.to_node_id)],
    })));
    const movements = path.segments.map(s => MOVEMENT_LABELS[s.edge_type] ?? s.edge_type)
      .filter((v, i, a) => i === 0 || v !== a[i - 1]);
    const { name, level_code } = path.destination;
    const summary = movements.join(' → ') || 'Đã tới điểm đến';
    ui('result').textContent = `Điểm gần nhất: ${name} (${level_code}) · ${path.distance_m.toFixed(1)} m · ${path.estimated_seconds.toFixed(0)} s (ước tính). ${summary}.`;
  } catch (err) {
    if (load !== stationLoad || attempt !== routeRequest) return;
    ui('result').textContent = err.status === 409
      ? 'Không có điểm đến nào đi tới được với chế độ di chuyển và điều kiện vé đã chọn.'
      : err.status === 404 ? 'Chưa có điểm tiếp cận khả dụng cho lựa chọn này.' : `Không tìm được đường: ${err.message}`;
  }
}
function routeSelectionChanged() {
  ui('route').disabled = !ui('start').value || !ui('poi').value;
  if (ui('route').disabled) resetRoute();
  else findRoute();
}
ui('station').addEventListener('change', loadStation);
ui('start-level').addEventListener('change', () => {
  updateStartPositions();
  updateStationDestinations();
  updatePreviewDestinations();
  routeSelectionChanged();
});
ui('start').addEventListener('change', () => {
  updateStationDestinations();
  updatePreviewDestinations();
  routeSelectionChanged();
});
ui('poi').addEventListener('change', routeSelectionChanged);
for (const id of ['profile', 'ticket']) {
  ui(id).addEventListener('change', () => {
    updateStationDestinations();
    routeSelectionChanged();
  });
}
ui('route').addEventListener('click', findRoute);
ui('reset').addEventListener('click', resetRoute);
ui('reload-scene').addEventListener('click', loadStation);
ui('level-options').addEventListener('change', updateLevels);
ui('all-levels').addEventListener('change', event => setAllLevels(event.target.checked));
loadStation();
