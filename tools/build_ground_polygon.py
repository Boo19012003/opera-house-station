"""Draw a schematic ground surface from the modeled station exits."""
import json
import math

from shapely.geometry import LineString, Point, box, mapping, shape
from shapely.ops import nearest_points, unary_union

from data_paths import data_path

GROUND_Z_M = 0.0
B1_Z_M = -8.7
PORTAL_MARGIN_M = 2.0
BRANCH_WIDTH_M = 5.0


def features(name):
    path = data_path(f'b1/{name}')
    return [f for f in json.loads(path.read_text(encoding='utf-8-sig'))['features']
            if f['geometry'] and f['geometry'].get('coordinates')]


def link_to_surface(point, surface):
    if surface.covers(point):
        return point.buffer(BRANCH_WIDTH_M / 2, cap_style='square')
    nearest = nearest_points(point, surface)[1]
    return LineString([point, nearest]).buffer(BRANCH_WIDTH_M / 2, cap_style='square', join_style='mitre')


def ground_polygon():
    portals = {}
    openings = []
    for feature in features('b1_stairn.geojson'):
        p = feature['properties']
        if (p.get('part_type') == 'FLIGHT' and p.get('z_end_b1_m') is not None
                and math.isclose(B1_Z_M + p['z_end_b1_m'], GROUND_Z_M)):
            portals[int(p['entrance_no'])] = Point(*map(float, p['end_xy_m'].split(',')))
            openings.append(shape(feature['geometry']))
    # The upper escalator marks the location of entrance 1 even though its model ends above G.
    for feature in features('b1_escalators.geojson'):
        p = feature['properties']
        if p.get('part_type') == 'FLIGHT' and p.get('floor_to') in ('GROUND', 'G'):
            portals[int(p['entrance_no'])] = Point(*map(float, p['end_xy_m'].split(',')))
            openings.append(shape(feature['geometry']))

    concourses = {f['properties']['space_id']: shape(f['geometry']) for f in features('b1_walkable.geojson')}
    min_x, _, max_x, _ = concourses['B1_PAID_001'].bounds
    mid_x = (min_x + max_x) / 2
    hall = unary_union([concourses['B1_PAID_001'], concourses['B1_UNPAID_001']])
    _, min_y, _, max_y = hall.bounds
    section = hall.intersection(LineString([(mid_x, min_y - 1), (mid_x, max_y + 1)]))
    if section.is_empty:
        raise ValueError('Could not estimate the central station width from the B1 plan')
    _, south, _, north = section.bounds
    # Entrance 4 is on a side branch of the schematic surface.
    central_x = [point.x for entrance, point in portals.items() if entrance != 4]
    spine = box(min(central_x) - PORTAL_MARGIN_M, south, max(central_x) + PORTAL_MARGIN_M, north)
    surfaces = [spine, *(link_to_surface(point, spine) for point in portals.values())]

    for feature in features('b1_elevators.geojson'):
        p = feature['properties']
        if p.get('floor_to') in ('GROUND', 'G') and p.get('z_to') == GROUND_Z_M:
            shaft = shape(feature['geometry'])
            openings.append(shaft)
            entrance = portals.get(int(p.get('entrance_no') or 0), spine)
            surfaces.append(link_to_surface(shaft.centroid, entrance))

    envelopes = [opening.buffer(PORTAL_MARGIN_M, join_style='mitre') for opening in openings]
    ground = unary_union([*surfaces, *envelopes]).difference(unary_union(openings))
    if ground.geom_type != 'Polygon' or ground.is_empty or not ground.is_valid:
        raise ValueError('The modeled entrances do not produce a single valid ground polygon')
    return ground, sorted(portals), len(openings)


def main():
    ground, entrances, opening_count = ground_polygon()
    output = data_path('g/g_walkable.geojson')
    output.parent.mkdir(parents=True, exist_ok=True)
    document = {'type': 'FeatureCollection', 'name': 'g_walkable', 'features': [{
        'type': 'Feature',
        'properties': {
            'space_id': 'G_GROUND_MODEL', 'floor_id': 'G', 'name': 'Mặt đất sơ bộ',
            'space_type': 'other', 'fare_zone': 'PUBLIC', 'floor_z_m': GROUND_Z_M,
            'confidence': 'approximate', 'entrances': entrances, 'opening_count': opening_count,
            'source': 'B1 stairs, escalator and elevator footprints, with a schematic ground envelope',
        },
        'geometry': mapping(ground),
    }]}
    output.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(f'Wrote {output} ({ground.area:,.1f} m2, {len(ground.interiors)} openings)')


if __name__ == '__main__':
    main()
