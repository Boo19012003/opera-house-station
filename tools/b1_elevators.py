"""Build landing doors, entrance roofs, shaft walls and one cabin per B1 lift footprint."""
import math


SOURCE_FILE = 'b1_elevators.geojson'
LANDING_HEIGHT_M = 3.0
DOOR_HEIGHT_M = 2.1
SHAFT_WALL_THICKNESS_M = 0.16
DOOR_WALL_RETURN_M = 0.40
ROOF_THICKNESS_M = 0.16
GROUND_LIFT = 'B1_ELEV_B1_GF'
PLATFORM_LIFT = 'B1_ELEV_B1_B4'


def polygon(ring, *holes):
    return {'type': 'Polygon', 'coordinates': [[*points, points[0]] for points in (ring, *holes)]}


def front_first(geometry, front_edge):
    points = geometry['coordinates'][0][:-1]
    if len(geometry['coordinates']) != 1 or len(points) != 4 or not 0 <= front_edge < 4:
        raise ValueError('Elevator footprints need four corners and a valid door_edge')
    return points[front_edge:] + points[:front_edge]


def interpolate(a, b, fraction):
    return tuple(x + (y - x) * fraction for x, y in zip(a, b))


def inset(points, thickness):
    inner = []
    for i, corner in enumerate(points):
        prev, following = points[i - 1], points[(i + 1) % len(points)]
        a = interpolate(corner, prev, thickness / math.dist(corner, prev))
        b = interpolate(corner, following, thickness / math.dist(corner, following))
        inner.append(tuple(x + y - z for x, y, z in zip(a, b, corner)))
    return inner


def scaled_cabin(cabin, source_shaft, target_shaft):
    def basis(points):
        x, y = points[0]
        return x, y, points[1][0] - x, points[1][1] - y, points[3][0] - x, points[3][1] - y

    x, y, ux, uy, vx, vy = basis(source_shaft)
    tx, ty, tux, tuy, tvx, tvy = basis(target_shaft)
    determinant = ux * vy - uy * vx
    mapped = []
    for cx, cy in cabin:
        u = ((cx - x) * vy - (cy - y) * vx) / determinant
        v = (ux * (cy - y) - uy * (cx - x)) / determinant
        mapped.append((tx + u * tux + v * tvx, ty + u * tuy + v * tvy))
    return mapped


def opening(points, inner, center, width):
    half = width / (2 * math.dist(points[0], points[1]))
    left, right = center - half, center + half
    if not 0 < left < right < 1:
        raise ValueError('Elevator door opening must fit inside the front edge')
    a, b = (interpolate(*points[:2], fraction) for fraction in (left, right))
    c, d = (interpolate(*inner[:2], fraction) for fraction in (left, right))
    surround = polygon([b, *points[1:], points[0], a, c, inner[0], *inner[:0:-1], d])
    return surround, [a, b, d, c]


def landing_jambs(shaft, inner, doorway):
    left, right, inner_right, inner_left = doorway

    def return_end(outer_front, outer_back, inner_front, inner_back):
        depth = math.dist(inner_front, inner_back)
        inner_end = interpolate(inner_front, inner_back, min(DOOR_WALL_RETURN_M / depth, 0.25))
        dx, dy = (b - a for a, b in zip(outer_front, outer_back))
        fraction = ((inner_end[0] - outer_front[0]) * dx + (inner_end[1] - outer_front[1]) * dy) / (dx * dx + dy * dy)
        return interpolate(outer_front, outer_back, fraction), inner_end

    outside_left, inside_left = return_end(shaft[0], shaft[3], inner[0], inner[3])
    outside_right, inside_right = return_end(shaft[1], shaft[2], inner[1], inner[2])
    return (polygon([shaft[0], left, inner_left, inner[0], inside_left, outside_left]),
            polygon([right, shaft[1], outside_right, inside_right, inner[1], inner_right]))


def b2_landing_walls(features):
    """Build the B2 entrance wall around its imported door and frame."""
    explicit_enclosures = {p.get('connector_id') for feature in features
                           if (p := feature['properties']).get('render_auto_enclosure') is False}
    for feature in features:
        p = feature['properties']
        if p.get('object_type') != 'elevator_footprint' or not p.get('connector_id'):
            continue
        if p['connector_id'] in explicit_enclosures:
            continue
        entrance = [part for part in features if part['properties'].get('connector_id') == p['connector_id']
                    and part['properties'].get('render_mode') == 'extrude'
                    and part['properties'].get('object_type') in {'elevator_door', 'elevator_frame'}]
        doors = [part for part in entrance if part['properties']['object_type'] == 'elevator_door']
        if not doors:
            continue
        shaft = [point[:2] for point in front_first(feature['geometry'], 0)]
        door_points = [point[:2] for door in doors for point in door['geometry']['coordinates'][0][:-1]]
        door_center = [sum(axis) / len(door_points) for axis in zip(*door_points)]
        edges = list(zip(shaft, shaft[1:] + shaft[:1]))

        def distance_to_door(edge):
            (ax, ay), (bx, by) = edge
            dx, dy = bx - ax, by - ay
            fraction = ((door_center[0] - ax) * dx + (door_center[1] - ay) * dy) / (dx * dx + dy * dy)
            return math.dist(door_center, interpolate(*edge, max(0, min(1, fraction))))

        front_edge = min(range(len(edges)), key=lambda i: distance_to_door(edges[i]))
        shaft = shaft[front_edge:] + shaft[:front_edge]
        (x, y), (bx, by) = shaft[:2]
        dx, dy = bx - x, by - y
        edge_span = dx * dx + dy * dy

        def project(px, py, *_):
            return (px - x) * dx + (py - y) * dy

        projections = [project(*point) for part in entrance
                       for point in part['geometry']['coordinates'][0][:-1]]
        left, right = min(projections), max(projections)
        inner = inset(shaft, SHAFT_WALL_THICKNESS_M)
        inner_start, inner_end = (project(*point) for point in inner[:2])
        if not (0 < left < right < edge_span and inner_start < left < right < inner_end):
            raise ValueError(f"{p['part_id']} requires the door to fit between the landing walls")
        a, b = (interpolate(*shaft[:2], value / edge_span) for value in (left, right))
        # Keep the clearance the same across the thickness of the entrance wall.
        c, d = (interpolate(*inner[:2], (value - inner_start) / (inner_end - inner_start))
                for value in (left, right))
        lintel = [a, b, d, c]
        left_wall, right_wall = landing_jambs(shaft, inner, lintel)

        floor_z = float(p['z_bottom'])
        top_z = floor_z + LANDING_HEIGHT_M
        opening_z = max(float(part['properties']['z_top']) for part in entrance)
        if not floor_z < opening_z < top_z:
            raise ValueError(f"{p['part_id']} requires an opening below the top of the landing wall")
        for name, geometry, bottom in (
            ('SURROUND', left_wall, floor_z), ('JAMB_RIGHT', right_wall, floor_z),
            ('ABOVE_DOOR', polygon(lintel), opening_z),
        ):
            yield {
                'type': 'Feature', 'geometry': geometry,
                'properties': {**p, 'part_id': f"{p['part_id']}_{name}", 'object_type': 'elevator_frame',
                               'render_mode': 'extrude', 'z_bottom': bottom, 'z_top': top_z},
            }


def entrance_roof(shaft, covers_shaft):
    a, b, c, d = inset(shaft, -0.15)
    # The front overhang follows the door edge selected for this landing.
    left = math.dist(a, d)
    right = math.dist(b, c)
    front = [interpolate(a, d, -0.45 / left), interpolate(b, c, -0.45 / right)]
    back = [c, d] if covers_shaft else [interpolate(b, c, 0.27 / right), interpolate(a, d, 0.27 / left)]
    return polygon([*front, *back])


def elevator_parts(features):
    """Yield each part with elevations relative to its start and end levels."""
    by_code = {f['properties']['connector_id']: f for f in features}
    if len(by_code) != len(features):
        raise ValueError('Duplicate connector_id in the elevator layer')
    shafts = {}
    cabins = {}
    for code, feature in by_code.items():
        p = feature['properties']
        if p['floor_from'] is None:
            continue
        shafts[code] = front_first(feature['geometry'], p['door_edge'])
        cabin = by_code.get(f'{code}_1')
        if cabin:
            cabins[code] = front_first(cabin['geometry'], p['door_edge'])
    if GROUND_LIFT in shafts and PLATFORM_LIFT in cabins and GROUND_LIFT not in cabins:
        cabins[GROUND_LIFT] = scaled_cabin(cabins[PLATFORM_LIFT], shafts[PLATFORM_LIFT], shafts[GROUND_LIFT])

    for code, shaft in shafts.items():
        feature = by_code[code]
        p = feature['properties']
        levels = [level.strip().replace('GROUND', 'G') for level in p['served_floors'].split(',')]
        elevations = {levels[0]: p['z_from'], levels[-1]: p['z_to']}
        if 'B2' in levels:
            elevations['B2'] = p['z_b2_m']
        if not all(math.isfinite(elevations[level]) for level in levels):
            raise ValueError(f'{code} requires a finite model elevation at each stop')
        ordered = sorted(levels, key=elevations.__getitem__)
        inner = inset(shaft, SHAFT_WALL_THICKNESS_M)
        center = p.get('door_center_fraction')
        if center is None:
            center = 0.5
        width = p['door_width_m']
        has_roof = code != PLATFORM_LIFT
        landing_tops = dict.fromkeys(levels, LANDING_HEIGHT_M)

        for level in levels:
            landing_shaft = shaft
            landing_inner = inner
            if level == 'G' and 'door_edge_g' in p:
                landing_shaft = front_first(feature['geometry'], p['door_edge_g'])
                landing_inner = inset(landing_shaft, SHAFT_WALL_THICKNESS_M)
            _, lintel = opening(landing_shaft, landing_inner, center, width)
            left_frame, right_frame = landing_jambs(landing_shaft, landing_inner, lintel)
            a, b, d, c = lintel
            # Recess both panels within the jamb and leave a seam between them.
            leaf_front = [interpolate(a, c, 0.10), interpolate(b, d, 0.10)]
            leaf_back = [interpolate(a, c, 0.45), interpolate(b, d, 0.45)]
            leaves = [polygon([interpolate(*leaf_front, lo), interpolate(*leaf_front, hi),
                               interpolate(*leaf_back, hi), interpolate(*leaf_back, lo)])
                      for lo, hi in ((0.005, 0.493), (0.507, 0.995))]
            parts = [
                ('frame', 'ELEVATOR_FRAME', left_frame, 0, LANDING_HEIGHT_M),
                ('frame-right', 'ELEVATOR_FRAME', right_frame, 0, LANDING_HEIGHT_M),
                ('lintel', 'ELEVATOR_FRAME', polygon(lintel), DOOR_HEIGHT_M, LANDING_HEIGHT_M),
                *[(f'door-{i}', 'ELEVATOR_DOOR', leaf, 0, DOOR_HEIGHT_M) for i, leaf in enumerate(leaves)],
            ]
            if has_roof and level in ('G', 'B1'):
                roof = entrance_roof(landing_shaft, covers_shaft=(level == 'G'))
                parts.append(('entry-roof', 'ELEVATOR_FRAME', roof, LANDING_HEIGHT_M,
                              LANDING_HEIGHT_M + ROOF_THICKNESS_M))
            if level == 'B1' and code in cabins:
                cabin = cabins[code]
                # Project the shaft doorway centre onto the cabin face.
                midpoint = interpolate(*shaft[:2], center)
                x, y = cabin[0]
                dx, dy = cabin[1][0] - x, cabin[1][1] - y
                cabin_center = ((midpoint[0] - x) * dx + (midpoint[1] - y) * dy) / (dx * dx + dy * dy)
                walls, header = opening(cabin, inset(cabin, 0.08), cabin_center, width)
                cabin_parts = [
                    ('cabin-floor', 'ELEVATOR_CABIN', polygon(cabin), 0, 0.04),
                    ('cabin-walls', 'ELEVATOR_CABIN', walls, 0.04, 2.92),
                    ('cabin-header', 'ELEVATOR_CABIN', polygon(header), DOOR_HEIGHT_M, 2.92),
                ]
                if has_roof:
                    cabin_parts.append(('cabin-roof', 'ELEVATOR_CABIN', polygon(cabin), 2.92, LANDING_HEIGHT_M))
                landing_tops[level] = max(top for _, _, _, _, top in cabin_parts)
                parts.extend(cabin_parts)
            for name, kind, footprint, bottom, top in parts:
                z = elevations[level]
                yield f'{code}/{level}/{name}', kind, footprint, level, z, bottom, level, z, top

        for lower, upper in zip(ordered, ordered[1:]):
            yield (f'{code}/{lower}/{upper}/shaft', 'ELEVATOR_SHAFT', polygon(shaft, inner[::-1]),
                   lower, elevations[lower], landing_tops[lower], upper, elevations[upper], 0)
