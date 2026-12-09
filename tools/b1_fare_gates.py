"""Model a bank of fare gates from body axes and transverse lane lines."""
import math
from collections import defaultdict


SOURCE_FILE = 'b1_fare_gate.geojson'
BODY_LENGTH_M = 1.80
BODY_WIDTH_M = 0.25
BODY_HEIGHT_M = 1.00
STANDARD_LANE_M = 0.60
WIDE_LANE_M = 0.90
MARKER_HEIGHT_M = 0.015
MARKER_TYPES = {'entry': 'FARE_GATE_ENTRY', 'exit': 'FARE_GATE_EXIT'}
# Group 1's railing projects into the longer bodies on the public side.
RAILING_SETBACK_M = {'1': 0.14}


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def footprint(points):
    return {'type': 'Polygon', 'coordinates': [[*points, points[0]]]}


def contains(geometry, point):
    if geometry['type'] == 'MultiPolygon':
        return any(contains({'type': 'Polygon', 'coordinates': rings}, point) for rings in geometry['coordinates'])
    x, y = point
    crossings = 0
    for ring in geometry['coordinates']:
        for (ax, ay), (bx, by) in zip(ring, ring[1:]):
            if (ay > y) != (by > y) and x < ax + (bx - ax) * (y - ay) / (by - ay):
                crossings += 1
    return crossings % 2 == 1


def bank_positions(centers, lanes):
    positions = centers.copy()
    for start in sorted(lanes):
        if start - 1 in lanes:
            continue
        end = start
        distances = [0]
        while end in lanes:
            width, _, _ = lanes[end]
            distances.append(distances[-1] + width + BODY_WIDTH_M)
            end += 1
        # Keep the outer bodies fixed when the bank borders an unmarked gap.
        if start == 0 and end < len(centers) - 1:
            anchor = centers[start]
        elif start > 0 and end == len(centers) - 1:
            anchor = centers[end] - distances[-1]
        else:
            anchor = (centers[start] + centers[end] - distances[-1]) / 2
        positions[start:end + 1] = [anchor + distance for distance in distances]
    return positions


def fare_gate_parts(features, paid, public):
    groups = defaultdict(lambda: ([], []))
    for feature in features:
        p, geometry = feature['properties'], feature['geometry']
        if geometry is None or geometry.get('coordinates') == []:
            continue
        gate_id, direction = p.get('gate_id'), p.get('direction')
        points = geometry['coordinates'] if geometry and geometry['type'] == 'LineString' else []
        if len(points) < 2 or points[0] == points[-1]:
            raise ValueError('Each fare gate body or lane needs a nonzero LineString')
        endpoints = (points[0][:2], points[-1][:2])
        bodies, lines = groups[p['group_id']]
        if gate_id:
            bodies.append((gate_id, *endpoints))
        elif direction in MARKER_TYPES:
            lines.append((direction, *endpoints))
        else:
            raise ValueError('Fare gate features need either a gate_id or an entry/exit direction')

    for group, (bodies, lines) in groups.items():
        if not bodies or len({code for code, _, _ in bodies}) != len(bodies):
            raise ValueError(f'Fare gate group {group} needs unique body IDs')
        _, a, b = min(bodies)
        length = math.dist(a, b)
        along = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        across = (-along[1], along[0])

        def world(u, v):
            return (along[0] * u + across[0] * v, along[1] * u + across[1] * v)

        gates = []
        for code, a, b in bodies:
            midpoint = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            gates.append((dot(midpoint, across), dot(midpoint, along), code))
        gates.sort()
        centers = [v for v, _, _ in gates]
        lanes = {}
        normal_span = STANDARD_LANE_M + BODY_WIDTH_M
        wide_span = WIDE_LANE_M + BODY_WIDTH_M
        for direction, a, b in lines:
            v_a, v_b = sorted((dot(a, across), dot(b, across)))
            left = min(range(len(gates)), key=lambda i: abs(v_a - centers[i]))
            right = min(range(len(gates)), key=lambda i: abs(v_b - centers[i]))
            if right != left + 1 or left in lanes:
                raise ValueError(f'Each fare gate lane in group {group} needs two adjacent bodies and a unique direction')
            drawn_span = v_b - v_a
            width = WIDE_LANE_M if abs(drawn_span - wide_span) < abs(drawn_span - normal_span) else STANDARD_LANE_M
            lanes[left] = (width, direction, (dot(a, along) + dot(b, along)) / 2)

        positions = bank_positions(centers, lanes)
        if any(b - a < BODY_WIDTH_M for a, b in zip(positions, positions[1:])):
            raise ValueError(f'There is insufficient room for the fare gate lanes in group {group}')
        setback = RAILING_SETBACK_M.get(str(group), 0)
        body_shift = 0
        for left, (_, direction, u) in sorted(lanes.items()):
            v = (positions[left] + positions[left + 1]) / 2
            plus, minus = world(u + 0.45, v), world(u - 0.45, v)
            if contains(paid, plus) and contains(public, minus):
                toward_paid = 1
            elif contains(paid, minus) and contains(public, plus):
                toward_paid = -1
            else:
                raise ValueError(f'Fare gate group {group} must sit between the paid and public areas')
            body_shift = toward_paid * setback
            sign = toward_paid if direction == 'entry' else -toward_paid
            ring = [world(u + sign * du, v + dv) for du, dv in
                    [(-0.34, -0.06), (0.04, -0.06), (0.04, -0.14), (0.34, 0),
                     (0.04, 0.14), (0.04, 0.06), (-0.34, 0.06)]]
            yield (f'{group}/lane/{gates[left][2]}/{gates[left + 1][2]}',
                   MARKER_TYPES[direction], footprint(ring), MARKER_HEIGHT_M)

        for v, (_, u, code) in zip(positions, gates):
            half_length, half_width = BODY_LENGTH_M / 2, BODY_WIDTH_M / 2
            ring = [world(u + body_shift + du, v + dv) for du, dv in
                    [(-half_length, -half_width), (half_length, -half_width),
                     (half_length, half_width), (-half_length, half_width)]]
            yield f'{group}/body/{code}', 'FARE_GATE_BODY', footprint(ring), BODY_HEIGHT_M
