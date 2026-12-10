
from qgis.core import *
from qgis.PyQt.QtCore import QVariant
from math import dist, isfinite
import unicodedata

project = QgsProject.instance()

# ==========================================
# 1. CẤU HÌNH
# ==========================================

SOURCE_LAYERS = {
    "G":  "ground_poi_access",
    "B1": "b1_poi_access",
    "B2": "b2_poi_access",
    "B4": "b4_poi_access"
}

# Chỉ đổi thành True nếu XY là tọa độ cục bộ
# của mô hình và có đơn vị mét.
LOCAL_XY_METRES = False

# ==========================================
# 2. ĐỌC CÁC LAYER NGUỒN
# ==========================================

sources = {}

for floor, layer_name in SOURCE_LAYERS.items():
    matches = project.mapLayersByName(layer_name)

    if len(matches) != 1:
        raise Exception(
            f"Cần đúng một layer: {layer_name}"
        )

    sources[floor] = matches[0]

crs = sources["G"].crs()

for floor, layer in sources.items():
    if layer.crs() != crs:
        raise Exception(f"CRS không đồng nhất: {floor}")

for layer_name in ["network_nodes", "network_edges"]:
    if project.mapLayersByName(layer_name):
        raise Exception(
            f"Layer {layer_name} đã tồn tại."
        )

# ==========================================
# 3. HÀM XỬ LÝ THUỘC TÍNH
# ==========================================

def get_attr(feature, *names):
    fields = feature.fields().names()

    for name in names:
        if name in fields:
            value = feature[name]

            if value is not None and value != NULL:
                if str(value).strip():
                    return value

    return None


def normalize(value):
    text = str(value or "").lower()
    text = text.replace("đ", "d")

    return "".join(
        c for c in unicodedata.normalize("NFD", text)
        if unicodedata.category(c) != "Mn"
    )


def classify_node(name, poi_type):
    text = normalize(f"{name or ''} {poi_type or ''}")
    text = text.replace("_", " ")

    rules = {
        "elevator": [
            "thang may", "elevator", "lift"
        ],
        "escalator": [
            "thang cuon", "escalator"
        ],
        "stairs": [
            "cau thang", "thang bo", "stair"
        ],
        "toilet": [
            "nha ve sinh", "toilet", "restroom"
        ],
        "bench": [
            "ghe", "bench", "seat"
        ],
        "charging": [
            "sac", "charging", "charge"
        ],
        "ticket_machine": [
            "may ban ve", "ticket machine", "tvm"
        ],
        "fare_gate": [
            "soat ve", "fare gate", "ticket gate"
        ],
        "platform": [
            "san ga", "platform"
        ],
        "entrance": [
            "loi vao", "cua vao", "entrance"
        ],
        "exit": [
            "loi ra", "cua ra", "exit"
        ],
        "junction": [
            "junction", "nut giao"
        ],
        "waypoint": [
            "waypoint", "chuyen huong"
        ]
    }

    for node_type, keywords in rules.items():
        if any(word in text for word in keywords):
            return node_type

    return "other"


# ==========================================
# 4. TẠO LAYER NODE
# ==========================================

nodes = QgsVectorLayer(
    "PointZ",
    "network_nodes",
    "memory"
)

nodes.setCrs(crs)
node_provider = nodes.dataProvider()

node_provider.addAttributes([
    QgsField("node_id", QVariant.String, len=32),
    QgsField("name", QVariant.String, len=150),
    QgsField("floor_id", QVariant.String, len=8),
    QgsField("node_type", QVariant.String, len=32),
    QgsField("z", QVariant.Double),
    QgsField("connector_id", QVariant.String, len=32)
])

nodes.updateFields()

node_features = []

# ==========================================
# 5. CHUYỂN ĐỔI POI THÀNH NODE
# ==========================================

for floor, layer in sources.items():

    features = sorted(
        layer.getFeatures(),
        key=lambda f: f.id()
    )

    for index, feature in enumerate(features, 1):

        geometry = feature.geometry()

        if (geometry.isEmpty()
                or geometry.isMultipart()
                or geometry.type() != QgsWkbTypes.PointGeometry):
            raise Exception(
                f"Geometry không hợp lệ: {floor}, "
                f"FID={feature.id()}"
            )

        point = next(geometry.vertices())

        x = point.x()
        y = point.y()

        # Ưu tiên cao độ trong bảng thuộc tính.
        z_value = get_attr(feature, "z", "Z", "elevation")

        # Nếu không có trường z, đọc từ PointZ.
        z = float(z_value) if z_value is not None else point.z()

        if not isfinite(z):
            raise Exception(
                f"Thiếu cao độ: {floor}, "
                f"FID={feature.id()}"
            )

        node_id = f"N_{floor}_{index:04d}"

        name = get_attr(feature, "name", "poi_name", "label")
        poi_type = get_attr(feature, "poi_type", "node_type")
        connector = get_attr(feature, "connector_id")

        node_type = classify_node(name, poi_type)

        new_feature = QgsFeature(nodes.fields())

        new_feature.setGeometry(
            QgsGeometry(QgsPoint(x, y, z))
        )

        new_feature.setAttributes([
            node_id,
            name,
            floor,
            node_type,
            z,
            connector
        ])

        node_features.append(new_feature)

    print(f"Tầng {floor}: {len(features)} Node")

ok, _ = node_provider.addFeatures(node_features)

if not ok:
    raise Exception("Không thể thêm Node")

nodes.updateExtents()

# ==========================================
# 6. TẠO LAYER EDGE
# ==========================================

edges = QgsVectorLayer(
    "LineStringZ",
    "network_edges",
    "memory"
)

edges.setCrs(crs)
edge_provider = edges.dataProvider()

edge_provider.addAttributes([
    QgsField("edge_id", QVariant.String, len=32),
    QgsField("from_node", QVariant.String, len=32),
    QgsField("to_node", QVariant.String, len=32),
    QgsField("from_floor", QVariant.String, len=8),
    QgsField("to_floor", QVariant.String, len=8),
    QgsField("edge_type", QVariant.String, len=32),
    QgsField("length_m", QVariant.Double),
    QgsField("direction", QVariant.Int),
    QgsField("wheelchair", QVariant.Bool)
])

edges.updateFields()

project.addMapLayer(edges)
project.addMapLayer(nodes)

# ==========================================
# 7. HÀM TẠO EDGE
# ==========================================

def add_edge(
    from_id,
    to_id,
    edge_type="corridor",
    direction=0,
    wheelchair=None,
    via=()
):

    if not LOCAL_XY_METRES:
        if (not crs.isValid()
                or crs.isGeographic()
                or crs.mapUnits() != QgsUnitTypes.DistanceMeters):
            raise Exception(
                "Cần xác nhận hệ tọa độ mét trước khi tính chiều dài."
            )

    if direction not in (-1, 0, 1):
        raise Exception("Direction chỉ nhận -1, 0 hoặc 1")

    if from_id == to_id:
        raise Exception("Hai Node phải khác nhau")

    lookup = {}

    for f in nodes.getFeatures():
        key = f["node_id"]
        if key in lookup:
            raise Exception(f"Trùng Node ID: {key}")
        lookup[key] = f

    if from_id not in lookup or to_id not in lookup:
        raise Exception("Không tìm thấy Node")

    start = lookup[from_id]
    end = lookup[to_id]

    p1 = next(start.geometry().vertices())
    p2 = next(end.geometry().vertices())

    from_floor = start["floor_id"]
    to_floor = end["floor_id"]

    prefix = (
        f"E_{from_floor}_"
        if from_floor == to_floor
        else "E_V_"
    )

    existing = [
        int(str(f["edge_id"])[len(prefix):])
        for f in edges.getFeatures()
        if str(f["edge_id"]).startswith(prefix)
        and str(f["edge_id"])[len(prefix):].isdigit()
    ]

    edge_id = f"{prefix}{max(existing, default=0) + 1:04d}"

    # Các đỉnh trung gian (x, y, z), nếu có.
    coords = [
        (p1.x(), p1.y(), p1.z()),
        *via,
        (p2.x(), p2.y(), p2.z())
    ]

    if not all(
        isfinite(v) for xyz in coords for v in xyz
    ):
        raise Exception("Tọa độ Edge không hợp lệ")

    length_m = sum(
        dist(a, b)
        for a, b in zip(coords, coords[1:])
    )

    if length_m <= 0:
        raise Exception("Edge có chiều dài bằng 0")

    if edge_type in ("stairs", "escalator"):
        wheelchair = False

    geometry = QgsGeometry.fromPolyline([
        QgsPoint(x, y, z)
        for x, y, z in coords
    ])

    feature = QgsFeature(edges.fields())
    feature.setGeometry(geometry)

    feature.setAttributes([
        edge_id,
        from_id,
        to_id,
        from_floor,
        to_floor,
        edge_type,
        round(length_m, 3),
        direction,
        wheelchair
    ])

    if edges.isEditable():
        ok = edges.addFeature(feature)
    else:
        ok, _ = edge_provider.addFeatures([feature])

    if not ok:
        raise Exception("Không thể thêm Edge")

    edges.updateExtents()
    edges.triggerRepaint()

    print(f"Đã tạo {edge_id}: {length_m:.3f} m")

    return edge_id


# ==========================================
# 8. HOÀN THÀNH
# ==========================================

print("=" * 40)
print(f"Tổng số Node: {nodes.featureCount()}")
print(f"Tổng số Edge: {edges.featureCount()}")
print("Đã tạo thành công hai layer.")
print("=" * 40)
