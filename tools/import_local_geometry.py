"""Import local-metre polygons into a known station/level (idempotent).

Usage: pip install -r backend/requirements.txt
       python tools/import_local_geometry.py data/b1_geometry_template.json
The template has EMPTY collections until real coordinates are digitized.
"""
import json
import math
import os
import sys
import uuid

import psycopg

from data_paths import DataPathError, input_path

NS = uuid.UUID('5c066c56-706e-4f10-af25-96a26c9640b2')


def polygon_wkt(rings):
    def xy(p):
        if len(p) != 2:
            raise ValueError('Each polygon vertex must be [x,y] (local metres)')
        x,y=(float(v) for v in p)
        if not(math.isfinite(x) and math.isfinite(y)):
            raise ValueError('Nonfinite polygon coordinate')
        return f'{x:.9f} {y:.9f}'
    out=[]
    for ring in rings:
        if len(ring)<4 or ring[0]!=ring[-1]:
            raise ValueError('Ring must be closed and contain at least 4 points')
        out.append('('+','.join(xy(p) for p in ring)+')')
    if not out:
        raise ValueError('Polygon must have an outer ring')
    return 'POLYGON('+','.join(out)+')'


def import_data(path: str):
    payload=json.loads(input_path(path).read_text(encoding='utf-8-sig'))
    url=os.getenv('DATABASE_URL')
    cfg=({"conninfo":url} if url else {
        "host":os.getenv('PGHOST','localhost'),
        "port":int(os.getenv('PGPORT','5432')),
        "dbname":os.getenv('PGDATABASE','metro'),
        "user":os.getenv('PGUSER','metro'),
        "password":os.getenv('PGPASSWORD',os.getenv('POSTGRES_PASSWORD','metro_local_dev_only'))})
    n_space=n_obs=0
    with psycopg.connect(**cfg) as conn:
        with conn.cursor() as cur:
            cur.execute('''SELECT l.id FROM levels l JOIN stations s ON s.id=l.station_id
                           WHERE s.code=%s AND l.code=%s''',
                        (payload['station_code'],payload['level_code']))
            row=cur.fetchone()
            if row is None: raise ValueError('Station/level not found in reference seed')
            level_id=row[0]
            cur.execute('SELECT id FROM data_sources WHERE file_reference=%s',(payload['source_file_reference'],))
            row=cur.fetchone()
            if row is None: raise ValueError('Data source not found; register it in data_sources first')
            source_id=row[0]
            for item in payload.get('spaces',[]):
                wkt=polygon_wkt(item['rings'])
                cur.execute('''INSERT INTO spaces(level_id,code,space_type,fare_zone,walkable_geom,operational_status,source_id)
                   VALUES (%s,%s,%s,%s,ST_GeomFromText(%s,0),%s,%s)
                   ON CONFLICT(level_id,code) DO UPDATE SET
                      space_type=EXCLUDED.space_type,fare_zone=EXCLUDED.fare_zone,
                      walkable_geom=EXCLUDED.walkable_geom,operational_status=EXCLUDED.operational_status,source_id=EXCLUDED.source_id''',
                    (level_id,item['code'],item['space_type'],item.get('fare_zone','PUBLIC'),wkt,
                     item.get('operational_status','UNKNOWN'),source_id))
                n_space+=1
            for item in payload.get('obstacles',[]):
                wkt=polygon_wkt(item['rings'])
                obstacle_id=uuid.uuid5(NS,':'.join(['obstacle',payload['station_code'],payload['level_code'],item['code']]))
                cur.execute('''INSERT INTO obstacles(id,level_id,obstacle_type,footprint_geom,base_z_m,height_m,source_id)
                  VALUES (%s,%s,%s,ST_GeomFromText(%s,0),%s,%s,%s)
                  ON CONFLICT(id) DO UPDATE SET
                    obstacle_type=EXCLUDED.obstacle_type,footprint_geom=EXCLUDED.footprint_geom,
                    base_z_m=EXCLUDED.base_z_m,height_m=EXCLUDED.height_m,source_id=EXCLUDED.source_id''',
                    (obstacle_id,level_id,item['obstacle_type'],wkt,item['base_z_m'],item['height_m'],source_id))
                n_obs+=1
    print(f'Imported/updated {n_space} spaces, {n_obs} obstacles at {payload["station_code"]}/{payload["level_code"]}')


if __name__=='__main__':
    if len(sys.argv)!=2:
        raise SystemExit('Usage: python tools/import_local_geometry.py FILE.json')
    try:
        import_data(sys.argv[1])
    except DataPathError as exc:
        raise SystemExit(str(exc)) from None
