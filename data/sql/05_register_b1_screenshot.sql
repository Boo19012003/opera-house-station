-- Evidence registration for traced user-defined PUBLIC/PAID regions.
-- Run AFTER data/sql/02_seed_reference.sql, BEFORE importing polygons.
-- This records the screenshot geometry as INFERRED (not as-built survey).
INSERT INTO data_sources (title,source_type,issued_on,evidence_quality,file_reference,notes)
VALUES (
  'User-marked B1 navigation zoning in QGIS screenshot',
  'INFERRED',NULL,'INFERRED','Screenshot (435).webp',
  'User color semantics: light blue = pre-fare/public waiting/ticketing; light green = after fare gates/paid. Raster tracing calibrated with grid 0-19=190m and OD-OA=26.675m. Plan source: Mat_bang_B1.pdf. Approximate geometry only. No fare gate location, lift, stair or POI inferred. OPEN means permitted area in user-annotated drawing, NOT live operational guarantee.'
)
ON CONFLICT (file_reference) DO UPDATE SET
  title=EXCLUDED.title,
  source_type=EXCLUDED.source_type,
  evidence_quality=EXCLUDED.evidence_quality,
  notes=EXCLUDED.notes;
