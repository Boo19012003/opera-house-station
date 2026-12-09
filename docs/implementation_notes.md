# Ghi chú thiết kế và giới hạn thực thi

## 1. Quyết định giữ từ bản UML đã duyệt

- `spaces` khác `nav_nodes`: polygon là hình học đi bộ và bối cảnh; node-edge là graph.
- `nav_edges` directed, `edge_profiles` chi phí theo profile; reverse arc phải tạo riêng.
- Scene Three.js sinh mesh từ polygon + độ cao. Không có bảng mặt/đỉnh B-Rep tường minh.

## 2. Trạng thái và an toàn của dữ liệu

- `OPEN` là dữ liệu có thể xét cho routing; `UNKNOWN`, `PLANNED`, `CLOSED` đều loại.
- Mỗi node hợp lệ khi XY nằm trong polygon space với dung sai 0.05m; mỗi edge có đầu/cuối PointZ với dung sai 0.05m. Hai tầng không nối trực tiếp bằng edge WALK.
- Trạng thái level `VERIFIED` hoặc `SIMULATED` mới được dùng trong API; `SIMULATED` chỉ dùng cho ga demo riêng (`DEMO_NAV`).
- `VALID_TICKET` là một điều kiện mô phỏng ở API, không xác nhận vé. `STAFF` không bao giờ được API công cộng cho phép.
- Trigger không thể tự xác minh hướng hoạt động thang cuốn, trạng thái thực tế, hoặc đảm bảo tất cả edge đi trong vùng đi bộ suốt chiều dài; cần quality checks và kiểm tra thực địa.
- Cấp `graph_revision` đang là metadata dự phòng, **chưa** tăng tự động khi sửa graph; API không cache. Khi triển khai cache phải làm trigger revision hoặc transaction update.
- `ST_IsValid` chủ yếu kiểm tra polygon 2D, không chứng nhận mesh 3D kín.

## 3. Dữ liệu nguồn và hiện trạng

- `51-1-1.pdf`: tường thuật thiết kế/xây dựng ga và mặt cắt điển hình, không phải bản đồ navigation chi tiết.
- `Mat_bang_B1.pdf`: phát hành 2017, có hệ trục và ghi chú FUTURE; không khẳng định lối đó đang mở.
- `Cac_loi_vao_B1.pdf`: ảnh cầu thang/hành lang, ghi chú thủ công; cần xác thực vị trí trên mặt bằng trước khi tạo node.
- `Kích thước lối đi số 4.txt`: phép tính dựa trên bản vẽ, xem là INFERRED.

## 4. Việc cần làm sau implementation v1

1. Tạo công cụ số hóa/nhập CSV/GeoJSON local XY có audit và giao diện hiệu chỉnh cao độ.
2. Xây network thực cho B1, xác định điểm chuyển tầng B1–B4 trên các mặt bằng chưa có.
3. Thêm validator tuyến nằm trong hợp vùng đi bộ và không cắt obstacle (lưu ý lối đi qua cửa phải đánh dấu `DOOR`/`GATE`).
4. Lập integration tests Postgres/PostGIS cho trigger, các truy vấn closure và fare zones.
5. Bổ sung quản lý revision, quy trình xác minh hiện trạng và đánh giá navigation qua khảo sát thực địa.
