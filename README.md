# Ga Nhà hát Thành phố — GIS 3D và dẫn đường trong ga

Dự án dựng mô hình 3D các tầng G, B1, B2 và B4 bằng Three.js. Trình duyệt tìm đường bằng A* trên mạng GeoJSON. API FastAPI cung cấp dữ liệu mô hình 3D từ PostgreSQL/PostGIS.


## Chạy bằng Docker Compose

Tạo `.env` từ `.env.example` và đặt mật khẩu `POSTGRES_PASSWORD` trước khi chạy.

```powershell
docker compose up -d --build
docker compose exec -T db sh /usr/local/bin/metro-load-data station
```

Mở [giao diện 3D](http://localhost:5173) và chọn `OPERA_HOUSE`. Xem tài liệu và thử API trong [Swagger](http://localhost:8000/docs).


```powershell
```

## Cập nhật dữ liệu

Mở [dự án QGIS](gis/OperaHouse.qgz) để chỉnh các lớp GeoJSON theo tầng trong `data/`. Chạy `python tools/export_b1_sql.py` rồi nạp lại `station` bằng lệnh ở trên. Để tạo lại tuyến xem trước từ API đang chạy, cài NetworkX 3 và Shapely 2 rồi chạy `python tools/build_station_routes.py`.

## Cấu trúc dự án

- `backend/` và `frontend/` chứa API và giao diện 3D.
- `data/` chứa GeoJSON theo tầng, SQL nạp dữ liệu và JSON cho giao diện.
- `gis/` chứa dự án QGIS, raster và tài liệu tham chiếu.
- `tools/` chứa công cụ xử lý dữ liệu. `sql/` chứa schema, lệnh nạp và truy vấn kiểm tra.

## Tài liệu

- [Quy trình số hóa B1](docs/B1_DIGITIZATION_README.md)
- [Sơ đồ cơ sở dữ liệu](docs/implemented_schema.mmd)
- [Truy vấn kiểm tra dữ liệu](sql/04_quality_checks.sql)

## Kiểm thử

```powershell
cd backend
python -m pip install -r requirements-dev.txt
python -m pytest -q tests
```
