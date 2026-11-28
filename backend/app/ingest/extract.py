"""特征提取编排：异构传感器 → 统一标准特征字典。

extract_features(lat, lon, bundle) 把一个样地点在各传感器上的观测
统一成一个 dict，键名与多源适配层（app.adapters.sources）约定一致，
于是 resolve_sample → 引擎链路完全复用，换林场/换传感器零改动。

缺某传感器（如该点无 SAR 覆盖、GEDI 停采）时自动跳过对应字段，
由适配层备源/降级逻辑接管。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.ingest.gedi import GediFootprints
from app.ingest.raster import (
    GridRaster,
    optical_indices,
    sar_features,
    terrain_features,
    texture_features,
    zonal_mean,
)


@dataclass(slots=True)
class SensorBundle:
    """一个项目区可用的传感器集合（任意子集，缺谁降级谁）。"""

    optical: GridRaster | None = None   # Sentinel-2 多波段
    sar: GridRaster | None = None       # Sentinel-1 VV/VH
    gedi: GediFootprints | None = None  # GEDI 足迹点
    dem: GridRaster | None = None       # 高程


def extract_features(lat: float, lon: float, bundle: SensorBundle,
                     radius_px: int = 3, gedi_radius_m: float = 400.0) -> dict[str, float]:
    """单样地点 → 标准特征字典（喂给 resolve_sample）。"""
    feats: dict[str, float] = {"lat": lat, "lon": lon}

    if bundle.optical is not None:
        means, coverage = zonal_mean(bundle.optical, lat, lon, radius_px)
        feats.update(optical_indices(means))
        feats["optical_coverage"] = coverage
        feats.update(texture_features(bundle.optical, lat, lon, radius_px=radius_px))  # 纹理

    if bundle.sar is not None:
        means, _ = zonal_mean(bundle.sar, lat, lon, radius_px)
        feats.update(sar_features(means))

    if bundle.gedi is not None:
        feats.update(bundle.gedi.query(lat, lon, gedi_radius_m))

    if bundle.dem is not None:
        feats.update(terrain_features(bundle.dem, lat, lon))  # 海拔/坡度/坡向

    return feats


def load_bundle(optical: str | None = None, sar: str | None = None,
                gedi: str | None = None, dem: str | None = None) -> SensorBundle:
    """从文件载入传感器集合。

    GridRaster.open 按扩展名自动选择：.tif/.tiff → 真实 GeoTIFF(rasterio)，
    否则 .npz。所以同一接口既吃生产 GeoTIFF 又吃演示 .npz，换数据零改动。
    """
    return SensorBundle(
        optical=GridRaster.open(optical) if optical and Path(optical).exists() else None,
        sar=GridRaster.open(sar) if sar and Path(sar).exists() else None,
        gedi=GediFootprints.from_geojson(gedi) if gedi and Path(gedi).exists() else None,
        dem=GridRaster.open(dem) if dem and Path(dem).exists() else None,
    )
