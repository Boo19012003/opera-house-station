# Mặt bằng đi bộ tầng B1

## Nguồn nhập hiện tại

[`b1_walkable.geojson`](../data/b1/b1_walkable.geojson) là lớp vector QGIS dùng để nạp mặt bằng B1. Hai đối tượng có nguồn `Mat_bang_B1.pdf` và độ tin cậy `approximate`. Tọa độ được nhập theo hệ XY cục bộ mét.

| Mã trong QGIS | Phân vùng | Diện tích xấp xỉ | Số vòng khuyết |
|---|---|---:|---:|
| `B1_UNPAID_001` | Trước cổng vé (`PUBLIC`) | 2.760,84 m² | 11 |
| `B1_PAID_001` | Sau cổng vé (`PAID`) | 1.186,13 m² | 0 |

Mở [dự án QGIS](../gis/OperaHouse.qgz) để chỉnh trực tiếp các lớp trong `data/`. `python tools/export_b1_sql.py` tạo `data/sql/07_import_b1_spaces.sql` từ các lớp này. Mỗi `MultiPolygon` trong lớp mặt bằng đi bộ B1 có một polygon, được lưu vào cột `Polygon` cùng toàn bộ vòng khuyết. Script giữ mã bản ghi của lần nhập trước để cập nhật tại chỗ. [Lệnh cập nhật dữ liệu](../README.md#cập-nhật-dữ-liệu)

[`b1_pillar.geojson`](../data/b1/b1_pillar.geojson) cung cấp 32 polygon cột. Các đối tượng thiếu `floor_id` lấy tầng B1 từ lớp nguồn. Chiều cao cột trong mô hình là 3 m trong khi chờ số đo thực tế.

## Hồ sơ số hóa từ Screenshot (435)

## Mục tiêu

Dữ liệu đầu tiên cho ga Nhà hát Thành phố, tập trung mô hình dẫn đường 3D tối giản. Kết quả **là POLYGON đi bộ 2D trong hệ tọa độ cục bộ mét**, chưa có đường tìm đường / vị trí cổng vé, chưa có Z sàn được kiểm chứng.

## Nguồn và diễn giải

- Nguồn phân vùng: `Screenshot (435).webp` do người dùng tự tô / đánh dấu trong QGIS.
- Nguồn kích thước hiệu chuẩn: `Mat_bang_B1.pdf` với trục **0–19 = 190 m**, trục **OD–OA = 26,675 m**.
- **Xanh dương nhạt**: chưa qua cổng (`PUBLIC`) – khu chờ và mua vé, hành lang kết nối.
- **Xanh lá nhạt**: đã qua cổng (`PAID`).
- Màu vàng/cam/tím trong ảnh biểu diễn đối tượng khác (thang/vật cản/thiết bị), **không được tự số hóa thành lối đi hoặc node** vì không có đủ ngữ nghĩa, kích thước, cao độ và hướng đi.
- Hồ sơ khảo sát ga: `51-1-1.pdf` minh họa kết cấu 4 tầng ngầm, không cung cấp cao độ mặt sàn đi lại theo mô hình này.

## Kết quả và giới hạn

| Space code | `fare_zone` | Diện tích suy ra | Biên sơ bộ XYZ | Lỗ nội bộ |
|---|---|---:|---|---:|
| `B1_PUBLIC_SCREENSHOT435` | `PUBLIC` | ~2.495,55 m² | XY (-22,04,-37,14) đến (183,86,53,82), Z chưa biết | 11 |
| `B1_PAID_SCREENSHOT435` | `PAID` | ~1.086,75 m² | XY (48,64,6,14) đến (141,20,21,56), Z chưa biết | 0 |

Cả hai polygon **đã kiểm tra hợp lệ và không chồng nhau**. Các vùng bị khuyết giữa phần màu xanh dương, có khả năng là footprint cột, được giữ thành 11 vòng trong (`holes`) của polygon `PUBLIC`. Chưa ghi vào bảng `obstacles` vì chưa xác minh loại đối tượng và **không có chiều cao thực tế**.

Tổng diện tích phần tô màu ~3.582,30 m², không phải diện tích toàn bộ B1 hoặc diện tích sàn của ga. Diện tích được tính theo số hóa ảnh, **không được xem là số đo khảo sát**.

## Quy ước tọa độ từ ảnh chụp

Hệ tọa độ cục bộ XY, đơn vị mét, không sử dụng GPS:

- `X = (image_x - 421.0) / ((1628.0-421.0) / 190.0)`
- `Y = (image_y - 477.0) / ((646.5-477.0) / 26.675)`

Gốc local `(0,0)` đặt tại giao **trục 0 × OD** trong screenshot; X tăng về trục 19, Y tăng từ OD về OA (chiều xuống trên ảnh). Mốc này là **mốc quy ước trong phạm vi screenshot**, không phải tọa độ địa chính hay hệ VN-2000. Nếu căn chỉnh lại trực tiếp từ CAD hoặc dữ liệu QGIS vector gốc, cần cập nhật phép chuyển hệ trước khi có graph.

> Cảnh báo quan trọng: `GeoJSON` thông thường theo RFC 7946 được hiểu theo kinh/vĩ độ WGS84. File GeoJSON ở đây chỉ là định dạng đối tượng hình học cho review **trong hệ XY cục bộ mét**. Không đưa lên nền địa lý như GPS, không gán EPSG:4326. File JSON nhập vào PostGIS chỉ rõ SRID 0 để tránh nhận nhầm hệ tọa độ.

## Dữ liệu tạo lại từ ảnh

- `data/b1_digitized/b1_digitized_review.png` – ảnh đối chiếu biên polygon trên Screenshot (435).
- `data/b1_digitized/b1_geometry_screenshot435.json` – file JSON của lần số hóa từ ảnh, có hai `spaces`.
- `data/b1_digitized/b1_walkable_review.geojson` – hai polygon phục vụ kiểm tra bằng phần mềm hình học / GIS, tọa độ cục bộ.
- `data/b1_digitized/b1_column_holes_review.geojson` – 11 footprint cột/vùng khuyết có khả năng là vật cản, **chỉ để xác minh**.
- `data/b1_digitized/b1_digitization_metrics.json` – tham số hiệu chuẩn, diện tích, bounding boxes, trạng thái xác minh.
- `tools/digitize_b1_screenshot.py` – chạy lại số hóa ảnh màu từ screenshot (Pillow/OpenCV/Shapely).

## Xem trước trong giao diện 3D

Mở http://localhost:5173, chọn ga Nhà hát Thành phố. Frontend đã được cập nhật để vẫn **hiển thị các polygon B1 tại Z=0 tạm thời** khi `levels.floor_z_m IS NULL`. Cao độ tạm này chỉ phục vụ trình bày, không ghi vào database, và **API vẫn từ chối routing node tại tầng có cao độ chưa xác minh**.

## Các việc cần người dùng kiểm tra trước khi triển khai graph

1. Dùng `b1_digitized_review.png` so với đường bao các vùng tô trực tiếp trong QGIS, ưu tiên kiểm tra biên tường/cột, đặc biệt các đoạn hẹp.
2. Xác nhận 11 vòng khuyết có đúng là các cột/vật cản hay không.
3. Bổ sung hình học hoặc chọn vị trí của các **cổng soát vé** để nối `PUBLIC` ↔ `PAID` (mỗi chiều là cạnh riêng, hướng và quyền vé được cấu hình tương ứng).
4. Xác minh cao độ **mặt sàn đi bộ B1** chứ không lấy cao độ kết cấu một cách máy móc; sau đó tạo `nav_nodes(PointZ)` và `nav_edges(LineStringZ)`.
5. Xác minh lối được ghi `(FUTURE)` trong bản vẽ lịch sử có đang vận hành hay không trước khi tạo route tới đó.

## Tái tạo polygon từ screenshot

```sh
pip install -r tools/requirements-digitize.txt
python tools/digitize_b1_screenshot.py 'data/source/Screenshot (435).webp' --out data/b1_digitized
```
