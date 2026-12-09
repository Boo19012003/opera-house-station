-- Verify the B1 walkable, wall, pillar, railing, stair and escalator layers after data/sql/07_import_b1_spaces.sql.
SELECT s.code,s.fare_zone,s.operational_status,d.file_reference AS source,
       round(ST_Area(s.walkable_geom)::numeric,2) AS approximate_area_m2,
       ST_NumInteriorRings(s.walkable_geom) AS excluded_rings,
       ST_IsValid(s.walkable_geom) AS is_valid
FROM spaces s JOIN levels l ON l.id=s.level_id JOIN stations t ON t.id=l.station_id
LEFT JOIN data_sources d ON d.id=s.source_id
WHERE t.code='OPERA_HOUSE' AND l.code='B1'
ORDER BY s.fare_zone;

SELECT round(ST_Area(ST_Intersection(p.walkable_geom,q.walkable_geom))::numeric,6) AS overlap_m2
FROM spaces p JOIN levels lp ON lp.id=p.level_id JOIN stations sp ON sp.id=lp.station_id
CROSS JOIN spaces q
JOIN levels lq ON lq.id=q.level_id
JOIN stations sq ON sq.id=lq.station_id
WHERE sp.code='OPERA_HOUSE' AND sq.code='OPERA_HOUSE' AND lp.code='B1' AND lq.code='B1'
AND p.code='B1_PUBLIC_SCREENSHOT435' AND q.code='B1_PAID_SCREENSHOT435';

SELECT o.obstacle_type,d.file_reference AS source,count(*) AS obstacle_count,
       min(o.height_m) AS min_height_m,max(o.height_m) AS max_height_m,
       min(ST_ZMin(o.surface_geom)) AS min_surface_z_m,
       max(ST_ZMax(o.surface_geom)) AS max_surface_z_m,
       bool_and(ST_IsValid(o.footprint_geom)) AS all_valid
FROM obstacles o
JOIN levels l ON l.id=o.level_id
JOIN stations t ON t.id=l.station_id
JOIN data_sources d ON d.id=o.source_id
WHERE t.code='OPERA_HOUSE' AND l.code='B1'
  AND d.file_reference IN ('b1_walls.geojson','b1_pillar.geojson','b1_railling.geojson','b1_stairn.geojson',
                           'b1_escalators.geojson','b1_fare_gate.geojson','b1_ticket_machines.geojson','b1_facilities.geojson')
GROUP BY o.obstacle_type,d.file_reference
ORDER BY o.obstacle_type,d.file_reference;

SELECT l.code AS level_code, o.obstacle_type, count(*) AS part_count,
       min(o.base_z_m) AS min_z_m, max(o.base_z_m+o.height_m) AS max_z_m,
       bool_and(ST_IsValid(o.footprint_geom)) AS all_valid
FROM obstacles o
JOIN levels l ON l.id=o.level_id
JOIN stations t ON t.id=l.station_id
JOIN data_sources d ON d.id=o.source_id
WHERE t.code='OPERA_HOUSE' AND d.file_reference='b1_elevators.geojson'
GROUP BY l.code,l.sort_order,o.obstacle_type
ORDER BY l.sort_order DESC,o.obstacle_type;

-- Review any navigation edges attached to the updated zones.
SELECT e.code,e.edge_type,e.required_permission,
       a.fare_zone AS start_zone,b.fare_zone AS end_zone
FROM nav_edges e
JOIN nav_nodes x ON x.id=e.from_node_id JOIN spaces a ON a.id=x.space_id
JOIN nav_nodes y ON y.id=e.to_node_id JOIN spaces b ON b.id=y.space_id
WHERE a.code IN ('B1_PUBLIC_SCREENSHOT435','B1_PAID_SCREENSHOT435')
   OR b.code IN ('B1_PUBLIC_SCREENSHOT435','B1_PAID_SCREENSHOT435');
