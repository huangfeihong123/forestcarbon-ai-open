"""数据质量门控（V2 强化）。

V1 蓝图 9.1 的判断："最大风险不是算法，而是输入质量。"
故此处把样地校验从"字段存在性"升级为：
  - 必填字段存在
  - 经纬度取值域（中国陆域粗范围）+ 可解析
  - AGB 取值域（非负、非异常大）
  - plot_id 重复检测、坐标重复点检测
  - 生态区标签存在性（缺失则警告，影响路由）
返回 (errors, warnings)：errors 阻断流程，warnings 仅提示并留痕。
"""

from __future__ import annotations

from csv import DictReader
from pathlib import Path

REQUIRED_PLOT_FIELDS = {"plot_id", "lat", "lon", "forest_type", "agb_mg_ha"}
RECOMMENDED_PLOT_FIELDS = {"eco_region", "forest_zone", "data_source_level"}

# 中国陆域粗范围（粗校验坐标系/录入错误，非精确边界）
LAT_RANGE = (3.0, 54.0)
LON_RANGE = (73.0, 136.0)
AGB_MAX = 600.0  # Mg/ha，超过基本是录入错误


def _to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def validate_plots(csv_path: str) -> tuple[list[str], list[str]]:
    """返回 (errors, warnings)。"""
    errors: list[str] = []
    warnings: list[str] = []
    path = Path(csv_path)
    if not path.exists():
        return [f"缺少文件: {csv_path}"], warnings

    with path.open("r", encoding="utf-8") as handle:
        reader = DictReader(handle)
        fields = set(reader.fieldnames or [])
        missing = REQUIRED_PLOT_FIELDS - fields
        if missing:
            return [f"缺少必填字段: {', '.join(sorted(missing))}"], warnings
        rows = list(reader)

    if not rows:
        return ["样地模板无数据行"], warnings

    missing_recommended = RECOMMENDED_PLOT_FIELDS - fields
    if missing_recommended:
        warnings.append(
            f"缺少推荐字段 {', '.join(sorted(missing_recommended))}，将影响生态区路由与飞轮沉淀。"
        )

    seen_ids: set[str] = set()
    seen_coords: set[tuple[float, float]] = set()
    for i, row in enumerate(rows, start=1):
        pid = (row.get("plot_id") or "").strip()
        if not pid:
            errors.append(f"第 {i} 行 plot_id 为空")
        elif pid in seen_ids:
            errors.append(f"plot_id 重复: {pid}")
        else:
            seen_ids.add(pid)

        lat, lon = _to_float(row.get("lat")), _to_float(row.get("lon"))
        if lat is None or lon is None:
            errors.append(f"第 {i} 行经纬度无法解析")
        else:
            if not (LAT_RANGE[0] <= lat <= LAT_RANGE[1] and LON_RANGE[0] <= lon <= LON_RANGE[1]):
                warnings.append(f"第 {i} 行坐标 ({lat},{lon}) 超出中国陆域粗范围，请核对坐标系。")
            key = (round(lat, 5), round(lon, 5))
            if key in seen_coords:
                warnings.append(f"第 {i} 行坐标与已有样地重复: {key}")
            else:
                seen_coords.add(key)

        agb = _to_float(row.get("agb_mg_ha"))
        if agb is None:
            errors.append(f"第 {i} 行 agb_mg_ha 无法解析")
        elif agb < 0 or agb > AGB_MAX:
            errors.append(f"第 {i} 行 agb_mg_ha={agb} 超出合理取值域 [0, {AGB_MAX}]")

    return errors, warnings


# --- 向后兼容的旧接口（保留，返回 errors 列表）---

def validate_plot_template(csv_path: str) -> list[str]:
    errors, _ = validate_plots(csv_path)
    return errors


def validate_boundary_template(geojson_path: str) -> list[str]:
    path = Path(geojson_path)
    if not path.exists():
        return [f"缺少文件: {geojson_path}"]
    if path.suffix.lower() not in {".geojson", ".json"}:
        return ["边界模板必须是 GeoJSON 文件"]
    return []
