-- Diagnostic queries; 0 rows means the check found no issues. Review each carefully.
-- 1) Crossings through blocked polygons (may include wall-edge boundary touches).
SELECT e.id, e.code, o.id AS obstacle_id
FROM nav_edges e
JOIN nav_nodes n ON n.id=e.from_node_id
JOIN spaces s ON s.id=n.space_id
JOIN obstacles o ON o.level_id=s.level_id
WHERE e.edge_type='WALK'
  AND o.obstacle_type NOT IN ('STAIR_FOOTPRINT','FARE_GATE_ENTRY','FARE_GATE_EXIT','FLOOR_SLAB','ENTRANCE_DECORATION')
  AND ST_Intersects(ST_Force2D(e.geom), o.footprint_geom);

-- 2) Active nodes that have no outgoing active edge.
SELECT n.id,n.code,s.code AS space_code
FROM nav_nodes n JOIN spaces s ON s.id=n.space_id
WHERE s.operational_status='OPEN'
AND NOT EXISTS(SELECT 1 FROM nav_edges e WHERE e.from_node_id=n.id AND e.operational_status='OPEN');

-- 3) Open POIs without any access node.
SELECT p.id,p.name FROM pois p
WHERE p.operational_status='OPEN'
AND NOT EXISTS (SELECT 1 FROM poi_access_nodes a WHERE a.poi_id=p.id);

-- 4) Vertically connected edges with unresolved level elevations.
SELECT e.id,e.code FROM nav_edges e
JOIN nav_nodes n1 ON n1.id=e.from_node_id JOIN spaces s1 ON s1.id=n1.space_id JOIN levels l1 ON l1.id=s1.level_id
JOIN nav_nodes n2 ON n2.id=e.to_node_id JOIN spaces s2 ON s2.id=n2.space_id JOIN levels l2 ON l2.id=s2.level_id
WHERE l1.id <> l2.id AND (l1.floor_z_m IS NULL OR l2.floor_z_m IS NULL);

-- 5) OPEN edges missing cost config for DEFAULT.
SELECT e.id,e.code FROM nav_edges e
JOIN routing_profiles rp ON rp.code='DEFAULT'
LEFT JOIN edge_profiles ep ON ep.edge_id=e.id AND ep.profile_id=rp.id
WHERE e.operational_status='OPEN' AND ep.edge_id IS NULL;

-- 6) Source/target geometry consistency after import or manual edits.
SELECT e.id,e.code FROM nav_edges e
JOIN nav_nodes a ON a.id=e.from_node_id JOIN nav_nodes b ON b.id=e.to_node_id
WHERE NOT ST_3DDWithin(ST_StartPoint(e.geom),a.geom,0.05)
   OR NOT ST_3DDWithin(ST_EndPoint(e.geom),b.geom,0.05);

-- 7) OPEN nodes in unverified spaces/levels are excluded by API.
SELECT n.id,n.code,l.code AS level_code,l.verification_status
FROM nav_nodes n JOIN spaces s ON s.id=n.space_id JOIN levels l ON l.id=s.level_id
WHERE s.operational_status='OPEN'
AND l.verification_status NOT IN ('VERIFIED','SIMULATED');
