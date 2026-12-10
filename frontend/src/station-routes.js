const round = value => Math.floor(value * 1_000_000 + 0.5);
const polygon = geometry => geometry?.coordinates.map(ring => ring.map(point => point.map(round))) ?? null;
const sortByKey = (a, b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0;

export function stationRoutesMatchScene(preview, scene) {
  const fields = [
    scene.levels.map(l => [l.code, l.floor_z_m == null ? null : round(l.floor_z_m)]).sort(sortByKey),
    scene.spaces.map(s => [s.code, s.operational_status, s.fare_zone, polygon(s.geometry)]).sort(sortByKey),
    scene.obstacles.map(o => [o.id, o.obstacle_type, round(o.base_z_m), round(o.height_m),
      polygon(o.geometry), polygon(o.surface_geometry)]).sort(sortByKey),
  ];
  let signature = 2166136261;
  const snapshot = JSON.stringify(fields);
  for (let i = 0; i < snapshot.length; i++) {
    signature = Math.imul(signature ^ snapshot.charCodeAt(i), 16777619) >>> 0;
  }
  return signature === preview.signature;
}

export function findPreviewRoutes(preview, start, profile, hasTicket) {
  const walkTypes = ['WALK', 'GATE', 'DOOR', 'ENTRANCE'];
  const allowedTypes = {
    ELEVATOR_ONLY: new Set([...walkTypes, 'ELEVATOR']),
    STEP_FREE: new Set([...walkTypes, 'ELEVATOR']),
    STAIRS_ONLY: new Set([...walkTypes, 'STAIRS']),
    WALK_ONLY: new Set(walkTypes),
  }[profile];
  const adjacency = new Map();
  function add(from, to, distance, segment) {
    if (!adjacency.has(from)) adjacency.set(from, []);
    adjacency.get(from).push({ to, distance, segment });
  }
  for (const [a, b, distance, levels, kind, gate, coordinates, forwardOnly = false] of preview.edges) {
    if (allowedTypes && !allowedTypes.has(kind)) continue;
    if (gate !== 'exit' && (gate !== 'entry' || hasTicket)) {
      add(a, b, distance, { levels, coordinates, kind });
    }
    if (gate !== 'entry' && !forwardOnly) add(b, a, distance, { levels: [...levels].reverse(),
      coordinates: [...coordinates].reverse(), kind });
  }
  const distances = new Map([[start, 0]]);
  const previous = new Map();
  const pending = new Set([start]);
  while (pending.size) {
    const current = [...pending].reduce((a, b) => distances.get(a) <= distances.get(b) ? a : b);
    pending.delete(current);
    for (const { to, distance, segment } of adjacency.get(current) ?? []) {
      const total = distances.get(current) + distance;
      if (total >= (distances.get(to) ?? Infinity)) continue;
      distances.set(to, total);
      previous.set(to, { from: current, segment });
      pending.add(to);
    }
  }
  return { distances, segmentsTo(id) {
    const segments = [];
    while (id !== start && previous.has(id)) {
      const { from, segment } = previous.get(id);
      segments.push(segment);
      id = from;
    }
    return segments.reverse();
  } };
}
