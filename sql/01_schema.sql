-- Navigation-first indoor GIS: PostgreSQL 16+, PostGIS 3+
-- Coordinates: local Cartesian XYZ in METRES; SRID 0 is intentionally unknown.
-- Do NOT interpret these coordinates as WGS84 longitude/latitude.
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS data_sources (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  title text NOT NULL,
  source_type text NOT NULL CHECK (source_type IN ('DRAWING','SECTION','PHOTO','SURVEY','PAPER','INFERRED','SYNTHETIC')),
  issued_on date,
  evidence_quality text NOT NULL DEFAULT 'UNVERIFIED' CHECK (evidence_quality IN ('VERIFIED','REFERENCE','INFERRED','UNVERIFIED','SYNTHETIC')),
  file_reference text NOT NULL,
  notes text,
  UNIQUE (file_reference)
);

CREATE TABLE IF NOT EXISTS stations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code text NOT NULL UNIQUE,
  name text NOT NULL,
  local_origin text NOT NULL,
  z_reference text NOT NULL,
  xy_unit text NOT NULL DEFAULT 'm' CHECK (xy_unit = 'm'),
  graph_revision integer NOT NULL DEFAULT 1 CHECK (graph_revision > 0)
);

CREATE TABLE IF NOT EXISTS levels (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  station_id uuid NOT NULL REFERENCES stations(id) ON DELETE RESTRICT,
  code text NOT NULL,
  sort_order integer NOT NULL,
  floor_z_m double precision,
  verification_status text NOT NULL DEFAULT 'UNKNOWN' CHECK (verification_status IN ('VERIFIED','INFERRED','UNKNOWN','SIMULATED')),
  source_id uuid REFERENCES data_sources(id) ON DELETE SET NULL,
  CHECK (verification_status NOT IN ('VERIFIED','SIMULATED') OR floor_z_m IS NOT NULL),
  UNIQUE (station_id, code),
  UNIQUE (station_id, sort_order)
);

CREATE TABLE IF NOT EXISTS spaces (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  level_id uuid NOT NULL REFERENCES levels(id) ON DELETE RESTRICT,
  code text NOT NULL,
  space_type text NOT NULL CHECK (space_type IN ('CORRIDOR','CONCOURSE','PLATFORM','LOBBY','LANDING','ENTRANCE','OTHER')),
  fare_zone text NOT NULL DEFAULT 'PUBLIC' CHECK (fare_zone IN ('PUBLIC','PAID','STAFF','RESTRICTED')),
  walkable_geom geometry(Polygon,0) NOT NULL,
  operational_status text NOT NULL DEFAULT 'UNKNOWN' CHECK (operational_status IN ('OPEN','CLOSED','PLANNED','UNKNOWN')),
  source_id uuid REFERENCES data_sources(id) ON DELETE SET NULL,
  CHECK (ST_IsValid(walkable_geom) AND NOT ST_IsEmpty(walkable_geom)),
  UNIQUE (level_id, code)
);

CREATE TABLE IF NOT EXISTS obstacles (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  level_id uuid NOT NULL REFERENCES levels(id) ON DELETE RESTRICT,
  obstacle_type text NOT NULL CONSTRAINT obstacles_obstacle_type_check
    CHECK (obstacle_type IN ('WALL','COLUMN','BLOCKED_AREA','OTHER','RAILING','STAIR_FOOTPRINT',
                             'ELEVATOR_SHAFT','ELEVATOR_FRAME','ELEVATOR_DOOR','ELEVATOR_CABIN',
                             'FARE_GATE_BODY','FARE_GATE_ENTRY','FARE_GATE_EXIT','TICKET_MACHINE','FACILITY',
                             'ENTRANCE_CANOPY','FLOOR_SLAB','ENTRANCE_STRUCTURE','ENTRANCE_DECORATION')),
  footprint_geom geometry(Polygon,0) NOT NULL,
  surface_geom geometry(PolygonZ,0),
  base_z_m double precision NOT NULL,
  height_m double precision NOT NULL CHECK (height_m > 0),
  source_id uuid REFERENCES data_sources(id) ON DELETE SET NULL,
  CHECK (ST_IsValid(footprint_geom) AND NOT ST_IsEmpty(footprint_geom))
);

CREATE TABLE IF NOT EXISTS vertical_connectors (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  station_id uuid NOT NULL REFERENCES stations(id) ON DELETE RESTRICT,
  code text NOT NULL,
  connector_type text NOT NULL CHECK (connector_type IN ('STAIRS','ESCALATOR','ELEVATOR','RAMP')),
  width_m double precision CHECK (width_m > 0),
  operational_status text NOT NULL DEFAULT 'UNKNOWN' CHECK (operational_status IN ('OPEN','CLOSED','PLANNED','UNKNOWN')),
  source_id uuid REFERENCES data_sources(id) ON DELETE SET NULL,
  UNIQUE (station_id, code)
);

CREATE TABLE IF NOT EXISTS nav_nodes (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  space_id uuid NOT NULL REFERENCES spaces(id) ON DELETE RESTRICT,
  code text NOT NULL,
  node_type text NOT NULL DEFAULT 'WAYPOINT' CHECK (node_type IN ('WAYPOINT','JUNCTION','LANDING','ENTRANCE','GATE','POI_ACCESS')),
  geom geometry(PointZ,0) NOT NULL,
  source_id uuid REFERENCES data_sources(id) ON DELETE SET NULL,
  UNIQUE (space_id, code)
);

CREATE TABLE IF NOT EXISTS nav_edges (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code text NOT NULL UNIQUE,
  from_node_id uuid NOT NULL REFERENCES nav_nodes(id) ON DELETE RESTRICT,
  to_node_id uuid NOT NULL REFERENCES nav_nodes(id) ON DELETE RESTRICT,
  connector_id uuid REFERENCES vertical_connectors(id) ON DELETE RESTRICT,
  geom geometry(LineStringZ,0) NOT NULL,
  edge_type text NOT NULL CHECK (edge_type IN ('WALK','STAIRS','ESCALATOR','ELEVATOR','RAMP','GATE','DOOR','ENTRANCE')),
  required_permission text NOT NULL DEFAULT 'NONE' CHECK (required_permission IN ('NONE','VALID_TICKET','STAFF')),
  operational_status text NOT NULL DEFAULT 'UNKNOWN' CHECK (operational_status IN ('OPEN','CLOSED','PLANNED','UNKNOWN')),
  source_id uuid REFERENCES data_sources(id) ON DELETE SET NULL,
  CHECK (from_node_id <> to_node_id),
  CHECK (ST_NPoints(geom) >= 2 AND ST_3DLength(geom) > 0),
  CHECK ((edge_type IN ('STAIRS','ESCALATOR','ELEVATOR','RAMP')) = (connector_id IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS routing_profiles (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code text NOT NULL UNIQUE,
  name text NOT NULL,
  description text
);

CREATE TABLE IF NOT EXISTS edge_profiles (
  edge_id uuid NOT NULL REFERENCES nav_edges(id) ON DELETE CASCADE,
  profile_id uuid NOT NULL REFERENCES routing_profiles(id) ON DELETE CASCADE,
  allowed boolean NOT NULL,
  cost_seconds double precision,
  cost_estimated boolean NOT NULL DEFAULT TRUE,
  PRIMARY KEY(edge_id, profile_id),
  CHECK ((allowed = TRUE AND cost_seconds IS NOT NULL AND cost_seconds > 0)
      OR (allowed = FALSE AND cost_seconds IS NULL))
);

CREATE TABLE IF NOT EXISTS edge_closures (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  edge_id uuid NOT NULL REFERENCES nav_edges(id) ON DELETE CASCADE,
  starts_at timestamptz NOT NULL,
  ends_at timestamptz,
  reason text NOT NULL,
  CHECK (ends_at IS NULL OR ends_at > starts_at)
);

CREATE TABLE IF NOT EXISTS poi_categories (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code text NOT NULL UNIQUE,
  name text NOT NULL
);

CREATE TABLE IF NOT EXISTS pois (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  space_id uuid NOT NULL REFERENCES spaces(id) ON DELETE RESTRICT,
  category_id uuid NOT NULL REFERENCES poi_categories(id) ON DELETE RESTRICT,
  name text NOT NULL,
  geom geometry(PointZ,0) NOT NULL,
  operational_status text NOT NULL DEFAULT 'UNKNOWN' CHECK (operational_status IN ('OPEN','CLOSED','PLANNED','UNKNOWN')),
  source_id uuid REFERENCES data_sources(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS poi_access_nodes (
  poi_id uuid NOT NULL REFERENCES pois(id) ON DELETE CASCADE,
  node_id uuid NOT NULL REFERENCES nav_nodes(id) ON DELETE RESTRICT,
  is_primary boolean NOT NULL DEFAULT FALSE,
  approach_label text,
  PRIMARY KEY(poi_id,node_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_one_primary_access_per_poi ON poi_access_nodes(poi_id) WHERE is_primary;

-- Spatial indexes, plus graph access indexes
CREATE INDEX IF NOT EXISTS idx_spaces_walkable_gist ON spaces USING gist(walkable_geom);
CREATE INDEX IF NOT EXISTS idx_obstacles_geom_gist ON obstacles USING gist(footprint_geom);
CREATE INDEX IF NOT EXISTS idx_nav_nodes_geom_gist ON nav_nodes USING gist(geom);
CREATE INDEX IF NOT EXISTS idx_nav_edges_geom_gist ON nav_edges USING gist(geom);
CREATE INDEX IF NOT EXISTS idx_pois_geom_gist ON pois USING gist(geom);
CREATE INDEX IF NOT EXISTS idx_edges_from ON nav_edges(from_node_id);
CREATE INDEX IF NOT EXISTS idx_edges_to ON nav_edges(to_node_id);
CREATE INDEX IF NOT EXISTS idx_closures_edge_time ON edge_closures(edge_id, starts_at, ends_at);
CREATE INDEX IF NOT EXISTS idx_spaces_level ON spaces(level_id);
CREATE INDEX IF NOT EXISTS idx_nodes_space ON nav_nodes(space_id);
CREATE INDEX IF NOT EXISTS idx_poi_space ON pois(space_id);

-- Enforce local graph invariants. Polygon/obstacle and accessibility audits are separate checks.
CREATE OR REPLACE FUNCTION validate_nav_node() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE walkable geometry;
BEGIN
  SELECT s.walkable_geom INTO walkable FROM spaces s WHERE s.id = NEW.space_id;
  IF NOT ST_DWithin(ST_Force2D(NEW.geom), walkable, 0.05) THEN
    RAISE EXCEPTION 'Node % outside walkable space by more than 0.05 m', NEW.code;
  END IF;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS trg_validate_nav_node ON nav_nodes;
CREATE TRIGGER trg_validate_nav_node BEFORE INSERT OR UPDATE OF space_id, geom ON nav_nodes
  FOR EACH ROW EXECUTE FUNCTION validate_nav_node();

CREATE OR REPLACE FUNCTION validate_nav_edge() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  from_geom geometry;
  to_geom geometry;
  from_level uuid;
  to_level uuid;
  from_station uuid;
  to_station uuid;
  connector_station uuid;
  from_fare text;
  to_fare text;
BEGIN
  SELECT n.geom, l.id, l.station_id, s.fare_zone INTO from_geom, from_level, from_station, from_fare
  FROM nav_nodes n JOIN spaces s ON s.id=n.space_id JOIN levels l ON l.id=s.level_id
  WHERE n.id=NEW.from_node_id;
  SELECT n.geom, l.id, l.station_id, s.fare_zone INTO to_geom, to_level, to_station, to_fare
  FROM nav_nodes n JOIN spaces s ON s.id=n.space_id JOIN levels l ON l.id=s.level_id
  WHERE n.id=NEW.to_node_id;
  IF from_station IS DISTINCT FROM to_station THEN
    RAISE EXCEPTION 'Cross-station edge % is not allowed', NEW.code;
  END IF;
  IF NOT ST_3DDWithin(ST_StartPoint(NEW.geom), from_geom, 0.05)
     OR NOT ST_3DDWithin(ST_EndPoint(NEW.geom), to_geom, 0.05) THEN
    RAISE EXCEPTION 'Edge % endpoints must match node PointZ within 0.05m', NEW.code;
  END IF;
  IF from_level <> to_level AND NEW.connector_id IS NULL THEN
    RAISE EXCEPTION 'Inter-floor edge % must have a vertical connector', NEW.code;
  END IF;
  IF from_fare <> to_fare THEN
    IF from_fare IN ('PUBLIC','PAID') AND to_fare IN ('PUBLIC','PAID') AND NEW.edge_type <> 'GATE' THEN
      RAISE EXCEPTION 'Fare zone crossing % must be a GATE', NEW.code;
    END IF;
    IF to_fare='PAID' AND from_fare='PUBLIC' AND NEW.required_permission <> 'VALID_TICKET' THEN
      RAISE EXCEPTION 'PUBLIC-to-PAID GATE must require VALID_TICKET: %', NEW.code;
    END IF;
  END IF;
  IF to_fare IN ('STAFF','RESTRICTED') AND NEW.required_permission <> 'STAFF' THEN
    RAISE EXCEPTION 'Entering restricted area % must require STAFF', NEW.code;
  END IF;
  IF NEW.connector_id IS NOT NULL THEN
    SELECT station_id INTO connector_station FROM vertical_connectors WHERE id=NEW.connector_id;
    IF connector_station IS DISTINCT FROM from_station THEN
      RAISE EXCEPTION 'Vertical connector % belongs to another station', NEW.connector_id;
    END IF;
    IF (SELECT connector_type FROM vertical_connectors WHERE id=NEW.connector_id) <> NEW.edge_type THEN
      RAISE EXCEPTION 'Edge type must match connector type: %', NEW.code;
    END IF;
  END IF;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS trg_validate_nav_edge ON nav_edges;
CREATE TRIGGER trg_validate_nav_edge BEFORE INSERT OR UPDATE OF from_node_id,to_node_id,connector_id,geom,edge_type ON nav_edges
  FOR EACH ROW EXECUTE FUNCTION validate_nav_edge();

CREATE OR REPLACE FUNCTION validate_poi_access() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE poi_station uuid; node_station uuid;
BEGIN
  SELECT l.station_id INTO poi_station FROM pois p JOIN spaces s ON s.id=p.space_id JOIN levels l ON l.id=s.level_id WHERE p.id=NEW.poi_id;
  SELECT l.station_id INTO node_station FROM nav_nodes n JOIN spaces s ON s.id=n.space_id JOIN levels l ON l.id=s.level_id WHERE n.id=NEW.node_id;
  IF poi_station IS DISTINCT FROM node_station THEN
    RAISE EXCEPTION 'POI access node must belong to same station';
  END IF;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS trg_validate_poi_access ON poi_access_nodes;
CREATE TRIGGER trg_validate_poi_access BEFORE INSERT OR UPDATE OF poi_id,node_id ON poi_access_nodes
  FOR EACH ROW EXECUTE FUNCTION validate_poi_access();

-- Prevent node-coordinate updates from silently invalidating existing edges.
CREATE OR REPLACE FUNCTION validate_connected_edges_after_node_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM nav_edges e
    WHERE (e.from_node_id=NEW.id AND NOT ST_3DDWithin(ST_StartPoint(e.geom),NEW.geom,0.05))
       OR (e.to_node_id=NEW.id AND NOT ST_3DDWithin(ST_EndPoint(e.geom),NEW.geom,0.05))
  ) THEN
    RAISE EXCEPTION 'Updating node % would invalidate connected edge geometry', NEW.code;
  END IF;
  RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS trg_recheck_edges_on_node_update ON nav_nodes;
CREATE CONSTRAINT TRIGGER trg_recheck_edges_on_node_update
  AFTER UPDATE OF geom ON nav_nodes DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION validate_connected_edges_after_node_update();
