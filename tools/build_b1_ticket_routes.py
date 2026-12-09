"""Build preview walking routes from the B1 stairs to modeled visitor services."""
import argparse
import math
import subprocess
import sys
from collections import Counter
from itertools import combinations

import networkx as nx
from shapely.geometry import LineString, Point, shape
from shapely.ops import nearest_points, unary_union
from shapely.prepared import prep

from data_paths import ROOT

CLEARANCE_M = 0.15
SUPPORT_PREFIX = 'B1_SUPPORT_INFORMATION_'
FACILITY_CATEGORIES = {
    'vending_machine': 'VENDING_MACHINE',
    'information_charging': 'INFORMATION',
    'reverse_vending': 'RECYCLING',
}


def layout_key(space, obstacles, support_areas):
    def coordinates(geometry):
        return [[[math.floor(v * 1_000_000 + 0.5) for v in point] for point in ring]
                for ring in geometry['coordinates']]

    return [coordinates(space['geometry']),
            [[o['id'], coordinates(o['geometry'])] for o in obstacles],
            [[s['code'], coordinates(s['geometry'])] for s in support_areas]]


def access_point(origin, direction, walkable, obstacles):
    x, y = origin
    dx, dy = direction
    approach_start = (x + dx * 0.02, y + dy * 0.02)
    for step in range(5, 21):
        candidate = (x + dx * step / 10, y + dy * step / 10)
        if walkable.covers(Point(candidate)) and not obstacles.intersects(LineString([approach_start, candidate])):
            return candidate
    return None


def build_routes(scene, layers, elevator_styles):
    level = next(l for l in scene['levels'] if l['code'] == 'B1')
    z = level['floor_z_m']
    space = next(s for s in scene['spaces'] if s['level_id'] == level['id']
                 and s['code'] == 'B1_PUBLIC_SCREENSHOT435' and s['fare_zone'] == 'PUBLIC'
                 and s['operational_status'] == 'OPEN')
    obstacles = sorted((o for o in scene['obstacles'] if o['level_id'] == level['id']
                        and o['base_z_m'] < z + 1.5 and o['base_z_m'] + o['height_m'] > z + 0.01
                        and elevator_styles.get(o['id'], {}).get('blocks_walkable', True)
                        and o['obstacle_type'] not in ('FARE_GATE_ENTRY', 'FARE_GATE_EXIT', 'FLOOR_SLAB')),
                       key=lambda o: o['id'])
    support_areas = sorted((s for s in scene['spaces'] if s['level_id'] == level['id']
                            and s['code'].startswith(SUPPORT_PREFIX) and s['fare_zone'] == 'STAFF'
                            and s['operational_status'] != 'CLOSED'), key=lambda s: s['code'])
    support_shapes = [shape(s['geometry']) for s in support_areas]
    blocked = unary_union([shape(o['geometry']) for o in obstacles] + support_shapes)
    walkable = shape(space['geometry']).buffer(-CLEARANCE_M, join_style='mitre').difference(
        blocked.buffer(CLEARANCE_M, join_style='mitre'))
    clear_area = prep(walkable)
    barriers = prep(blocked)

    starts = []
    for feature in layers['b1_stairn.geojson']:
        p = feature['properties']
        if p.get('part_type') != 'FLIGHT' or p.get('z_start_b1_m') != 0 or not p.get('entrance_no'):
            continue
        point = tuple(map(float, p['start_xy_m'].split(',')))
        uphill = tuple(map(float, p['end_xy_m'].split(',')))
        length = math.dist(point, uphill)
        away = tuple((a - b) / length for a, b in zip(point, uphill))
        access = access_point(point, away, clear_area, barriers)
        if access:
            entrance = str(p['entrance_no'])
            starts.append((entrance, access))

    sources = {
        'TICKET_MACHINE': [(shape(f['geometry']), f['properties']['name'], 'TICKET_MACHINE')
                           for f in layers['b1_ticket_machines.geojson']
                           if f['geometry'] and f['geometry']['coordinates']],
        'FACILITY': [(shape(f['geometry']), f['properties']['name'],
                      FACILITY_CATEGORIES.get(f['properties'].get('facility_type'), 'OTHER'))
                     for f in layers['b1_facilities.geojson'] if f['geometry'] and f['geometry']['coordinates']],
    }
    targets = []
    for obstacle in obstacles:
        cabinets = sources.get(obstacle['obstacle_type'])
        if cabinets is None:
            continue
        footprint = shape(obstacle['geometry'])
        matches = [(name, category) for cabinet, name, category in cabinets
                   if footprint.hausdorff_distance(cabinet) <= 0.00001]
        if not matches:
            raise ValueError(f'Cabinet {obstacle["id"]} differs from GeoJSON. Import the current B1 SQL first.')
        name, category = matches[0]
        a, b = obstacle['geometry']['coordinates'][0][:2]
        front = tuple((x + y) / 2 for x, y in zip(a, b))
        width = math.dist(a, b)
        outward = ((b[1] - a[1]) / width, (a[0] - b[0]) / width)
        access = access_point(front, outward, clear_area, barriers)
        if access:
            targets.append((obstacle['id'], name, category, access))

    components = [walkable] if walkable.geom_type == 'Polygon' else walkable.geoms
    if support_shapes and starts:
        reachable = [p for p in components if any(p.covers(Point(xy)) for _, xy in starts)]
        # Approach points stay on the public side of the wall or counter.
        corridor = unary_union(reachable).buffer(-0.02)
        if not corridor.is_empty:
            for area, staff_zone in zip(support_areas, support_shapes):
                point, _ = nearest_points(corridor, staff_zone)
                if point.distance(staff_zone) <= 2.0:
                    label = area['code'].removeprefix(SUPPORT_PREFIX).split('_PART_', 1)[0]
                    targets.append((area['code'], f'Khu hỗ trợ thông tin {label} (phía hành lang)',
                                    'INFORMATION', (point.x, point.y)))

    vertices = {point for _, point in starts} | {point for _, _, _, point in targets}
    for polygon in components:
        for ring in [polygon.exterior, *polygon.interiors]:
            vertices.update(ring.coords[:-1])
    graph = nx.Graph()
    graph.add_nodes_from(sorted(vertices))
    for a, b in combinations(sorted(vertices), 2):
        if clear_area.covers(LineString([a, b])):
            graph.add_edge(a, b, weight=math.dist(a, b))

    routes = {}
    nearest = {}
    for entrance, start in sorted(starts):
        distances, paths = nx.single_source_dijkstra(graph, start)
        by_target = {}
        for target, _, _, end in targets:
            if end in paths:
                distance = distances[end]
                by_target[target] = {'distance_m': round(distance, 6), 'xy': paths[end]}
                nearest[target] = min(nearest.get(target, (math.inf, '')), (distance, entrance))
        if by_target:
            routes[entrance] = by_target

    names = Counter(name for target, name, _, _ in targets if target in nearest)
    destinations = [{
        'id': target, 'name': f'{name} · gần lối {nearest[target][1]}' if names[name] > 1 else name,
        'category': category, 'level_code': level['code'],
    } for target, name, category, _ in targets if target in nearest]
    return {'layout': layout_key(space, obstacles, support_areas), 'routes': routes,
            'starts': [{'id': entrance, 'name': f'Chân thang lối {entrance}'} for entrance in routes],
            'destinations': sorted(destinations, key=lambda d: d['name'])}


def build_local_preview(walkable_spaces, support_spaces, obstacle_layers, elevator_rows, elevations, route_layers,
                        elevator_styles):
    if not walkable_spaces or elevator_rows is None or any(rows is None for rows in obstacle_layers.values()):
        raise ValueError('The B1 preview requires readable walkable, obstacle and elevator layers in data/b1')

    z = elevations['B1']
    spaces = [{'level_id': 'B1', 'code': code, 'fare_zone': zone, 'operational_status': status,
               'geometry': geometry}
              for code, zone, _, status, geometry in [*walkable_spaces, *support_spaces]]
    obstacles = [{'level_id': 'B1', 'id': part.id, 'obstacle_type': part.kind, 'geometry': part.footprint,
                  'base_z_m': z - part.height if part.kind == 'FLOOR_SLAB' else z, 'height_m': part.height}
                 for rows in obstacle_layers.values() for _, part in rows]
    for part_id, kind, footprint, start_level, _, bottom, end_level, end_z, top in elevator_rows:
        if start_level == 'B1':
            base = z + bottom
            height = elevations.get(end_level, end_z) + top - base
            if height > 0:
                obstacles.append({'level_id': 'B1', 'id': part_id, 'obstacle_type': kind, 'geometry': footprint,
                                  'base_z_m': base, 'height_m': height})

    for item in [*spaces, *obstacles]:
        geometry = shape(item['geometry'])
        if not geometry.is_valid or geometry.area <= 0:
            raise ValueError(f'Invalid B1 preview geometry for {item.get("code") or item["id"]}')

    scene = {'levels': [{'id': 'B1', 'code': 'B1', 'floor_z_m': z}], 'spaces': spaces, 'obstacles': obstacles}
    preview = build_routes(scene, route_layers, elevator_styles)
    if not preview['routes']:
        raise ValueError('No B1 destination is reachable from the modeled stair landings')
    return preview


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    raise SystemExit(subprocess.call([sys.executable, str(ROOT / 'tools/export_b1_sql.py'), '--with-routes']))


if __name__ == '__main__':
    main()
