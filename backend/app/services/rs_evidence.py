"""遥感证据服务（任务2 · 变化检测/靶向核查拳头功能）。

面向造林碳汇项目核查（对齐 CEC《CCER 审定/核查实施细则》§9.4 项目实施与设计文件符合性核查）：
给定项目 AOI（小班边界）+ 基线/监测时间窗 → 拉真 Sentinel-2 影像 → NDVI 时序变化 →
网格化检出疑点斑块（未见造林 / 疑似毁林 / 显著扰动）→ **在真影像上标注** →
产出可嵌报告/看板的证据图（PNG base64）+ 靶向现场核查清单。

定位（诚实）：**辅助验证 + 靶向现场抽样**，不替代法定现场核查；变化检测是遥感真正稳的能力
（相对变化不需绝对精度）。绕开 GCP thumbnails 权限：sampleRectangle → PIL → PNG。
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field

from app.compliance import crs
from app.compliance.data_source import assess_data_source, resolve_source_template
from app.ingest.gee import GEEAdapter

# 每个网格单元判定阈值（NDVI 变化）。造林预期 NDVI 上升。
# 用**像素占比**而非单元均值——毁林/清林是局部的，均值会被稀释。
DEFOREST_DROP = -0.15     # 单像素 NDVI 明显下降 → 疑似毁林/扰动
DROP_FRAC = 0.12          # 单元内跌破 DEFOREST_DROP 的像素占比 ≥ 此值 → 标疑点
NO_GROWTH_MAX = 0.05      # 造林区 NDVI 几乎无上升 → 未见造林疑点（AOI 内本应造林）
GROWTH_FRAC = 0.6         # 造林区应有≥此占比像素上升；不足则疑"未见造林"
GRID = 8                  # AOI 切 GRID×GRID 网格做斑块级判定


@dataclass
class RSEvidence:
    ok: bool
    reason: str = ""
    baseline_png: str = ""            # base64 RGB（项目前基线）
    monitoring_png: str = ""          # base64 RGB（监测期）
    annotated_png: str = ""           # base64 监测期 RGB + 疑点框标注
    anomalies: list[dict] = field(default_factory=list)  # 疑点斑块清单
    stats: dict = field(default_factory=dict)
    boundary_rings: list = field(default_factory=list)   # 各小班地块外环 [[[lon,lat],...],...]（对齐 §9.8）


def _to_b64_png(arr) -> str:
    from PIL import Image
    im = Image.fromarray(arr, "RGB")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _all_rings(geojson: dict) -> list[list[list[float]]]:
    """取**所有小班地块**的外环列表 [[[lon,lat],...], ...]。

    支持 FeatureCollection（多 Feature，每 Feature 一个小班）/Feature/Geometry，
    几何为 Polygon 或 MultiPolygon（多分散地块）。真实造林项目边界常是多小班，
    须逐块取，勿只取第一块（旧 bug）。
    """
    g = geojson
    geoms: list[dict] = []
    if g.get("type") == "FeatureCollection":
        for f in g.get("features", []):
            geoms.append(f["geometry"] if f.get("type") == "Feature" else f)
    elif g.get("type") == "Feature":
        geoms.append(g["geometry"])
    else:
        geoms.append(g)
    rings: list[list[list[float]]] = []
    for gm in geoms:
        t = gm.get("type")
        c = gm.get("coordinates")
        if t == "Polygon":
            rings.append(c[0])
        elif t == "MultiPolygon":
            for poly in c:
                rings.append(poly[0])
        else:
            raise ValueError(f"不支持的边界几何类型：{t}")
    if not rings:
        raise ValueError("边界 geojson 无有效多边形")
    return rings


def _bbox_of(rings: list[list[list[float]]], buf: float = 0.008) -> list[float]:
    """所有地块的**联合包围盒**（影像按此拉一次，覆盖全部小班）。"""
    lons = [p[0] for ring in rings for p in ring]
    lats = [p[1] for ring in rings for p in ring]
    return [min(lons) - buf, min(lats) - buf, max(lons) + buf, max(lats) + buf]


def _ring_area_ha(ring: list[list[float]]) -> float:
    """单环面积（公顷）——等距圆柱近似（小面积足够，随纬度做 cos 校正）。"""
    import math
    if len(ring) < 3:
        return 0.0
    lat0 = sum(p[1] for p in ring) / len(ring)
    kx = 111320.0 * math.cos(math.radians(lat0))
    ky = 110540.0
    pts = [(p[0] * kx, p[1] * ky) for p in ring]
    s = 0.0
    for i in range(len(pts) - 1):
        s += pts[i][0] * pts[i + 1][1] - pts[i + 1][0] * pts[i][1]
    return abs(s) / 2.0 / 1e4


def _polygon_area_ha(rings: list[list[list[float]]]) -> float:
    """所有地块面积之和（公顷）。"""
    return sum(_ring_area_ha(r) for r in rings)


def _ll_to_px(lon, lat, bbox, w, h):
    """经纬度 → 像素坐标（与 sampleRectangle 的 bbox 线性映射一致；影像行 y 向下=纬度减）。"""
    min_lon, min_lat, max_lon, max_lat = bbox
    x = (lon - min_lon) / (max_lon - min_lon) * w
    y = (max_lat - lat) / (max_lat - min_lat) * h
    return x, y


def _boundary_mask(rings, bbox, h, w):
    """把**所有地块**栅格化成 H×W 的 bool 掩膜（任一地块内=True）。"""
    import numpy as np
    from PIL import Image, ImageDraw
    im = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(im)
    for ring in rings:
        poly = [tuple(_ll_to_px(lon, lat, bbox, w, h)) for lon, lat in ring]
        draw.polygon(poly, fill=1)
    return np.asarray(im, dtype=bool)


def _sample(ee, aoi, start, end, scale, cloud_pct):
    """在 AOI 上取一期 S2 中值合成的 RGB(uint8) + NDVI(float) 数组。"""
    import numpy as np

    def mask(img):
        qa = img.select("QA60")
        m = qa.bitwiseAnd(1 << 10).eq(0).And(qa.bitwiseAnd(1 << 11).eq(0))
        return img.updateMask(m)

    comp = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
            .filterBounds(aoi).filterDate(start, end)
            .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", cloud_pct))
            .map(mask).select(["B4", "B3", "B2", "B8"]).median()
            .reproject(crs="EPSG:3857", scale=scale))
    d = comp.sampleRectangle(region=aoi, defaultValue=0).getInfo()["properties"]
    b = {k: np.asarray(d[k], dtype="float32") for k in ("B4", "B3", "B2", "B8")}
    h = min(v.shape[0] for v in b.values())
    w = min(v.shape[1] for v in b.values())
    b = {k: v[:h, :w] for k, v in b.items()}
    rgb = np.clip(np.stack([b["B4"], b["B3"], b["B2"]], axis=-1) / 3000.0 * 255, 0, 255).astype("uint8")
    denom = (b["B8"] + b["B4"])
    ndvi = np.where(denom > 1e-6, (b["B8"] - b["B4"]) / denom, 0.0)
    return rgb, ndvi


def _sample_sar(ee, aoi, start, end, scale):
    """在 AOI 上取一期 Sentinel-1 VH 后向散射中值合成（dB）。用于变化佐证。

    S1_GRD 的 VH 已是 dB 量纲。红树林被清除/退化 → VH 显著下降；
    而潮汐/物候引起的 NDVI 波动通常不伴随 VH 同步下降——据此区分真损毁与假阳。
    """
    import numpy as np
    comp = (ee.ImageCollection("COPERNICUS/S1_GRD")
            .filterBounds(aoi).filterDate(start, end)
            .filter(ee.Filter.eq("instrumentMode", "IW"))
            .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH"))
            .select("VH").median()
            .reproject(crs="EPSG:3857", scale=scale))
    d = comp.sampleRectangle(region=aoi, defaultValue=0).getInfo()["properties"]
    return np.asarray(d["VH"], dtype="float32")


def _s2_mean_cloud(ee, aoi, start, end, cloud_pct):
    """采一期 S2 集合的逐景 CLOUDY_PIXEL_PERCENTAGE 均值（拿不到→None）。"""
    s2 = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
          .filterBounds(aoi).filterDate(start, end)
          .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", cloud_pct)))
    if int(s2.size().getInfo()):
        mc = s2.aggregate_mean("CLOUDY_PIXEL_PERCENTAGE").getInfo()
        return round(float(mc), 1) if mc is not None else None
    return None


def _capture_scene_meta(ee, aoi, baseline: dict, monitoring: dict, cloud_pct) -> dict:
    """best-effort 采基线/监测两期逐景元数据（合规参数溯源）：S2 云量均值 + S1 相对轨道号。

    诚实红线：GEE 拿得到就填真值，拿不到（如 S1 覆盖空洞）留 None → 报告显占位，绝不编。
    每项独立 try/except，一项失败不影响另一项，全失败也不阻断主流程。
    """
    out: dict = {"cloud_pct_actual": None, "baseline_cloud_pct": None, "orbit": None}
    try:
        out["cloud_pct_actual"] = _s2_mean_cloud(ee, aoi, monitoring["start"], monitoring["end"], cloud_pct)
    except Exception:  # noqa: BLE001  采不到就留 None，不编
        pass
    try:
        out["baseline_cloud_pct"] = _s2_mean_cloud(ee, aoi, baseline["start"], baseline["end"], cloud_pct)
    except Exception:  # noqa: BLE001
        pass
    try:
        s1 = (ee.ImageCollection("COPERNICUS/S1_GRD")
              .filterBounds(aoi).filterDate(monitoring["start"], monitoring["end"])
              .filter(ee.Filter.eq("instrumentMode", "IW")))
        orbits = s1.aggregate_array("relativeOrbitNumber_start").distinct().getInfo()
        if orbits:
            out["orbit"] = "/".join(str(int(o)) for o in sorted(orbits)[:4])
    except Exception:  # noqa: BLE001
        pass
    return out


def export_cgcs2000_geotiff(rgb, bbox: list[float], out_path: str) -> tuple[str | None, str]:
    """把标注 RGB 写成 EPSG:4490（CGCS2000）地理坐标 GeoTIFF 成果（条件② 落地）。返回 (path|None, note)。

    诚实：CGCS2000 与 WGS84 地理格网数值等价（<1m、无可感知基准平移），故以 EPSG:4490 标注**同一格网、
    不重采样**——这是合规 GeoTIFF 成果的正当做法；正射/DEM 级 DOM 由具资质机构复核。缺 rasterio 优雅降级留因。
    """
    try:
        import numpy as np
        import rasterio
        from rasterio.transform import from_bounds
        h, w = rgb.shape[:2]
        min_lon, min_lat, max_lon, max_lat = bbox
        transform = from_bounds(min_lon, min_lat, max_lon, max_lat, w, h)
        arr = np.transpose(np.ascontiguousarray(rgb), (2, 0, 1))   # HWC → CHW
        with rasterio.open(out_path, "w", driver="GTiff", height=h, width=w,
                           count=3, dtype="uint8", crs="EPSG:4490", transform=transform) as dst:
            dst.write(arr)
        return out_path, "EPSG:4490（CGCS2000）地理坐标 GeoTIFF；与源 WGS84 格网数值等价、未重采样。"
    except Exception as exc:  # noqa: BLE001  缺 rasterio/写盘失败不阻断主流程，留真因
        return None, f"GeoTIFF 成果导出不可用（{type(exc).__name__}）；正式 CGCS2000 GeoTIFF 由出具主体在测绘软件导出。"


# VH(dB) 变化阈值：≤ 此值视为 SAR 佐证的结构性损失（红树林清除/退化）
SAR_CORROBORATE_DVH = -1.5


_RS_STAGES = 6   # 供 SSE 进度：校验/基线/监测/检测/出图/完成


def build_evidence(aoi_bbox: list[float] | None, baseline: dict, monitoring: dict,
                   *, scale_m: int = 30, cloud_pct: int = 40,
                   expect_afforestation: bool = True,
                   corroborate_sar: bool = False,
                   boundary_geojson: dict | None = None,
                   adapter: GEEAdapter | None = None,
                   geotiff_out: str | None = None,
                   on_progress=None) -> RSEvidence:
    """产出遥感变化证据。传 `boundary_geojson`（项目小班边界）则：影像按边界包围盒拉、
    疑点**只保留落在边界内**、监测图叠加边界轮廓、并算面积（对齐 DOE 边界/面积核实）。
    否则用 aoi_bbox=[min_lon,min_lat,max_lon,max_lat] 矩形。windows={start,end}。
    `on_progress(step,total,label)` 供 SSE 实时进度（可选）。
    """
    prog = on_progress or (lambda *a: None)
    from os import getenv

    import numpy as np
    # 影像源：gee（走 Google，境外）/ stac（走 AWS Earth Search 公开 S2，境内可达）。
    # 默认 gee 保持既有行为/测试；生产境内部署设 RS_IMAGERY_SOURCE=stac。
    source = getenv("RS_IMAGERY_SOURCE", "gee").strip().lower()

    rings = None
    area_ha = None
    if boundary_geojson is not None:
        try:
            rings = _all_rings(boundary_geojson)          # 所有小班地块
            aoi_bbox = _bbox_of(rings)                     # 联合包围盒
            area_ha = round(_polygon_area_ha(rings), 2)    # 各地块面积之和
        except Exception as exc:  # noqa: BLE001
            return RSEvidence(ok=False, reason=f"边界解析失败：{exc}")
    if not aoi_bbox:
        return RSEvidence(ok=False, reason="缺少 aoi_bbox 或 boundary_geojson")

    ee = None
    aoi = None
    if source == "stac":
        from app.ingest import stac_s2
        try:
            prog(1, _RS_STAGES, "拉取基线期 Sentinel-2（境内公开源 Planetary Computer）")
            rgb_b, ndvi_b = stac_s2.sample(aoi_bbox, baseline["start"], baseline["end"], cloud_pct, scale_m)
            prog(2, _RS_STAGES, "拉取监测期 Sentinel-2（境内公开源 Planetary Computer）")
            rgb_m, ndvi_m = stac_s2.sample(aoi_bbox, monitoring["start"], monitoring["end"], cloud_pct, scale_m)
        except Exception as exc:  # noqa: BLE001
            return RSEvidence(ok=False, reason=f"境内 S2 源取数失败：{type(exc).__name__}: {str(exc)[:200]}")
    else:
        prog(0, _RS_STAGES, "校验 GEE 可用性")
        adapter = adapter or GEEAdapter()
        if not adapter.is_available():
            return RSEvidence(ok=False, reason=f"GEE 不可用：{adapter.last_error}")
        import ee as _ee
        ee = _ee
        try:
            aoi = ee.Geometry.Rectangle(aoi_bbox)
            prog(1, _RS_STAGES, "拉取基线期 Sentinel-2 影像")
            rgb_b, ndvi_b = _sample(ee, aoi, baseline["start"], baseline["end"], scale_m, cloud_pct)
            prog(2, _RS_STAGES, "拉取监测期 Sentinel-2 影像")
            rgb_m, ndvi_m = _sample(ee, aoi, monitoring["start"], monitoring["end"], scale_m, cloud_pct)
        except Exception as exc:  # noqa: BLE001
            return RSEvidence(ok=False, reason=f"{type(exc).__name__}: {str(exc)[:200]}")

    prog(3, _RS_STAGES, "NDVI 变化检测 + 边界内疑点")
    h = min(ndvi_b.shape[0], ndvi_m.shape[0])
    w = min(ndvi_b.shape[1], ndvi_m.shape[1])
    ndvi_b, ndvi_m = ndvi_b[:h, :w], ndvi_m[:h, :w]
    rgb_m = rgb_m[:h, :w]
    dndvi = ndvi_m - ndvi_b
    # 相对辐射归一化（境内 STAC 源）：两期合成有物候/大气系统性偏移（全区均匀升降），
    # 减去全区 ΔNDVI 中位数 → 只检测"偏离整体趋势的局部变化"（靶向疑点，去系统偏移假阳）。
    # GEE 源合成较一致，不做（保持既有行为/测试）。
    norm_offset = 0.0
    if source == "stac" and np.any(~np.isnan(dndvi)):
        norm_offset = float(np.nanmedian(dndvi))
        dndvi = dndvi - norm_offset

    inb = _boundary_mask(rings, aoi_bbox, h, w) if rings else None
    min_lon, min_lat, max_lon, max_lat = aoi_bbox
    anomalies, outside_change = [], 0
    gh, gw = max(1, h // GRID), max(1, w // GRID)
    for gy in range(GRID):
        for gx in range(GRID):
            y0, y1 = gy * gh, min(h, (gy + 1) * gh)
            x0, x1 = gx * gw, min(w, (gx + 1) * gw)
            if y0 >= y1 or x0 >= x1:
                continue
            cell = dndvi[y0:y1, x0:x1]
            in_cell = inb[y0:y1, x0:x1] if inb is not None else None
            # 有边界时只在边界内像素上判定
            vals = cell[in_cell] if in_cell is not None and in_cell.any() else cell.ravel()
            # 排除 NaN（境内 STAC 源标记的无数据/多云像素）——不当作变化，防假疑点。GEE 源无 NaN 不受影响。
            vals = vals[~np.isnan(vals)]
            if in_cell is not None and not in_cell.any():
                # 单元完全在边界外——统计"边界外显著变化"（边界外扩线索）但不列为疑点
                cv = cell[~np.isnan(cell)]
                if cv.size and float(np.mean(cv <= DEFOREST_DROP)) >= DROP_FRAC:
                    outside_change += 1
                continue
            if vals.size == 0:      # 单元全为无数据（多云）——跳过，不判定
                continue
            mean_d = float(np.mean(vals))
            drop_frac = float(np.mean(vals <= DEFOREST_DROP))
            grow_frac = float(np.mean(vals >= NO_GROWTH_MAX))
            kind = None
            if drop_frac >= DROP_FRAC:
                kind = "疑似毁林/扰动"
                risk = "high" if drop_frac >= 2 * DROP_FRAC else "medium"
            elif expect_afforestation and grow_frac < GROWTH_FRAC:
                kind, risk = "未见造林（边界内 NDVI 未普遍上升）", "medium"
            if kind:
                clon = min_lon + (x0 + x1) / 2 / w * (max_lon - min_lon)
                clat = max_lat - (y0 + y1) / 2 / h * (max_lat - min_lat)
                anomalies.append({
                    "anomaly_id": f"RS-{gy}{gx}", "risk_level": risk, "type": kind,
                    "ndvi_change": round(mean_d, 3), "drop_frac": round(drop_frac, 2),
                    "lat": round(clat, 5), "lon": round(clon, 5),
                    "px": [int(x0), int(y0), int(x1), int(y1)],
                })

    # SAR 佐证（可选）：用 S1 VH 双期变化区分"真损毁"与"潮汐/物候假阳"。
    # 默认关闭（保持既有行为/测试）；蓝碳等淹水场景开启。失败则优雅降级并留因，不阻断。
    sar_note = None
    if corroborate_sar and anomalies and ee is None:
        # STAC（境内源）暂不含 S1 SAR 佐证——诚实标注，疑点仅光学、请人工区分潮汐/物候。
        sar_note = "境内 S2 源（STAC）暂未接入 Sentinel-1 SAR 佐证：疑点为仅光学 NDVI 变化，须现场区分潮汐/物候/立地。"
        for a in anomalies:
            if a.get("ndvi_change", 0) < 0:
                a["confidence"] = "optical_only"
                a["confidence_note"] = "仅光学 NDVI 下降（境内源无 SAR 佐证）：须现场判读"
    elif corroborate_sar and anomalies:
        try:
            vh_b = _sample_sar(ee, aoi, baseline["start"], baseline["end"], scale_m)
            vh_m = _sample_sar(ee, aoi, monitoring["start"], monitoring["end"], scale_m)
            sh = min(vh_b.shape[0], vh_m.shape[0], h)
            sw = min(vh_b.shape[1], vh_m.shape[1], w)
            dvh = vh_m[:sh, :sw] - vh_b[:sh, :sw]
            corr = 0
            for a in anomalies:
                x0, y0, x1, y1 = a["px"]
                cell = dvh[y0:min(y1, sh), x0:min(x1, sw)]
                mv = float(np.mean(cell)) if cell.size else 0.0
                a["sar_dvh"] = round(mv, 2)
                # 仅对"NDVI 下降类"疑点做损毁佐证；"未见造林"类不适用
                is_loss = a["ndvi_change"] < 0
                a["sar_corroborated"] = bool(is_loss and mv <= SAR_CORROBORATE_DVH)
                if a["sar_corroborated"]:
                    a["confidence"] = "high"          # 光学+SAR 双降 → 结构性损毁，高置信
                    corr += 1
                elif is_loss:
                    a["confidence"] = "optical_only"  # 仅光学下降 → 需区分潮汐/物候
                    a["confidence_note"] = "仅光学 NDVI 下降、SAR 未同步下降：可能为潮汐/物候，须现场判读区分"
                else:
                    a["confidence"] = "n/a"
            sar_note = (f"SAR 佐证：{corr}/{len(anomalies)} 个疑点获 Sentinel-1 VH 同步下降"
                        f"（≤{SAR_CORROBORATE_DVH}dB）佐证为结构性损毁；其余仅光学下降者标记'需区分潮汐/物候'。")
        except Exception as exc:  # noqa: BLE001  佐证失败不阻断主流程，留真因
            sar_note = f"SAR 佐证不可用（{type(exc).__name__}），疑点未做潮汐/物候区分，请人工留意假阳。"

    prog(4, _RS_STAGES, "在真影像上标注边界与疑点")
    annotated = rgb_m.copy()
    if rings:
        _draw_polygon(annotated, rings, aoi_bbox)   # 先画所有地块边界轮廓
    _draw_boxes(annotated, anomalies)
    _draw_corner_coords(annotated, aoi_bbox)        # 四角经纬度→影像自带地理参照

    stats = {"grid": GRID, "px_h": h, "px_w": w,
             "extent": [round(v, 5) for v in aoi_bbox],   # 影像范围 [minlon,minlat,maxlon,maxlat] WGS84
             "scale_m": scale_m,                          # 像元地面分辨率(m)
             # nan-aware（境内 STAC 源无数据像素为 NaN）；全 NaN 兜底 0，不崩
             "ndvi_change_mean": round(float(np.nan_to_num(np.nanmean(dndvi)) if np.any(~np.isnan(dndvi)) else 0.0), 3),
             "ndvi_change_min": round(float(np.nanmin(dndvi)) if np.any(~np.isnan(dndvi)) else 0.0, 3),
             "ndvi_change_max": round(float(np.nanmax(dndvi)) if np.any(~np.isnan(dndvi)) else 0.0, 3),
             "n_anomaly": len(anomalies)}
    if rings:
        stats["boundary_area_ha"] = area_ha
        stats["boundary_vertices"] = sum(len(r) for r in rings)
        stats["boundary_blocks"] = len(rings)      # 小班地块数
        stats["outside_change_cells"] = outside_change
    if sar_note:
        stats["sar_note"] = sar_note
        stats["sar_corroborated_count"] = sum(1 for a in anomalies if a.get("sar_corroborated"))

    # 数据源合规元数据 + 门禁（验收条件①）+ 坐标系声明（条件②）。
    from dataclasses import asdict
    # P1a：best-effort 真采基线/监测两期逐景云量均值 + S1 相对轨道号（拿不到留占位，不编）。
    if source == "stac":
        from app.ingest import stac_s2
        scene = {"cloud_pct_actual": None, "baseline_cloud_pct": None, "orbit": None}
        try:
            scene["cloud_pct_actual"] = stac_s2.scenes_cloud_mean(aoi_bbox, monitoring["start"], monitoring["end"], cloud_pct)
            scene["baseline_cloud_pct"] = stac_s2.scenes_cloud_mean(aoi_bbox, baseline["start"], baseline["end"], cloud_pct)
        except Exception:  # noqa: BLE001  拿不到留 None，不编
            pass
    else:
        scene = _capture_scene_meta(ee, aoi, baseline, monitoring, cloud_pct)
    src = resolve_source_template("sentinel-2")
    src.baseline_cloud_pct = scene.get("baseline_cloud_pct")
    src.time_window = (f"基线 {baseline.get('start', '?')}~{baseline.get('end', '?')} ／ "
                       f"监测 {monitoring.get('start', '?')}~{monitoring.get('end', '?')}")
    src.imaging_date = f"{monitoring.get('start', '?')}~{monitoring.get('end', '?')}（监测期中值合成）"
    if scene.get("cloud_pct_actual") is not None:
        src.cloud_pct = scene["cloud_pct_actual"]
        src.cloud_pct_kind = "scene_measured"      # 逐景实测均值（真采）
    else:
        src.cloud_pct = float(cloud_pct)
        src.cloud_pct_kind = "filter_threshold"    # 采不到→退回滤云阈值，如实标注
    src.orbit = scene.get("orbit")                 # None → 报告显"待补"，不编
    src.notes = (src.notes + f" 采样输出尺度 {scale_m}m（S2 原生 10m 重采样）。"
                 + (f" 取数渠道：Microsoft Planetary Computer 公开 S2 COG（Azure，境内可达，"
                    f"SAS 签名下载 AOI 窗口，变化检测计算在境内 ECS 完成）。多景中值合成（≥{2}景晴空/像素）"
                    f"+ 相对辐射归一化（减全区 ΔNDVI 中位数 {round(norm_offset, 3)}，去物候/大气系统偏移，"
                    f"只检测偏离整体趋势的局部变化）。"
                    if source == "stac" else " 取数渠道：Google Earth Engine。"))
    verdict = assess_data_source(src)
    stats["data_source"] = asdict(src)
    stats["compliance"] = asdict(verdict)
    stats["crs"] = {"declaration": crs.datum_declaration(),
                    "label": crs.crs_label(),
                    "reprojected": crs.reproject_available()}

    # P1b：导出 EPSG:4490（CGCS2000）地理坐标 GeoTIFF 成果（条件② 落地为成果文件）。
    if geotiff_out:
        gpath, gnote = export_cgcs2000_geotiff(annotated, aoi_bbox, geotiff_out)
        stats["geotiff_cgcs2000"] = {"path": gpath, "note": gnote,
                                     "filename": gpath.split("/")[-1] if gpath else None}

    result = RSEvidence(
        ok=True,
        baseline_png=_to_b64_png(rgb_b[:h, :w]),
        monitoring_png=_to_b64_png(rgb_m),
        annotated_png=_to_b64_png(annotated),
        anomalies=sorted(anomalies, key=lambda a: (a["risk_level"] != "high", a["ndvi_change"])),
        stats=stats,
        boundary_rings=[[[round(p[0], 6), round(p[1], 6)] for p in r] for r in rings] if rings else [],
    )
    prog(_RS_STAGES, _RS_STAGES, "完成")
    return result


def _software_versions() -> dict:
    """best-effort 真采处理软件版本（供报告 §3.4，缺则 None → 模板占位，不编）。"""
    out = {"gdal": None, "rasterio": None, "proj": None}
    try:
        import rasterio
        out["rasterio"] = rasterio.__version__
        out["gdal"] = getattr(rasterio, "__gdal_version__", None)
    except Exception:  # noqa: BLE001
        pass
    try:
        import pyproj
        out["proj"] = pyproj.proj_version_str
    except Exception:  # noqa: BLE001
        pass
    return out


def build_report_context(payload: dict) -> dict:
    """把 build_evidence 的 payload 映射为 DOE 专用版报告模板（doe_evidence_pack.html）的 context。

    诚实红线：只填工具真产出（数据源合规参数 / 疑点 / NDVI / 边界面积 / 合规自检）；
    工具结构上产不出的（10 类地类分类 / 混淆矩阵精度 / 测绘资质章）留占位，靠模板红字标"须机构/外业回填"。
    """
    import sys

    p = payload
    b = p.get("baseline", {})
    m = p.get("monitoring", {})
    s = p.get("stats", {})
    meta = p.get("meta", {}) or {}
    an = p.get("anomalies", [])
    rings = p.get("boundary_rings")
    if not rings and p.get("boundary_ring"):      # 兼容旧缓存（单环）
        rings = [p["boundary_ring"]]
    rings = rings or []

    # 边界中心（项目地理位置，§9.3）
    all_pts = [pt for r in rings for pt in r]
    geoloc = None
    if all_pts:
        clat = sum(pt[1] for pt in all_pts) / len(all_pts)
        clon = sum(pt[0] for pt in all_pts) / len(all_pts)
        geoloc = f"约 {round(clat, 4)}°N, {round(clon, 4)}°E"

    # ————— 数据源合规参数（条件① 数据来源合法可溯源）—————
    ds = {**s.get("data_source", {}), **(meta.get("data_source") or {})}
    cv = s.get("compliance", {})
    crs_info = s.get("crs", {})
    crs_label = crs_info.get("label") or crs.crs_label()
    crs_declaration = crs_info.get("declaration") or crs.datum_declaration()
    res = ds.get("spatial_resolution_m")

    cp, cpk, bcp = ds.get("cloud_pct"), ds.get("cloud_pct_kind"), ds.get("baseline_cloud_pct")
    if cp is None:
        cloud_cover = "待补"
    elif cpk == "scene_measured":
        cloud_cover = (f"基线{bcp}%/监测{cp}%（逐景实测）" if bcp is not None
                       else f"{cp}%（逐景实测）")
    else:
        cloud_cover = f"≤{cp}%（滤云阈值）"

    b_start, b_end = b.get("start", "?"), b.get("end", "?")
    m_start, m_end = m.get("start", "?"), m.get("end", "?")
    baseline_window = f"{b_start} ~ {b_end}"
    monitoring_window = f"{m_start} ~ {m_end}"
    data_sources = [{
        "id": 1,
        "satellite": ds.get("platform") or "Sentinel-2",
        "sensor": ds.get("sensor") or "MSI 多光谱",
        "resolution": (f"{res} m" if res else "10 m"),
        "period": ds.get("time_window") or f"基线 {baseline_window} / 监测 {monitoring_window}",
        "cloud_cover": cloud_cover,
        "product_level": ds.get("product_level") or "L2A（SR 地表反射率）",
        "channel": "Copernicus / Google Earth Engine",
        # 诚实分列：工具主源为免费公开 S2，非商业采购
        "license": "公开开放授权（Copernicus，免采购合同）",
        "usage": "全域变化检测主源",
    }]

    classified = bool(cv.get("classified"))
    max_resolution = f"{res} m" if res else None
    # 纯文本（不含 HTML）——样式由模板按 classified 布尔加，避免关闭 autoescape 引入 XSS。
    classified_text = ("属涉密（优于0.5m，须脱密/地图审核/备案）" if classified
                       else "均为公开级民用遥感数据，无涉密风险")
    source_warnings = "；".join(cv.get("warnings", []) or []) or None

    from app.compliance.data_source import lidar_transition_note, resolution_adequacy_note
    resolution_note = resolution_adequacy_note(res)
    lidar_note = lidar_transition_note()

    # 项目申报数据源（P3：与工具 S2 分列，诚实不混淆）
    proj_ds, proj_authref = meta.get("project_data_source"), meta.get("authorization_ref")
    project_data_source = None
    if proj_ds or proj_authref:
        parts = []
        if proj_ds:
            parts.append(f"申报源：{proj_ds}")
        if proj_authref:
            parts.append(f"采购/授权凭证：{proj_authref}")
        project_data_source = "；".join(parts)

    # ————— 疑点/扰动（4.3，工具真产出）—————
    highs = [a for a in an if a.get("risk_level") == "high"]
    meds = [a for a in an if a.get("risk_level") == "medium"]
    disturbance_stats = []
    if highs:
        corr = sum(1 for a in highs if a.get("sar_corroborated"))
        disturbance_stats.append({"level": "高风险", "cls": "st-none", "count": len(highs),
                                  "sar": f"{corr}/{len(highs)}", "desc": "NDVI 强降，疑似结构性损毁/毁林"})
    if meds:
        corr = sum(1 for a in meds if a.get("sar_corroborated"))
        disturbance_stats.append({"level": "中风险", "cls": "st-partial", "count": len(meds),
                                  "sar": f"{corr}/{len(meds)}", "desc": "NDVI 下降或未见造林，须区分潮汐/物候/立地"})

    def _conf(a):
        c = a.get("confidence")
        if c == "high":
            return f"高·SAR 佐证（VH {a.get('sar_dvh')}dB）", "st-none"
        if c == "optical_only":
            dvh = a.get("sar_dvh", 0)
            return f"仅光学·需区分潮汐/物候（VH {'+' if dvh >= 0 else ''}{dvh}dB）", "st-partial"
        return "—", ""

    disturbance_details = []
    for a in an:
        conf, conf_cls = _conf(a)
        disturbance_details.append({
            "id": a.get("anomaly_id"),
            "coord": f"{a.get('lat')}, {a.get('lon')}",
            "ndvi": a.get("ndvi_change"),
            "drop": a.get("drop_frac", "—"),
            "reason": a.get("type"),
            "conf": conf, "conf_cls": conf_cls,
        })

    disturbance_conclusion = (
        "监测期内遥感辅助未发现边界内显著变化疑点，未见明显非法采伐/毁林线索，整体风险可控。"
        if not an else
        f"监测期内遥感辅助在边界内检出 {len(an)} 处变化疑点（含 {len(highs)} 高风险），"
        "扰动性质须以现场核查与审批文件为准，建议优先核实。")
    if s.get("outside_change_cells"):
        disturbance_conclusion += f" 另有 {s['outside_change_cells']} 处边界外显著变化，提示核实边界外扩/占地。"
    if s.get("sar_note"):
        disturbance_conclusion += f" {s['sar_note']}"

    # ————— NDVI 长势（4.4）—————
    ndvi_mean = s.get("ndvi_change_mean")
    if ndvi_mean is None:
        ndvi_trend, ndvi_result = "待补", "须影像回填"
    elif ndvi_mean > 0.02:
        ndvi_trend, ndvi_result = "整体上升", "符合造林/森林经营项目生长规律，碳汇增长趋势具备遥感侧合理性"
    elif ndvi_mean < -0.02:
        ndvi_trend, ndvi_result = "整体下降", "须重点核实退化/扰动原因"
    else:
        ndvi_trend, ndvi_result = "基本稳定", "无大面积长势异常衰退区域"

    # ————— 边界拐点坐标（5.3，§9.8 GNSS）——最多列 16 行 —————
    _MAX_PTS = 16
    total_pts = sum(len(r) for r in rings)
    truncated = total_pts > _MAX_PTS          # 恰好 16 不算截断（不误标"仅列前16"）
    boundary_points, _cnt = [], 0
    for bi, r in enumerate(rings):
        if _cnt >= _MAX_PTS:
            break
        for j, pt in enumerate(r):
            if _cnt >= _MAX_PTS:
                break
            boundary_points.append({"block": f"地块{bi+1}", "id": f"P{j+1}",
                                    "lat": pt[1], "lon": pt[0]})
            _cnt += 1

    # ————— 外业方案（5.1，条件③ 一票否决）—————
    from app.compliance.field_verification import field_check_plan
    fp = field_check_plan(len(an), domain=meta.get("domain", "forestry"))

    # ————— 合规自检清单（6.1，四项硬条件三态）—————
    banned_ok = cv.get("legal", True)
    gt = s.get("geotiff_cgcs2000") or {}
    c1_status, c1_cls = ("◐", "st-partial") if banned_ok else ("⚠", "st-none")
    crs_done = ("、已导出 EPSG:4490 GeoTIFF 成果" if gt.get("path")
                else "（与 WGS84 数值等价）")
    compliance_checklist = [
        {"name": "① 数据来源合法可溯源", "status": c1_status, "status_class": c1_cls,
         "desc": "合法源已校验（禁用源硬阻断）、参数表已出 ｜ 轨道号/采购合同/发票/备案由出具主体与影像元数据补"},
        {"name": "② 数据处理标准化 + CGCS2000", "status": "◐", "status_class": "st-partial",
         "desc": f"产品级预处理链已声明、坐标基准 CGCS2000{crs_done} ｜ DOM 级正射/DEM 校正与最终成果复核由出具主体在测绘软件中完成"},
        {"name": "③ 配套野外实地核查", "status": "◐", "status_class": "st-partial",
         "desc": "出核查方案骨架（抽样比例/应查图斑） ｜ 一票否决项：点位表/混淆矩阵/精度/现场照片须外业回填，缺失驳回"},
        {"name": "④ 出具主体测绘资质", "status": "⚠", "status_class": "st-none",
         "desc": "—（工具结构上不能提供） ｜ 须具摄影测量与遥感测绘资质 + 加盖测绘成果专用章"},
    ]

    risk_points = ("边界内未检出显著变化疑点（NDVI 稳定）" if not an else
                   f"边界内 {len(an)} 处变化疑点（含 {len(highs)} 高风险），已列 GNSS 坐标供靶向核查")

    ver = _software_versions()
    remote_area = s.get("boundary_area_ha")
    class_count = s.get("boundary_blocks")
    outside_cells = s.get("outside_change_cells", 0)
    issuer = meta.get("issuer") or {}

    return {
        # 封面 / 声明
        "project_name": p.get("name", "—"),
        "report_no": meta.get("report_no"),
        "check_type": meta.get("check_type") or "项目审定 / 定期监测核查",
        "methodology": meta.get("methodology") or "__________（如 CCER-14-001-V01）",
        "methodology_name": meta.get("methodology_name"),
        "issue_unit": issuer.get("org"),
        "main_report_name": meta.get("main_report_name"),
        "report_date": meta.get("report_date"),
        "version": meta.get("version") or "A/0（辅助验证）",
        "crs_declaration": crs_declaration,
        "crs_label": crs_label,
        # 第1章
        "project_owner": meta.get("project_owner"),
        "record_no": meta.get("record_no"),
        "total_area": remote_area,
        "class_count": class_count,
        "location": geoloc,
        "baseline_year": meta.get("baseline_year"),
        "check_period": meta.get("monitoring_period") or f"基线 {baseline_window} / 监测 {monitoring_window}",
        "ownership": meta.get("ownership"),
        # 第2章
        "data_sources": data_sources,
        "source_warnings": source_warnings,
        "project_data_source": project_data_source,
        "max_resolution": max_resolution,
        "classified": classified,
        "classified_text": classified_text,
        "resolution_note": resolution_note,
        "lidar_note": lidar_note,
        "baseline_window": baseline_window,
        "monitoring_window": monitoring_window,
        # 第3章
        "gdal_version": ver["gdal"],
        "rasterio_version": ver["rasterio"],
        "proj_version": ver["proj"],
        "python_version": ".".join(map(str, sys.version_info[:3])),
        # 第4章
        "annotated_png": p.get("annotated_png", ""),
        "baseline_png": p.get("baseline_png", ""),
        "monitoring_png": p.get("monitoring_png", ""),
        "declared_area": None,
        "remote_area": remote_area,
        "area_deviation": None,
        "area_deviation_result": None,
        "over_count": 0,
        "over_result": "须与申报边界比对",
        "outside_change_cells": outside_cells,
        "outside_result": ("无" if not outside_cells else "提示核实边界外扩/占地"),
        "boundary_offset_desc": "项目整体边界与遥感影像地物边界叠加见附图1；具体偏移距离须与申报矢量精确比对",
        "baseline_land_types": [],
        "disturbance_stats": disturbance_stats,
        "disturbance_details": disturbance_details,
        "disturbance_conclusion": disturbance_conclusion,
        "ndvi_change_mean": ndvi_mean if ndvi_mean is not None else "?",
        "ndvi_change_min": s.get("ndvi_change_min", "?"),
        "ndvi_change_max": s.get("ndvi_change_max", "?"),
        "ndvi_trend": ndvi_trend,
        "ndvi_result": ndvi_result,
        "px_w": s.get("px_w", "?"),
        "px_h": s.get("px_h", "?"),
        "scale_m": s.get("scale_m", 30),
        # 第5章
        "field_change_count": fp["change_patch_count"],
        "field_change_rule": fp["change_patch_rule"],
        "field_stable_rate": fp["stable_sample_rate_pct"],
        "field_terrain": fp["stable_terrain"],
        "field_accuracy": int(fp["accuracy_threshold"] * 100),
        "boundary_points": boundary_points,
        "boundary_points_truncated": truncated,
        # 第6章
        "compliance_checklist": compliance_checklist,
        "risk_points": risk_points,
        # 第8/9章
        "geotiff_filename": gt.get("filename"),
        "survey_qualification_no": issuer.get("qualification_no"),
        "sign_date": meta.get("sign_date"),
        "provenance_hash": meta.get("provenance_hash"),
    }


def render_evidence_report_html(payload: dict) -> str:
    """遥感专项核查佐证报告 HTML（DOE 核查专用版，9 章公文结构，可转 PDF）。

    对齐 CEC《CCER 审定/核查实施细则》(CEC-4009GHG) §9.3/§9.4/§9.8；模板见
    templates/doe_evidence_pack.html。诚实红线：工具产不出的章节（地类分类/混淆矩阵精度/
    测绘资质章）留占位，不虚标"已合规"。
    """
    from pathlib import Path

    from jinja2 import Environment, FileSystemLoader

    tpl_dir = Path(__file__).resolve().parents[1] / "reports" / "templates"
    # autoescape=True：防止上传方可控字段（项目名/方法学/申报源等）注入 HTML/脚本（存储型 XSS）。
    # 模板中确需 HTML 的仅两处（宏输出 + classified 条件 span），均为受控常量。
    env = Environment(loader=FileSystemLoader(str(tpl_dir)), autoescape=True)
    template = env.get_template("doe_evidence_pack.html")
    return template.render(**build_report_context(payload))


def _draw_polygon(rgb, rings, bbox) -> None:
    """在 RGB 上画**所有地块**边界轮廓（青色）。"""
    import numpy as np
    from PIL import Image, ImageDraw
    h, w = rgb.shape[:2]
    im = Image.fromarray(rgb, "RGB")
    draw = ImageDraw.Draw(im)
    for ring in rings:
        pts = [tuple(_ll_to_px(lon, lat, bbox, w, h)) for lon, lat in ring]
        draw.line(pts + [pts[0]], fill=(34, 211, 238), width=3)
    rgb[:] = np.asarray(im)


def _draw_boxes(rgb, anomalies) -> None:
    """在 RGB(uint8, HxWx3) 上按风险画疑点矩形框 + **疑点中心坐标**（就地修改）。"""
    from PIL import Image, ImageDraw
    im = Image.fromarray(rgb, "RGB")
    dr = ImageDraw.Draw(im)
    col = {"high": (239, 68, 68), "medium": (245, 158, 11), "low": (16, 185, 129)}
    for a in anomalies:
        x0, y0, x1, y1 = a["px"]
        c = col.get(a["risk_level"], (245, 158, 11))
        for off in range(2):  # 加粗
            dr.rectangle([x0 + off, y0 + off, x1 - off, y1 - off], outline=c)
        dr.text((x0 + 3, y0 + 2), a["anomaly_id"], fill=c)
        # 疑点中心坐标直接标在框内，使框可独立地理核验（WGS84）
        dr.text((x0 + 3, y0 + 12), f"{a['lat']:.4f},{a['lon']:.4f}", fill=(255, 235, 59))
    rgb[:] = __import__("numpy").asarray(im)


def _corner_label(dr, x, y, text, ha, va) -> None:
    """在 (x,y) 处按对齐（ha:l/r, va:t/b）画带深色底衬的坐标标签。"""
    tw = int(dr.textlength(text)) if hasattr(dr, "textlength") else len(text) * 6
    th = 11
    bx = x if ha == "l" else x - tw - 4
    by = y if va == "t" else y - th - 2
    dr.rectangle([bx, by, bx + tw + 4, by + th + 1], fill=(0, 0, 0))
    dr.text((bx + 2, by), text, fill=(255, 235, 59))


def _draw_corner_coords(rgb, bbox) -> None:
    """在影像四角标注经纬度（WGS84），使影像自带地理参照（可独立核验范围）。"""
    import numpy as np
    from PIL import Image, ImageDraw
    min_lon, min_lat, max_lon, max_lat = bbox
    h, w = rgb.shape[:2]
    im = Image.fromarray(rgb, "RGB")
    dr = ImageDraw.Draw(im)
    _corner_label(dr, 2, 2, f"{max_lat:.4f}N,{min_lon:.4f}E", "l", "t")           # 西北
    _corner_label(dr, w - 2, 2, f"{max_lat:.4f}N,{max_lon:.4f}E", "r", "t")       # 东北
    _corner_label(dr, 2, h - 2, f"{min_lat:.4f}N,{min_lon:.4f}E", "l", "b")       # 西南
    _corner_label(dr, w - 2, h - 2, f"{min_lat:.4f}N,{max_lon:.4f}E", "r", "b")   # 东南
    rgb[:] = np.asarray(im)
