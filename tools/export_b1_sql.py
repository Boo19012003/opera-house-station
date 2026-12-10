"""Generate the PostGIS import for the editable station QGIS layers."""
import argparse
import json
import math
import re
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from b1_elevators import SOURCE_FILE as ELEVATOR_FILE, b2_landing_walls, elevator_parts
from b1_fare_gates import BODY_HEIGHT_M as FARE_GATE_HEIGHT_M
from b1_fare_gates import SOURCE_FILE as FARE_GATE_FILE, fare_gate_parts
from data_paths import DATA_ROOT, data_path

SOURCE_DIR = DATA_ROOT / 'b1'
B2_DIR = DATA_ROOT / 'b2'
B4_DIR = DATA_ROOT / 'b4'
GROUND_DIR = DATA_ROOT / 'g'
WALL_HEIGHT_M = 3
PILLAR_HEIGHT_M = 3
RAILING_HEIGHT_M = 1.5
STAIR_FOOTPRINT_HEIGHT_M = 0.04  # Display thickness of the footprint above the floor.
B1_SLAB_THICKNESS_M = 0.5
WALKABLE_FILE = 'b1_walkable.geojson'
B2_WALKABLE_FILE = 'b2_walkable.geojson'
B2_SLAB_FILE = 'b2_floor.geojson'
B2_LOBBY_FILE = 'b2_st1_lobby.geojson'
B2_STAIR_FILE = 'b1_b2_stairs.geojson'
B2_B4_STAIR_FILE = 'b2_b4_stairs.geojson'
B2_B4_ESCALATOR_FILE = 'b2_b4_escalators.geojson'
B4_CONNECTOR_TYPES = {
    B2_B4_STAIR_FILE: {'stair_flight', 'stair_landing'},
    B2_B4_ESCALATOR_FILE: {'escalator', 'escalator_landing'},
}
B4_WALKABLE_FILE = 'b4_walkable.geojson'
B4_WALL_FILE = 'b4_wall.geojson'
B4_FACILITY_FILE = 'b4_facilities.geojson'
B4_SLAB_FILE = 'floor.geojson'
B2_ESCALATOR_FILE = 'b1_b2_escalators.geojson'
B2_STAIR_LOBBIES_FILE = 'b2_st1_st2_lobby.geojson'
B2_ESCALATOR_LOBBIES_FILE = 'b2_esc1_esc2_lobby.geojson'
B2_POI_FILE = 'b2_poi_access.geojson'
B2_WALKABLE_CODE = 'B2_WALKABLE'
B2_MODEL_Z_M = -15.6
B4_MODEL_Z_M = -27.8
B1_MODEL_Z_M = -8.7
GROUND_MODEL_Z_M = 0.0
B2_SLAB_THICKNESS_M = 0.5
B4_SLAB_THICKNESS_M = 0.5
B2_ENTITY_TYPES = {
    'b2_walls.geojson': {'wall': 'WALL'},
    'b2_pillar.geojson': {'pillar': 'COLUMN'},
    'b2_elevators.geojson': {
        'elevator_shaft_wall': 'ELEVATOR_FRAME', 'elevator_frame': 'ELEVATOR_FRAME',
        'elevator_roof': 'ELEVATOR_FRAME', 'elevator_door': 'ELEVATOR_DOOR', 'wall': 'WALL',
    },
    'b2_platform_doors.geojson': {'platform_screen_door_boundary': 'WALL'},
    'b2_facilities.geojson': dict.fromkeys(
        ('bench_part', 'digital_information', 'information_charging', 'trash_bin', 'station_map'), 'FACILITY'),
    'b2_tactile.geojson': {'tactile_paving': 'ENTRANCE_DECORATION'},
}
B4_ENTITY_TYPES = {
    B4_WALL_FILE: B2_ENTITY_TYPES['b2_walls.geojson'],
    B4_FACILITY_FILE: B2_ENTITY_TYPES['b2_facilities.geojson'],
    'b4_platform_doors.geojson': B2_ENTITY_TYPES['b2_platform_doors.geojson'],
    'b4_tactile.geojson': B2_ENTITY_TYPES['b2_tactile.geojson'],
}
B1_SLAB_FILE = 'b1_floor.geojson'
GROUND_FILE = 'ground.geojson'
GROUND_ELEVATOR_FILE = 'ground_elevator_walls.geojson'
B4_ELEVATOR_FILE = 'b4_elevator_walls.geojson'
CANOPY_FILE = 'ground_entrance_canopy.geojson'
ENTRANCE_FILE = 'ground_entrance_04.geojson'
GROUND_SPACE_CODE = 'G_GROUND_MODEL'
WALL_FILE = 'b1_walls.geojson'
RAILING_FILE = 'b1_railling.geojson'
GATE_RAILING_CODES = {'railling_gate_1', 'railling_gate_2'}
STAIR_FILE = 'b1_stairn.geojson'
ESCALATOR_FILE = 'b1_escalators.geojson'
TICKET_MACHINE_FILE = 'b1_ticket_machines.geojson'
FACILITY_FILE = 'b1_facilities.geojson'
# Two features in the B1 wall layer have mistyped floor IDs in the QGIS export.
WALL_FLOOR_CORRECTIONS = {(8, 'B12'), (13, 'B11')}
# Retain the database IDs of the four footprints reclassified from walls.
RAILING_FORMER_WALL_FIDS = {18, 21, 23, 28}
ZONES = {
    'B1_UNPAID_001': ('B1_PUBLIC_SCREENSHOT435', 'PUBLIC'),
    'B1_PAID_001': ('B1_PAID_SCREENSHOT435', 'PAID'),
}
SPACE_TYPES = {'CORRIDOR', 'CONCOURSE', 'PLATFORM', 'LOBBY', 'LANDING', 'ENTRANCE', 'OTHER'}
b2_polygon_checks = []
invalid_b2_layers = []


def polygon_parts(geometry, source_id):
    if geometry['type'] == 'Polygon':
        polygons = [geometry['coordinates']]
    elif geometry['type'] == 'MultiPolygon':
        polygons = geometry['coordinates']
    else:
        raise ValueError(f'{source_id} needs Polygon or MultiPolygon geometry')

    parts = []
    for rings in polygons:
        if not rings:
            continue
        normalized = []
        for ring in rings:
            points = [point[:2] for point in ring]
            if any(len(point) != 2 or not all(math.isfinite(value) for value in point) for point in points):
                raise ValueError(f'{source_id} needs finite XY coordinates')
            if len({tuple(point) for point in points}) < 3:
                raise ValueError(f'{source_id} has a polygon ring with fewer than three distinct points')
            if points[0] != points[-1]:
                points.append(points[0])
            normalized.append(points)
        parts.append({'type': 'Polygon', 'coordinates': normalized})
    return parts


def sql_geometry(geometry):
    return json.dumps(geometry, separators=(',', ':'), allow_nan=False).replace("'", "''")


def sql_text(value):
    return "'" + value.replace("'", "''") + "'"


@dataclass
class Obstacle:
    id: str
    filename: str
    kind: str
    footprint: dict
    height: float
    surface: dict | None = None

    def sql(self, *, b2=False):
        surface = f"'{sql_geometry(self.surface)}'::json" if self.surface is not None else 'NULL::json'
        offset = ',0' if b2 else ''
        return (f"  ('{self.id}'::uuid,'{sql_geometry(self.footprint)}'::json,'{self.filename}',"
                f"'{self.kind}',{self.height},{surface}{offset})")


def polygon_area(geometry):
    areas = [abs(sum(ax * by - bx * ay for (ax, ay), (bx, by) in zip(ring, ring[1:])))
             for ring in geometry['coordinates']]
    return (areas[0] - sum(areas[1:])) / 2


def feature_label(feature):
    p = feature['properties']
    feature_id = next((p[key] for key in ('part_id', 'space_id', 'poi_id', 'object_id', 'fid')
                       if p.get(key) is not None and p[key] != ''), feature.get('id'))
    label = f'feature #{feature["source_row"]}' if 'source_row' in feature else 'generated feature'
    return f'{label} ({feature_id})' if feature_id is not None else label


def b2_polygon_parts(feature, filename, directory=B2_DIR):
    label = feature_label(feature)
    parts = polygon_parts(feature['geometry'], label)
    for index, part in enumerate(parts, 1):
        location = f'data/{directory.name}/{filename}, {label}'
        if len(parts) > 1:
            location += f', polygon #{index}'
        b2_polygon_checks.append((location, part))
    return parts


@cache
def load_features(filename, directory=SOURCE_DIR):
    layer = json.loads(data_path(directory / filename).read_text(encoding='utf-8-sig'))
    if (
        not isinstance(layer, dict)
        or layer.get('type') != 'FeatureCollection'
        or not isinstance(layer.get('features'), list)
    ):
        raise ValueError(f'Expected a GeoJSON FeatureCollection in {filename}')
    features = []
    for index, feature in enumerate(layer['features'], 1):
        if not isinstance(feature, dict) or feature.get('type') != 'Feature':
            raise ValueError(f'Expected GeoJSON Feature at row {index}')
        properties = feature.get('properties')
        if properties is not None and not isinstance(properties, dict):
            raise ValueError(f'Expected GeoJSON properties at row {index}')
        geometry = feature.get('geometry')
        if geometry is not None and not isinstance(geometry, dict):
            raise ValueError(f'Expected GeoJSON geometry at row {index}')
        features.append({**feature, 'properties': properties or {}, 'geometry': geometry, 'source_row': index})
    return features


def load_layer(filename, build_rows, *, directory=SOURCE_DIR):
    try:
        features = load_features(filename, directory)
        rows = build_rows(features)
        if features and not rows:
            raise ValueError('no complete features found')
        return rows
    except (OSError, ValueError, KeyError, TypeError, IndexError, ZeroDivisionError, OverflowError) as exc:
        problem = f'missing required field {exc}' if isinstance(exc, KeyError) else str(exc)
        action = ('The previous export will be kept.' if directory == B2_DIR
                  else 'Existing database rows for this layer will be kept.')
        print(f'WARNING {filename}: {problem}. {action}')
        return None


def load_b2_layer(filename, build_rows, *, directory=B2_DIR):
    if not data_path(directory / filename).is_file():
        return None
    rows = load_layer(filename, build_rows, directory=directory)
    if rows is None:
        invalid_b2_layers.append(filename)
    return rows


def load_walkable_spaces(features, level_code='B1'):
    groups = defaultdict(dict)
    default_code = {'G': GROUND_SPACE_CODE, 'B2': B2_WALKABLE_CODE, 'B4': 'B4_WALKABLE'}.get(level_code, '')
    for feature in features:
        geometry = feature['geometry']
        if geometry is None or geometry.get('coordinates') == []:
            continue
        p = feature['properties']
        source_id = str(p.get('space_id') or default_code).strip().upper()
        floor = str(p.get('floor_id') or level_code).strip().upper()
        if floor != level_code and (level_code, floor) != ('G', 'GROUND'):
            raise ValueError(f'{feature_label(feature)}: expected floor_id {level_code!r}, got {p["floor_id"]!r}')
        if level_code == 'B1' and source_id in ZONES:
            code, fare_zone = ZONES[source_id]
            space_type, status = 'CONCOURSE', 'OPEN'
        else:
            code = source_id
            match = re.match(rf'{re.escape(level_code)}_(UNPAID|PAID)(?:_|$)', source_id)
            inferred_zone = {'UNPAID': 'PUBLIC', 'PAID': 'PAID'}[match[1]] if match else 'RESTRICTED'
            if level_code == 'G' and source_id == GROUND_SPACE_CODE:
                inferred_zone = 'PUBLIC'
            fare_zone = str(p.get('fare_zone') or inferred_zone).strip().upper()
            if fare_zone not in {'PUBLIC', 'PAID', 'STAFF', 'RESTRICTED'}:
                fare_zone = 'RESTRICTED'
            space_type = str(p.get('space_type') or 'OTHER').strip().upper()
            if space_type not in SPACE_TYPES:
                space_type = 'OTHER'
            status = 'UNKNOWN'

        parts = (b2_polygon_parts(feature, B2_WALKABLE_FILE) if level_code == 'B2'
                 else polygon_parts(geometry, feature_label(feature)))
        for part in parts:
            key = sql_geometry(part)
            part_code = code or f'{level_code}_SPACE_' + uuid.uuid5(uuid.NAMESPACE_URL, key).hex[:16].upper()
            groups[part_code][key] = (fare_zone, space_type, status, part)

    spaces = []
    for code, parts in groups.items():
        # The largest piece keeps the original space code and existing associations.
        ordered = sorted(parts, key=lambda key: (-polygon_area(parts[key][-1]), key))
        for index, key in enumerate(ordered):
            fare_zone, space_type, status, geometry = parts[key]
            part_code = code
            if index:
                part_code += '_PART_' + uuid.uuid5(uuid.NAMESPACE_URL, key).hex[:16].upper()
                status = 'UNKNOWN'
            spaces.append((part_code, fare_zone, space_type, status, geometry))
    return spaces


def stair_surface(feature, filename):
    p = feature['properties']
    geometry = feature['geometry']
    if geometry is None or geometry['coordinates'] == []:
        return None

    z_start, z_end = p.get('z_start_b1_m'), p.get('z_end_b1_m')
    if (filename == ESCALATOR_FILE and z_start is None and z_end is None
            and p.get('z_from') is not None and p.get('z_to') is not None):
        low, high = sorted((float(p['z_from']), float(p['z_to'])))
        # The escalator source records the model elevations of the two ends.
        # The XY axis runs uphill independently of their order in that file.
        z_start, z_end = low - B1_MODEL_Z_M, high - B1_MODEL_Z_M
    if z_start is None or z_end is None:
        return None
    source_id = f"{filename} feature {p.get('fid')}"
    if not (math.isfinite(z_start) and math.isfinite(z_end)):
        raise ValueError(f'{source_id} must have finite elevations')

    if p['part_type'] == 'FLIGHT':
        if not p.get('start_xy_m') or not p.get('end_xy_m'):
            return None
        start_x, start_y = map(float, p['start_xy_m'].split(','))
        end_x, end_y = map(float, p['end_xy_m'].split(','))
        dx, dy = end_x - start_x, end_y - start_y
        squared_length = dx * dx + dy * dy
        if not math.isfinite(squared_length) or squared_length == 0 or z_end <= z_start:
            raise ValueError(f'{source_id} must have a nonzero uphill axis and increasing elevation')

        def elevation(x, y):
            fraction = ((x - start_x) * dx + (y - start_y) * dy) / squared_length
            return round(z_start + fraction * (z_end - z_start), 9)
    else:
        if z_start != z_end:
            raise ValueError(f'{source_id} must have a single landing elevation')

        def elevation(x, y):
            return z_start

    return [{'type': 'Polygon', 'coordinates': [
        [[x, y, elevation(x, y)] for x, y in ring] for ring in polygon['coordinates']
    ]} for polygon in polygon_parts(geometry, source_id)]


def obstacle_rows(features, filename, obstacle_type, height_m, floor_corrections=(), *,
                  floor_property='floor_id', level_code='B1'):
    rows = {}
    fid_counts = Counter(feature['properties'].get('fid') for feature in features
                         if feature['geometry'] and feature['geometry'].get('coordinates'))
    surfaces = {}
    stairs_with_parts = set()
    stairs_awaiting_parts = set()
    uses_surfaces = obstacle_type == 'STAIR_FOOTPRINT'
    if uses_surfaces:
        for index, feature in enumerate(features):
            p = feature['properties']
            if p.get('part_type') in ('FLIGHT', 'LANDING'):
                surface = stair_surface(feature, filename)
                if surface is None:
                    stairs_awaiting_parts.add(p['connector_id'])
                else:
                    stairs_with_parts.add(p['connector_id'])
                    surfaces[index] = surface
    detailed_stairs = stairs_with_parts - stairs_awaiting_parts

    for index, feature in enumerate(features):
        properties = feature['properties']
        fid = properties.get('fid')
        geometry = feature['geometry']
        if geometry is None:
            continue  # Feature awaiting digitization.
        if geometry['type'] in ('Polygon', 'MultiPolygon') and geometry['coordinates'] == []:
            if properties.get('part_type') not in ('FLIGHT', 'LANDING'):
                print(f'Skipping {filename} feature {fid}: empty footprint')
            continue
        floor = properties.get(floor_property)
        floor = str(floor).strip().upper() if floor else None
        # Features without a floor ID inherit the source layer's floor.
        if floor not in (level_code, None) and (fid, floor) not in floor_corrections:
            raise ValueError(f'Unexpected floor {floor} for feature {fid} in {filename}')
        if filename == RAILING_FILE and properties.get('facility_id'):
            raise ValueError(f'Found facility {properties["facility_id"]!r} in the railing layer')
        if uses_surfaces and properties.get('part_type') == 'FOOTPRINT' and properties['connector_id'] in detailed_stairs:
            continue
        # Feature IDs identify distinct footprints even if source obstacle codes repeat.
        id_source = filename
        if filename == RAILING_FILE and fid in RAILING_FORMER_WALL_FIDS:
            id_source = WALL_FILE
        parts = (b2_polygon_parts(feature, filename) if level_code == 'B2'
                 else polygon_parts(geometry, f'{filename}, {feature_label(feature)}'))
        part_height = height_m
        if filename == RAILING_FILE and properties.get('wall_id') in GATE_RAILING_CODES:
            part_height = FARE_GATE_HEIGHT_M
        for part_index, part in enumerate(parts):
            geometry_json = sql_geometry(part)
            surface = surfaces[index][part_index] if index in surfaces else None
            surface_json = sql_geometry(surface) if surface is not None else None
            # Geometry identifies pieces when the original fid cannot distinguish them.
            feature_key = fid
            if fid is None:
                feature_key = f'footprint/{geometry_json}/{surface_json}'
            elif fid_counts[fid] > 1 or len(parts) > 1:
                feature_key = f'{fid}/footprint/{geometry_json}/{surface_json}'
            obstacle_id = uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/{level_code}/{id_source}/{feature_key}')
            obstacle = Obstacle(str(obstacle_id), filename, obstacle_type, part, part_height, surface)
            row = obstacle.sql(b2=True) if level_code == 'B2' else obstacle
            rows[str(obstacle_id)] = row
    return list(rows.items())


def wall_and_support_rows(features):
    walls, supports = [], []
    support_pattern = r'(?:b1_)?support[ _-]*(?:information|infomation|informaion)(?:[ _-]*(\d+))?'
    for feature in features:
        p = feature['properties']
        source_id = str(p.get('space_id') or '').strip()
        match = re.fullmatch(support_pattern, source_id, re.IGNORECASE)
        if match is None:
            match = re.fullmatch(support_pattern, str(p.get('area_name') or '').strip(), re.IGNORECASE)
        if match:
            properties = {**p, 'space_id': f'B1_SUPPORT_INFORMATION_{match[1] or "1"}',
                          'fare_zone': 'STAFF', 'space_type': 'OTHER'}
            supports.append({**feature, 'properties': properties})
        elif not source_id or p.get('wall_id'):
            walls.append(feature)
    wall_rows = obstacle_rows(walls, WALL_FILE, 'WALL', WALL_HEIGHT_M, WALL_FLOOR_CORRECTIONS)
    if features and not wall_rows:
        print(f'WARNING {WALL_FILE}: no wall polygons found. Existing database walls will be kept.')
        wall_rows = None
    return wall_rows, load_walkable_spaces(supports)


def cabinet_footprint(footprint, dx, dy, front_width=None):
    outline, *holes = footprint['coordinates']
    signed_area = sum(ax * by - bx * ay for (ax, ay), (bx, by) in zip(outline, outline[1:]))
    if signed_area == 0:
        raise ValueError('A cabinet footprint needs positive area')
    corners = outline[:-1]
    if signed_area < 0:
        corners.reverse()
    # Store the front edge first so the viewer can place the face on it.
    edges = list(zip(corners, corners[1:] + corners[:1]))
    candidates = range(len(edges))
    if front_width is not None:
        differences = [abs(math.dist(a, b) - front_width) for a, b in edges]
        nearest = min(differences)
        candidates = [i for i in candidates if differences[i] <= nearest + 0.01]
    scores = [dx * (a[0] + b[0]) + dy * (a[1] + b[1]) for a, b in edges]
    front = max(candidates, key=scores.__getitem__)
    ring = corners[front:] + corners[:front]
    return {'type': 'Polygon', 'coordinates': [[*ring, ring[0]], *holes]}


def ticket_machine_rows(features):
    rows = {}
    parts = [(f['properties'], part) for f in features if f['geometry']
             for part in polygon_parts(f['geometry'], f'Ticket machine {f["properties"].get("machine_id")}')]
    key_counts = Counter((p.get('group_id'), p.get('machine_id')) for p, _ in parts)
    for p, footprint in parts:
        code = p.get('machine_id')
        key = (p.get('group_id'), code)
        if str(p.get('floor_id') or 'B1').strip().upper() != 'B1':
            raise ValueError(f'Unexpected floor {p["floor_id"]!r} for ticket machine {key}')
        dx, dy, height = (float(p[field]) for field in ('front_dx', 'front_dy', 'height_m'))
        if not all(math.isfinite(v) for v in (dx, dy, height)) or (dx == dy == 0) or height <= 0:
            raise ValueError(f'Ticket machine {code} needs a nonzero front direction and positive height')

        footprint = cabinet_footprint(footprint, dx, dy)
        geometry_json = sql_geometry(footprint)
        part_key = f'{key[0]}/{code}'
        if not code or key_counts[key] > 1:
            part_key += f'/footprint/{geometry_json}/{height}'
        part_id = uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/B1/{TICKET_MACHINE_FILE}/{part_key}')
        rows[str(part_id)] = Obstacle(str(part_id), TICKET_MACHINE_FILE, 'TICKET_MACHINE', footprint, height)
    return list(rows.items())


def facility_rows(features):
    parts = []
    for feature in features:
        p, geometry = feature['properties'], feature['geometry']
        if geometry:
            parts.extend((p, part) for part in polygon_parts(geometry, f'Facility {p.get("facility_id")}'))
    counts = Counter(p.get('facility_id') for p, _ in parts)
    rows = {}
    for p, footprint in parts:
        code = p.get('facility_id')
        if str(p.get('floor_id') or 'B1').strip().upper() != 'B1':
            raise ValueError(f'Unexpected floor {p["floor_id"]!r} for facility {code}')
        dx, dy, height = (float(p[key]) for key in ('front_dx', 'front_dy', 'height_m'))
        if not all(math.isfinite(v) for v in (dx, dy, height)) or (dx == dy == 0) or height <= 0:
            raise ValueError(f'Facility {code} needs a front direction and a positive height')
        width = float(p['width_m']) if p.get('width_m') is not None else None
        if width is not None and (not math.isfinite(width) or width <= 0):
            raise ValueError(f'Facility {code} needs a positive width')
        footprint = cabinet_footprint(footprint, dx, dy, width)
        geometry = sql_geometry(footprint)
        key = str(code) if code and counts[code] == 1 else f'{code}/footprint/{geometry}/{height}'
        facility_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/B1/{FACILITY_FILE}/{key}'))
        color = str(p.get('color') or '#879CAE')
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
            raise ValueError(f'Facility {code} needs a hexadecimal color such as #879CAE')
        style = {'color': color, 'kind': p.get('facility_type') or 'other', 'name': p.get('name') or 'Tiện ích'}
        obstacle = Obstacle(facility_id, FACILITY_FILE, 'FACILITY', footprint, height)
        rows[facility_id] = (obstacle, style)
    return rows


def canopy_rows(features):
    exits = []
    for filename in (STAIR_FILE, ESCALATOR_FILE):
        try:
            connectors = load_features(filename)
        except (OSError, ValueError):
            continue
        for feature in connectors:
            p = feature['properties']
            if (p.get('part_type') == 'FLIGHT' and p.get('end_xy_m')
                    and (p.get('floor_to') in ('G', 'GROUND') or p.get('z_end_b1_m') == 8.7)):
                exits.append(tuple(map(float, p['end_xy_m'].split(','))))

    rows = {}
    dimensions = ('roof_thickness_m', 'plinth_height_m', 'plinth_thickness_m', 'glass_thickness_m', 'frame_width_m')
    for feature in features:
        if not feature['geometry'] or not feature['geometry'].get('coordinates'):
            continue
        p = feature['properties']
        code = p['entrance_id']
        if not code or code in rows or p.get('floor_id') not in ('G', 'GROUND'):
            raise ValueError(f'Expected a unique ground entrance ID, got {code!r}')
        [footprint] = polygon_parts(feature['geometry'], code)
        [ring] = footprint['coordinates']
        if len(ring) != 5 or len({tuple(point) for point in ring[:-1]}) != 4:
            raise ValueError(f'{code} needs a four-corner canopy footprint')
        first_short_edge = min(range(2), key=lambda i: math.dist(ring[i], ring[i + 1]))
        short_edges = (first_short_edge, first_short_edge + 2)
        front_edge = p.get('front_edge')
        if front_edge is None:
            # The tall end and entrance opening face the closest upper stair or escalator exit.
            midpoints = {i: tuple((a + b) / 2 for a, b in zip(ring[i], ring[i + 1])) for i in short_edges}
            front_edge = min(
                reversed(short_edges),
                key=lambda i: min((math.dist(midpoints[i], exit_xy) for exit_xy in exits), default=math.inf),
            )
        if front_edge not in short_edges:
            raise ValueError(f'{code} needs a front edge across the width of the canopy')

        bottom, top = float(p['z_bottom']), float(p['z_top'])
        height = top - bottom
        profile = [(float(x), float(z)) for x, z in p['roof_profile_xz']]
        sizes = {key: float(p[key]) for key in dimensions}
        if (not math.isfinite(bottom) or not math.isfinite(height) or height <= 0
                or not all(math.isfinite(value) and value > 0 for value in sizes.values())):
            raise ValueError(f'{code} needs finite elevations and positive dimensions')
        width = math.dist(ring[front_edge], ring[front_edge + 1])
        if (2 * sizes['plinth_thickness_m'] >= width
                or max(sizes['glass_thickness_m'], sizes['frame_width_m']) > sizes['plinth_thickness_m']):
            raise ValueError(f'{code} needs side walls and a frame that fit the canopy width')
        if (len(profile) < 2 or profile[0][0] != 0
                or any(not math.isfinite(x) or not sizes['plinth_height_m'] + sizes['roof_thickness_m'] < z <= height
                       for x, z in profile)
                or any(b[0] <= a[0] for a, b in zip(profile, profile[1:]))):
            raise ValueError(f'{code} needs a roof profile starting at zero, increasing in distance and above the plinth')
        part_id = uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/G/{CANOPY_FILE}/{code}')
        row = f"  ('{part_id}'::uuid,'{sql_geometry(footprint)}'::json,'{CANOPY_FILE}','ENTRANCE_CANOPY',{bottom},{height})"
        rows[code] = (str(part_id), row, {'front_edge': front_edge, 'roof_profile_xz': profile, **sizes})
    return rows


def entrance_rows(features):
    openings = {}
    for feature in features:
        p = feature['properties']
        if p.get('object_type') == 'stair_opening':
            [footprint] = polygon_parts(feature['geometry'], p['part_id'])
            ring = footprint['coordinates'][0][:-1]
            openings[p['entrance_id']] = tuple(sum(axis) / len(ring) for axis in zip(*ring))

    rows = {}
    for feature in features:
        p = feature['properties']
        if p.get('render') is False:
            continue
        code = p['part_id']
        if not code or code in rows or p.get('floor_id') not in ('G', 'GROUND') or p.get('render_mode') != 'extrude':
            raise ValueError(f'Expected a unique extruded entrance part on ground level, got {code!r}')
        [footprint] = polygon_parts(feature['geometry'], code)
        bottom, top = float(p['z_bottom']), float(p['z_top'])
        opacity = float(p.get('opacity', 1))
        color = p['color']
        if not (math.isfinite(bottom) and math.isfinite(top) and top > bottom and 0 <= opacity <= 1
                and re.fullmatch(r'#[0-9a-fA-F]{6}', color)):
            raise ValueError(f'{code} requires valid entrance elevations, color and opacity')
        style = {'color': color, 'opacity': opacity}
        if p.get('label'):
            ring = footprint['coordinates'][0]
            edges = list(zip(ring, ring[1:]))
            max_length = max(math.dist(a, b) for a, b in edges)
            opening = openings.get(p['entrance_id'])
            if opening is None:
                center = tuple(sum(axis) / len(edges) for axis in zip(*ring[:-1]))
                opening = (center[0] + p['front_dx'], center[1] + p['front_dy'])
            long_edges = [i for i, (a, b) in enumerate(edges) if math.dist(a, b) >= 0.99 * max_length]
            midpoints = [tuple((x + y) / 2 for x, y in zip(a, b)) for a, b in edges]
            text_color = p['text_color']
            if not re.fullmatch(r'#[0-9a-fA-F]{6}', text_color):
                raise ValueError(f'{code} requires a valid label color')
            style.update(label=p['label'], text_color=text_color,
                         label_edge=min(long_edges, key=lambda i: math.dist(midpoints[i], opening)))
        kind = 'ENTRANCE_STRUCTURE' if p['blocks_walkable'] else 'ENTRANCE_DECORATION'
        part_id = uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/G/{ENTRANCE_FILE}/{code}')
        row = f"  ('{part_id}'::uuid,'{sql_geometry(footprint)}'::json,'{ENTRANCE_FILE}','{kind}',{bottom},{top - bottom})"
        rows[code] = (str(part_id), row, style)
    return rows


def station_entity_rows(features, filename, kinds, *, level='B2', datum=B2_MODEL_Z_M):
    rows = {}
    styles = {}
    part_ids = set()
    if filename == 'b2_elevators.geojson':
        features = [*features, *b2_landing_walls(features)]
    for feature in features:
        p = feature['properties']
        label = feature_label(feature)
        mode = p.get('render_mode')
        if mode == 'none':
            continue
        code = p.get('part_id')
        if not code or code in part_ids:
            raise ValueError(f'{label}: expected a unique part_id, got {code!r}')
        if p.get('floor_id') != level:
            raise ValueError(f'{label}: expected floor_id {level}, got {p.get("floor_id")!r}')
        part_ids.add(code)
        object_type = p.get('object_type')
        if object_type not in kinds:
            raise ValueError(f'{label}: unsupported object_type {object_type!r}; expected {", ".join(sorted(kinds))}')
        kind = kinds[object_type]
        bottom, top = float(p['z_bottom']), float(p['z_top'])
        color, opacity = p['color'], float(p['opacity'])
        if (not all(map(math.isfinite, (bottom, top))) or not 0 <= opacity <= 1
                or not re.fullmatch(r'#[0-9a-fA-F]{6}', color)):
            raise ValueError(f'{code} requires finite elevations, a color and valid opacity')
        geometry = feature['geometry']
        if mode == 'surface':
            polygons = [geometry['coordinates']] if geometry['type'] == 'Polygon' else geometry['coordinates']
            if top != bottom or any(len(point) != 3 or point[2] != bottom
                                    for polygon in polygons for ring in polygon for point in ring):
                raise ValueError(f'{code} requires a flat XYZ surface at its modeled elevation')
            # The obstacle table requires positive height. The renderer draws this as a plane.
            height = 0.001
        elif mode == 'extrude' and top > bottom:
            height = round(top - bottom, 9)
        else:
            raise ValueError(f'{code} requires a flat surface or a positive extrusion')
        footprints = b2_polygon_parts(feature, filename) if level == 'B2' else polygon_parts(geometry, label)
        for index, footprint in enumerate(footprints):
            entity_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/{level}/{filename}/{code}/{index}'))
            offset = round(bottom - datum, 9)
            rows[entity_id] = (f"  ('{entity_id}'::uuid,'{sql_geometry(footprint)}'::json,"
                               f"{sql_text(filename)},'{kind}',{height},NULL::json,{offset})")
            styles[entity_id] = {'color': color, 'opacity': opacity, 'render_mode': mode}
    return list(rows.items()), styles


def b4_properties(features, *, distinguish_parts=False):
    """Rebase template elevations and identify copies of the same facility part."""
    delta = B4_MODEL_Z_M - B2_MODEL_Z_M
    part_counts = Counter(f['properties'].get('part_id') for f in features
                          if f['properties'].get('render_mode') != 'none') if distinguish_parts else {}
    for feature in features:
        p = feature['properties']
        geometry = feature['geometry']
        if p.get('floor_id') == 'B2':
            p = {**p, 'floor_id': 'B4'}
            for key in ('z_bottom', 'z_top'):
                if p.get(key) is not None:
                    p[key] = float(p[key]) + delta
            if p.get('render_mode') == 'surface' and geometry:
                coordinates = geometry['coordinates']
                polygons = [coordinates] if geometry['type'] == 'Polygon' else coordinates
                shifted = [[[[x, y, z + delta] for x, y, z in ring] for ring in polygon]
                           for polygon in polygons]
                geometry = {**geometry, 'coordinates': shifted[0] if geometry['type'] == 'Polygon' else shifted}
        code = p.get('part_id')
        if code and p.get('render_mode') != 'none' and part_counts.get(code, 0) > 1:
            suffix = uuid.uuid5(uuid.NAMESPACE_URL, sql_geometry(geometry)).hex
            p = {**p, 'part_id': f'{code}/{suffix}'}
        yield {**feature, 'properties': p, 'geometry': geometry}


def b2_poi_rows(features):
    categories = {'digital_information': 'INFORMATION', 'information_charging': 'INFORMATION',
                  'station_map': 'INFORMATION', 'elevator': 'ELEVATOR'}
    rows = {}
    for feature in features:
        p = feature['properties']
        code = p['poi_id']
        geometry = feature['geometry']
        x, y = geometry['coordinates']
        offset = round(float(p['z']) - B2_MODEL_Z_M, 9)
        if (not code or code in rows or p['floor_id'] != 'B2' or geometry['type'] != 'Point'
                or p['routing_ready'] != 0 or not all(map(math.isfinite, (x, y, offset)))):
            raise ValueError(f'{code!r} requires a unique B2 reference point without routing')
        poi_id = uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/B2/{B2_POI_FILE}/{code}')
        category = categories.get(p['poi_type'], 'OTHER')
        rows[code] = f"  ('{poi_id}'::uuid,'{category}',{sql_text(p['name'])},{x},{y},{offset})"
    return list(rows.values())


def b2_connector_rows(features, filename, *, style_lobby=False, directory=B2_DIR):
    rows = {}
    lobbies = set()
    styles = {}
    groups = {}
    for feature in features:
        p = feature['properties']
        start, end = p.get('connector_z_from'), p.get('connector_z_to')
        group = p.get('group_id')
        if group and start is not None and end is not None:
            datums = tuple(sorted((float(start), float(end))))
            if datums[0] == datums[1]:
                # A single edited part can retain a copied endpoint; use its group's distinct floor datums.
                continue
            if group in groups and groups[group] != datums:
                raise ValueError(f'{group} has inconsistent B1–B2 datum elevations')
            groups[group] = datums

    lobby_kinds = {'wall': 'WALL', 'parapet': 'RAILING', 'railing': 'RAILING',
                   'tactile_paving': 'ENTRANCE_DECORATION', 'lobby_floor': 'ENTRANCE_DECORATION'}
    flat_parts = {'tactile_paving', 'lobby_floor'}
    for feature in features:
        geometry = feature['geometry']
        if not geometry or not geometry.get('coordinates'):
            continue
        p = feature['properties']
        part_id = p['part_id']
        mode, kind = p['render_mode'], p.get('object_type')
        if filename in B4_CONNECTOR_TYPES and (mode != 'surface' or kind not in B4_CONNECTOR_TYPES[filename]):
            raise ValueError(f'{part_id} requires a supported B2–B4 surface')
        # The openings and envelopes define the edited B2 floor and walkable layers.
        if mode == 'none' or (kind == 'lobby_floor' and not style_lobby):
            continue
        if not part_id:
            raise ValueError(f'{filename} requires identifiable B1–B2 parts')
        footprints = b2_polygon_parts(feature, filename, directory)
        polygons = [geometry['coordinates']] if geometry['type'] == 'Polygon' else geometry['coordinates']
        for part_index, (footprint, polygon) in enumerate(zip(footprints, (rings for rings in polygons if rings))):
            key = f'{part_id}/{part_index}'
            if key in rows:
                raise ValueError(f'Duplicate part ID {part_id!r} in {filename}')
            obstacle_id = uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/B2/{filename}/{key}')
            if mode == 'extrude' or (mode == 'surface' and kind in flat_parts):
                if p.get('floor_id') != 'B2' or kind not in lobby_kinds:
                    raise ValueError(f'{part_id} requires a supported B2 lobby part type')
                if mode == 'extrude':
                    bottom, top = float(p['z_bottom']), float(p['z_top'])
                    height = round(top - bottom, 9)
                else:
                    bottom = polygon[0][0][2]
                    if any(point[2] != bottom for ring in polygon for point in ring):
                        raise ValueError(f'{part_id} requires a flat lobby surface')
                    height = 0.001 if style_lobby else 0.008
                if not (math.isfinite(bottom) and math.isfinite(height) and height > 0):
                    raise ValueError(f'{part_id} requires valid lobby elevations')
                offset = round(bottom - B2_MODEL_Z_M, 9)
                row = (f"  ('{obstacle_id}'::uuid,'{sql_geometry(footprint)}'::json,{sql_text(filename)},"
                       f"'{lobby_kinds[kind]}',{offset},{height})")
                color = None
                lobbies.add(p.get('space_id'))
                if style_lobby:
                    shade = p['color']
                    opacity = float(p['opacity']) if p.get('opacity') is not None else 1.0
                    if not re.fullmatch(r'#[0-9a-fA-F]{6}', shade) or not 0 <= opacity <= 1:
                        raise ValueError(f'{part_id} requires a color and valid opacity')
                    styles[str(obstacle_id)] = {'color': shade, 'opacity': opacity, 'render_mode': mode}
                    if mode == 'surface':
                        styles[str(obstacle_id)]['display_offset_m'] = 0.008 if p.get('overlay') else 0.001
            else:
                row, color = b2_surface_row(p, polygon, groups, obstacle_id, filename)
            rows[key] = (str(obstacle_id), row, color)
    if features and not rows:
        raise ValueError('no complete features found')
    return rows, lobbies, styles


def b2_surface_row(p, polygon, groups, obstacle_id, filename):
    code = p['part_id']
    floors = {'B2', 'B4'} if filename in B4_CONNECTOR_TYPES else {'B1', 'B2'}
    interlevel = {p.get('floor_from'), p.get('floor_to')} == floors
    metal_panel = (filename not in B4_CONNECTOR_TYPES and p.get('object_type') == 'metal_panel'
                   and p.get('group_id') in groups)
    if p['render_mode'] != 'surface' or not (interlevel or metal_panel):
        raise ValueError(f'{code} requires a surface between {" and ".join(sorted(floors))}')
    datums = groups.get(p.get('group_id'))
    if datums is None:
        start = p.get('connector_z_from', p.get('z_from'))
        end = p.get('connector_z_to', p.get('z_to'))
        datums = sorted((float(start), float(end)))
    bottom, top = datums
    if not math.isfinite(top - bottom) or top <= bottom:
        raise ValueError(f'{code} requires distinct floor datum elevations')
    color = p['color']
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
        raise ValueError(f'{code} needs a hexadecimal color')
    surface = {'type': 'Polygon', 'coordinates': []}
    for ring in polygon:
        points = []
        for x, y, z in ring:
            if not math.isfinite(z) or not bottom <= z <= top:
                raise ValueError(f'{code} has a vertex outside the connector elevation range')
            points.append([x, y, (z - bottom) / (top - bottom)])
        if points[0] != points[-1]:
            if points[0][:2] == points[-1][:2]:
                raise ValueError(f'{code} has different elevations at the ring closure')
            points.append(points[0])
        surface['coordinates'].append(points)
    return f"  ('{obstacle_id}'::uuid,'{sql_geometry(surface)}'::json,{sql_text(filename)})", color


def b2_lobby_rows(features):
    kinds = {'wall': 'WALL', 'partition': 'WALL', 'parapet': 'RAILING', 'handrail': 'RAILING',
             'tactile_paving': 'ENTRANCE_DECORATION', 'stair_flight': 'STAIR_FOOTPRINT'}
    rows = {}
    for feature in features:
        p = feature['properties']
        if p.get('render') is False:
            continue
        code = p['part_id']
        if not code or code in rows or p['floor_id'] != 'B2':
            raise ValueError(f'Expected a unique B2 stair lobby part, got {code!r}')
        geometry = feature['geometry']
        [footprint] = b2_polygon_parts(feature, B2_LOBBY_FILE)
        object_type = p.get('object_type')
        if object_type not in kinds:
            raise ValueError(f'{feature_label(feature)}: unsupported object_type {object_type!r}; '
                             f'expected {", ".join(sorted(kinds))}')
        kind = kinds[object_type]
        bottom, top = float(p['z_bottom']), float(p['z_top'])
        if not (math.isfinite(bottom) and math.isfinite(top) and top > bottom):
            raise ValueError(f'{code} requires valid bottom and top elevations')
        surface_sql = 'NULL::json'
        if kind == 'STAIR_FOOTPRINT':
            if geometry['type'] != 'Polygon':
                raise ValueError(f'{code} requires a single 3D flight polygon')
            rings = []
            for ring in geometry['coordinates']:
                points = [[x, y, round(z - B2_MODEL_Z_M, 9)] for x, y, z in ring]
                if points[0][:2] == points[-1][:2] and points[0] != points[-1]:
                    raise ValueError(f'{code} has different elevations at the ring closure')
                if points[0] != points[-1]:
                    points.append(points[0])
                rings.append(points)
            surface = {'type': 'Polygon', 'coordinates': rings}
            surface_sql = f"'{sql_geometry(surface)}'::json"
        part_id = uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/B2/{B2_LOBBY_FILE}/{code}')
        height = STAIR_FOOTPRINT_HEIGHT_M if kind == 'STAIR_FOOTPRINT' else round(top - bottom, 9)
        offset = round(bottom - B2_MODEL_Z_M, 9)
        row = (f"  ('{part_id}'::uuid,'{sql_geometry(footprint)}'::json,"
               f"'{B2_LOBBY_FILE}','{kind}',{height},{surface_sql},{offset})")
        rows[code] = (str(part_id), row)
    return list(rows.values())


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--with-routes', action='store_true', help='Also rebuild the B1 preview from local layers')
args = parser.parse_args()
OUTPUT = data_path('sql/07_import_b1_spaces.sql')
ESCALATOR_IDS_OUTPUT = data_path('viewer/escalator-ids.json')
FACILITY_STYLES_OUTPUT = data_path('viewer/b1-facilities.json')
CANOPY_STYLES_OUTPUT = data_path('viewer/ground-canopies.json')
ENTRANCE_STYLES_OUTPUT = data_path('viewer/ground-entrance-parts.json')
B2_CONNECTOR_STYLES_OUTPUT = data_path('viewer/b1-b2-connectors.json')
B2_ENTITY_STYLES_OUTPUT = data_path('viewer/b2-entities.json')
B4_ENTITY_STYLES_OUTPUT = data_path('viewer/b4-entities.json')
ELEVATOR_STYLES_OUTPUT = data_path('viewer/elevator-parts.json')

walkable_spaces = load_layer(WALKABLE_FILE, load_walkable_spaces)
b2_spaces = load_b2_layer(B2_WALKABLE_FILE, lambda features: load_walkable_spaces(features, 'B2'))
b2_pois = load_b2_layer(B2_POI_FILE, b2_poi_rows)
b2_obstacle_layers = {
    B2_SLAB_FILE: load_b2_layer(B2_SLAB_FILE, lambda features: obstacle_rows(
        features, B2_SLAB_FILE, 'FLOOR_SLAB', B2_SLAB_THICKNESS_M, level_code='B2')),
}
b2_styles = {}
styled_b2_layers = set()
for filename, kinds in B2_ENTITY_TYPES.items():
    layer = load_b2_layer(filename, lambda features: station_entity_rows(features, filename, kinds))
    if layer is not None:
        b2_obstacle_layers[filename], styles = layer
        b2_styles.update(styles)
        styled_b2_layers.add(filename)

b2_connector_layers = {}
superseded_connectors = {}
b2_stair_source = B2_STAIR_FILE
b2_escalator_source = B2_ESCALATOR_FILE
replaces_st1_lobby = False
for current, legacy in ((B2_STAIR_LOBBIES_FILE, B2_STAIR_FILE), (B2_ESCALATOR_LOBBIES_FILE, B2_ESCALATOR_FILE)):
    modern = data_path(B2_DIR / current).is_file()
    filename = current if modern else legacy
    part_layers = load_b2_layer(filename, lambda features: b2_connector_rows(features, filename, style_lobby=modern))
    if part_layers is None:
        continue
    b2_connector_layers[filename], lobbies, styles = part_layers
    if modern:
        superseded_connectors[legacy] = filename
        b2_styles.update(styles)
        styled_b2_layers.add(filename)
    if legacy == B2_STAIR_FILE:
        b2_stair_source = filename
        replaces_st1_lobby = modern or 'B2_ST1_LOBBY' in lobbies
    else:
        b2_escalator_source = filename
if not replaces_st1_lobby:
    b2_obstacle_layers[B2_LOBBY_FILE] = load_b2_layer(B2_LOBBY_FILE, b2_lobby_rows)
b4_connectors = {}
for filename in B4_CONNECTOR_TYPES:
    directory = B4_DIR if data_path(B4_DIR / filename).is_file() else B2_DIR
    layer = load_b2_layer(filename, lambda features: b2_connector_rows(features, filename, directory=directory),
                          directory=directory)
    if layer is not None:
        b4_connectors[filename] = layer[0]
if invalid_b2_layers:
    raise SystemExit(f'Could not export {len(invalid_b2_layers)} B2 layer(s): '
                     f'{", ".join(invalid_b2_layers)}. The previous export was kept.')
if b2_pois and not b2_spaces:
    raise SystemExit(f'Load {B2_POI_FILE} together with {B2_WALKABLE_FILE}. The previous export was kept.')
ground_spaces = load_layer(GROUND_FILE, lambda features: load_walkable_spaces(features, 'G'), directory=GROUND_DIR)
b4_spaces = None
if data_path(B4_DIR / B4_WALKABLE_FILE).is_file():
    b4_spaces = load_layer(B4_WALKABLE_FILE, lambda features: load_walkable_spaces(b4_properties(features), 'B4'),
                          directory=B4_DIR)
b4_obstacles = {}
b4_styles = None
if data_path(B4_DIR / B4_SLAB_FILE).is_file():
    b4_obstacles[B4_SLAB_FILE] = load_layer(B4_SLAB_FILE, lambda features: [
        (id_, row.sql(b2=True)) for id_, row in obstacle_rows(
            features, B4_SLAB_FILE, 'FLOOR_SLAB', B4_SLAB_THICKNESS_M, level_code='B4')], directory=B4_DIR)
for filename, kinds in B4_ENTITY_TYPES.items():
    if not data_path(B4_DIR / filename).is_file():
        continue
    layer = load_layer(filename, lambda features: station_entity_rows(
        b4_properties(features, distinguish_parts=(filename == B4_FACILITY_FILE)), filename, kinds,
        level='B4', datum=B4_MODEL_Z_M), directory=B4_DIR)
    if layer is not None:
        b4_obstacles[filename], styles = layer
        if b4_styles is None:
            b4_styles = {}
        b4_styles.update(styles)
canopies = load_layer(CANOPY_FILE, canopy_rows, directory=GROUND_DIR)
entrance_parts = load_layer(ENTRANCE_FILE, entrance_rows, directory=GROUND_DIR)
walls_and_supports = load_layer(WALL_FILE, wall_and_support_rows)
wall_rows, support_spaces = walls_and_supports if walls_and_supports is not None else (None, [])

b2_sources = [name for name in B2_ENTITY_TYPES if name in b2_obstacle_layers]
if b2_pois is not None:
    b2_sources.append(B2_POI_FILE)
b2_source_rows = ''.join(
    f" ('Opera House B2: {Path(name).stem}','INFERRED',NULL,'INFERRED',{sql_text(name)},"
    "'Local station geometry from data/b2.'),\n"
    for name in b2_sources)
b4_layers = {**b4_obstacles, B4_WALKABLE_FILE: b4_spaces}
b4_sources = [name for name, rows in b4_layers.items() if rows is not None]
b4_source_rows = ''.join(
    f" ('Opera House B4: {Path(name).stem}','INFERRED',NULL,'INFERRED',{sql_text(name)},"
    "'Local station geometry from data/b4; placement is pending verification.'),\n"
    for name in b4_sources) + ''.join(
    f" ('Opera House B2–B4: {Path(name).stem}','INFERRED',NULL,'INFERRED',{sql_text(name)},"
    "'Provisional connector surfaces between B2 and B4.'),\n"
    for name in b4_connectors)
strict_b2_geometry = ', true' if styled_b2_layers or b2_pois is not None or b4_connectors else ''
b2_preflight = ''
if strict_b2_geometry and b2_polygon_checks:
    checks = ',\n'.join(f"  ({sql_text(label)},'{sql_geometry(polygon)}'::json)"
                        for label, polygon in b2_polygon_checks)
    b2_preflight = f"""
-- Validate every required B2 polygon before changing any station records.
CREATE TEMP TABLE b2_geometry_errors ON COMMIT DROP AS
SELECT source_feature,
       CASE WHEN ST_IsEmpty(footprint) THEN 'Empty polygon'
            ELSE concat_ws(' at ', reason, ST_AsText(location, 6)) END AS problem
FROM (VALUES
{checks}
) AS incoming(source_feature, geometry_json)
CROSS JOIN LATERAL (SELECT ST_GeomFromGeoJSON(incoming.geometry_json) AS footprint) parsed
CROSS JOIN LATERAL ST_IsValidDetail(parsed.footprint) validity
WHERE NOT validity.valid OR ST_IsEmpty(footprint);

DO $$
DECLARE issues text;
BEGIN
  SELECT string_agg(source_feature || ': ' || problem, chr(10) ORDER BY source_feature)
  INTO issues FROM b2_geometry_errors;
  IF issues IS NOT NULL THEN
    RAISE EXCEPTION USING MESSAGE = 'Invalid B2 polygons. The import was canceled.', DETAIL = issues;
  END IF;
END;
$$;
"""

lines = [f'''-- Generated by tools/export_b1_sql.py from the station QGIS layers.
-- Sources use approximate local XY coordinates in metres (SRID 0).
-- The existing space codes are retained to update the earlier screenshot polygons in place.
BEGIN;
{b2_preflight}

-- Update databases initialized before detailed ground entrances and stair surfaces were supported.
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'obstacles'::regclass
      AND conname = 'obstacles_obstacle_type_check'
      AND pg_get_constraintdef(oid) NOT LIKE '%''ENTRANCE_DECORATION''%'
  ) THEN
    ALTER TABLE obstacles
      DROP CONSTRAINT obstacles_obstacle_type_check,
      ADD CONSTRAINT obstacles_obstacle_type_check
        CHECK (obstacle_type IN ('WALL','COLUMN','BLOCKED_AREA','OTHER','RAILING','STAIR_FOOTPRINT',
                                 'ELEVATOR_SHAFT','ELEVATOR_FRAME','ELEVATOR_DOOR','ELEVATOR_CABIN',
                                 'FARE_GATE_BODY','FARE_GATE_ENTRY','FARE_GATE_EXIT','TICKET_MACHINE','FACILITY',
                                 'ENTRANCE_CANOPY','FLOOR_SLAB','ENTRANCE_STRUCTURE','ENTRANCE_DECORATION'));
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_attribute
    WHERE attrelid = 'obstacles'::regclass AND attname = 'surface_geom' AND NOT attisdropped
  ) THEN
    ALTER TABLE obstacles ADD COLUMN IF NOT EXISTS surface_geom geometry(PolygonZ,0);
  END IF;
END;
$$;

CREATE OR REPLACE FUNCTION pg_temp.b1_polygon_ok(footprint geometry, label text, required boolean DEFAULT false)
RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE problem text;
BEGIN
  IF footprint IS NULL OR ST_IsEmpty(footprint) THEN
    problem := 'empty polygon';
  ELSE
    SELECT concat_ws(' at ', detail.reason, ST_AsText(detail.location, 6)) INTO problem
    FROM ST_IsValidDetail(footprint) detail WHERE NOT detail.valid;
  END IF;
  IF problem IS NOT NULL THEN
    IF required THEN
      RAISE EXCEPTION '%: %', label, problem;
    END IF;
    RAISE WARNING '%: %. Previous geometry will be kept.', label, problem;
    RETURN false;
  END IF;
  RETURN true;
END;
$$;

-- Carry the original source ID forward after the QGIS layer was renamed.
UPDATE data_sources SET file_reference='{WALKABLE_FILE}'
WHERE file_reference='b1_floors.geojson'
  AND NOT EXISTS (SELECT 1 FROM data_sources WHERE file_reference='{WALKABLE_FILE}');

INSERT INTO data_sources (title,source_type,issued_on,evidence_quality,file_reference,notes)
VALUES ('B1 walkable areas from QGIS',
  'INFERRED',NULL,'INFERRED','{WALKABLE_FILE}',
  'Approximate vectors based on Mat_bang_B1.pdf. Local XY in metres. OPEN describes the intended walkable areas.'),
 ('B1 floor slab from QGIS',
  'INFERRED',NULL,'INFERRED','{B1_SLAB_FILE}',
  'Structural floor footprint. The modeled slab extends {B1_SLAB_THICKNESS_M} m below the B1 floor elevation.'),
 ('B2 walkable areas from QGIS',
  'INFERRED',NULL,'INFERRED','{B2_WALKABLE_FILE}',
  'Walkable footprints in local metres. B2 model datum is {B2_MODEL_Z_M} m.'),
 ('B2 floor slab from QGIS',
  'INFERRED',NULL,'INFERRED','{B2_SLAB_FILE}',
  'Structural footprint with the ST1 opening and a modeled {B2_SLAB_THICKNESS_M} m slab thickness.'),
 ('B2 ST1 stair lobby',
  'INFERRED',NULL,'INFERRED','{B2_LOBBY_FILE}',
  'Approximate photo dimensions. XY follows the existing ST1 foot; the descending flight is modeled within the B2 opening.'),
 ('B1–B2 stairs from QGIS',
  'INFERRED',NULL,'INFERRED','{b2_stair_source}',
  'Flights and landings with local XYZ coordinates. Placement is pending verification.'),
 ('B1–B2 escalators from QGIS',
  'INFERRED',NULL,'INFERRED','{b2_escalator_source}',
  'Inclined local XYZ surfaces. Placement and operating direction are pending verification.'),
{b2_source_rows}{b4_source_rows} ('Ground plan from QGIS',
  'INFERRED',NULL,'INFERRED','{GROUND_FILE}',
  'Ground polygon with interior rings for the station exits and lift shaft.'),
 ('Ground entrance canopies from QGIS',
  'INFERRED',NULL,'INFERRED','{CANOPY_FILE}',
  'Preliminary canopy footprints and roof profiles in local metres. Placement is pending verification.'),
 ('Ground entrance 4 details from QGIS',
  'INFERRED',NULL,'INFERRED','{ENTRANCE_FILE}',
  'Stone walls, caps, piers, signage and tactile paving. Placement is pending verification.'),
 ('B1 wall footprints from QGIS',
  'INFERRED',NULL,'INFERRED','b1_walls.geojson',
  'Local XY in metres. Model walls start at the B1 floor elevation.'),
 ('B1 pillar footprints from QGIS',
  'INFERRED',NULL,'INFERRED','b1_pillar.geojson',
  'Approximate vectors based on Mat_bang_B1.pdf. Pillar heights are modeled, pending measurement.'),
 ('B1 railing footprints from QGIS',
  'INFERRED',NULL,'INFERRED','b1_railling.geojson',
  'Local XY in metres. Railing heights are modeled, pending measurement.'),
 ('B1 stair footprints from QGIS',
  'INFERRED',NULL,'INFERRED','b1_stairn.geojson',
  'Local XY in metres. Model datum supplied for B1 (-8.7 m) and ground (0 m). Stair surface Z is relative to B1 in the source.'),
 ('B1 escalator footprints from QGIS',
  'INFERRED',NULL,'INFERRED','b1_escalators.geojson',
  'Local XY in metres. Escalator flight and landing surface Z is relative to B1 in the source.'),
 ('B1 elevators from QGIS',
  'INFERRED',NULL,'INFERRED','{ELEVATOR_FILE}',
  'Elevator footprints or modeled walls, doors, roofs and shaft segments in local metres.'),
 ('Ground elevator walls from QGIS',
  'INFERRED',NULL,'INFERRED','{GROUND_ELEVATOR_FILE}',
  'Modeled walls around the ground landing in local metres.'),
 ('B4 elevator parts from QGIS',
  'INFERRED',NULL,'INFERRED','{B4_ELEVATOR_FILE}',
  'Provisional EV1 landing geometry based on the B2 footprint and B4 model datum.'),
 ('B1 fare gates from QGIS',
  'INFERRED',NULL,'INFERRED','{FARE_GATE_FILE}',
  'Visual model from gate axes and lane lines. Entry and exit arrows are floor markings.'),
 ('B1 ticket machines from QGIS',
  'INFERRED',NULL,'INFERRED','{TICKET_MACHINE_FILE}',
  'Cabinet footprints, heights and front directions from the approximate B1 model.'),
 ('B1 facilities from QGIS',
  'INFERRED',NULL,'INFERRED','{FACILITY_FILE}',
  'Approximate cabinet footprints for vending, charging and container return equipment.')
ON CONFLICT (file_reference) DO UPDATE SET title=EXCLUDED.title,
  source_type=EXCLUDED.source_type,evidence_quality=EXCLUDED.evidence_quality,
  notes=EXCLUDED.notes;

-- Initialize the model datum without replacing an existing floor elevation.
UPDATE levels l SET floor_z_m=z.floor_z_m, verification_status='INFERRED', source_id=d.id
FROM stations s
CROSS JOIN (VALUES ('B1',{B1_MODEL_Z_M}),('G',{GROUND_MODEL_Z_M})) AS z(code,floor_z_m)
JOIN data_sources d ON d.file_reference='b1_stairn.geojson'
WHERE l.station_id=s.id AND s.code='OPERA_HOUSE' AND l.code=z.code AND l.floor_z_m IS NULL;
''']
b2_datum_layers = {**b2_connector_layers, B2_WALKABLE_FILE: b2_spaces, **b2_obstacle_layers, **b4_connectors}
datum_source = next((filename for filename, layer in b2_datum_layers.items() if layer), None)
if datum_source:
    lines.append(f"""UPDATE levels l SET floor_z_m={B2_MODEL_Z_M}, verification_status='INFERRED', source_id=d.id
FROM stations s CROSS JOIN data_sources d
WHERE l.station_id=s.id AND s.code='OPERA_HOUSE' AND l.code='B2' AND l.floor_z_m IS NULL
  AND d.file_reference={sql_text(datum_source)};
""")
b4_datum_source = next((name for name, rows in b4_layers.items() if rows), None)
if b4_datum_source:
    lines.append(f"""UPDATE levels l SET floor_z_m={B4_MODEL_Z_M}, verification_status='INFERRED', source_id=d.id
FROM stations s CROSS JOIN data_sources d
WHERE l.station_id=s.id AND s.code='OPERA_HOUSE' AND l.code='B4' AND l.floor_z_m IS NULL
  AND d.file_reference={sql_text(b4_datum_source)};
""")
for source_file, level_code, spaces in (
    (WALKABLE_FILE, 'B1', walkable_spaces or []), (WALL_FILE, 'B1', support_spaces), (GROUND_FILE, 'G', ground_spaces or []),
    (B2_WALKABLE_FILE, 'B2', b2_spaces or []), (B4_WALKABLE_FILE, 'B4', b4_spaces or []),
):
    require_geometry = {'B2': strict_b2_geometry, 'B4': ', true'}.get(level_code, '')
    for space_code, fare_zone, space_type, status, geometry in spaces:
        geometry_json = sql_geometry(geometry)
        lines.append(f"""INSERT INTO spaces(level_id,code,space_type,fare_zone,walkable_geom,operational_status,source_id)
SELECT l.id,{sql_text(space_code)},'{space_type}','{fare_zone}',
       ST_SetSRID(ST_GeomFromGeoJSON('{geometry_json}'::json),0),'{status}',d.id
FROM stations s JOIN levels l ON l.station_id=s.id
CROSS JOIN data_sources d
WHERE s.code='OPERA_HOUSE' AND l.code='{level_code}' AND d.file_reference='{source_file}'
  AND pg_temp.b1_polygon_ok(ST_SetSRID(ST_GeomFromGeoJSON('{geometry_json}'::json),0), {sql_text(source_file + ' ' + space_code)}{require_geometry})
ON CONFLICT(level_id,code) DO UPDATE SET
  space_type=EXCLUDED.space_type, fare_zone=EXCLUDED.fare_zone,
  walkable_geom=EXCLUDED.walkable_geom,
  operational_status=CASE WHEN EXCLUDED.operational_status='UNKNOWN'
    THEN spaces.operational_status ELSE EXCLUDED.operational_status END,
  source_id=EXCLUDED.source_id;
""")

if b2_pois is not None:
    poi_values = '  VALUES\n' + ',\n'.join(b2_pois) if b2_pois else '''
  SELECT NULL::uuid, NULL::text, NULL::text, NULL::double precision,
         NULL::double precision, NULL::double precision WHERE FALSE'''
    lines.append(f"""-- Reference POIs use the provisional area and have no routing links.
WITH reference_points(id, category, name, x, y, offset_m) AS (
{poi_values}
), b2_level AS (
  SELECT l.id, l.floor_z_m FROM levels l JOIN stations s ON s.id=l.station_id
  WHERE s.code='OPERA_HOUSE' AND l.code='B2'
), positioned AS (
  SELECT p.id, p.category, p.name, l.id AS level_id,
         ST_SetSRID(ST_MakePoint(p.x,p.y,l.floor_z_m+p.offset_m),0) AS geom
  FROM reference_points p CROSS JOIN b2_level l
), assigned AS MATERIALIZED (
  SELECT p.*, area.id AS space_id FROM positioned p
  JOIN LATERAL (
    SELECT sp.id FROM spaces sp JOIN data_sources d ON d.id=sp.source_id
    WHERE sp.level_id=p.level_id AND d.file_reference={sql_text(B2_WALKABLE_FILE)}
      AND ST_Covers(sp.walkable_geom,p.geom)
    ORDER BY sp.code LIMIT 1
  ) area ON true
), removed_points AS (
  DELETE FROM pois old USING spaces sp,b2_level l,data_sources d
  WHERE old.space_id=sp.id AND sp.level_id=l.id AND old.source_id=d.id
    AND d.file_reference={sql_text(B2_POI_FILE)}
    AND NOT EXISTS (SELECT 1 FROM assigned p WHERE p.id=old.id)
)
INSERT INTO pois(id,space_id,category_id,name,geom,operational_status,source_id)
SELECT p.id,p.space_id,c.id,p.name,p.geom,'UNKNOWN',d.id
FROM assigned p JOIN poi_categories c ON c.code=p.category
CROSS JOIN data_sources d WHERE d.file_reference={sql_text(B2_POI_FILE)}
ON CONFLICT(id) DO UPDATE SET
  space_id=EXCLUDED.space_id, category_id=EXCLUDED.category_id, name=EXCLUDED.name,
  geom=EXCLUDED.geom, operational_status=EXCLUDED.operational_status, source_id=EXCLUDED.source_id;
""")
    if b2_pois:
        lines.append(f"""DO $$
BEGIN
  IF (
    SELECT count(*) FROM pois p JOIN spaces sp ON sp.id=p.space_id JOIN levels l ON l.id=sp.level_id
    JOIN stations s ON s.id=l.station_id JOIN data_sources d ON d.id=p.source_id
    WHERE s.code='OPERA_HOUSE' AND l.code='B2' AND d.file_reference={sql_text(B2_POI_FILE)}
  ) <> {len(b2_pois)} THEN
    RAISE EXCEPTION 'Some B2 POIs could not be assigned to {B2_WALKABLE_FILE}';
  END IF;
END;
$$;
""")

if ground_spaces:
    ground_codes = ','.join(sql_text(code) for code, *_ in ground_spaces)
    lines.append(f"""-- Retire the schematic ground polygons once every replacement has been imported.
DELETE FROM spaces old
USING levels l, stations s, data_sources legacy
WHERE old.level_id=l.id AND l.station_id=s.id AND old.source_id=legacy.id
  AND s.code='OPERA_HOUSE' AND l.code='G' AND legacy.file_reference='g_walkable.geojson'
  AND (
    SELECT count(*) FROM spaces active JOIN data_sources d ON d.id=active.source_id
    WHERE active.level_id=l.id AND active.code IN ({ground_codes}) AND d.file_reference='{GROUND_FILE}'
  ) = {len(ground_spaces)};
""")

ground_layers = {CANOPY_FILE: canopies, ENTRANCE_FILE: entrance_parts}
ground_layers = {filename: layer for filename, layer in ground_layers.items() if layer is not None}
if ground_layers:
    ground_rows = [row for layer in ground_layers.values() for _, row, _ in layer.values()]
    ground_values = '  VALUES\n' + ',\n'.join(ground_rows) if ground_rows else '''
  SELECT NULL::uuid, NULL::json, NULL::text, NULL::text, NULL::double precision, NULL::double precision WHERE FALSE'''
    ground_sources = ','.join(sql_text(filename) for filename in ground_layers)
    lines.append(f"""WITH ground_footprints(id, geometry_json, source_file, obstacle_type, bottom_m, height_m) AS (
{ground_values}
), parsed AS MATERIALIZED (
  SELECT p.*,ST_SetSRID(ST_GeomFromGeoJSON(p.geometry_json),0) AS footprint_geom FROM ground_footprints p
), invalid_sources AS MATERIALIZED (
  SELECT DISTINCT p.source_file FROM parsed p
  WHERE NOT pg_temp.b1_polygon_ok(p.footprint_geom,p.source_file || ' (' || p.id || ')')
), ground_level AS (
  SELECT l.id,l.floor_z_m FROM levels l JOIN stations s ON s.id=l.station_id
  WHERE s.code='OPERA_HOUSE' AND l.code='G'
), removed_entrance_parts AS (
  DELETE FROM obstacles old
  USING ground_level l, data_sources d
  WHERE old.level_id=l.id AND old.source_id=d.id AND d.file_reference IN ({ground_sources})
    AND NOT EXISTS (SELECT 1 FROM invalid_sources i WHERE i.source_file=d.file_reference)
    AND NOT EXISTS (SELECT 1 FROM parsed p WHERE p.id=old.id)
)
INSERT INTO obstacles(id,level_id,obstacle_type,footprint_geom,base_z_m,height_m,source_id)
SELECT p.id,l.id,p.obstacle_type,p.footprint_geom,COALESCE(l.floor_z_m,0)+p.bottom_m,p.height_m,d.id
FROM ground_level l CROSS JOIN parsed p JOIN data_sources d ON d.file_reference=p.source_file
WHERE NOT EXISTS (SELECT 1 FROM invalid_sources i WHERE i.source_file=p.source_file)
ON CONFLICT(id) DO UPDATE SET
  level_id=EXCLUDED.level_id, obstacle_type=EXCLUDED.obstacle_type, footprint_geom=EXCLUDED.footprint_geom,
  base_z_m=EXCLUDED.base_z_m, height_m=EXCLUDED.height_m, source_id=EXCLUDED.source_id;
""")

def gate_rows(gate_features):
    areas = {zone: {'type': 'MultiPolygon', 'coordinates': [
        shape['coordinates'] for _, fare_zone, _, _, shape in walkable_spaces or [] if fare_zone == zone
    ]} for zone in ('PAID', 'PUBLIC')}
    rows = []
    for code, kind, footprint, height in fare_gate_parts(gate_features, areas['PAID'], areas['PUBLIC']):
        part_id = uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/B1/{FARE_GATE_FILE}/{code}')
        row = Obstacle(str(part_id), FARE_GATE_FILE, kind, footprint, height)
        rows.append((str(part_id), row))
    return rows


obstacle_specs = {
    'b1_pillar.geojson': ('COLUMN', PILLAR_HEIGHT_M, 'floor_id', ()),
    RAILING_FILE: ('RAILING', RAILING_HEIGHT_M, 'floor_id', ()),
    STAIR_FILE: ('STAIR_FOOTPRINT', STAIR_FOOTPRINT_HEIGHT_M, 'floor_from', ()),
    # Escalator floor_from describes intermediate landings rather than the B1 layer.
    ESCALATOR_FILE: ('STAIR_FOOTPRINT', STAIR_FOOTPRINT_HEIGHT_M, None, ()),
}
obstacle_layers = {WALL_FILE: wall_rows}
for filename, (kind, height, floor_property, corrections) in obstacle_specs.items():
    obstacle_layers[filename] = load_layer(filename, lambda features: obstacle_rows(
        features, filename, kind, height, corrections, floor_property=floor_property))
b1_slab_input = B1_SLAB_FILE
if not data_path(SOURCE_DIR / b1_slab_input).is_file() and data_path(SOURCE_DIR / 'b1_foor.geojson').is_file():
    b1_slab_input = 'b1_foor.geojson'
obstacle_layers[B1_SLAB_FILE] = load_layer(b1_slab_input, lambda features: obstacle_rows(
    features, B1_SLAB_FILE, 'FLOOR_SLAB', B1_SLAB_THICKNESS_M))
obstacle_layers[FARE_GATE_FILE] = load_layer(FARE_GATE_FILE, gate_rows)
obstacle_layers[TICKET_MACHINE_FILE] = load_layer(TICKET_MACHINE_FILE, ticket_machine_rows)
facilities = load_layer(FACILITY_FILE, facility_rows)
obstacle_layers[FACILITY_FILE] = [(id_, row) for id_, (row, _) in facilities.items()] if facilities is not None else None


def sync_obstacles_sql(level_code, layers, require_geometry=''):
    obstacle_values = [row.sql() if level_code == 'B1' else row
                       for rows in layers.values() if rows is not None for _, row in rows]
    synchronized_obstacles = ','.join(sql_text(name) for name, rows in layers.items() if rows is not None) or 'NULL'
    offset_column = ', base_offset_m' if level_code in ('B2', 'B4') else ''
    offset_type = ', NULL::double precision' if offset_column else ''
    base_offset_sql = '+o.base_offset_m' if offset_column else ''
    footprints_query = ('  VALUES\n' + ',\n'.join(obstacle_values) if obstacle_values else
                        '  SELECT NULL::uuid, NULL::json, NULL::text, NULL::text, NULL::double precision, '
                        f'NULL::json{offset_type} WHERE FALSE')
    return f"""-- The data_sources upsert holds row locks until COMMIT, serializing imports of these layers.
WITH obstacle_footprints(id, geometry_json, source_file, obstacle_type, height_m, surface_json{offset_column}) AS (
{footprints_query}
), parsed_footprints AS MATERIALIZED (
  SELECT o.*,ST_SetSRID(ST_GeomFromGeoJSON(o.geometry_json),0) AS footprint_geom FROM obstacle_footprints o
), invalid_sources AS MATERIALIZED (
  SELECT DISTINCT o.source_file FROM parsed_footprints o
  WHERE NOT pg_temp.b1_polygon_ok(o.footprint_geom,o.source_file || ' (' || o.id || ')'{require_geometry})
), floor_level AS (
  SELECT l.id,l.floor_z_m FROM levels l JOIN stations s ON s.id=l.station_id
  WHERE s.code='OPERA_HOUSE' AND l.code='{level_code}'
), removed_obstacles AS (
  DELETE FROM obstacles old
  USING floor_level l, data_sources d
  WHERE old.level_id=l.id AND old.source_id=d.id
    AND d.file_reference IN ({synchronized_obstacles})
    AND NOT EXISTS (SELECT 1 FROM invalid_sources i WHERE i.source_file=d.file_reference)
    AND NOT EXISTS (SELECT 1 FROM obstacle_footprints incoming WHERE incoming.id=old.id)
)
INSERT INTO obstacles(id,level_id,obstacle_type,footprint_geom,base_z_m,height_m,source_id,surface_geom)
SELECT o.id,l.id,o.obstacle_type,o.footprint_geom,
       COALESCE(l.floor_z_m,0)-CASE WHEN o.obstacle_type='FLOOR_SLAB' THEN o.height_m ELSE 0 END{base_offset_sql},o.height_m,d.id,
       ST_Translate(ST_SetSRID(ST_GeomFromGeoJSON(o.surface_json),0),0,0,COALESCE(l.floor_z_m,0))
FROM floor_level l
CROSS JOIN parsed_footprints o
JOIN data_sources d ON d.file_reference=o.source_file
WHERE NOT EXISTS (SELECT 1 FROM invalid_sources i WHERE i.source_file=o.source_file)
ON CONFLICT(id) DO UPDATE SET
  obstacle_type=EXCLUDED.obstacle_type, footprint_geom=EXCLUDED.footprint_geom,
  base_z_m=EXCLUDED.base_z_m, height_m=EXCLUDED.height_m, source_id=EXCLUDED.source_id,
  surface_geom=EXCLUDED.surface_geom;
"""


lines.append(sync_obstacles_sql('B1', obstacle_layers))
if any(rows is not None for rows in b2_obstacle_layers.values()):
    lines.append(sync_obstacles_sql('B2', b2_obstacle_layers, strict_b2_geometry))
if any(rows is not None for rows in b4_obstacles.values()):
    lines.append(sync_obstacles_sql('B4', b4_obstacles, ', true'))


ELEVATOR_LANDINGS = {
    'B1': ('B1', B1_MODEL_Z_M, 'B1', B1_MODEL_Z_M),
    'B4': ('B4', B4_MODEL_Z_M, 'B4', B4_MODEL_Z_M),
    'SHAFT_B1_GF': ('B1', B1_MODEL_Z_M, 'G', GROUND_MODEL_Z_M),
    'SHAFT_B2_B1': ('B2', B2_MODEL_Z_M, 'B1', B1_MODEL_Z_M),
    'SHAFT_B4_B2': ('B4', B4_MODEL_Z_M, 'B2', B2_MODEL_Z_M),
    'GROUND': ('G', GROUND_MODEL_Z_M, 'G', GROUND_MODEL_Z_M),
    'G': ('G', GROUND_MODEL_Z_M, 'G', GROUND_MODEL_Z_M),
}
ELEVATOR_PART_TYPES = {
    'elevator_shaft_wall': 'ELEVATOR_FRAME',
    'elevator_frame': 'ELEVATOR_FRAME',
    'elevator_door': 'ELEVATOR_DOOR',
    'elevator_roof': 'ELEVATOR_FRAME',
}


def build_modeled_elevator_layer(features, filename, floor_ids):
    rows = []
    styles = {}
    seen = set()
    for feature in features:
        p = feature['properties']
        if p.get('render_mode') == 'none':
            continue
        label = feature_label(feature)
        code = p['part_id']
        if not isinstance(code, str) or not code.strip() or code in seen:
            raise ValueError(f'{label}: expected a unique part_id')
        seen.add(code)
        floor_id, kind = p['floor_id'], p['object_type']
        if p['render_mode'] != 'extrude' or floor_id not in floor_ids or kind not in ELEVATOR_PART_TYPES:
            raise ValueError(f'{label}: unsupported render mode, elevator floor or part type')
        start, start_z, end, end_z = ELEVATOR_LANDINGS[floor_id]
        obstacle_type = 'ELEVATOR_SHAFT' if start != end else ELEVATOR_PART_TYPES[kind]
        bottom, top = float(p['z_bottom']), float(p['z_top'])
        color, opacity = p['color'], float(p['opacity'])
        blocks_walkable = p.get('blocks_walkable', True)
        if (not math.isfinite(bottom) or not math.isfinite(top) or bottom >= top
                or not re.fullmatch(r'#[0-9a-fA-F]{6}', color) or not 0 <= opacity <= 1
                or not isinstance(blocks_walkable, bool)):
            raise ValueError(f'{label}: invalid elevations, color, opacity or blocks_walkable')
        if not feature['geometry'] or not (footprints := polygon_parts(feature['geometry'], label)):
            raise ValueError(f'{label}: missing elevator part geometry')
        for index, footprint in enumerate(footprints):
            part_id = str(uuid.uuid5(uuid.NAMESPACE_URL,
                                    f'metro-navigation/OPERA_HOUSE/{filename}/parts/{code}/{index}'))
            rows.append((part_id, obstacle_type, footprint, start, start_z, round(bottom - start_z, 9),
                         end, end_z, round(top - end_z, 9)))
            styles[part_id] = {'color': color, 'opacity': opacity, 'blocks_walkable': blocks_walkable}
    if features and not rows:
        raise ValueError('no complete elevator parts found')
    return rows, styles


def build_elevator_rows(features, modeled_landings):
    rows = []
    features = [f for f in features if f['geometry'] and f['geometry'].get('coordinates')]
    for code, kind, footprint, start_level, start_z, bottom, end_level, end_z, top in elevator_parts(features):
        if start_level in modeled_landings and kind != 'ELEVATOR_SHAFT':
            continue
        part_id = uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/{ELEVATOR_FILE}/{code}')
        rows.append((str(part_id), kind, footprint, start_level, start_z, bottom, end_level, end_z, top))
    return rows


def build_b1_elevator_layer(features, modeled_landings):
    if any('part_id' in f['properties'] or 'parent_connector_id' in f['properties'] for f in features):
        rows, styles = build_modeled_elevator_layer(
            features, ELEVATOR_FILE, {'B1', 'SHAFT_B1_GF', 'SHAFT_B2_B1', 'SHAFT_B4_B2'},
        )
        return rows, styles, True
    rows = build_elevator_rows(features, modeled_landings)
    if features and not rows:
        raise ValueError('no complete elevator features found')
    return rows, {}, False


def sync_elevator_sql(rows, filename, *, level_filter='', replaces_legacy_landing=False):
    sources = sql_text(filename)
    if replaces_legacy_landing:
        sources += ', ' + sql_text(ELEVATOR_FILE)
        level_filter += f" AND (d.file_reference<>{sql_text(ELEVATOR_FILE)} OR old.obstacle_type<>'ELEVATOR_SHAFT')"
    values = '  VALUES\n' + ',\n'.join(
        f"  ('{part_id}'::uuid,'{kind}','{sql_geometry(footprint)}'::json,"
        f"{sql_text(start_level)},{start_z},{bottom},{sql_text(end_level)},{end_z},{top})"
        for part_id, kind, footprint, start_level, start_z, bottom, end_level, end_z, top in rows
    ) if rows else '''
  SELECT NULL::uuid, NULL::text, NULL::json, NULL::text, NULL::double precision,
         NULL::double precision, NULL::text, NULL::double precision, NULL::double precision WHERE FALSE'''
    return f"""-- Elevator landing geometry follows each floor; connecting shaft walls span the gap above each landing.
WITH elevator_parts(id, obstacle_type, geometry_json, start_level, start_z, bottom_m, end_level, end_z, top_m) AS (
{values}
), station_levels AS (
  SELECT l.id,l.code,l.floor_z_m FROM levels l JOIN stations s ON s.id=l.station_id
  WHERE s.code='OPERA_HOUSE'
), positioned AS (
  SELECT p.id,l.id AS level_id,p.obstacle_type,ST_SetSRID(ST_GeomFromGeoJSON(p.geometry_json),0) AS footprint_geom,
         COALESCE(l.floor_z_m,p.start_z)+p.bottom_m AS base_z_m,
         COALESCE(u.floor_z_m,p.end_z)+p.top_m-COALESCE(l.floor_z_m,p.start_z)-p.bottom_m AS height_m
  FROM elevator_parts p
  JOIN station_levels l ON l.code=p.start_level
  JOIN station_levels u ON u.code=p.end_level
), elevator_geometry_ok AS MATERIALIZED (
  SELECT COALESCE(bool_and(pg_temp.b1_polygon_ok(p.footprint_geom,{sql_text(filename)} || ' (' || p.id || ')')),true) AS valid
  FROM positioned p
), removed_elevator_parts AS (
  DELETE FROM obstacles old
  USING station_levels l, data_sources d
  WHERE old.level_id=l.id AND old.source_id=d.id AND d.file_reference IN ({sources}){level_filter}
    AND (SELECT valid FROM elevator_geometry_ok)
    AND NOT EXISTS (SELECT 1 FROM positioned p WHERE p.id=old.id AND p.height_m>0)
)
INSERT INTO obstacles(id,level_id,obstacle_type,footprint_geom,base_z_m,height_m,source_id)
SELECT p.id,p.level_id,p.obstacle_type,p.footprint_geom,p.base_z_m,p.height_m,d.id
FROM positioned p JOIN data_sources d ON d.file_reference={sql_text(filename)}
WHERE p.height_m>0 AND (SELECT valid FROM elevator_geometry_ok)
ON CONFLICT(id) DO UPDATE SET
  level_id=EXCLUDED.level_id, obstacle_type=EXCLUDED.obstacle_type, footprint_geom=EXCLUDED.footprint_geom,
  base_z_m=EXCLUDED.base_z_m, height_m=EXCLUDED.height_m, source_id=EXCLUDED.source_id;
"""


modeled_elevator_layers = {}
for level, directory, filename, floor_ids in (
    ('G', GROUND_DIR, GROUND_ELEVATOR_FILE, {'G', 'GROUND'}),
    ('B4', B4_DIR, B4_ELEVATOR_FILE, {'B4'}),
):
    if data_path(directory / filename).is_file():
        layer = load_layer(filename, lambda features: build_modeled_elevator_layer(features, filename, floor_ids),
                           directory=directory)
        if layer is not None:
            modeled_elevator_layers[level] = (filename, *layer)

modeled_landings = {level for level, (_, rows, _) in modeled_elevator_layers.items() if rows}
if 'b2_elevators.geojson' in b2_obstacle_layers:
    modeled_landings.add('B2')
b1_elevator_layer = load_layer(ELEVATOR_FILE, lambda features: build_b1_elevator_layer(features, modeled_landings))
elevator_rows, b1_elevator_styles, modeled_elevators = b1_elevator_layer or (None, {}, False)
if elevator_rows is not None:
    # The B1 source owns its landings and the shafts for both lifts.
    level_filter = ''
    if modeled_elevators:
        level_filter = " AND l.code IN ('B1', 'B2', 'B4')"
    else:
        for level in sorted(modeled_landings.intersection(modeled_elevator_layers)):
            level_filter += f" AND (l.code<>{sql_text(level)} OR old.obstacle_type='ELEVATOR_SHAFT')"
    lines.append(sync_elevator_sql(elevator_rows, ELEVATOR_FILE, level_filter=level_filter))
for level, (filename, rows, _) in modeled_elevator_layers.items():
    lines.append(sync_elevator_sql(rows, filename, level_filter=f" AND l.code={sql_text(level)}",
                                   replaces_legacy_landing=bool(rows)))

def sync_b2_connectors_sql(layers, *, to_b4=False, superseded=(), retire_lobby=''):
    connector_rows = [row for layer in layers.values() for _, row, color in layer.values() if color]
    detail_rows = [row for layer in layers.values() for _, row, color in layer.values() if color is None]
    connector_values = '  VALUES\n' + ',\n'.join(connector_rows) if connector_rows else '''
  SELECT NULL::uuid, NULL::json, NULL::text WHERE FALSE'''
    detail_values = '  VALUES\n' + ',\n'.join(detail_rows) if detail_rows else '''
  SELECT NULL::uuid, NULL::json, NULL::text, NULL::text, NULL::double precision, NULL::double precision WHERE FALSE'''
    connector_sources = ','.join(sql_text(filename) for filename in (*layers, *superseded))
    other_floor = 'B4' if to_b4 else 'B1'
    bottom = f'COALESCE(adjacent.floor_z_m,{B4_MODEL_Z_M})' if to_b4 else 'b2.floor_z_m'
    top = f'COALESCE(b2.floor_z_m,{B2_MODEL_Z_M})' if to_b4 else 'adjacent.floor_z_m'
    return f"""-- Position normalized connector surfaces between B2 and {other_floor}.
WITH b2_connector_parts(id, surface_json, source_file) AS (
{connector_values}
), b2_connector_details(id, footprint_json, source_file, obstacle_type, offset_m, height_m) AS (
{detail_values}
), connector_levels AS (
  SELECT b2.id,{bottom} AS floor_z_m,({top})-({bottom}) AS rise_m
  FROM stations s
  JOIN levels b2 ON b2.station_id=s.id AND b2.code='B2'
  JOIN levels adjacent ON adjacent.station_id=s.id AND adjacent.code='{other_floor}'
  WHERE s.code='OPERA_HOUSE' AND ({top})>({bottom})
), surfaces AS (
  SELECT p.*,ST_Translate(ST_Scale(ST_SetSRID(ST_GeomFromGeoJSON(p.surface_json),0),1,1,l.rise_m),0,0,l.floor_z_m)
    AS surface_geom
  FROM b2_connector_parts p CROSS JOIN connector_levels l
), parsed AS MATERIALIZED (
  SELECT id,source_file,'STAIR_FOOTPRINT'::text AS obstacle_type,ST_Force2D(surface_geom) AS footprint_geom,
    surface_geom,ST_ZMin(surface_geom) AS base_z_m,{STAIR_FOOTPRINT_HEIGHT_M} AS height_m FROM surfaces
  UNION ALL
  SELECT p.id,p.source_file,p.obstacle_type,ST_SetSRID(ST_GeomFromGeoJSON(p.footprint_json),0),
    NULL::geometry,l.floor_z_m+p.offset_m,p.height_m
  FROM b2_connector_details p CROSS JOIN connector_levels l
), invalid_sources AS MATERIALIZED (
  SELECT DISTINCT source_file FROM parsed p
  WHERE NOT pg_temp.b1_polygon_ok(p.footprint_geom,p.source_file || ' (' || p.id || ')'{strict_b2_geometry})
), removed_connectors AS (
  DELETE FROM obstacles old USING connector_levels l,data_sources d
  WHERE old.level_id=l.id AND old.source_id=d.id AND (d.file_reference IN ({connector_sources}){retire_lobby})
    AND NOT EXISTS (SELECT 1 FROM invalid_sources i WHERE i.source_file=d.file_reference)
    AND NOT EXISTS (SELECT 1 FROM parsed p WHERE p.id=old.id)
)
INSERT INTO obstacles(id,level_id,obstacle_type,footprint_geom,surface_geom,base_z_m,height_m,source_id)
SELECT p.id,l.id,p.obstacle_type,p.footprint_geom,p.surface_geom,p.base_z_m,p.height_m,d.id
FROM parsed p CROSS JOIN connector_levels l JOIN data_sources d ON d.file_reference=p.source_file
WHERE NOT EXISTS (SELECT 1 FROM invalid_sources i WHERE i.source_file=p.source_file)
ON CONFLICT(id) DO UPDATE SET
  level_id=EXCLUDED.level_id, obstacle_type=EXCLUDED.obstacle_type, footprint_geom=EXCLUDED.footprint_geom,
  surface_geom=EXCLUDED.surface_geom, base_z_m=EXCLUDED.base_z_m, height_m=EXCLUDED.height_m,
  source_id=EXCLUDED.source_id;
"""


loaded_b2_connectors = {filename: layer for filename, layer in b2_connector_layers.items() if layer is not None}
if loaded_b2_connectors:
    retire_lobby = f""" OR (d.file_reference={sql_text(B2_LOBBY_FILE)}
      AND NOT EXISTS (SELECT 1 FROM invalid_sources WHERE source_file={sql_text(b2_stair_source)}))""" if replaces_st1_lobby else ''
    lines.append(sync_b2_connectors_sql(loaded_b2_connectors, superseded=superseded_connectors,
                                       retire_lobby=retire_lobby))
if b4_connectors:
    lines.append(sync_b2_connectors_sql(b4_connectors, to_b4=True))

lines.append('COMMIT;\n')
if (walkable_spaces is None and b2_spaces is None and ground_spaces is None and not ground_layers
        and not b4_spaces and not b4_sources and not support_spaces and not loaded_b2_connectors and not b4_connectors
        and elevator_rows is None and not modeled_elevator_layers
        and all(rows is None for rows in (*obstacle_layers.values(), *b2_obstacle_layers.values()))):
    raise SystemExit('No station layer could be exported. The previous SQL file was kept.')
if args.with_routes:
    from build_b1_ticket_routes import build_local_preview

    route_output = data_path('viewer/b1-ticket-routes.json')
    route_layers = {name: load_features(name) for name in (STAIR_FILE, TICKET_MACHINE_FILE, FACILITY_FILE)}
    preview = build_local_preview(walkable_spaces, support_spaces, obstacle_layers, elevator_rows,
                                  {'B1': B1_MODEL_Z_M, 'B2': B2_MODEL_Z_M, 'G': GROUND_MODEL_Z_M}, route_layers,
                                  b1_elevator_styles)

connector_layers = {**loaded_b2_connectors, **b4_connectors}
if connector_layers:
    colors = {}
    if B2_CONNECTOR_STYLES_OUTPUT.is_file():
        colors = json.loads(B2_CONNECTOR_STYLES_OUTPUT.read_text(encoding='utf-8'))
    for filename in superseded_connectors:
        colors.pop(filename, None)
    for filename, layer in connector_layers.items():
        colors[filename] = {id_: color for id_, _, color in layer.values() if color}

OUTPUT.write_text('\n'.join(lines), encoding='utf-8', newline='\n')
if b1_elevator_layer is not None or modeled_elevator_layers:
    elevator_styles = (json.loads(ELEVATOR_STYLES_OUTPUT.read_text(encoding='utf-8'))
                       if ELEVATOR_STYLES_OUTPUT.is_file() else {})
    if b1_elevator_layer is not None:
        elevator_styles[ELEVATOR_FILE] = b1_elevator_styles
    for filename, _, styles in modeled_elevator_layers.values():
        elevator_styles[filename] = styles
    ELEVATOR_STYLES_OUTPUT.write_text(json.dumps(elevator_styles, indent=2) + '\n', encoding='utf-8', newline='\n')
if obstacle_layers[ESCALATOR_FILE] is not None:
    escalator_ids = [obstacle_id for obstacle_id, _ in obstacle_layers[ESCALATOR_FILE]]
    ESCALATOR_IDS_OUTPUT.write_text(json.dumps(escalator_ids, indent=2) + '\n', encoding='utf-8', newline='\n')
if facilities is not None:
    styles = {id_: style for id_, (_, style) in facilities.items()}
    FACILITY_STYLES_OUTPUT.write_text(json.dumps(styles, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
if loaded_b2_connectors:
    B2_CONNECTOR_STYLES_OUTPUT.write_text(json.dumps(colors, indent=2) + '\n', encoding='utf-8', newline='\n')
if styled_b2_layers:
    B2_ENTITY_STYLES_OUTPUT.write_text(json.dumps(b2_styles, indent=2) + '\n', encoding='utf-8', newline='\n')
if b4_styles is not None or not B4_ENTITY_STYLES_OUTPUT.is_file():
    B4_ENTITY_STYLES_OUTPUT.write_text(json.dumps(b4_styles or {}, indent=2) + '\n', encoding='utf-8', newline='\n')
for layer, output in ((canopies, CANOPY_STYLES_OUTPUT), (entrance_parts, ENTRANCE_STYLES_OUTPUT)):
    if layer is not None:
        styles = {id_: style for id_, _, style in layer.values()}
        indent = 2 if output == ENTRANCE_STYLES_OUTPUT else None
        separators = (',', ':') if indent is None else None
        output.write_text(json.dumps(styles, ensure_ascii=False, indent=indent, separators=separators) + '\n',
                          encoding='utf-8', newline='\n')
if args.with_routes:
    route_output.write_text(json.dumps(preview, ensure_ascii=False, separators=(',', ':')) + '\n',
                            encoding='utf-8', newline='\n')
    print(f'Wrote {sum(map(len, preview["routes"].values()))} routes to {len(preview["destinations"])} destinations')
print(f'Wrote {OUTPUT} ({OUTPUT.stat().st_size:,} bytes)')
