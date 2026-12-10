export const floors = ['G', 'B1', 'B2', 'B4'];
export const distance = (a, b) => Math.hypot(a[0]-b[0], a[1]-b[1], a[2]-b[2]);
const xyz = p => Array.isArray(p) && p.length === 3 && p.every(Number.isFinite);
const named = value => typeof value === 'string' && !!value.trim();
const tolerance = 0.001; // metres, for coordinate comparisons only

function uniqueFeatures(features, key, issues) {
  const counts = new Map();
  for (const f of features) {
    const id = f?.properties?.[key];
    counts.set(id, (counts.get(id) ?? 0) + 1);
  }
  return features.filter((f, index) => {
    const id = f?.properties?.[key];
    if (f?.type === 'Feature' && named(id) && counts.get(id) === 1) return true;
    issues.push(`${key} [${index}]: ID thiếu, trùng hoặc Feature sai (${id})`);
    return false;
  });
}

export function buildGraph(nodeFeatures, edgeFeatures) {
  const nodes = new Map(), edges = [], adjacency = new Map(), issues = [];
  let scale = 1;
  for (const f of uniqueFeatures(nodeFeatures, 'node_id', issues)) {
    const p = f.properties, point = f.geometry?.coordinates;
    if (f.geometry?.type !== 'Point' || !xyz(point) || !floors.includes(p.floor_id)
        || !Number.isFinite(p.z) || Math.abs(p.z-point[2]) > tolerance) {
      issues.push(`${p.node_id}: sai PointZ, tầng hoặc cao độ`);
      continue;
    }
    nodes.set(p.node_id, { ...p, point });
    adjacency.set(p.node_id, []);
  }
  for (const f of uniqueFeatures(edgeFeatures, 'edge_id', issues)) {
    const p = f.properties, coords = f.geometry?.coordinates;
    const a = nodes.get(p.from_node), b = nodes.get(p.to_node);
    let error;
    if (!a || !b) error = 'thiếu nút đầu/cuối';
    else if (a.floor_id !== p.from_floor || b.floor_id !== p.to_floor) error = 'sai tầng đầu/cuối';
    else if (p.from_floor === 'G' && p.to_floor === 'G') error = 'cạnh nội tầng G';
    else if (![-1, 0, 1].includes(p.direction)) error = 'direction không hợp lệ';
    else if (!Number.isFinite(p.length_m) || p.length_m <= 0) error = 'length_m không hợp lệ';
    else if (!named(p.edge_type)) error = 'sai loại cạnh';
    else if (p.edge_type === 'fare_gate' && (p.direction === 0 || !['entry', 'exit'].includes(p.gate_action))) {
      error = 'cổng soát vé phải là cạnh một chiều và có gate_action hợp lệ';
    }
    else if (f.geometry?.type !== 'LineString' || !Array.isArray(coords) || coords.length < 2
        || !coords.every(xyz) || !coords.some(v => distance(v, coords[0]) > 0)
        || distance(coords[0], a.point) > tolerance || distance(coords.at(-1), b.point) > tolerance) {
      error = 'LineStringZ không hợp lệ hoặc lệch nút đầu/cuối';
    }
    if (error) {
      issues.push(`${p.edge_id}: ${error}`);
      continue;
    }
    const edge = { ...p, coordinates: coords, levels: [a.floor_id, b.floor_id] };
    edges.push(edge);
    if (p.direction !== -1) adjacency.get(a.node_id).push({ to: b.node_id, edge, reverse: false });
    if (p.direction !== 1) adjacency.get(b.node_id).push({ to: a.node_id, edge, reverse: true });
    const chord = distance(a.point, b.point);
    if (chord > 0) scale = Math.min(scale, p.length_m / chord);
  }
  return { nodes, edges, adjacency, scale, issues };
}

export function buildStationGraph(nodeFeatures, edgeFeatures, referenceFeatures) {
  const primaryIds = new Set(nodeFeatures.map(feature => feature?.properties?.node_id));
  const primaryFloors = new Set(nodeFeatures.map(feature => feature?.properties?.floor_id));
  const endpoints = new Map();
  for (const feature of edgeFeatures) {
    const coordinates = feature?.geometry?.coordinates;
    const properties = feature?.properties;
    if (!properties || feature.geometry?.type !== 'LineString' || !Array.isArray(coordinates)
        || coordinates.length < 2 || !coordinates.every(xyz)) continue;
    for (const [id, floor, point] of [
      [properties.from_node, properties.from_floor, coordinates[0]],
      [properties.to_node, properties.to_floor, coordinates.at(-1)],
    ]) {
      if (!named(id) || primaryIds.has(id) || primaryFloors.has(floor)) continue;
      if (!endpoints.has(id)) endpoints.set(id, []);
      endpoints.get(id).push({ floor, point });
    }
  }
  // A partial node export can omit a whole floor. Recover only named, consistent
  // endpoints of the current edges from the QGIS reference layer.
  const supplemental = uniqueFeatures(referenceFeatures, 'node_id', []).filter(feature => {
    const { node_id, floor_id } = feature.properties;
    const point = feature.geometry?.coordinates;
    return xyz(point) && endpoints.get(node_id)?.every(endpoint =>
      endpoint.floor === floor_id && distance(endpoint.point, point) <= tolerance);
  });
  const graph = buildGraph([...nodeFeatures, ...supplemental], edgeFeatures);
  graph.supplementedCount = supplemental.filter(feature => graph.nodes.has(feature.properties.node_id)).length;
  return graph;
}
