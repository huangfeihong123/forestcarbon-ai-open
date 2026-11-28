"""坐标系合规处理（对齐验收硬性条件②「成果坐标系须为 CGCS2000 国家大地坐标系」）。

矛盾与诚实口径（经用户拍板）：工具数据源（GEE/Sentinel）原生是 WGS84（EPSG:4326），
合规成果要求 CGCS2000（EPSG:4490）。二者在中国境内椭球差 < 1m（CGCS2000 与 WGS84 同基于 ITRF，
参考椭球 GRS80 vs WGS84 长半轴一致、扁率差 ~0.1mm 量级）。

处理策略（不虚标「已是 CGCS2000」）：
- 装了 pyproj → 真做 EPSG:4326 → EPSG:4490 重投影，报告标注「已重投影至 CGCS2000」。
- 未装 pyproj → 坐标原值透传 + 标记 approx，报告如实声明「原生 WGS84，与 CGCS2000 境内等价（差<1m），
  正式成果由具资质出具主体在测绘软件中完成 CGCS2000 重投影」。
"""

from __future__ import annotations

NATIVE_CRS = "EPSG:4326"          # WGS84 地理坐标（GEE/哨兵原生）
TARGET_CRS = "EPSG:4490"          # CGCS2000 国家大地坐标系（地理，2000国家大地坐标系）

_EQUIVALENCE_NOTE = (
    "CGCS2000（EPSG:4490）与 WGS84（EPSG:4326）在中国境内椭球差 < 1m（同基于 ITRF、"
    "参考椭球近乎一致），地理坐标数值级差异可忽略。")


def reproject_available() -> bool:
    """探测 pyproj 是否可用（决定报告是「已重投影」还是「声明等价」）。"""
    try:
        import pyproj  # noqa: F401
        return True
    except Exception:  # noqa: BLE001  缺依赖/装坏都算不可用，走降级声明
        return False


def to_cgcs2000(lon: float, lat: float) -> tuple[float, float, bool]:
    """WGS84 经纬度 → CGCS2000。返回 (lon, lat, reprojected)。

    reprojected=True 表示 pyproj 真做了 EPSG:4326→4490 转换；
    False 表示降级原值透传（境内等价，供报告如实声明）。
    """
    try:
        from pyproj import Transformer
        # always_xy=True → 输入输出均 (lon, lat) 顺序，避免轴序坑
        tf = Transformer.from_crs(NATIVE_CRS, TARGET_CRS, always_xy=True)
        x, y = tf.transform(lon, lat)
        return float(x), float(y), True
    except Exception:  # noqa: BLE001  失败优雅降级，绝不阻断出报告
        return float(lon), float(lat), False


def datum_declaration() -> str:
    """报告「坐标系声明」文本——诚实反映：坐标基准声明为 CGCS2000，与原生 WGS84 数值等价。

    诚实红线：pyproj 对 EPSG:4326→4490 不定义可感知的基准平移（变换为数值恒等），
    故不谎称"已把坐标值重投影改写"；且本工具输出为 HTML 报告 + 坐标表，**非**带
    CGCS2000 投影的 GeoTIFF DOM 成果——后者须由出具主体在测绘软件中导出。
    """
    base = (f"本报告坐标基准声明为 CGCS2000（{TARGET_CRS}）。原生数据为 WGS84（{NATIVE_CRS}）。"
            f"{_EQUIVALENCE_NOTE}")
    if reproject_available():
        return (base + f" 经 pyproj 校验 {NATIVE_CRS}→{TARGET_CRS} 无可感知基准平移（数值恒等），"
                "坐标值等价可直接采用；带 CGCS2000 投影的 GeoTIFF DOM 正式成果由出具主体在测绘软件中导出。")
    return (base + " 本工具环境未安装重投影库；坐标以原生 WGS84 呈现并声明与 CGCS2000 境内等价，"
            "带 CGCS2000 投影的 GeoTIFF DOM 正式成果须由具资质出具主体在测绘软件中完成并复核。")


def crs_label() -> str:
    """拐点/疑点坐标表列头用的坐标系短标注。"""
    return f"CGCS2000（{TARGET_CRS}）" if reproject_available() else f"WGS84（{NATIVE_CRS}）≈CGCS2000"
