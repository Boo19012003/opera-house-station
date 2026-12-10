import json
from pathlib import Path

INPUT_FILE = Path(r"data/b1/b1_facilities.geojson")
OUTPUT_FILE = Path(r"data/b1/b1_facilities_fix.geojson")

# False: Tăng ID theo từng feature (B1_BENCH_01, B1_BENCH_02, B1_BENCH_03, ...)
# True : Gom nhóm theo từng chiếc ghế (1 footprint chính + 4 visual component dùng chung 1 ID)
GROUP_BY_BENCH = False


def update_b1_facilities(input_path: Path, output_path: Path, group_by_bench: bool = False):
    with input_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    for feature in data.get("features", []):
        props = feature.get("properties", {})
        fid = props.get("floor_id")

        # Kiểm tra điều kiện facility_id hoặc group_id là "B2_BENCH_02" hoặc null
        if fid == "B2":
            props["floor_id"] = "B1"

    # Ghi ra file GeoJSON giữ định dạng gọn mỗi feature 1 dòng như file gốc
    with output_path.open("w", encoding="utf-8") as f:
        f.write('{\n')
        f.write(f'"type": {json.dumps(data.get("type", "FeatureCollection"))},\n')
        if "name" in data:
            f.write(f'"name": {json.dumps(data["name"], ensure_ascii=False)},\n')
        if "crs" in data:
            f.write(f'"crs": {json.dumps(data["crs"], ensure_ascii=False)},\n')
        f.write('"features": [\n')

        features = data.get("features", [])
        for i, feat in enumerate(features):
            comma = "," if i < len(features) - 1 else ""
            line = json.dumps(feat, ensure_ascii=False, separators=(",", ":"))
            f.write(f"{line}{comma}\n")

        f.write("]\n}\n")

    print(f"Hoàn tất).")


if __name__ == "__main__":
    update_b1_facilities(INPUT_FILE, OUTPUT_FILE, group_by_bench=GROUP_BY_BENCH)