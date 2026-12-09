# Metro Indoor Navigation – Thiết kế database v1.0 (review draft)

**Phạm vi:** Ga Nhà hát Thành phố. **Mục tiêu:** dẫn hướng trong nhà ga đến POI trên nhiều tầng; hình học 3D giản lược, không mô hình hóa kiến trúc chi tiết.

## 0. Kiến trúc và những giả định cần duyệt

- PostgreSQL + PostGIS là nguồn dữ liệu chuẩn; FastAPI/NetworkX đọc graph, Three.js dựng tầng, vật cản và tuyến đường.
- Sử dụng tọa độ **cục bộ** `(x, y, z)` đo bằng mét, trục Z thẳng đứng. Hệ quy chiếu chưa gán SRID địa lý; có thể dùng **SRID 0** và ghi rõ đơn vị trong `stations.xy_unit`. SRID 0 **không tự xác định đơn vị**.
- **Level** có `floor_z_m` được xác minh theo cao độ sàn hoàn thiện; không tự lấy mốc cấu kiện trong mặt cắt làm cao độ đi bộ. Ban đầu cho phép NULL.
- **Space** lưu footprint Polygon 2D của vùng có thể đi lại. **Obstacle** lưu footprint + chiều cao. **NavNode** là PointZ, **NavEdge** là directed LineStringZ.
- Mỗi cạnh **có hướng duy nhất**; lối hai chiều có hai bản ghi ngược nhau. Không suy ra kết nối chỉ vì các đường có cùng XY nhưng khác Z.
- Giá trị tên tầng, tọa độ lối ra, vị trí POI và trạng thái vận hành chỉ đưa vào CSDL khi có bằng chứng. Hệ thống hỗ trợ trạng thái `PLANNED` và `UNKNOWN` và không định tuyến qua chúng.
- Hình học B-Rep đơn giản được tạo khi hiển thị (extrude footprint); không duy trì riêng Vertex/Edge/Face trong CSDL v1 vì việc này không phục vụ thuật toán tìm đường.

## 1. UML nhóm core navigation

```mermaid
classDiagram
    direction LR

    class Level {
      +UUID id PK
      +UUID station_id FK
      +string code
      +decimal floor_z_m nullable
      +string verification_status
    }
    class Space {
      +UUID id PK
      +UUID level_id FK
      +string code
      +string type
      +string fare_zone
      +Polygon walkable_geom
      +string operational_status
    }
    class NavNode {
      +UUID id PK
      +UUID space_id FK
      +string node_type
      +PointZ geom
    }
    class NavEdge {
      +UUID id PK
      +UUID from_node_id FK
      +UUID to_node_id FK
      +UUID connector_id FK nullable
      +LineStringZ geom
      +string edge_type
      +string required_permission
      +string operational_status
    }
    class VerticalConnector {
      +UUID id PK
      +UUID station_id FK
      +string type
      +string code
      +string operational_status
    }
    class RoutingProfile {
      +UUID id PK
      +string code UNIQUE
      +string name
    }
    class EdgeProfile {
      +UUID edge_id PK_FK
      +UUID profile_id PK_FK
      +boolean allowed
      +decimal cost_seconds
      +boolean cost_estimated
    }
    class EdgeClosure {
      +UUID id PK
      +UUID edge_id FK
      +datetime starts_at
      +datetime ends_at nullable
      +string reason
    }
    class POICategory {
      +UUID id PK
      +string code UNIQUE
      +string name
    }
    class POI {
      +UUID id PK
      +UUID space_id FK
      +UUID category_id FK
      +string name
      +PointZ geom
      +string operational_status
    }
    class POIAccessNode {
      +UUID poi_id PK_FK
      +UUID node_id PK_FK
      +boolean is_primary
      +string approach_label
    }

    Level "1" --> "0..*" Space : contains
    Space "1" --> "0..*" NavNode : hosts
    NavNode "1" <-- "0..*" NavEdge : from_node
    NavNode "1" <-- "0..*" NavEdge : to_node
    VerticalConnector "0..1" <-- "0..*" NavEdge : connector
    NavEdge "1" --> "0..*" EdgeProfile : cost_per_profile
    RoutingProfile "1" --> "0..*" EdgeProfile : defines
    NavEdge "1" --> "0..*" EdgeClosure : closures
    Space "1" --> "0..*" POI : contains
    POICategory "1" --> "0..*" POI : classifies
    POI "1" --> "0..*" POIAccessNode : accessible_at
    NavNode "1" --> "0..*" POIAccessNode : serves

```

## 2. UML nhóm không gian và nguồn

```mermaid
classDiagram
    direction LR
    class Station {
      +UUID id PK
      +string code UNIQUE
      +string name
      +string local_origin
      +string z_reference
      +string xy_unit
      +int graph_revision
    }
    class Level {
      +UUID id PK
      +UUID station_id FK
      +string code
      +int sort_order
      +decimal floor_z_m nullable
      +string verification_status
    }
    class Space {
      +UUID id PK
      +UUID level_id FK
      +string type
      +string fare_zone
      +Polygon walkable_geom
      +UUID source_id FK nullable
    }
    class Obstacle {
      +UUID id PK
      +UUID level_id FK
      +string type
      +Polygon footprint_geom
      +decimal base_z_m
      +decimal height_m
      +UUID source_id FK nullable
    }
    class VerticalConnector {
      +UUID id PK
      +UUID station_id FK
      +string type
      +decimal width_m nullable
      +string operational_status
      +UUID source_id FK nullable
    }
    class POI {
      +UUID id PK
      +UUID space_id FK
      +string name
      +PointZ geom
      +UUID source_id FK nullable
    }
    class DataSource {
      +UUID id PK
      +string title
      +string source_type
      +date issued_on nullable
      +string evidence_quality
      +string file_reference
    }
    Station "1" --> "0..*" Level : levels
    Station "1" --> "0..*" VerticalConnector : connectors
    Level "1" --> "0..*" Space : spaces
    Level "1" --> "0..*" Obstacle : barriers
    Space "1" --> "0..*" POI : places
    DataSource "0..1" <-- "0..*" Level : evidence
    DataSource "0..1" <-- "0..*" Space : evidence
    DataSource "0..1" <-- "0..*" Obstacle : evidence
    DataSource "0..1" <-- "0..*" VerticalConnector : evidence
    DataSource "0..1" <-- "0..*" POI : evidence

```

**Ghi chú:** `UUID PK` là khóa chính; `FK` là khóa ngoại. `EdgeProfile` và `POIAccessNode` dùng khóa chính ghép. `source_id` trong `levels`, `spaces`, `obstacles`, `vertical_connectors`, `nav_edges`, `pois` tham chiếu `data_sources`, nhưng một số mối quan hệ được rút gọn trong sơ đồ để dễ đọc.

## 3. Data dictionary – 14 bảng

### Nhóm không gian (5 bảng)

| Bảng | Trường cần lưu | Ràng buộc chính |
|---|---|---|
| `stations` | `id UUID PK`, `code TEXT UNIQUE`, `name TEXT`, `local_origin TEXT`, `z_reference TEXT`, `xy_unit TEXT='m'`, `graph_revision INTEGER` | Một phiên bản graph tăng khi thay dữ liệu ảnh hưởng điều hướng; nguồn gốc tọa độ được ghi cụ thể. |
| `levels` | `id UUID PK`, `station_id FK`, `code TEXT`, `sort_order INTEGER`, `floor_z_m NUMERIC NULL`, `verification_status TEXT`, `source_id FK NULL` | `UNIQUE(station_id, code)`; chưa xác minh Z thì không đưa vào mạng định tuyến. |
| `spaces` | `id UUID PK`, `level_id FK`, `code TEXT`, `type TEXT`, `fare_zone TEXT`, `walkable_geom geometry(Polygon,0)`, `operational_status TEXT`, `source_id FK NULL` | Polygon hợp lệ, không tự ý đi xuyên tường; `fare_zone`: PUBLIC/PAID/STAFF/RESTRICTED. |
| `obstacles` | `id UUID PK`, `level_id FK`, `type TEXT`, `footprint_geom geometry(Polygon,0)`, `base_z_m NUMERIC`, `height_m NUMERIC`, `source_id FK NULL` | `type`: WALL/COLUMN/BLOCKED_AREA; `height_m>0`. Để dựng 3D và kiểm tra đường xuyên vật cản. |
| `vertical_connectors` | `id UUID PK`, `station_id FK`, `code TEXT`, `type TEXT`, `width_m NUMERIC NULL`, `operational_status TEXT`, `source_id FK NULL` | `type`: STAIRS/ESCALATOR/ELEVATOR/RAMP; cạnh có `connector_id` tương ứng liên kết các điểm dừng trên những tầng liên quan. |

### Nhóm core navigation (5 bảng)

| Bảng | Trường cần lưu | Ràng buộc chính |
|---|---|---|
| `nav_nodes` | `id UUID PK`, `space_id FK`, `node_type TEXT`, `geom geometry(PointZ,0)` | Mỗi node thuộc đúng một space, tọa độ Z khớp cao độ thực của vị trí; các node chỗ lên/xuống được xác nhận từ bản vẽ. |
| `nav_edges` | `id UUID PK`, `from_node_id FK`, `to_node_id FK`, `connector_id FK NULL`, `geom geometry(LineStringZ,0)`, `edge_type TEXT`, `required_permission TEXT`, `operational_status TEXT`, `source_id FK NULL` | Cạnh có hướng; `edge_type`: WALK/STAIRS/ESCALATOR/ELEVATOR/RAMP/GATE/DOOR/ENTRANCE. Chỉ định tuyến nếu OPEN và thỏa permission. |
| `routing_profiles` | `id UUID PK`, `code TEXT UNIQUE`, `name TEXT` | Bắt đầu với DEFAULT, STEP_FREE; có thể thêm FASTEST, AVOID_ESCALATOR mà không đổi graph. |
| `edge_profiles` | `(edge_id FK, profile_id FK) PK`, `allowed BOOLEAN`, `cost_seconds NUMERIC`, `cost_estimated BOOLEAN` | Mỗi cạnh có cấu hình rõ cho mỗi profile. Để `allowed=true`, chi phí phải dương và có giá trị. |
| `edge_closures` | `id UUID PK`, `edge_id FK`, `starts_at TIMESTAMPTZ`, `ends_at TIMESTAMPTZ NULL`, `reason TEXT` | Khoảng thời gian hợp lệ; cạnh đóng tại thời điểm truy vấn được loại khỏi đồ thị. Dùng cho thay đổi tạm thời, không xóa topology gốc. |

### Nhóm POI và nguồn (4 bảng)

| Bảng | Trường cần lưu | Ràng buộc chính |
|---|---|---|
| `poi_categories` | `id UUID PK`, `code TEXT UNIQUE`, `name TEXT` | Danh mục: ENTRANCE, TICKET_MACHINE, FARE_GATE, TOILET, INFORMATION, ELEVATOR, PLATFORM, ... |
| `pois` | `id UUID PK`, `space_id FK`, `category_id FK`, `name TEXT`, `geom geometry(PointZ,0)`, `operational_status TEXT`, `source_id FK NULL` | Chỉ thêm POI thực tế khi có vị trí được xác minh; loại và tên không đồng nghĩa vị trí tiếp cận. |
| `poi_access_nodes` | `(poi_id FK, node_id FK) PK`, `is_primary BOOLEAN`, `approach_label TEXT` | Một POI có thể được tiếp cận từ nhiều phía; route đến access node, không route đến tâm vật thể. |
| `data_sources` | `id UUID PK`, `title TEXT`, `source_type TEXT`, `issued_on DATE NULL`, `evidence_quality TEXT`, `file_reference TEXT` | `source_type`: DRAWING/SECTION/PHOTO/SURVEY/INFERRED; phân biệt dữ liệu gốc và suy diễn. |

## 4. Quy tắc bảo toàn dữ liệu cần triển khai

1. **Endpoint integrity**: `nav_edges.geom` bắt đầu/kết thúc tại tọa độ các node liên kết với sai số cho phép theo đơn vị mét; `from_node_id != to_node_id` trừ trường hợp đặc biệt chủ động khai báo.
2. **Floor/space consistency**: node ở một space của tầng có Z phù hợp mặt sàn (hoặc landing thực tế); kiểm tra `PointOnSurface` hay buffer tolerance theo XY và Z riêng.
3. **Inter-floor constraints**: cạnh chuyển tầng phải liên kết với `vertical_connectors`; không nối trực tiếp hai tầng khác nhau bằng WALK thông thường.
4. **Walkability**: các đoạn WALK không đi xuyên vùng obstacle, không xuyên qua tường; đường chuyển space chỉ qua cửa/gate/chuyển tiếp đã khai báo.
5. **Direction**: thang cuốn đi một chiều chỉ tạo arc thuận; cầu thang bộ hai chiều tạo hai arc, nếu thực tế cho phép.
6. **Fare controls**: `spaces.fare_zone` phân biệt PUBLIC/PAID/STAFF/RESTRICTED; cạnh qua cổng được phân loại GATE và có `required_permission = VALID_TICKET` nếu hướng vào khu PAID. Hướng ra có thể có quyền khác. Các edge đi vào STAFF cần quyền phù hợp.
7. **Profile-specific routing**: một arc thiếu cấu hình `edge_profiles` với profile đang tìm không được xem là đi được; STEP_FREE loại các thang không phù hợp.
8. **Status/time**: `PLANNED`, `UNKNOWN`, `CLOSED`, active closure đều bị loại khỏi route thông thường; không giả định lối ghi FUTURE trên bản vẽ 2017 đã hoạt động.
9. **POI accessibility**: một POI hiển thị được chỉ khi có ít nhất một `poi_access_nodes` hợp lệ khi bật chức năng dẫn đến POI đó.
10. **Source and uncertainty**: không suy đoán thành dữ liệu verified; lưu source và ghi `cost_estimated=true` cho thời gian chờ thang máy/đi thang cuốn khi chưa đo thực tế.

Phần kiểm tra XY polygon nên dùng các hàm PostGIS phù hợp; `ST_IsValid` là kiểm tra hình học 2D, không thể thay thế việc kiểm tra topology mạng hoặc mesh kín trong không gian 3D.

## 5. Truy vấn chạy thuật toán (quy ước)

`GET /route?from_node=<uuid>&to_poi=<uuid>&profile=DEFAULT&ticket=HAS_VALID_TICKET`

Backend lấy các `poi_access_nodes` hợp lệ cho POI đích, lọc `nav_edges` theo trạng thái, closures, `required_permission`, và `edge_profiles`. Sau đó chạy Dijkstra/A* theo `cost_seconds` với mục tiêu tập node. Kết quả gồm `edge_ids`, polyline XYZ, `distance_m` và `estimated_seconds`. Dữ liệu route không phải một bảng trong DB v1.

## 6. Những giả định dựa trên dữ liệu nguồn

- Tài liệu **51-1-1.pdf**, trang 2: nhà ga bốn tầng ngầm, chiều dài thiết kế 190m và năm lối vào theo hồ sơ năm 2020.
- **Mat_bang_B1.pdf**, một trang: mặt bằng B1 với hệ trục 0–19, OD–OA, AREA 1–3 và các ghi chú UNION SQUARE ENTRANCE UPDATE, SATRA TAX PLAZA ENTRANCE (FUTURE). Đây là bản vẽ phát hành 2017, không mặc nhiên phản ánh trạng thái vận hành hiện tại.
- **Cac_loi_vao_B1.pdf**, trang 8–12: ảnh hành lang, cầu thang lối 4 và ghi chép số đo sơ bộ.
- **Kích thước lối đi số 4.txt**: các số đo suy từ bản vẽ; dùng dưới dạng **INFERRED** cho đến khi kiểm tra CAD hoặc đo bổ sung, không tự mặc định là kích thước chuẩn chính thức.
- IE402 **Chương 6**, trang 16: mô hình UDM/LOD4 + network 3D cho điều hướng trong nhà. Đây là cơ sở chọn thiết kế navigation-first.

## 7. Phạm vi cố ý không đưa vào phiên bản 1

Không lưu bảng `mesh_vertices`, `mesh_faces`, `materials`, `train`, `rail_tracks`, `session_history`, `user_accounts`. B-Rep hiển thị được sinh từ footprint+chiều cao. Nếu sau này môn học yêu cầu topology B-Rep tường minh (Node-Edge-Face-Solid), có thể tách mô-đun geometry bổ sung, không thay đổi lõi điều hướng.

**Điểm cần duyệt:** sự phù hợp của 14 bảng, cách chia POI/node, mô hình cung một chiều, xử lý vé/cổng và các profile. Sau khi duyệt mới thực hiện DDL SQL và seed dữ liệu thực tế.
