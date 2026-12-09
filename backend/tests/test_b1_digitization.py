"""Geometry QA that needs only shapely and local JSON (no database)."""
import json
import re
import uuid
from collections import Counter
from pathlib import Path
import pytest

shapely = pytest.importorskip('shapely')
from shapely.geometry import Polygon, shape

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'data' / 'b1'
SCREENSHOT_OUTPUT = ROOT / 'data' / 'b1_digitized'


def read_screenshot_output(filename):
    path = SCREENSHOT_OUTPUT / filename
    if not path.is_file():
        pytest.skip('Screenshot review outputs can be regenerated with tools/digitize_b1_screenshot.py')
    return json.loads(path.read_text(encoding='utf-8'))


def load():
    payload=read_screenshot_output('b1_geometry_screenshot435.json')
    spaces={a['fare_zone']:Polygon(a['rings'][0],a['rings'][1:]) for a in payload['spaces']}
    return payload,spaces


def test_two_zones_only():
    payload,spaces=load()
    assert payload['station_code']=='OPERA_HOUSE' and payload['level_code']=='B1'
    assert set(spaces)=={'PUBLIC','PAID'}
    assert payload['obstacles']==[]  # column heights have not been invented


def test_valid_nonoverlapping_zones():
    _,s=load()
    assert all(p.is_valid and p.area>0 for p in s.values())
    assert s['PUBLIC'].intersection(s['PAID']).area < .001


def test_preserves_column_exclusions():
    _,s=load()
    assert len(s['PUBLIC'].interiors)==11
    assert len(s['PAID'].interiors)==0


def test_metrics_match_geojson():
    _,s=load()
    geo=read_screenshot_output('b1_walkable_review.geojson')
    assert len(geo['features'])==2
    for f in geo['features']:
        p=shape(f['geometry'])
        assert abs(p.area-s[f['properties']['fare_zone']].area)<.001


def test_source_not_claimed_as_brep_or_cad():
    report=read_screenshot_output('b1_digitization_metrics.json')
    assert 'NOT WGS84' in report['coordinate_reference']
    assert 'PRELIMINARY' in report['status']
    assert 'no gate edges inferred' in report['status']


def test_b1_import_uses_qgis_coordinates_and_updates_existing_spaces():
    payload = json.loads((DATA / 'b1_walkable.geojson').read_text(encoding='utf-8-sig'))
    source = {feature['properties']['space_id']: feature['geometry'] for feature in payload['features']}
    sql = (ROOT / 'data/sql/07_import_b1_spaces.sql').read_text(encoding='utf-8')
    imports = re.findall(
        r"SELECT l\.id,'([^']+)','CONCOURSE','([^']+)',\s*"
        r"ST_SetSRID\(ST_GeomFromGeoJSON\('([^']+)'::json\),0\)",
        sql,
    )
    expected = {
        'B1_PUBLIC_SCREENSHOT435': ('B1_UNPAID_001', 'PUBLIC'),
        'B1_PAID_SCREENSHOT435': ('B1_PAID_001', 'PAID'),
    }
    assert len(imports) == len(expected)
    assert {code for code, _, _ in imports} == expected.keys()

    polygons = {}
    for code, fare_zone, geometry_json in imports:
        source_id, expected_zone = expected[code]
        assert fare_zone == expected_zone
        geometry = json.loads(geometry_json)
        assert geometry['coordinates'] == source[source_id]['coordinates'][0]
        polygon = shape(geometry)
        assert polygon.geom_type == 'Polygon' and polygon.is_valid and polygon.area > 0
        polygons[fare_zone] = polygon

    assert polygons['PUBLIC'].intersection(polygons['PAID']).area == 0


def test_b1_import_preserves_distinct_ticket_machine_footprints():
    filename = 'b1_ticket_machines.geojson'
    layer = json.loads((DATA / filename).read_text(encoding='utf-8-sig'))
    expected = set()
    for feature in layer['features']:
        if not feature['geometry'] or not feature['geometry']['coordinates']:
            continue
        footprint = shape(feature['geometry'])
        if footprint.geom_type == 'MultiPolygon':
            assert len(footprint.geoms) == 1
            footprint = footprint.geoms[0]
        expected.add((footprint.normalize().wkb, feature['properties']['height_m']))

    sql = (ROOT / 'data/sql/07_import_b1_spaces.sql').read_text(encoding='utf-8')
    rows = re.findall(
        r"\('([0-9a-f-]+)'::uuid,'([^']+)'::json,'b1_ticket_machines\.geojson','TICKET_MACHINE',([\d.]+),NULL::json\)",
        sql,
    )
    assert len(rows) == len({row[0] for row in rows}) == len(expected)
    assert {(shape(json.loads(geometry)).normalize().wkb, float(height)) for _, geometry, height in rows} == expected


def test_b1_import_accepts_additional_walkable_spaces():
    layer = json.loads((DATA / 'b1_walkable.geojson').read_text(encoding='utf-8-sig'))
    main_spaces = {'B1_UNPAID_001', 'B1_PAID_001'}
    additional = {f['properties']['space_id']: shape(f['geometry']) for f in layer['features']
                  if f['geometry'] and f['geometry']['coordinates'] and f['properties']['space_id'] not in main_spaces}
    sql = (ROOT / 'data/sql/07_import_b1_spaces.sql').read_text(encoding='utf-8')
    inserts = re.findall(
        r"SELECT l\.id,'(B1_(?:UNPAID|PAID)_\d+)','[^']+','(PUBLIC|PAID)',\s*"
        r"ST_SetSRID\(ST_GeomFromGeoJSON\('([^']+)'::json\),0\),'UNKNOWN',d\.id", sql,
    )
    assert len(inserts) == len(additional)
    for code, fare_zone, geometry in inserts:
        assert fare_zone == ('PUBLIC' if code.startswith('B1_UNPAID_') else 'PAID')
        assert shape(json.loads(geometry)).equals(additional[code])


@pytest.mark.parametrize(('filename', 'obstacle_type', 'expected_height'), [
    ('b1_walls.geojson', 'WALL', 3),
    ('b1_pillar.geojson', 'COLUMN', 3),
    ('b1_railling.geojson', 'RAILING', 1.5),
    ('b1_stairn.geojson', 'STAIR_FOOTPRINT', 0.04),
])
def test_b1_import_includes_each_obstacle_at_the_layer_height(filename, obstacle_type, expected_height):
    layer = json.loads((DATA / filename).read_text(encoding='utf-8-sig'))
    features = [feature for feature in layer['features'] if feature['geometry'] and feature['geometry']['coordinates']]
    if filename == 'b1_walls.geojson':
        features = [f for f in features if not f['properties'].get('space_id') or f['properties'].get('wall_id')]
    if obstacle_type == 'STAIR_FOOTPRINT':
        modeled_stairs = {f'B1_STAIR_{number:02d}' for number in (2, 3, 4, 5)}
        features = [feature for feature in features if not (
            feature['properties']['connector_id'] in modeled_stairs and feature['properties']['part_type'] == 'FOOTPRINT'
        )]
    sql = (ROOT / 'data/sql/07_import_b1_spaces.sql').read_text(encoding='utf-8')
    rows = re.findall(
        r"\('([0-9a-f-]+)'::uuid,'([^']+)'::json,'([^']+)','([^']+)',(\d+(?:\.\d+)?),(NULL|'[^']+')::json\)", sql
    )
    obstacles = [(obstacle_id, geometry, kind, height) for obstacle_id, geometry, source, kind, height, _
                 in rows if source == filename]
    assert len({row[0] for row in rows}) == len(rows)
    gate_railings = {json.dumps(f['geometry'], sort_keys=True) for f in features
                     if obstacle_type == 'RAILING' and f['properties'].get('wall_id') in {'railling_gate_1', 'railling_gate_2'}}
    for _, geometry, kind, height in obstacles:
        target = 1.0 if json.dumps(json.loads(geometry), sort_keys=True) in gate_railings else expected_height
        assert kind == obstacle_type and float(height) == target
    actual = {obstacle_id: json.loads(geometry) for obstacle_id, geometry, _, _ in obstacles}
    expected = {}
    fid_counts = Counter(feature['properties'].get('fid') for feature in features)
    footprints_with_fallback_id = set()
    for feature in features:
        fid = feature['properties'].get('fid')
        if fid is None or fid_counts[fid] > 1:
            footprints_with_fallback_id.add(json.dumps(feature['geometry'], sort_keys=True))
            continue
        id_source = filename
        if obstacle_type == 'RAILING' and fid in {18, 21, 23, 28}:
            id_source = 'b1_walls.geojson'
        obstacle_id = str(uuid.uuid5(
            uuid.NAMESPACE_URL,
            f'metro-navigation/OPERA_HOUSE/B1/{id_source}/{fid}',
        ))
        expected[obstacle_id] = feature['geometry']
    assert {obstacle_id: actual[obstacle_id] for obstacle_id in expected} == expected
    imported_with_fallback_id = [json.dumps(geometry, sort_keys=True) for obstacle_id, geometry in actual.items()
                                 if obstacle_id not in expected]
    assert sorted(imported_with_fallback_id) == sorted(footprints_with_fallback_id)
    polygons = [shape(geometry) for geometry in actual.values()]
    assert all(polygon.is_valid and polygon.area > 0 for polygon in polygons)
    assert 'COALESCE(l.floor_z_m,0),o.height_m,d.id' in sql

    if obstacle_type == 'STAIR_FOOTPRINT':
        surfaces = {obstacle_id: json.loads(surface[1:-1]) for obstacle_id, _, source, _, _, surface
                    in rows if source == filename and surface != 'NULL'}
        sections = {code: [] for code in modeled_stairs}
        for feature in features:
            p = feature['properties']
            if p['connector_id'] not in modeled_stairs:
                continue
            obstacle_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f'metro-navigation/OPERA_HOUSE/B1/{filename}/{p["fid"]}'))
            ring = surfaces[obstacle_id]['coordinates'][0]
            assert [point[:2] for point in ring] == feature['geometry']['coordinates'][0]
            if p['part_type'] == 'FLIGHT':
                assert [point[2] for point in ring] == [p['z_start_b1_m']] * 2 + [p['z_end_b1_m']] * 2 + [p['z_start_b1_m']]
            else:
                assert {point[2] for point in ring} == {p['z_start_b1_m']}
            sections[p['connector_id']].append((p['part_order'], ring))
        for code, count in [('B1_STAIR_02', 5), ('B1_STAIR_03', 5), ('B1_STAIR_04', 8), ('B1_STAIR_05', 5)]:
            ordered = [ring for _, ring in sorted(sections[code])]
            assert len(ordered) == count
            for previous, current in zip(ordered, ordered[1:]):
                shared = set(map(tuple, previous)).intersection(map(tuple, current))
                assert len(shared) == 2
