"""Regression coverage for routine edits to QGIS exports."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
LAYERS = (
    'b1_walkable.geojson', 'b1_walls.geojson', 'b1_pillar.geojson', 'b1_railling.geojson',
    'b1_stairn.geojson', 'b1_escalators.geojson', 'b1_elevators.geojson',
    'b1_fare_gate.geojson', 'b1_ticket_machines.geojson', 'b1_facilities.geojson',
)


def write_layer(workspace, filename, features, *, floor='b1'):
    (workspace / 'data' / floor / filename).write_text(json.dumps({
        'type': 'FeatureCollection', 'features': features,
    }), encoding='utf-8')


def rectangle(x, width=1):
    return [[[x, 0], [x + width, 0], [x + width, 1], [x, 1], [x, 0]]]


def feature(properties, coordinates, geometry_type='Polygon'):
    return {'type': 'Feature', 'properties': properties,
            'geometry': {'type': geometry_type, 'coordinates': coordinates}}


def make_workspace(tmp_path):
    for directory in ('tools', 'data/b1', 'data/b2', 'data/g', 'data/sql', 'data/viewer'):
        (tmp_path / directory).mkdir(parents=True)
    for filename in ('export_b1_sql.py', 'b1_elevators.py', 'b1_fare_gates.py', 'data_paths.py'):
        shutil.copyfile(ROOT / 'tools' / filename, tmp_path / 'tools' / filename)
    for layer in LAYERS:
        write_layer(tmp_path, layer, [])
    write_layer(tmp_path, 'ground.geojson', [], floor='g')
    write_layer(tmp_path, 'ground_entrance_canopy.geojson', [], floor='g')
    write_layer(tmp_path, 'ground_entrance_04.geojson', [], floor='g')
    write_layer(tmp_path, 'b1_floor.geojson', [])
    for filename in ('b2_walkable.geojson', 'b2_floor.geojson', 'b2_st1_lobby.geojson',
                     'b1_b2_stairs.geojson', 'b1_b2_escalators.geojson'):
        write_layer(tmp_path, filename, [], floor='b2')


def export(workspace):
    result = subprocess.run([sys.executable, 'tools/export_b1_sql.py'], cwd=workspace,
                            capture_output=True, text=True, check=True)
    return (workspace / 'data/sql/07_import_b1_spaces.sql').read_text(encoding='utf-8'), result.stdout


def test_export_rejects_a_layer_linked_outside_data(tmp_path):
    make_workspace(tmp_path)
    layer_dir = tmp_path / 'data/b1'
    outside = tmp_path / 'outside'
    layer_dir.rename(outside)
    try:
        if os.name == 'nt':
            from _winapi import CreateJunction

            CreateJunction(str(outside), str(layer_dir))
        else:
            layer_dir.symlink_to(outside, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip('This environment cannot create symbolic links')

    result = subprocess.run([sys.executable, 'tools/export_b1_sql.py'], cwd=tmp_path,
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert 'must resolve inside' in result.stderr
    assert not (tmp_path / 'data/sql/07_import_b1_spaces.sql').exists()


def test_export_accepts_split_and_new_features(tmp_path):
    make_workspace(tmp_path)
    write_layer(tmp_path, 'b1_walkable.geojson', [
        feature({'space_id': ' b1_unpaid_001 '}, [rectangle(0, 4), rectangle(8)], 'MultiPolygon'),
        feature({'space_id': 'B1_UNPAID_001'}, rectangle(10)),
        feature({'space_id': 'B1_PAID_001'}, rectangle(12)),
        feature(None, rectangle(14)),
    ])
    walls = [
        feature({'fid': 16}, [rectangle(1), rectangle(3)], 'MultiPolygon'),
        feature({'fid': 16}, rectangle(5)),
        feature(None, [[[x, y, -8.7] for x, y in rectangle(7)[0][:-1]]]),
        feature({'fid': 16}, []),
    ]
    write_layer(tmp_path, 'b1_walls.geojson', walls)
    sql, _ = export(tmp_path)
    assert sql.count("SELECT l.id,'B1_PUBLIC_SCREENSHOT435','CONCOURSE','PUBLIC'") == 1
    assert len(re.findall(r"SELECT l\.id,'B1_PUBLIC_SCREENSHOT435_PART_[A-F0-9]+'", sql)) == 2
    assert re.search(r"SELECT l\.id,'B1_SPACE_[A-F0-9]+','OTHER','RESTRICTED'", sql)
    wall_rows = r"\('([0-9a-f-]+)'::uuid,'([^']+)'::json,'b1_walls\.geojson','WALL',"
    first = set(re.findall(wall_rows, sql))
    assert len(first) == 4 and len({row[0] for row in first}) == 4
    write_layer(tmp_path, 'b1_walls.geojson', list(reversed(walls)))
    assert set(re.findall(wall_rows, export(tmp_path)[0])) == first


def test_export_keeps_missing_invalid_and_draft_layers(tmp_path):
    make_workspace(tmp_path)
    (tmp_path / 'data/b1/b1_walls.geojson').write_text('{', encoding='utf-8')
    (tmp_path / 'data/b1/b1_elevators.geojson').unlink()
    write_layer(tmp_path, 'b1_railling.geojson', [feature(None, [])])
    write_layer(tmp_path, 'b1_ticket_machines.geojson', [feature({'machine_id': '1'}, rectangle(4))])
    write_layer(tmp_path, 'b1_pillar.geojson', [feature({}, rectangle(7))])
    sql, output = export(tmp_path)
    for filename in ('b1_walls.geojson', 'b1_railling.geojson', 'b1_elevators.geojson', 'b1_ticket_machines.geojson'):
        assert f'WARNING {filename}' in output
    sources = re.search(r'AND d.file_reference IN \(([^\n]+)\)', sql.split('), removed_obstacles AS (', 1)[1])[1]
    assert "'b1_pillar.geojson'" in sources and "'b1_stairn.geojson'" in sources
    assert not {'b1_walls.geojson', 'b1_railling.geojson', 'b1_ticket_machines.geojson'}.intersection(
        value.strip("'") for value in sources.split(','))
    assert "'b1_pillar.geojson','COLUMN',3" in sql


def test_export_keeps_railings_when_the_layer_contains_facilities(tmp_path):
    make_workspace(tmp_path)
    write_layer(tmp_path, 'b1_railling.geojson', [feature({'facility_id': 'B1_VEND_01'}, rectangle(1))])
    sql, output = export(tmp_path)
    assert "WARNING b1_railling.geojson: Found facility 'B1_VEND_01'" in output
    sources = sql.split('), removed_obstacles AS (', 1)[1].split(')', 1)[0]
    assert "'b1_railling.geojson'" not in sources
    assert "'b1_railling.geojson','RAILING'" not in sql


def test_export_reads_support_areas_from_a_space_only_wall_file(tmp_path):
    make_workspace(tmp_path)
    write_layer(tmp_path, 'b1_walls.geojson', [
        feature({'space_id': 'B1_UNPAID_001'}, rectangle(1)),
        feature({'space_id': 'Support_Infomation_1'}, [rectangle(4)], 'MultiPolygon'),
        feature({'space_id': 'support_informaion_2'}, rectangle(7)),
    ])
    sql, output = export(tmp_path)
    assert 'Existing database walls will be kept' in output
    assert "SELECT l.id,'B1_SUPPORT_INFORMATION_1','OTHER','STAFF'" in sql
    assert "SELECT l.id,'B1_SUPPORT_INFORMATION_2','OTHER','STAFF'" in sql
    assert "'b1_walls.geojson','WALL'" not in sql
    sources = re.search(r'AND d.file_reference IN \(([^\n]+)\)', sql.split('), removed_obstacles AS (', 1)[1])[1]
    assert "'b1_walls.geojson'" not in sources


def test_export_replaces_legacy_ground_and_preserves_its_opening(tmp_path):
    make_workspace(tmp_path)
    rings = rectangle(0, 5) + [[[1, 0.2], [2, 0.2], [2, 0.8], [1, 0.8], [1, 0.2]]]
    ground = feature({'fid': 1}, rings)
    write_layer(tmp_path, 'ground.geojson', [ground], floor='g')

    sql, _ = export(tmp_path)
    statement = sql[sql.index("SELECT l.id,'G_GROUND_MODEL','OTHER','PUBLIC'"):].split(';', 1)[0]
    footprint = re.search(r"ST_GeomFromGeoJSON\('([^']+)'::json\)", statement)[1]
    assert json.loads(footprint)['coordinates'] == rings
    assert "l.code='G' AND d.file_reference='ground.geojson'" in statement
    assert "l.code='G' AND legacy.file_reference='g_walkable.geojson'" in sql
    assert sql.index(statement) < sql.index('DELETE FROM spaces old')


def test_export_imports_b1_floor_as_a_half_metre_slab(tmp_path):
    make_workspace(tmp_path)
    rings = rectangle(0, 5)
    write_layer(tmp_path, 'b1_floor.geojson', [feature({}, rings)])
    write_layer(tmp_path, 'b1_foor.geojson', [feature({}, rectangle(10))])
    sql, _ = export(tmp_path)
    row = re.search(r"'([^']+)'::json,'b1_floor\.geojson','FLOOR_SLAB',0\.5,NULL::json", sql)
    assert json.loads(row[1])['coordinates'] == rings
    assert "COALESCE(l.floor_z_m,0)-CASE WHEN o.obstacle_type='FLOOR_SLAB' THEN o.height_m ELSE 0 END" in sql
    (tmp_path / 'data/b1/b1_floor.geojson').replace(tmp_path / 'data/b1/b1_foor.geojson')
    assert export(tmp_path)[0] == sql


def test_export_imports_b2_walkable_and_xyz_connectors(tmp_path):
    make_workspace(tmp_path)
    write_layer(tmp_path, 'b2_walkable.geojson', [feature({'fid': 1}, rectangle(0, 5))], floor='b2')
    common = {'floor_from': 'B1', 'floor_to': 'B2', 'render_mode': 'surface', 'connector_z_from': -8.7,
              'connector_z_to': -15.6, 'z_from': -8.7, 'z_to': -12.15}
    stair = [[0, 0, -8.7], [1, 0, -12.15], [1, 1, -12.15], [0, 1, -8.7], [0, 0, -8.7]]
    ramp = [[2, 0, -8.7], [4, 0, -15.6], [4, 1, -15.6], [2, 1, -8.7], [2, 0, -8.7]]
    write_layer(tmp_path, 'b1_b2_stairs.geojson', [
        feature({**common, 'part_id': 'STAIR_1', 'color': '#259E99'}, [stair]),
    ], floor='b2')
    write_layer(tmp_path, 'b1_b2_escalators.geojson', [
        feature({**common, 'part_id': 'ESC_1', 'color': '#4357AC', 'z_to': -15.6}, [ramp]),
    ], floor='b2')
    sql, _ = export(tmp_path)
    assert "SELECT l.id,'B2_WALKABLE','OTHER','RESTRICTED'" in sql
    assert "WHERE s.code='OPERA_HOUSE' AND l.code='B2' AND d.file_reference='b2_walkable.geojson'" in sql
    assert "l.code='B2' AND l.floor_z_m IS NULL" in sql
    stair_row = re.search(r"'([^']+)'::json,'b1_b2_stairs\.geojson'\)", sql)
    scaled = json.loads(stair_row[1])['coordinates'][0]
    assert [point[:2] for point in scaled] == [point[:2] for point in stair]
    assert [round(point[2], 8) for point in scaled] == [1, 0.5, 0.5, 1, 1]
    assert "ST_Translate(ST_Scale(ST_SetSRID(ST_GeomFromGeoJSON(p.surface_json),0),1,1,l.rise_m),0,0,l.floor_z_m)" in sql
    styles = json.loads((tmp_path / 'data/viewer/b1-b2-connectors.json').read_text(encoding='utf-8'))
    assert list(styles['b1_b2_stairs.geojson'].values()) == ['#259E99']
    assert list(styles['b1_b2_escalators.geojson'].values()) == ['#4357AC']


def test_export_keeps_b2_slab_opening_and_positions_lobby_parts(tmp_path):
    make_workspace(tmp_path)
    shell = rectangle(0, 5)[0]
    opening = [[1, 0.2], [1, 0.8], [4, 0.8], [4, 0.2], [1, 0.2]]
    write_layer(tmp_path, 'b2_floor.geojson', [feature({}, [shell, opening])], floor='b2')
    common = {'floor_id': 'B2'}
    slope = [[1, 0.2, -15.6], [1, 0.8, -15.6], [4, 0.8, -16.6], [4, 0.2, -16.6], [1, 0.2, -15.6]]
    write_layer(tmp_path, 'b2_st1_lobby.geojson', [
        feature({**common, 'render': False}, [shell]),
        feature({**common, 'part_id': 'rail', 'object_type': 'handrail',
                 'z_bottom': -14.75, 'z_top': -14.7}, rectangle(7)),
        feature({**common, 'part_id': 'down', 'object_type': 'stair_flight',
                 'z_bottom': -16.6, 'z_top': -15.6}, [slope]),
    ], floor='b2')
    sql, _ = export(tmp_path)
    slab = re.search(r"'([^']+)'::json,'b2_floor\.geojson','FLOOR_SLAB',0\.5,NULL::json,0", sql)
    assert json.loads(slab[1])['coordinates'] == [shell, opening]
    assert "'RAILING',0.05,NULL::json,0.85" in sql
    down = re.search(r"'STAIR_FOOTPRINT',0\.04,'([^']+)'::json,-1\.0", sql)
    assert [point[2] for point in json.loads(down[1])['coordinates'][0]] == [0, 0, -1, -1, 0]
    assert "WHERE s.code='OPERA_HOUSE' AND l.code='B2'\n), removed_obstacles AS (" in sql


def test_export_imports_a_combined_b2_lobby_with_reversed_connectors(tmp_path):
    make_workspace(tmp_path)
    common = {'floor_id': 'B2', 'space_id': 'B2_ST1_LOBBY', 'group_id': 'B2_ST1'}
    stair = [[0, 0, -15.6], [2, 0, -8.7], [2, 1, -8.7], [0, 1, -15.6], [0, 0, -15.6]]
    write_layer(tmp_path, 'b1_b2_stairs.geojson', [
        feature({**common, 'part_id': 'OPENING', 'object_type': 'stair_opening', 'render_mode': 'none'},
                rectangle(4)),
        feature({**common, 'part_id': 'FLOOR', 'object_type': 'lobby_floor', 'render_mode': 'surface'},
                rectangle(2)),
        feature({**common, 'part_id': 'UP', 'object_type': 'stair_flight', 'render_mode': 'surface',
                 'floor_from': 'B2', 'floor_to': 'B1', 'connector_z_from': -15.6, 'connector_z_to': -8.7,
                 'color': '#259E99'}, [stair]),
        feature({**common, 'part_id': 'BOTTOM', 'object_type': 'stair_landing', 'render_mode': 'surface',
                 'floor_from': 'B2', 'floor_to': 'B1', 'connector_z_from': -15.6, 'connector_z_to': -15.6,
                 'color': '#259E99'}, [[[x, y, -15.6] for x, y in rectangle(5)[0]]]),
        feature({**common, 'part_id': 'WALL', 'object_type': 'wall', 'render_mode': 'extrude',
                 'z_bottom': -15.6, 'z_top': -12.8}, rectangle(3)),
    ], floor='b2')
    sql, _ = export(tmp_path)
    surface = re.search(r"'([^']+)'::json,'b1_b2_stairs\.geojson'\)", sql)
    assert [p[2] for p in json.loads(surface[1])['coordinates'][0]] == [0, 1, 1, 0, 0]
    assert "'b1_b2_stairs.geojson','WALL',0.0,2.8" in sql
    assert "OR (d.file_reference='b2_st1_lobby.geojson'" in sql
    styles = json.loads((tmp_path / 'data/viewer/b1-b2-connectors.json').read_text(encoding='utf-8'))
    assert list(styles['b1_b2_stairs.geojson'].values()) == ['#259E99', '#259E99']


def test_export_uses_current_b2_lobby_objects_and_reference_points(tmp_path):
    make_workspace(tmp_path)
    outline = rectangle(0, 7)
    write_layer(tmp_path, 'b2_walkable.geojson', [feature({}, outline)], floor='b2')
    write_layer(tmp_path, 'b2_floor.geojson', [feature({}, outline)], floor='b2')
    write_layer(tmp_path, 'b2_pillar.geojson', [feature({
        'part_id': 'PILLAR', 'floor_id': 'B2', 'object_type': 'pillar', 'render_mode': 'extrude',
        'z_bottom': -15.6, 'z_top': -12.8, 'color': '#987256', 'opacity': 1,
    }, rectangle(3))], floor='b2')
    write_layer(tmp_path, 'b2_poi_access.geojson', [{
        'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [0.5, 0.5]},
        'properties': {'poi_id': 'POI', 'floor_id': 'B2', 'poi_type': 'elevator', 'name': 'EV1',
                       'z': -15.6, 'routing_ready': 0},
    }], floor='b2')
    xyz_floor = [[[x, y, -15.6] for x, y in rectangle(1)[0]]]
    slope = [[[2, 0, -15.6], [4, 0, -8.7], [4, 1, -8.7], [2, 1, -15.6], [2, 0, -15.6]]]
    write_layer(tmp_path, 'b2_st1_st2_lobby.geojson', [
        feature({'part_id': 'FLOOR', 'floor_id': 'B2', 'object_type': 'lobby_floor',
                 'render_mode': 'surface', 'color': '#D5E5EF'}, xyz_floor),
        feature({'part_id': 'UP', 'floor_id': 'B2', 'object_type': 'stair_flight', 'render_mode': 'surface',
                 'floor_from': 'B2', 'floor_to': 'B1', 'connector_z_from': -15.6, 'connector_z_to': -8.7,
                 'color': '#259E99'}, slope),
    ], floor='b2')

    sql, _ = export(tmp_path)
    assert "'b2_pillar.geojson','COLUMN',2.8,NULL::json,0.0" in sql
    assert "'b2_st1_st2_lobby.geojson','ENTRANCE_DECORATION',0.0,0.001" in sql
    assert "d.file_reference='b2_poi_access.geojson'" in sql
    assert "d.file_reference IN ('b2_st1_st2_lobby.geojson'," in sql
    styles = json.loads((tmp_path / 'data/viewer/b2-entities.json').read_text(encoding='utf-8'))
    assert {style['color'] for style in styles.values()} == {'#D5E5EF', '#987256'}


def test_export_encloses_the_b2_landing_and_keeps_its_shaft_segment(tmp_path):
    make_workspace(tmp_path)
    shaft = [[[0, 0], [3, 0], [3, 3], [0, 3], [0, 0]]]
    door = [[[0.9, 0.04, -15.6], [2.1, 0.04, -15.6], [2.1, 0.08, -15.6],
             [0.9, 0.08, -15.6], [0.9, 0.04, -15.6]]]
    write_layer(tmp_path, 'b1_elevators.geojson', [feature({
        'connector_id': 'B1_ELEV_B1_B4', 'floor_from': 'B1', 'served_floors': 'B1,B2,B4',
        'door_edge': 0, 'door_width_m': 0.84, 'z_from': -8.7, 'z_b2_m': -15.6, 'z_to': -27.8,
    }, shaft)])
    common = {'floor_id': 'B2', 'connector_id': 'EV1', 'z_bottom': -15.6, 'color': '#E0E2E3', 'opacity': 1}
    write_layer(tmp_path, 'b2_elevators.geojson', [
        feature({**common, 'part_id': 'SHAFT', 'object_type': 'elevator_footprint', 'render_mode': 'none'}, shaft),
        feature({**common, 'part_id': 'DOOR', 'object_type': 'elevator_door', 'render_mode': 'extrude',
                 'z_top': -13.5}, door),
    ], floor='b2')

    sql, _ = export(tmp_path)
    jambs = re.findall(r"'([^']+)'::json,'b2_elevators\.geojson','ELEVATOR_FRAME',3\.0,NULL::json,0\.0", sql)
    assert len(jambs) == 2
    left, right = [json.loads(footprint)['coordinates'][0] for footprint in jambs]
    assert max(x for x, _ in left) <= 0.9 + 1e-9 and min(x for x, _ in right) >= 2.1 - 1e-9
    assert all(0.55 < max(y for _, y in ring) < 0.57 for ring in (left, right))
    assert "'b2_elevators.geojson','ELEVATOR_FRAME',0.9,NULL::json,2.1" in sql
    assert "'b2_elevators.geojson','ELEVATOR_DOOR',2.1,NULL::json,0.0" in sql
    assert re.search(r"'ELEVATOR_SHAFT','[^']+'::json,'B2',-15.6,3.0,'B1',-8.7,0\)", sql)
    assert not re.search(r"'ELEVATOR_FRAME','[^']+'::json,'B2',-15.6,0,'B2'", sql)


def test_export_positions_b2_b4_stairs_separately_from_b1_b2(tmp_path):
    make_workspace(tmp_path)
    filename = 'b2_b4_stairs.geojson'
    shutil.copyfile(ROOT / 'data/b4' / filename, tmp_path / 'data/b2' / filename)
    sql, output = export(tmp_path)
    colors = json.loads((tmp_path / 'data/viewer/b1-b2-connectors.json').read_text(encoding='utf-8'))
    section = sql.split('-- Position normalized connector surfaces between B2 and B4.', 1)[1]
    surfaces = re.findall(r"'([^']+)'::json,'b2_b4_stairs\.geojson'\)", section)

    assert f'WARNING {filename}' not in output
    assert len(surfaces) == len(colors[filename]) == 14
    assert {point[2] for surface in surfaces for point in json.loads(surface)['coordinates'][0]} >= {0, 1}
    assert "adjacent.code='B4'" in section and 'COALESCE(adjacent.floor_z_m,-27.8)' in section
    assert "d.file_reference IN ('b2_b4_stairs.geojson')" in section


def test_export_imports_b4_layers_and_prefers_the_moved_connectors(tmp_path):
    make_workspace(tmp_path)
    b4 = tmp_path / 'data/b4'
    b4.mkdir()
    for name in ('floor.geojson', 'b4_walkable.geojson', 'b4_wall.geojson',
                 'b2_b4_escalators.geojson', 'b2_b4_stairs.geojson'):
        shutil.copyfile(ROOT / 'data/b4' / name, b4 / name)
    (tmp_path / 'data/b2/b2_b4_stairs.geojson').write_text('{', encoding='utf-8')

    sql, output = export(tmp_path)

    assert 'WARNING' not in output
    assert "SELECT l.id,'B4_WALKABLE','OTHER','RESTRICTED'" in sql
    assert "SET floor_z_m=-27.8, verification_status='INFERRED'" in sql
    assert "'floor.geojson','FLOOR_SLAB',0.5,NULL::json,0" in sql
    assert len(re.findall(r"'b4_wall\.geojson','WALL',2\.8,NULL::json,0\.0", sql)) == 5
    assert 'data/b4/b2_b4_stairs.geojson, feature #1' in sql
    section = sql.split('-- Position normalized connector surfaces between B2 and B4.', 1)[1]
    assert len(re.findall(r"::json,'b2_b4_escalators\.geojson'\)", section)) == 12


def test_export_uses_the_current_b1_escalator_elevations(tmp_path):
    make_workspace(tmp_path)
    filename = 'b1_escalators.geojson'
    shutil.copyfile(ROOT / 'data/b1' / filename, tmp_path / 'data/b1' / filename)

    sql, output = export(tmp_path)

    assert f'WARNING {filename}' not in output
    surfaces = re.findall(r"'b1_escalators\.geojson','STAIR_FOOTPRINT',0\.04,'([^']+)'::json", sql)
    elevations = [{round(point[2] - 8.7, 3) for point in json.loads(surface)['coordinates'][0]}
                  for surface in surfaces]
    assert elevations == [{-3.45, 0}, {-7.5, -3.45}, {-3.45}]


def test_export_rebases_b4_platform_details_and_keeps_copied_facility_parts(tmp_path):
    make_workspace(tmp_path)
    b4 = tmp_path / 'data/b4'
    b4.mkdir()
    for name in ('b4_facilities.geojson', 'b4_platform_doors.geojson', 'b4_tactile.geojson'):
        shutil.copyfile(ROOT / 'data/b4' / name, b4 / name)

    sql, output = export(tmp_path)
    styles = json.loads((tmp_path / 'data/viewer/b4-entities.json').read_text(encoding='utf-8'))

    assert 'WARNING' not in output
    assert len(styles) == 27
    assert len(re.findall(r"'b4_facilities\.geojson','FACILITY',", sql)) == 24
    assert "'b4_platform_doors.geojson','WALL',2.5,NULL::json,0.0" in sql
    assert sql.count("'b4_tactile.geojson','ENTRANCE_DECORATION',0.001,NULL::json,0.005") == 2


def test_export_uses_b2_elevator_parts_without_generating_extra_walls(tmp_path):
    make_workspace(tmp_path)
    filename = 'b2_elevators.geojson'
    shutil.copyfile(ROOT / 'data/b2' / filename, tmp_path / 'data/b2' / filename)

    sql, output = export(tmp_path)

    assert f'WARNING {filename}' not in output
    assert len(re.findall(r"::json,'b2_elevators\.geojson','ELEVATOR_(?:FRAME|DOOR)'", sql)) == 12
    assert "'b2_elevators.geojson','ELEVATOR_FRAME',0.15,NULL::json,2.65" in sql
    assert 'B2_EV1_SHAFT_REF' not in sql


def test_export_replaces_b4_landings_and_preserves_the_ev1_shaft(tmp_path):
    make_workspace(tmp_path)
    b4 = tmp_path / 'data/b4'
    b4.mkdir()
    filename = 'b4_elevator_walls.geojson'
    shutil.copyfile(ROOT / 'data/b4' / filename, b4 / filename)
    write_layer(tmp_path, 'b1_elevators.geojson', [feature({
        'connector_id': 'B1_ELEV_B1_B4', 'floor_from': 'B1', 'served_floors': 'B1,B2,B4',
        'door_edge': 0, 'door_width_m': 0.84, 'z_from': -8.7, 'z_b2_m': -15.6, 'z_to': -27.8,
    }, [[[0, 0], [3, 0], [3, 3], [0, 3], [0, 0]]])])

    sql, output = export(tmp_path)
    styles = json.loads((tmp_path / 'data/viewer/elevator-parts.json').read_text(encoding='utf-8'))

    assert f'WARNING {filename}' not in output
    assert len(styles[filename]) == 12
    assert len(re.findall(r"::json,'B4',-27\.8,[0-9.]+,'B4',-27\.8,[0-9.]+\)", sql)) == 12
    assert re.search(r"'ELEVATOR_SHAFT','[^']+'::json,'B4',-27.8,3.0,'B2',-15.6,0\)", sql)
    assert "d.file_reference IN ('b4_elevator_walls.geojson', 'b1_elevators.geojson') AND l.code='B4'" in sql
    assert "AND (d.file_reference<>'b1_elevators.geojson' OR old.obstacle_type<>'ELEVATOR_SHAFT')" in sql


def test_export_imports_modeled_elevator_parts_without_connector_ids(tmp_path):
    make_workspace(tmp_path)
    common = {'render_mode': 'extrude', 'color': '#80BCC9', 'opacity': 0.25, 'blocks_walkable': False}
    door = feature({**common, 'part_id': 'B1_DOOR', 'floor_id': 'B1', 'object_type': 'elevator_door',
                    'z_bottom': -8.7, 'z_top': -6.6}, rectangle(2))
    shaft = feature({**common, 'part_id': 'SHAFT', 'floor_id': 'SHAFT_B1_GF', 'object_type': 'elevator_shaft_wall',
                     'z_bottom': -5.9, 'z_top': 0}, rectangle(4))
    ev1_upper = feature({**common, 'part_id': 'EV1_UPPER', 'floor_id': 'SHAFT_B2_B1',
                         'object_type': 'elevator_shaft_wall', 'z_bottom': -12.8, 'z_top': -8.7}, rectangle(8))
    ev1_lower = feature({**common, 'part_id': 'EV1_LOWER', 'floor_id': 'SHAFT_B4_B2',
                         'object_type': 'elevator_shaft_wall', 'z_bottom': -25.0, 'z_top': -15.6}, rectangle(8))
    ground = feature({**common, 'part_id': 'GROUND_WALL', 'floor_id': 'GROUND', 'object_type': 'elevator_shaft_wall',
                      'z_bottom': 0, 'z_top': 2.8, 'blocks_walkable': True}, rectangle(6))
    write_layer(tmp_path, 'b1_elevators.geojson', [door, shaft, ev1_upper, ev1_lower])
    write_layer(tmp_path, 'ground_elevator_walls.geojson', [ground], floor='g')

    sql, output = export(tmp_path)

    assert 'WARNING b1_elevators.geojson' not in output
    assert 'WARNING ground_elevator_walls.geojson' not in output
    assert re.search(r"'ELEVATOR_SHAFT','[^']+'::json,'B1',-8.7,2.8,'G',0.0,0.0\)", sql)
    assert re.search(r"'ELEVATOR_SHAFT','[^']+'::json,'B2',-15.6,2.8,'B1',-8.7,0.0\)", sql)
    assert re.search(r"'ELEVATOR_SHAFT','[^']+'::json,'B4',-27.8,2.8,'B2',-15.6,0.0\)", sql)
    assert re.search(r"'ELEVATOR_FRAME','[^']+'::json,'G',0.0,0.0,'G',0.0,2.8\)", sql)
    assert "d.file_reference IN ('b1_elevators.geojson') AND l.code IN ('B1', 'B2', 'B4')" in sql
    assert "d.file_reference IN ('ground_elevator_walls.geojson', 'b1_elevators.geojson') AND l.code='G'" in sql
    door_id, geometry = re.search(
        r"\('([0-9a-f-]+)'::uuid,'ELEVATOR_DOOR','([^']+)'::json,'B1',-8.7,0.0,'B1',-8.7,2.1\)", sql
    ).groups()
    assert json.loads(geometry) == door['geometry']
    style_path = tmp_path / 'data/viewer/elevator-parts.json'
    styles = json.loads(style_path.read_text(encoding='utf-8'))
    assert styles['b1_elevators.geojson'][door_id] == {
        'color': '#80BCC9', 'opacity': 0.25, 'blocks_walkable': False,
    }

    write_layer(tmp_path, 'b1_elevators.geojson', [door, door])
    sql, output = export(tmp_path)
    assert 'WARNING b1_elevators.geojson' in output and 'expected a unique part_id' in output
    assert "d.file_reference IN ('b1_elevators.geojson')" not in sql
    assert json.loads(style_path.read_text(encoding='utf-8')) == styles


def test_export_labels_all_required_b2_polygons_in_the_import_preflight(tmp_path):
    make_workspace(tmp_path)
    zero_area = [[[0, 0], [1, 0], [2, 0], [0, 0]]]
    write_layer(tmp_path, 'b2_walkable.geojson', [
        feature({'part_id': 'B2_AREA'}, zero_area),
    ], floor='b2')
    write_layer(tmp_path, 'b2_esc1_esc2_lobby.geojson', [
        feature({'part_id': code, 'floor_id': 'B2', 'object_type': 'wall', 'render_mode': 'extrude',
                 'z_bottom': -15.6, 'z_top': -12.8, 'color': '#89949D'}, zero_area)
        for code in ('ESC1_WALL', 'ESC2_WALL')
    ], floor='b2')
    sources = {path: path.read_bytes() for path in (tmp_path / 'data/b2').glob('*.geojson')}

    sql, _ = export(tmp_path)

    preflight = sql.split('UPDATE data_sources', 1)[0]
    assert 'ST_IsValidDetail' in preflight
    assert 'DETAIL = issues' in preflight
    assert 'data/b2/b2_walkable.geojson, feature #1 (B2_AREA)' in preflight
    assert 'data/b2/b2_esc1_esc2_lobby.geojson, feature #1 (ESC1_WALL)' in preflight
    assert 'data/b2/b2_esc1_esc2_lobby.geojson, feature #2 (ESC2_WALL)' in preflight
    assert all(path.read_bytes() == original for path, original in sources.items())


def test_export_reports_each_unreadable_b2_layer_and_keeps_previous_sql(tmp_path):
    make_workspace(tmp_path)
    write_layer(tmp_path, 'b2_elevators.geojson', [
        feature({'part_id': 'EV1_BAD', 'floor_id': 'B2', 'object_type': 'unknown', 'render_mode': 'extrude'},
                rectangle(0)),
    ], floor='b2')
    write_layer(tmp_path, 'b2_walkable.geojson', [
        feature({'part_id': 'WRONG_FLOOR', 'floor_id': 'B1'}, rectangle(5)),
    ], floor='b2')
    output = tmp_path / 'data/sql/07_import_b1_spaces.sql'
    output.write_text('-- previous export\n', encoding='utf-8')

    result = subprocess.run([sys.executable, 'tools/export_b1_sql.py'], cwd=tmp_path,
                            capture_output=True, text=True)

    assert result.returncode != 0
    assert "feature #1 (EV1_BAD): unsupported object_type 'unknown'" in result.stdout
    assert "feature #1 (WRONG_FLOOR): expected floor_id 'B2', got 'B1'" in result.stdout
    assert output.read_text(encoding='utf-8') == '-- previous export\n'


def test_export_positions_canopy_and_exports_its_profile(tmp_path):
    make_workspace(tmp_path)
    footprint = rectangle(0, 5)
    write_layer(tmp_path, 'ground_entrance_canopy.geojson', [feature({
        'entrance_id': 'ENTRANCE_1', 'floor_id': 'GROUND', 'z_bottom': 0.2, 'z_top': 4.0,
        'roof_profile_xz': [[0, 3.8], [5, 1.65]], 'roof_thickness_m': 0.16,
        'plinth_height_m': 0.45, 'plinth_thickness_m': 0.14, 'glass_thickness_m': 0.025,
        'frame_width_m': 0.085,
    }, footprint)], floor='g')
    write_layer(tmp_path, 'b1_stairn.geojson', [feature({
        'part_type': 'FLIGHT', 'connector_id': 'STAIR_1', 'floor_from': 'B1',
        'z_start_b1_m': 7.2, 'z_end_b1_m': 8.7, 'start_xy_m': '2,0.5', 'end_xy_m': '5,0.5',
    }, footprint)])
    sql, _ = export(tmp_path)
    styles = json.loads((tmp_path / 'data/viewer/ground-canopies.json').read_text(encoding='utf-8'))
    [(part_id, style)] = styles.items()
    assert style['front_edge'] == 1
    assert style['roof_profile_xz'] == [[0, 3.8], [5, 1.65]]
    assert f"('{part_id}'::uuid," in sql
    assert "'ground_entrance_canopy.geojson','ENTRANCE_CANOPY',0.2,3.8" in sql
    assert "SELECT p.id,l.id,p.obstacle_type,p.footprint_geom,COALESCE(l.floor_z_m,0)+p.bottom_m" in sql


def test_export_imports_detailed_entrance_without_filling_the_opening(tmp_path):
    make_workspace(tmp_path)
    source = 'ground_entrance_04.geojson'
    opening = rectangle(2, 5)
    shared = {'entrance_id': 'ENTRANCE_04', 'floor_id': 'GROUND'}
    write_layer(tmp_path, source, [
        feature({**shared, 'part_id': 'OPENING', 'object_type': 'stair_opening', 'render': False}, opening),
        feature({**shared, 'part_id': 'SIGN', 'render_mode': 'extrude', 'color': '#233B76',
                 'z_bottom': 0.5, 'z_top': 0.875, 'label': 'Opera House · 4', 'text_color': '#FFFFFF',
                 'blocks_walkable': False}, rectangle(1)),
        feature({**shared, 'part_id': 'WALL', 'render_mode': 'extrude', 'color': '#C6B6A1',
                 'z_bottom': 0, 'z_top': 1.08, 'blocks_walkable': True}, rectangle(0)),
    ], floor='g')
    sql, _ = export(tmp_path)
    styles = json.loads((tmp_path / 'data/viewer/ground-entrance-parts.json').read_text(encoding='utf-8'))
    assert len(styles) == 2
    assert any(style.get('label') == 'Opera House · 4' and style.get('label_edge') == 1 for style in styles.values())
    assert "'ground_entrance_04.geojson','ENTRANCE_DECORATION',0.5,0.375" in sql
    assert "'ground_entrance_04.geojson','ENTRANCE_STRUCTURE',0.0,1.08" in sql
