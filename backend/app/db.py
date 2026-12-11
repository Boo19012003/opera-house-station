"""Database access for confirmed/active navigable station data."""
import json
import os
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

def connection_settings():
    return {
        "host": "db" if os.getenv("METRO_COMPOSE") == "1" else "127.0.0.1",
        "port": int(os.getenv("PGPORT", "5432")),
        "dbname": os.getenv("PGDATABASE", "metro"),
        "user": os.getenv("PGUSER", "metro"),
        "password": os.getenv("PGPASSWORD", os.getenv("POSTGRES_PASSWORD", "metro_local_dev_only")),
    }


@contextmanager
def connection():
    with psycopg.connect(**connection_settings(), row_factory=dict_row) as conn:
        yield conn


def one(conn, sql: str, args: tuple = ()):
    return conn.execute(sql, args).fetchone()


def all_(conn, sql: str, args: tuple = ()):
    return conn.execute(sql, args).fetchall()


def get_station(conn, code: str):
    return one(conn, "SELECT id,code,name,graph_revision FROM stations WHERE code=%s", (code,))


def get_scene(conn, station_id):
    levels = all_(conn, """
        SELECT id,code,sort_order,floor_z_m,verification_status
        FROM levels WHERE station_id=%s ORDER BY sort_order DESC
    """, (station_id,))
    spaces = all_(conn, """
        SELECT s.id,s.level_id,s.code,s.space_type,s.fare_zone,s.operational_status,
            ST_AsGeoJSON(s.walkable_geom) AS geometry
        FROM spaces s JOIN levels l ON l.id=s.level_id
        WHERE l.station_id=%s ORDER BY s.code
    """, (station_id,))
    obstacles = all_(conn, """
        SELECT o.id,o.level_id,o.obstacle_type,o.base_z_m,o.height_m,
           ST_AsGeoJSON(o.footprint_geom) AS geometry,
           CASE WHEN o.obstacle_type='STAIR_FOOTPRINT'
                THEN to_jsonb(o)->'surface_geom' END AS surface_geometry
        FROM obstacles o JOIN levels l ON l.id=o.level_id WHERE l.station_id=%s
    """, (station_id,))
    for x in spaces + obstacles:
        x["geometry"] = json.loads(x["geometry"])
    return {"levels": levels, "spaces": spaces, "obstacles": obstacles}


def list_nodes(conn, station_id):
    rows = all_(conn, """
        SELECT n.id,n.code,n.node_type,n.space_id,l.code AS level_code,ST_AsGeoJSON(n.geom) AS geometry
        FROM nav_nodes n JOIN spaces s ON s.id=n.space_id JOIN levels l ON l.id=s.level_id
        WHERE l.station_id=%s AND s.operational_status='OPEN'
          AND s.fare_zone IN ('PUBLIC','PAID')
          AND l.verification_status IN ('VERIFIED','SIMULATED')
        ORDER BY l.sort_order DESC,n.code
    """, (station_id,))
    for row in rows:
        row["geometry"] = json.loads(row["geometry"])
    return rows


def list_pois(conn, station_id, category=None):
    rows = all_(conn, """
        SELECT p.id,p.name,p.operational_status,c.code AS category,c.name AS category_name,s.code AS space_code,
               l.code AS level_code,ST_AsGeoJSON(p.geom) AS geometry
        FROM pois p JOIN spaces s ON s.id=p.space_id JOIN levels l ON l.id=s.level_id
        JOIN poi_categories c ON c.id=p.category_id
        WHERE l.station_id=%s AND p.operational_status='OPEN'
          AND s.operational_status='OPEN' AND s.fare_zone IN ('PUBLIC','PAID')
          AND (%s::text IS NULL OR c.code=%s)
        ORDER BY c.code,p.name
    """, (station_id, category, category))
    for row in rows:
        row["geometry"] = json.loads(row["geometry"])
    return rows
