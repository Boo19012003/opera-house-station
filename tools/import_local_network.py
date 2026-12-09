"""Import verified navigation nodes/edges using stable (station-scoped) UUIDs.

JSON structure:
 nodes: [{"code":"N1","level_code":"B1","space_code":"CORR1", "xyz":[0,0,-8.5],"node_type":"WAYPOINT"}]
 edges: [{"code":"E12","from":"N1","to":"N2", "edge_type":"WALK",
          "xyz_path":[[0,0,-8.5],[4,0,-8.5]], "operational_status":"OPEN",
          "costs":{"DEFAULT":12.5,"STEP_FREE":12.5}}]
 connectors: [{"code":"STAIR1","connector_type":"STAIRS","operational_status":"OPEN"}]

Missing profile cost means FORBIDDEN (the edge is not selected) until evidence exists.
This tool must be used with reviewed data; it does not certify access safety.
"""
import json
import math
import os
import sys
import uuid

import psycopg

from data_paths import DataPathError, input_path

NS=uuid.UUID('f5eacefd-0b3f-4e9b-9914-60d2e18a6a1a')

def key(kind,station,code): return uuid.uuid5(NS,':'.join([kind,station,code]))

def xyz_wkt(points):
    if len(points)<2: raise ValueError('Edge needs >=2 XYZ points')
    arr=[]
    for point in points:
        if len(point)!=3: raise ValueError('XYZ points have exactly 3 coordinates')
        p=[float(i) for i in point]
        if any(not math.isfinite(v) for v in p): raise ValueError('Nonfinite XYZ')
        arr.append(' '.join(f'{v:.9f}' for v in p))
    return 'LINESTRING Z ('+','.join(arr)+')'


def import_data(filename):
    obj=json.loads(input_path(filename).read_text(encoding='utf-8-sig'))
    station_code=obj['station_code']
    url=os.getenv('DATABASE_URL')
    cfg=({"conninfo":url} if url else {
        "host":os.getenv('PGHOST','localhost'),
        "port":int(os.getenv('PGPORT','5432')),
        "dbname":os.getenv('PGDATABASE','metro'),
        "user":os.getenv('PGUSER','metro'),
        "password":os.getenv('PGPASSWORD',os.getenv('POSTGRES_PASSWORD','metro_local_dev_only'))})
    with psycopg.connect(**cfg) as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT id FROM stations WHERE code=%s',(station_code,))
            row=cur.fetchone()
            if row is None: raise ValueError('Station not found')
            station_id=row[0]
            cur.execute('SELECT id FROM data_sources WHERE file_reference=%s',(obj['source_file_reference'],))
            row=cur.fetchone()
            if row is None: raise ValueError('Source file not registered')
            source_id=row[0]
            for c in obj.get('connectors',[]):
                cid=key('connector',station_code,c['code'])
                cur.execute('''INSERT INTO vertical_connectors(id,station_id,code,connector_type,width_m,operational_status,source_id)
                   VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET
                   connector_type=EXCLUDED.connector_type,width_m=EXCLUDED.width_m,
                   operational_status=EXCLUDED.operational_status,source_id=EXCLUDED.source_id''',
                   (cid,station_id,c['code'],c['connector_type'],c.get('width_m'),
                    c.get('operational_status','UNKNOWN'),source_id))
            for n in obj.get('nodes',[]):
                nid=key('node',station_code,n['code'])
                cur.execute('''SELECT sp.id FROM spaces sp JOIN levels l ON l.id=sp.level_id
                   WHERE l.station_id=%s AND l.code=%s AND sp.code=%s''',
                   (station_id,n['level_code'],n['space_code']))
                row=cur.fetchone()
                if row is None: raise ValueError(f"Unknown space for {n['code']}")
                geom='POINT Z ('+' '.join(str(float(v)) for v in n['xyz'])+')'
                cur.execute('''INSERT INTO nav_nodes(id,space_id,code,node_type,geom,source_id)
                   VALUES (%s,%s,%s,%s,ST_GeomFromText(%s,0),%s)
                   ON CONFLICT(id) DO UPDATE SET space_id=EXCLUDED.space_id,code=EXCLUDED.code,
                   node_type=EXCLUDED.node_type,geom=EXCLUDED.geom,source_id=EXCLUDED.source_id''',
                   (nid,row[0],n['code'],n.get('node_type','WAYPOINT'),geom,source_id))
            profiles={code:pid for pid,code in cur.execute('SELECT id,code FROM routing_profiles').fetchall()}
            for e in obj.get('edges',[]):
                eid=key('edge',station_code,e['code'])
                connector=key('connector',station_code,e['connector_code']) if e.get('connector_code') else None
                wkt=xyz_wkt(e['xyz_path'])
                cur.execute('''INSERT INTO nav_edges(id,code,from_node_id,to_node_id,connector_id,geom,
                       edge_type,required_permission,operational_status,source_id)
                   VALUES (%s,%s,%s,%s,%s,ST_GeomFromText(%s,0),%s,%s,%s,%s)
                   ON CONFLICT(id) DO UPDATE SET from_node_id=EXCLUDED.from_node_id,to_node_id=EXCLUDED.to_node_id,
                       connector_id=EXCLUDED.connector_id,geom=EXCLUDED.geom,edge_type=EXCLUDED.edge_type,
                       required_permission=EXCLUDED.required_permission,
                       operational_status=EXCLUDED.operational_status,source_id=EXCLUDED.source_id''',
                   (eid,f'{station_code}_{e["code"]}',key('node',station_code,e['from']),key('node',station_code,e['to']),
                    connector,wkt,e['edge_type'],e.get('required_permission','NONE'),
                    e.get('operational_status','UNKNOWN'),source_id))
                for profile,cost in e.get('costs',{}).items():
                    if profile not in profiles: raise ValueError(f'Unknown profile: {profile}')
                    allowed=cost is not None
                    cur.execute('''INSERT INTO edge_profiles(edge_id,profile_id,allowed,cost_seconds,cost_estimated)
                       VALUES (%s,%s,%s,%s,%s) ON CONFLICT(edge_id,profile_id) DO UPDATE
                       SET allowed=EXCLUDED.allowed,cost_seconds=EXCLUDED.cost_seconds,
                           cost_estimated=EXCLUDED.cost_estimated''',
                       (eid,profiles[profile],allowed,cost,e.get('cost_estimated',True)))
    print('Imported graph nodes/edges. Run SQL quality checks before setting OPEN routing.')

if __name__=='__main__':
    if len(sys.argv)!=2: raise SystemExit('Usage: python tools/import_local_network.py FILE.json')
    try:
        import_data(sys.argv[1])
    except DataPathError as exc:
        raise SystemExit(str(exc)) from None
