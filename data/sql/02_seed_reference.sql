-- Real-world reference metadata only. NO geometry, levels elevations or POIs fabricated.
INSERT INTO data_sources(title,source_type,issued_on,evidence_quality,file_reference,notes) VALUES
 ('CP1b design and construction report','PAPER','2020-03-01','REFERENCE','51-1-1.pdf','Design report: four basement levels, station box approx 190m long; not an as-built indoor plan'),
 ('B1 toilet general plan','DRAWING','2017-11-28','REFERENCE','Mat_bang_B1.pdf','AREA 1-3; draft/layout; SATRA entrance marked FUTURE'),
 ('Photographs and handwritten measurements','PHOTO',NULL,'UNVERIFIED','Cac_loi_vao_B1.pdf','Photographs and notes; validate scale and date'),
 ('Inferred Union Square geometry','INFERRED',NULL,'INFERRED','Kích thước lối đi số 4.txt','Values inferred from drawings; not authoritative surveying')
ON CONFLICT(file_reference) DO NOTHING;
INSERT INTO stations(code,name,local_origin,z_reference) VALUES
 ('OPERA_HOUSE','Ga Nhà hát Thành phố','Local XY datum pending registration to grid intersections','Local Z=0 at selected ground datum; absolute datum pending confirmation')
ON CONFLICT (code) DO NOTHING;
-- G is a placeholder for surface entrance navigation, not an extra basement.
INSERT INTO levels(station_id,code,sort_order,floor_z_m,verification_status,source_id)
SELECT s.id, v.code, v.sort_order, NULL, 'UNKNOWN', d.id
FROM stations s
CROSS JOIN (VALUES ('G',0),('B1',-1),('B2',-2),('B3',-3),('B4',-4)) v(code,sort_order)
LEFT JOIN data_sources d ON d.file_reference='51-1-1.pdf'
WHERE s.code='OPERA_HOUSE'
ON CONFLICT(station_id,code) DO NOTHING;
INSERT INTO routing_profiles(code,name,description) VALUES
 ('DEFAULT','Đi đường thông thường','Allow confirmed walking/steps/escalators/lifts when available'),
 ('STEP_FREE','Tránh bậc cấp','Requires individually verified step-free connectors; never infer lift accessibility')
ON CONFLICT(code) DO NOTHING;
INSERT INTO poi_categories(code,name) VALUES
 ('ENTRANCE','Lối vào / ra'),('TICKET_MACHINE','Máy bán vé'),('FARE_GATE','Cổng soát vé'),
 ('TOILET','Nhà vệ sinh'),('INFORMATION','Quầy thông tin'),('ELEVATOR','Thang máy'),
 ('PLATFORM','Sân ga'),('VENDING_MACHINE','Máy bán nước'),('RECYCLING','Điểm thu đổi chai, lon'),
 ('OTHER','Tiện ích khác')
ON CONFLICT(code) DO NOTHING;
