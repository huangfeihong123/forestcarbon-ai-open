"""STAC 真实数据取数层（Sentinel-2 光学 + Sentinel-1 SAR）。

批次1 的真实数据接入：从公开 STAC（Microsoft Planetary Computer）按
(lat, lon, 时间窗) 拉取真实哨兵影像，在样地像元上算出标准观测字典：
    {ndvi, nbr, optical_coverage, vv, vh}
该字典与现有 adapters（Sentinel2Adapter/Sentinel1Adapter）的 raw 契约一致，
可直接喂给 app.adapters.registry.resolve_sample，上层业务零改动。

设计要点：
  - **无需 Google 认证**：Planetary Computer STAC 搜索匿名，读资产用 pc 签名。
  - **可降级**：pystac_client/planetary_computer/网络缺失时 is_available()=False，
    调用方回退到既有文件/演示数据路径，沙箱与离线环境不中断。
  - **数据源无关**：上层只认标准字段；将来加 GEEAdapter / Element84 仅换本模块实现。

反射率标定：Planetary Computer 的 sentinel-2-l2a 为 DN，
  反射率 = (DN + offset) / 10000，baseline≥04.00 时 offset=-1000。
  NDVI/NBR 为比值，本模块统一按 (DN-1000)/10000 折算后计算。
SAR：用 sentinel-1-rtc（辐射地形校正 gamma0，线性功率），dB = 10*log10(power)。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

PC_STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"

# Sentinel-2 L2A 反射率标定（baseline≥04.00）
_S2_OFFSET = -1000.0
_S2_SCALE = 10000.0


def is_available() -> bool:
    """依赖 + 可用性探测（不抛异常）。缺依赖即视为不可用，触发上层降级。"""
    try:
        import planetary_computer  # noqa: F401
        import pystac_client  # noqa: F401
        import rasterio  # noqa: F401
    except Exception:
        return False
    return True


def _open_client():
    import planetary_computer
    import pystac_client

    return pystac_client.Client.open(PC_STAC_URL, modifier=planetary_computer.sign_inplace)


def _read_pixel(href: str, lon: float, lat: float) -> float | None:
    """从 COG 资产读取 (lon,lat) 处单像元值；越界/失败返回 None。"""
    import rasterio
    from rasterio.warp import transform as warp_transform

    with rasterio.open(href) as ds:
        xs, ys = warp_transform("EPSG:4326", ds.crs, [lon], [lat])
        row, col = ds.index(xs[0], ys[0])
        if not (0 <= row < ds.height and 0 <= col < ds.width):
            return None
        val = ds.read(1, window=((row, row + 1), (col, col + 1)))
        if val.size == 0:
            return None
        return float(val[0, 0])


def _s2_reflectance(dn: float | None) -> float | None:
    if dn is None or dn <= 0:
        return None
    return max(0.0, min(1.0, (dn + _S2_OFFSET) / _S2_SCALE))


@dataclass(slots=True)
class OpticalObservation:
    ndvi: float
    nbr: float
    optical_coverage: float
    scene_date: str
    cloud_cover: float


def fetch_optical(lat: float, lon: float, start: str, end: str,
                  cloud_lt: float = 40.0) -> OpticalObservation | None:
    """样地光学观测：选窗口内最低云影像算 NDVI/NBR；覆盖率=晴空景占比。"""
    cat = _open_client()
    point = {"type": "Point", "coordinates": [lon, lat]}
    items = list(cat.search(collections=["sentinel-2-l2a"], intersects=point,
                            datetime=f"{start}/{end}").items())
    if not items:
        return None
    clear = [it for it in items if it.properties.get("eo:cloud_cover", 100.0) < cloud_lt]
    # 有效观测覆盖率：窗口内低云景 / 全部重访景（黑龙江云覆盖降级信号）
    optical_coverage = round(len(clear) / len(items), 3) if items else 0.0
    pool = clear or items
    best = min(pool, key=lambda x: x.properties.get("eo:cloud_cover", 100.0))
    red = _s2_reflectance(_read_pixel(best.assets["B04"].href, lon, lat))
    nir = _s2_reflectance(_read_pixel(best.assets["B08"].href, lon, lat))
    swir = _s2_reflectance(_read_pixel(best.assets["B12"].href, lon, lat))
    if None in (red, nir, swir):
        return None
    ndvi = (nir - red) / (nir + red) if (nir + red) else 0.0
    nbr = (nir - swir) / (nir + swir) if (nir + swir) else 0.0
    return OpticalObservation(
        ndvi=round(ndvi, 4), nbr=round(nbr, 4), optical_coverage=optical_coverage,
        scene_date=best.properties["datetime"][:10],
        cloud_cover=round(best.properties.get("eo:cloud_cover", 0.0), 1),
    )


@dataclass(slots=True)
class SarObservation:
    vv: float
    vh: float
    scene_date: str


def fetch_sar(lat: float, lon: float, start: str, end: str) -> SarObservation | None:
    """样地 SAR 观测：sentinel-1-rtc gamma0，读 VV/VH 并转 dB。"""
    cat = _open_client()
    point = {"type": "Point", "coordinates": [lon, lat]}
    items = list(cat.search(collections=["sentinel-1-rtc"], intersects=point,
                            datetime=f"{start}/{end}").items())
    if not items:
        return None
    best = max(items, key=lambda x: x.properties["datetime"])  # 取窗口内最新
    vv_lin = _read_pixel(best.assets["vv"].href, lon, lat)
    vh_lin = _read_pixel(best.assets["vh"].href, lon, lat)
    if vv_lin is None or vh_lin is None or vv_lin <= 0 or vh_lin <= 0:
        return None
    return SarObservation(
        vv=round(10.0 * math.log10(vv_lin), 2),
        vh=round(10.0 * math.log10(vh_lin), 2),
        scene_date=best.properties["datetime"][:10],
    )


def fetch_plot_raw(lat: float, lon: float, start: str, end: str,
                   base: dict | None = None) -> dict:
    """取一个样地的真实观测 → raw 字典（喂 resolve_sample）。

    base 可携带非遥感字段（plot_id/forest_type/agb_mg_ha 等）一并透传。
    provenance 由下游 adapter 记录；本层在 _stac_meta 里附影像日期/云量供报告留痕。
    """
    raw: dict = dict(base or {})
    raw["lat"], raw["lon"] = lat, lon
    meta: dict = {}
    opt = fetch_optical(lat, lon, start, end)
    if opt is not None:
        raw.update(ndvi=opt.ndvi, nbr=opt.nbr, optical_coverage=opt.optical_coverage)
        meta["optical"] = {"date": opt.scene_date, "cloud": opt.cloud_cover}
    sar = fetch_sar(lat, lon, start, end)
    if sar is not None:
        raw.update(vv=sar.vv, vh=sar.vh)
        meta["sar"] = {"date": sar.scene_date}
    raw["_stac_meta"] = meta
    return raw
