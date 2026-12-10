"""Build provisional Opera House routes from the geometry served by the 3D API."""
import argparse
import json
import math
import uuid
from collections import defaultdict
from itertools import combinations
from urllib.request import urlopen

import networkx as nx
from shapely.geometry import LineString, Point, shape
from shapely.ops import nearest_points, unary_union
from shapely.prepared import prep

from build_b1_ticket_routes import CLEARANCE_M, access_point
from data_paths import data_path


ZONES = {
    'G': ('G', 'PUBLIC'), 'B1': ('B1', 'PUBLIC'),
    'B1_PAID': ('B1', 'PAID'), 'B2': ('B2', 'PAID'), 'B4': ('B4', 'PAID'),
}
POI_ACCESS_FILES = {
    'G': 'g/ground_poi_access.geojson',
    'B1': 'b1/b1_poi_access.geojson',
    'B2': 'b2/b2_poi_access.geojson',
    'B4': 'b4/b4_poi_access.geojson',
}
BLOCKERS = {'WALL', 'COLUMN', 'BLOCKED_AREA', 'RAILING', 'ELEVATOR_FRAME', 'ELEVATOR_DOOR',
            'ELEVATOR_SHAFT', 'FARE_GATE_BODY', 'TICKET_MACHINE', 'FACILITY', 'ENTRANCE_STRUCTURE'}


def features(path):
    return [f for f in json.loads(data_path(path).read_text(encoding='utf-8-sig'))['features']
            if f['geometry'] and f['geometry']['coordinates']]


def layout_signature(scene):
    """Key the snapshot to its scene, with PostGIS/JavaScript rounding tolerance."""
    def quantize(value):
        return math.floor(value * 1_000_000 + 0.5)

    def polygon(geometry):
        return [[list(map(quantize, pt)) for pt in ring] for ring in geometry['coordinates']] if geometry else None

    fields = [
        sorted([l['code'], None if l['floor_z_m'] is None else quantize(l['floor_z_m'])] for l in scene['levels']),
        sorted([s['code'], s['operational_status'], s['fare_zone'], polygon(s['geometry'])] for s in scene['spaces']),
        sorted([o['id'], o['obstacle_type'], quantize(o['base_z_m']), quantize(o['height_m']),
                polygon(o['geometry']), polygon(o['surface_geometry'])] for o in scene['obstacles']),
    ]
    checksum = 2166136261
    for char in json.dumps(fields, separators=(',', ':')):
        checksum = ((checksum ^ ord(char)) * 16777619) & 0xffffffff
    return checksum


def walkable_by_zone(scene, levels, elevator_styles):
    zones, barriers, floors = {}, {}, {}
    for key, (floor, fare_zone) in ZONES.items():
        if floor not in levels or levels[floor]['floor_z_m'] is None:
            continue
        level = levels[floor]
        z = level['floor_z_m']
        areas = [shape(s['geometry']) for s in scene['spaces'] if s['level_id'] == level['id']
                 and s['operational_status'] not in ('CLOSED', 'PLANNED')
                 and (s['fare_zone'] == fare_zone or s['code'] in ('B2_WALKABLE', 'B4_WALKABLE'))]
        if not areas:
            continue
        floor_obstacles = [o for o in scene['obstacles'] if o['level_id'] == level['id']]
        blocked = [shape(o['geometry']) for o in floor_obstacles if o['obstacle_type'] in BLOCKERS
                   and o['base_z_m'] < z + 1.5 and o['base_z_m'] + o['height_m'] > z + 0.01
                   and elevator_styles.get(o['id'], {}).get('blocks_walkable', True)]
        blocked += [shape(s['geometry']) for s in scene['spaces'] if s['level_id'] == level['id']
                    and (s['fare_zone'] == 'STAFF' or s['operational_status'] in ('CLOSED', 'PLANNED'))]
        floor_shape = unary_union(areas)
        if floor == 'B2':
            slabs = [shape(o['geometry']) for o in floor_obstacles if o['obstacle_type'] == 'FLOOR_SLAB']
            if slabs:
                floor_shape = floor_shape.intersection(unary_union(slabs))
        barriers[key] = unary_union(blocked)
        floors[key] = floor_shape
        zones[key] = floor_shape.buffer(-CLEARANCE_M, join_style='mitre').difference(
            barriers[key].buffer(CLEARANCE_M, join_style='mitre'))
    return zones, barriers, floors


def snap(geometry, area, limit):
    if area.is_empty:
        return None
    point, _ = nearest_points(area, geometry)
    return (point.x, point.y) if point.distance(geometry) <= limit else None


def walking_paths(area, terminals):
    vertices = set(terminals.values())
    polygons = [area] if area.geom_type == 'Polygon' else area.geoms
    for polygon in polygons:
        if polygon.is_empty:
            continue
        for ring in (polygon.exterior, *polygon.interiors):
            vertices.update(ring.coords[:-1])
    graph = nx.Graph()
    graph.add_nodes_from(sorted(vertices))
    covering = prep(area.buffer(1e-8))
    for a, b in combinations(sorted(vertices), 2):
        if covering.covers(LineString((a, b))):
            graph.add_edge(a, b, weight=math.dist(a, b))
    for index, (id_, point) in enumerate(terminals.items()):
        paths = nx.single_source_dijkstra_path(graph, point)
        for other, end in list(terminals.items())[index + 1:]:
            if end in paths:
                yield id_, other, paths[end]


def stair_paths(obstacles, b1_z):
    groups = defaultdict(list)
    sources = (
        ('b1/b1_stairn.geojson', 'B1', 'G'),
        ('b2/b2_st1_st2_lobby.geojson', 'B2', 'B1_PAID'),
        ('b4/b2_b4_stairs.geojson', 'B2', 'B4'),
    )
    for path, start, end in sources:
        name = path.split('/')[-1]
        for feature in features(path):
            p = feature['properties']
            if start == 'B1':
                if p.get('part_type') not in ('FLIGHT', 'LANDING'):
                    continue
                code, group = p['fid'], str(p['entrance_no'])
                order = (p['z_start_b1_m'], p['z_end_b1_m'])
            else:
                if p.get('object_type') not in ('stair_flight', 'stair_landing'):
                    continue
                code, group = f"{p['part_id']}/0", p['group_id']
                order = p['part_order']
            level = ZONES[start][0]
            id_ = str(uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/{level}/{name}/{code}'))
            geometry = obstacles.get(id_, {}).get('surface_geometry')
            if geometry:
                if b1_z is not None and start == 'B1' and group == '2' and p.get('z_start_b1_m') == 0:
                    # The first modeled flight includes a display offset. Join its ends to B1 and the shared landing.
                    offset = min(point[2] for ring in geometry['coordinates'] for point in ring) - b1_z
                    geometry = {**geometry, 'coordinates': [
                        [[x, y, z - offset] for x, y, z in ring] for ring in geometry['coordinates']
                    ]}
                groups[(start, end, group)].append((order, geometry))
    for key, parts in groups.items():
        yield key, [geometry for _, geometry in sorted(parts, key=lambda part: part[0])]


def stair_line(parts, start_z, end_z):
    """Follow the modeled flights and cross each landing within its polygon."""
    up = end_z > start_z
    path = []
    for geometry in parts:
        ring = geometry['coordinates'][0][:-1]
        low, high = min(p[2] for p in ring), max(p[2] for p in ring)
        if math.isclose(low, high, abs_tol=0.01):
            continue
        endpoints = []
        for z in (low, high) if up else (high, low):
            points = [p for p in ring if abs(p[2] - z) <= 0.02]
            endpoints.append(tuple(sum(p[i] for p in points) / len(points) for i in range(2)) + (z,))
        path.extend(endpoints)
    if not path or abs(path[0][2] - start_z) > 0.05 or abs(path[-1][2] - end_z) > 0.05:
        return None
    footprint = unary_union([shape(p) for p in parts]).buffer(0.08)
    if any(not footprint.covers(LineString((a[:2], b[:2]))) for a, b in zip(path, path[1:]) if a[:2] != b[:2]):
        return None
    return path


def elevator_stops(scene, levels, zones):
    """Find matching elevator doors on different floors and return walkable access points."""
    zones_by_floor = {'G': ('G',), 'B1': ('B1', 'B1_PAID'), 'B2': ('B2',), 'B4': ('B4',)}
    level_by_id = {level['id']: level['code'] for level in levels.values()}
    doors_by_floor = defaultdict(list)
    for obstacle in scene['obstacles']:
        if obstacle['obstacle_type'] != 'ELEVATOR_DOOR':
            continue
        floor = level_by_id.get(obstacle['level_id'])
        if floor in zones_by_floor and any(zone in zones and not zones[zone].is_empty
                                           for zone in zones_by_floor[floor]):
            doors_by_floor[floor].append(shape(obstacle['geometry']))

    stops = []
    for floor, doors in doors_by_floor.items():
        # Buffering merges the two door leaves into one stop while keeping separate lifts apart.
        grouped = unary_union([door.buffer(0.35) for door in doors])
        components = [grouped] if grouped.geom_type == 'Polygon' else list(grouped.geoms)
        for index, footprint in enumerate(components):
            center = footprint.centroid
            approaches = []
            for zone in zones_by_floor[floor]:
                if zone not in zones or zones[zone].is_empty:
                    continue
                access = snap(center, zones[zone], 3.0)
                if access is not None:
                    approaches.append((math.dist((center.x, center.y), access), zone, access))
            if not approaches:
                continue
            _, zone, access = min(approaches)
            stops.append({'floor': floor, 'zone': zone, 'index': index,
                          'center': (center.x, center.y), 'access': access})
    return stops


def entrance_four_landing(path, parts, ground_z):
    start, end = path[-2:]
    dx, dy = (end[i] - start[i] for i in range(2))
    # Continue along the top landing between the parapets to reach the open end.
    top = parts[-1]
    if any(not math.isclose(point[2], ground_z, abs_tol=0.02)
           for ring in top['coordinates'] for point in ring):
        return path
    landing = shape(top)
    ray = LineString([end[:2], (end[0] + dx, end[1] + dy)])
    crossing = landing.buffer(0.02).intersection(ray)
    if crossing.geom_type == 'LineString' and not crossing.is_empty:
        x, y = crossing.coords[-1]
        return [*path, (x, y, ground_z)]
    return path


def entrance_one_path(shared, ground_z):
    source = 'b1/b1_escalators.geojson'
    if not data_path(source).is_file():
        return None
    features_by_id = {feature['properties']['connector_id']: feature
                      for feature in features(source)}
    if not all(f'B1_ESC_01_{part}' in features_by_id for part in ('A', 'B', 'C')):
        return None
    first, second, landing = (features_by_id[f'B1_ESC_01_{part}'] for part in ('A', 'B', 'C'))
    low = shared[2]
    middle = first['properties']['z_from']
    if not (math.isclose(first['properties']['z_to'], low, abs_tol=0.05)
            and math.isclose(second['properties']['z_to'], middle, abs_tol=0.05)
            and math.isclose(second['properties']['z_from'], ground_z, abs_tol=0.05)):
        return None

    def ends(feature):
        return [tuple(map(float, feature['properties'][key].split(','))) for key in ('start_xy_m', 'end_xy_m')]

    a, b = ends(first)
    c, d = ends(second)
    # The two escalator flights are joined by the N5 landing footprint.
    joining = next(walking_paths(shape(landing['geometry']).buffer(0.08), {'a': b, 'b': c}), None)
    if joining is None:
        return None
    lower_landing = next((feature for feature in features('b1/b1_stairn.geojson')
                          if feature['properties']['connector_id'] == 'B1_STAIR_02_8_1'), None)
    if lower_landing is None or not shape(lower_landing['geometry']).buffer(0.08).covers(LineString([shared[:2], a])):
        return None
    return [shared, (*a, low), *((*xy, middle) for xy in joining[2]), (*d, ground_z)]


def build_preview(scene):
    levels = {level['code']: level for level in scene['levels']}
    styles = json.loads(data_path('viewer/elevator-parts.json').read_text(encoding='utf-8'))
    elevator_styles = {id_: style for layer in styles.values() for id_, style in layer.items()}
    zones, barriers, floors = walkable_by_zone(scene, levels, elevator_styles)
    coordinates = {key: {} for key in zones}
    edges, starts, destinations = [], [], []
    obstacles = {o['id']: o for o in scene['obstacles']}

    def terminal(zone, label, xy, *, name=None, category=None):
        floor = ZONES[zone][0]
        id_ = f'{zone}/{label}'
        coordinates[zone][id_] = xy
        if category:
            destinations.append({'id': id_, 'name': name, 'category': category, 'level_code': floor})
        elif name:
            starts.append({'id': id_, 'name': name, 'level_code': floor})
        return id_

    def connect(a, b, path, floors, kind='WALK', *, gate=None, forward_only=False):
        length = sum(math.dist(x, y) for x, y in zip(path, path[1:]))
        edges.append([a, b, round(length, 4), floors, kind, gate,
                      [[round(v, 5) for v in p] for p in path]])
        if forward_only:
            edges[-1].append(True)

    for (start, end, group), parts in stair_paths(obstacles, levels.get('B1', {}).get('floor_z_m')):
        if start not in zones or end not in zones:
            continue
        floors_ = [ZONES[key][0] for key in (start, end)]
        za, zb = (levels[floor]['floor_z_m'] for floor in floors_)
        path = stair_line(parts, za, zb)
        if path is None:
            continue
        if start == 'B1' and group == '4':
            path = entrance_four_landing(path, parts, zb)
        approaches = [snap(Point(p[:2]), zones[key], 2.5) for key, p in ((start, path[0]), (end, path[-1]))]
        if None in approaches or any(barriers[key].intersects(LineString((xy, p[:2])))
                                     for key, xy, p in zip((start, end), approaches, (path[0], path[-1]))
                                     if xy != p[:2]):
            continue
        label = f'Lối {group}' if start == 'B1' else f'Cầu thang {group.rsplit("_", 1)[-1]} ({"–".join(floors_)})'
        a, b = [terminal(key, group, xy, name=label) for key, xy in zip((start, end), approaches)]
        path = [(*approaches[0], za), *path, (*approaches[1], zb)]
        if start == 'B1' and group == '2':
            shared = path[2]
            escalator = entrance_one_path(shared, zb)
            ground = snap(Point(escalator[-1][:2]), zones['G'], 2.5) if escalator else None
            if ground is not None and not barriers['G'].intersects(LineString([ground, escalator[-1][:2]])):
                junction = 'B1/entrance-1-landing'
                ground_one = terminal('G', '1', ground, name='Lối 1 · Xuống ga qua lối 2')
                terminal('G', 'exit-1', ground, name='Lối 1', category='ENTRANCE')
                connect(a, junction, path[:3], ['B1'], 'STAIRS')
                connect(junction, ground_one, [*escalator, (*ground, zb)], floors_, 'ESCALATOR', forward_only=True)
                a, path = junction, path[2:]
        connect(a, b, path, floors_, 'STAIRS')

    elevator_accesses = elevator_stops(scene, levels, zones)
    for index, first in enumerate(elevator_accesses):
        for second in elevator_accesses[index + 1:]:
            if first['floor'] == second['floor'] or math.dist(first['center'], second['center']) > 5.0:
                continue
            first_level, second_level = levels[first['floor']], levels[second['floor']]
            a = terminal(first['zone'], f"elevator-{first['floor']}-{first['index']}", first['access'],
                         name='Thang máy')
            b = terminal(second['zone'], f"elevator-{second['floor']}-{second['index']}", second['access'],
                         name='Thang máy')
            connect(a, b,
                    [(*first['access'], first_level['floor_z_m']),
                     (*second['access'], second_level['floor_z_m'])],
                    [first['floor'], second['floor']], 'ELEVATOR')

    b1 = levels.get('B1', {})
    if 'B1' in zones:
        for feature in features('b1/b1_stairn.geojson'):
            p = feature['properties']
            group = str(p.get('entrance_no'))
            if p.get('part_type') != 'FLIGHT' or p.get('z_start_b1_m') != 0 or f'B1/{group}' in coordinates['B1']:
                continue
            id_ = str(uuid.uuid5(uuid.NAMESPACE_URL, f"metro-navigation/OPERA_HOUSE/B1/b1_stairn.geojson/{p['fid']}"))
            if id_ not in obstacles:
                continue
            a, b = (tuple(map(float, p[key].split(','))) for key in ('start_xy_m', 'end_xy_m'))
            width = math.dist(a, b)
            direction = tuple((x - y) / width for x, y in zip(a, b))
            xy = access_point(a, direction, zones['B1'], barriers['B1'])
            if xy:
                terminal('B1', group, xy, name=f'Chân thang lối {group}')

    for obstacle in obstacles.values():
        kind = obstacle['obstacle_type']
        if obstacle['level_id'] != b1.get('id') or kind not in ('FARE_GATE_ENTRY', 'FARE_GATE_EXIT'):
            continue
        if 'B1' not in zones or 'B1_PAID' not in zones:
            continue
        gate = shape(obstacle['geometry'])
        a, b = [snap(gate, zones[key], 2.0) for key in ('B1', 'B1_PAID')]
        if a is None or b is None or a == b:
            continue
        lane = LineString((a, b))
        if not gate.buffer(0.3).intersects(lane) or barriers['B1'].intersects(lane):
            continue
        if not unary_union([floors['B1'], floors['B1_PAID'], gate.buffer(0.3)]).buffer(0.12).covers(lane):
            continue
        ids = [terminal(key, obstacle['id'], xy) for key, xy in zip(('B1', 'B1_PAID'), (a, b))]
        z = b1['floor_z_m']
        connect(*ids, [(*a, z), (*b, z)], ['B1'], 'GATE',
                gate='entry' if kind == 'FARE_GATE_ENTRY' else 'exit')

    # floor_id is authoritative because some source files contain copied features from another floor.
    for zone, file in POI_ACCESS_FILES.items():
        if zone not in zones:
            continue
        for feature in features(file):
            p = feature['properties']
            if p.get('floor_id') != zone or not p.get('poi_id') or not p.get('poi_type'):
                continue
            if p.get('poi_type') == 'assistance_room' and p.get('poi_id') != 'B1_FAC_ASSIST':
                continue
            xy = snap(shape(feature['geometry']), zones[zone], 1.5)
            if xy:
                terminal(zone, p['poi_id'], xy, name=p.get('name') or p['poi_type'],
                         category=p['poi_type'].upper())

    for zone, area in zones.items():
        if area.is_empty:
            continue
        floor = ZONES[zone][0]
        z = levels[floor]['floor_z_m']
        if not any(start['id'].startswith(f'{zone}/') for start in starts):
            point = area.representative_point()
            terminal(zone, 'walkway', (point.x, point.y), name='Hành lang')
        terminals = coordinates[zone]
        if zone == 'G':
            # The rendered ground slab does not represent continuous pedestrian access between entrances.
            by_entrance = defaultdict(dict)
            for id_, xy in terminals.items():
                entrance = id_.split('/', 1)[1].removeprefix('exit-')
                by_entrance['1–2' if entrance in ('1', '2') else entrance][id_] = xy
        else:
            by_entrance = {zone: terminals}
        for group in by_entrance.values():
            for a, b, xy in walking_paths(area, group):
                connect(a, b, [(*point, z) for point in xy], [floor])

    reachable = nx.DiGraph()
    reachable.add_nodes_from(start['id'] for start in starts)
    for a, b, _, _, _, gate, _, *direction in edges:
        if gate != 'exit':
            reachable.add_edge(a, b)
        if gate != 'entry' and not direction:
            reachable.add_edge(b, a)
    from_starts = nx.multi_source_dijkstra_path_length(reachable, [start['id'] for start in starts]) if starts else {}
    destinations = [destination for destination in destinations if destination['id'] in from_starts]
    return {'signature': layout_signature(scene), 'starts': starts, 'destinations': destinations, 'edges': edges}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api', default='http://127.0.0.1:5173/api')
    args = parser.parse_args()
    with urlopen(args.api.rstrip('/') + '/stations/OPERA_HOUSE/scene', timeout=20) as response:
        scene = json.load(response)
    preview = build_preview(scene)
    path = data_path('viewer/station-routes.json')
    path.write_text(json.dumps(preview, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    print(f'Wrote {len(preview["starts"])} starts, {len(preview["destinations"])} destinations, '
          f'{len(preview["edges"])} edges to {path}')


if __name__ == '__main__':
    main()
