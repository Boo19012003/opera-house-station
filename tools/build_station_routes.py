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

from build_b1_ticket_routes import CLEARANCE_M, FACILITY_CATEGORIES, access_point
from data_paths import data_path


ZONES = {
    'G': ('G', 'PUBLIC'), 'B1': ('B1', 'PUBLIC'),
    'B1_PAID': ('B1', 'PAID'), 'B2': ('B2', 'PAID'), 'B4': ('B4', 'PAID'),
}
SERVICES = {
    'waiting_bench': ('WAITING_BENCH', 'Ghế chờ'),
    'digital_information': ('INFORMATION', 'Màn hình thông tin'),
    'information_charging': ('CHARGING', 'Thông tin và sạc pin'),
    'station_map': ('STATION_MAP', 'Sơ đồ nhà ga và liên lạc nội bộ'),
    'trash_bin': ('TRASH_BIN', 'Thùng rác'),
    'elevator': ('ELEVATOR', 'Thang máy EV1'),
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


def stair_paths(obstacles):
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

    def connect(a, b, path, floors, kind='WALK', *, gate=None):
        length = sum(math.dist(x, y) for x, y in zip(path, path[1:]))
        edges.append([a, b, round(length, 4), floors, kind, gate,
                      [[round(v, 5) for v in p] for p in path]])

    for (start, end, group), parts in stair_paths(obstacles):
        if start not in zones or end not in zones:
            continue
        floors_ = [ZONES[key][0] for key in (start, end)]
        za, zb = (levels[floor]['floor_z_m'] for floor in floors_)
        path = stair_line(parts, za, zb)
        if path is None:
            continue
        approaches = [snap(Point(p[:2]), zones[key], 2.5) for key, p in ((start, path[0]), (end, path[-1]))]
        if None in approaches or any(barriers[key].intersects(LineString((xy, p[:2])))
                                     for key, xy, p in zip((start, end), approaches, (path[0], path[-1]))
                                     if xy != p[:2]):
            continue
        label = f'Lối {group}' if start == 'B1' else f'Cầu thang {group.rsplit("_", 1)[-1]} ({"–".join(floors_)})'
        a, b = [terminal(key, group, xy, name=label) for key, xy in zip((start, end), approaches)]
        connect(a, b, [(*approaches[0], za), *path, (*approaches[1], zb)], floors_, 'STAIRS')
        if end == 'G':
            terminal('G', f'exit-{group}', approaches[1], name=label, category='ENTRANCE')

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

    for zone, paths in {
        'B1': ('b1/b1_ticket_machines.geojson', 'b1/b1_facilities.geojson'),
        'B2': ('b2/b2_poi_access.geojson',), 'B4': ('b4/b4_facilities.geojson',)
    }.items():
        if zone not in zones:
            continue
        for file in paths:
            for i, feature in enumerate(features(file)):
                p = feature['properties']
                geometry = shape(feature['geometry'])
                if zone == 'B1':
                    category = 'TICKET_MACHINE' if 'ticket_machines' in file else FACILITY_CATEGORIES.get(p.get('facility_type'), 'OTHER')
                    name = p.get('name') or 'Tiện ích'
                else:
                    service = p.get('poi_type') or p.get('object_type')
                    if service not in SERVICES:
                        continue
                    category, default = SERVICES[service]
                    name = p.get('name') or default
                xy = snap(geometry, zones[zone], 1.5)
                if xy:
                    terminal(zone, f'{file}/{i}', xy, name=name, category=category)

    if 'B1' in zones:
        public_zone = zones['B1']
        components = [public_zone] if public_zone.geom_type == 'Polygon' else public_zone.geoms
        entrances = [Point(coordinates['B1'][start['id']]) for start in starts if start['id'] in coordinates['B1']]
        public_corridor = unary_union([p for p in components if any(p.buffer(1e-8).covers(xy) for xy in entrances)])
        for space in scene['spaces']:
            if space['level_id'] != b1['id'] or space['operational_status'] in ('CLOSED', 'PLANNED'):
                continue
            if space['code'].startswith('B1_SUPPORT_INFORMATION_'):
                category, name = 'INFORMATION', 'Quầy hỗ trợ thông tin'
            elif space['code'].startswith('B1_UNPAID_003'):
                category, name = 'TOILET', 'Nhà vệ sinh'
            else:
                continue
            xy = snap(shape(space['geometry']), public_corridor, 1.5)
            if xy:
                terminal('B1', space['code'], xy, name=name, category=category)

    for zone, area in zones.items():
        if area.is_empty:
            continue
        floor = ZONES[zone][0]
        z = levels[floor]['floor_z_m']
        if not any(start['id'].startswith(f'{zone}/') for start in starts):
            point = area.representative_point()
            terminal(zone, 'walkway', (point.x, point.y), name='Hành lang')
        for a, b, xy in walking_paths(area, coordinates[zone]):
            connect(a, b, [(*point, z) for point in xy], [floor])

    reachable = nx.DiGraph()
    reachable.add_nodes_from(start['id'] for start in starts)
    for a, b, _, _, _, gate, _ in edges:
        if gate != 'exit':
            reachable.add_edge(a, b)
        if gate != 'entry':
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
