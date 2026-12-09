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


def active_node_in_station(conn, station_id, node_id) -> bool:
    return bool(one(conn, """
        SELECT 1 FROM nav_nodes n
        JOIN spaces s ON s.id=n.space_id JOIN levels l ON l.id=s.level_id
        WHERE n.id=%s AND l.station_id=%s AND s.operational_status='OPEN'
          AND s.fare_zone IN ('PUBLIC','PAID')
          AND l.verification_status IN ('VERIFIED','SIMULATED')
    """, (node_id, station_id)))


def destination_access_nodes(conn, station_id, *, poi_id=None, category=None):
    return all_(conn, """
        SELECT a.node_id,p.id,p.name,c.code AS category,pl.code AS level_code
        FROM poi_access_nodes a
        JOIN pois p ON p.id=a.poi_id JOIN spaces ps ON ps.id=p.space_id
        JOIN poi_categories c ON c.id=p.category_id
        JOIN levels pl ON pl.id=ps.level_id
        JOIN nav_nodes n ON n.id=a.node_id JOIN spaces ns ON ns.id=n.space_id
        JOIN levels nl ON nl.id=ns.level_id
        WHERE pl.station_id=%s AND nl.station_id=%s
          AND (%s::uuid IS NULL OR p.id=%s) AND (%s::text IS NULL OR c.code=%s)
          AND p.operational_status='OPEN' AND ps.operational_status='OPEN'
          AND ns.operational_status='OPEN' AND ps.fare_zone IN ('PUBLIC','PAID')
          AND ns.fare_zone IN ('PUBLIC','PAID') AND nl.verification_status IN ('VERIFIED','SIMULATED')
        ORDER BY p.name,p.id
    """, (station_id, station_id, poi_id, poi_id, category, category))


def get_routing_profile(conn, code: str):
    return one(conn, "SELECT id,code,name FROM routing_profiles WHERE code=%s", (code,))


def get_active_edges(conn, station_id, profile_id, has_valid_ticket: bool, *, allowed_edge_types=None):
    rows = all_(conn, """
        SELECT e.id,e.from_node_id,e.to_node_id,e.edge_type,
               ep.cost_seconds,ep.cost_estimated,ST_3DLength(e.geom) AS length_m,
               ST_AsGeoJSON(e.geom) AS geometry
        FROM nav_edges e
        JOIN edge_profiles ep ON ep.edge_id=e.id AND ep.profile_id=%s AND ep.allowed
        JOIN nav_nodes a ON a.id=e.from_node_id JOIN spaces sa ON sa.id=a.space_id
        JOIN levels la ON la.id=sa.level_id
        JOIN nav_nodes b ON b.id=e.to_node_id JOIN spaces sb ON sb.id=b.space_id
        JOIN levels lb ON lb.id=sb.level_id
        LEFT JOIN vertical_connectors c ON c.id=e.connector_id
        WHERE la.station_id=%s AND lb.station_id=%s
          AND la.verification_status IN ('VERIFIED','SIMULATED')
          AND lb.verification_status IN ('VERIFIED','SIMULATED')
          AND sa.operational_status='OPEN' AND sb.operational_status='OPEN'
          AND sa.fare_zone IN ('PUBLIC','PAID') AND sb.fare_zone IN ('PUBLIC','PAID')
          AND e.operational_status='OPEN'
          AND (c.id IS NULL OR c.operational_status='OPEN')
          AND (e.required_permission='NONE' OR (e.required_permission='VALID_TICKET' AND %s))
          AND (%s::text[] IS NULL OR e.edge_type=ANY(%s::text[]))
          AND NOT EXISTS (
            SELECT 1 FROM edge_closures ec WHERE ec.edge_id=e.id
            AND ec.starts_at <= now() AND (ec.ends_at IS NULL OR ec.ends_at > now())
          )
    """, (profile_id, station_id, station_id, has_valid_ticket, allowed_edge_types, allowed_edge_types))
    for row in rows:
        row["coordinates"] = json.loads(row.pop("geometry"))["coordinates"]
    return rows
