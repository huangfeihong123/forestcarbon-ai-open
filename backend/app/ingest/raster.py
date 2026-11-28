"""栅格读取 + zonal 统计（光学多波段 / SAR 双极化 / DEM）。

GridRaster 承载一个北朝上的地理栅格：data (bands,H,W) + 仿射变换。
生产用 rasterio.open(geotiff) 得到等价的 (array, transform)；
本实现用 numpy 数组直接承载，zonal 统计逻辑与生产一致。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import numpy as np


@dataclass(slots=True)
class GridRaster:
    """北朝上地理栅格。transform=(x0, px, y0, py)：
    lon = x0 + col*px ；lat = y0 + row*py（py 通常为负）。
    data 形状 (bands, H, W)；band_names 与第 0 维对应。
    """

    data: np.ndarray
    transform: tuple[float, float, float, float]
    band_names: list[str]
    nodata: float = 0.0

    @property
    def height(self) -> int:
        return self.data.shape[-2]

    @property
    def width(self) -> int:
        return self.data.shape[-1]

    def index(self, lat: float, lon: float) -> tuple[int, int]:
        x0, px, y0, py = self.transform
        col = int(round((lon - x0) / px))
        row = int(round((lat - y0) / py))
        return row, col

    def band(self, name: str) -> np.ndarray:
        return self.data[self.band_names.index(name)]

    @classmethod
    def from_npz(cls, path: str) -> GridRaster:
        """从 .npz 载入（无 rasterio 时的轻量格式）。"""
        z = np.load(path, allow_pickle=True)
        meta = json.loads(str(z["meta"]))
        return cls(data=z["data"], transform=tuple(meta["transform"]),
                   band_names=list(meta["band_names"]), nodata=float(meta.get("nodata", 0.0)))

    @classmethod
    def from_geotiff(cls, path: str, band_names: list[str] | None = None) -> GridRaster:
        """从真实 GeoTIFF 载入（生产路径，需 rasterio）。

        rasterio 的 transform 是 Affine(a,b,c,d,e,f)：
          lon = c + col*a ；lat = f + row*e（e 为负）。映射到本类 (x0,px,y0,py)。
        """
        import rasterio  # 生产依赖；conda 环境提供

        with rasterio.open(path) as ds:
            data = ds.read().astype("float32")  # (bands, H, W)
            t = ds.transform
            transform = (t.c, t.a, t.f, t.e)
            names = band_names or [ds.descriptions[i] or f"B{i+1}" for i in range(ds.count)]
            nodata = float(ds.nodata) if ds.nodata is not None else 0.0
        return cls(data=data, transform=transform, band_names=list(names), nodata=nodata)

    @classmethod
    def open(cls, path: str, band_names: list[str] | None = None) -> GridRaster:
        """统一入口：.tif/.tiff → GeoTIFF；否则 .npz。换数据格式业务零改动。"""
        p = str(path).lower()
        if p.endswith((".tif", ".tiff")):
            return cls.from_geotiff(path, band_names)
        return cls.from_npz(path)


def zonal_mean(raster: GridRaster, lat: float, lon: float,
               radius_px: int = 3) -> tuple[dict[str, float], float]:
    """对样地点周边 (2r+1)² 窗口做各波段均值（忽略 nodata）。

    返回 (每波段均值, 有效像元覆盖率)。覆盖率即光学可用性的基础，
    驱动黑龙江式云覆盖 SAR 降级。
    """
    row, col = raster.index(lat, lon)
    r = radius_px
    r0, r1 = max(0, row - r), min(raster.height, row + r + 1)
    c0, c1 = max(0, col - r), min(raster.width, col + r + 1)
    means: dict[str, float] = {}
    coverage = 1.0
    total = max(1, (r1 - r0) * (c1 - c0))
    for bi, name in enumerate(raster.band_names):
        window = raster.data[bi, r0:r1, c0:c1].astype("float64")
        valid = window[window != raster.nodata]
        if name == raster.band_names[0]:
            coverage = float(valid.size) / total if total else 0.0
        means[name] = float(valid.mean()) if valid.size else 0.0
    return means, round(coverage, 3)


def optical_indices(bands: dict[str, float]) -> dict[str, float]:
    """由 Sentinel-2 反射率波段派生植被指数。

    约定波段名：BLUE(B2), RED(B4), NIR(B8), SWIR2(B12)。
      NDVI=(NIR-RED)/(NIR+RED)
      NBR =(NIR-SWIR2)/(NIR+SWIR2)
      EVI =2.5*(NIR-RED)/(NIR+6*RED-7.5*BLUE+1)
      NIRv=NDVI*NIR
    """
    blue = bands.get("BLUE", 0.0)
    red, nir, swir2 = bands.get("RED", 0.0), bands.get("NIR", 0.0), bands.get("SWIR2", 0.0)
    ndvi = (nir - red) / (nir + red) if (nir + red) else 0.0
    nbr = (nir - swir2) / (nir + swir2) if (nir + swir2) else 0.0
    evi_den = (nir + 6 * red - 7.5 * blue + 1)
    evi = 2.5 * (nir - red) / evi_den if evi_den else 0.0
    nirv = ndvi * nir
    return {
        "ndvi": round(ndvi, 4), "nbr": round(nbr, 4),
        "evi": round(evi, 4), "nirv": round(nirv, 4),
        "red": round(red, 4), "nir": round(nir, 4), "swir2": round(swir2, 4),
    }


def sar_features(bands: dict[str, float]) -> dict[str, float]:
    """由 Sentinel-1 VV/VH（dB）派生 SAR 特征。

    含 RVI（雷达植被指数，用线性域）：RVI = 4*VH_lin / (VV_lin + VH_lin)。
    """
    vv, vh = bands.get("VV", 0.0), bands.get("VH", 0.0)
    ratio = (vh / vv) if vv else 0.0  # dB 域比值
    vv_lin, vh_lin = 10 ** (vv / 10.0), 10 ** (vh / 10.0)
    rvi = (4 * vh_lin) / (vv_lin + vh_lin) if (vv_lin + vh_lin) else 0.0
    return {"vv": round(vv, 3), "vh": round(vh, 3),
            "vh_vv_ratio": round(ratio, 4), "rvi": round(rvi, 4)}


def terrain_features(raster: GridRaster, lat: float, lon: float) -> dict[str, float]:
    """由 DEM 派生海拔 / 坡度 / 坡向。"""
    row, col = raster.index(lat, lon)
    dem = raster.data[0].astype("float64")
    if not (1 <= row < raster.height - 1 and 1 <= col < raster.width - 1):
        elev = float(dem[min(max(row, 0), raster.height - 1), min(max(col, 0), raster.width - 1)])
        return {"elevation": round(elev, 1), "slope_deg": 0.0, "aspect_deg": 0.0}
    px = abs(raster.transform[1]) * 111000.0 or 1.0  # 度→米粗略
    dz_dx = (dem[row, col + 1] - dem[row, col - 1]) / (2 * px)
    dz_dy = (dem[row + 1, col] - dem[row - 1, col]) / (2 * px)
    slope = np.degrees(np.arctan(np.hypot(dz_dx, dz_dy)))
    aspect = (np.degrees(np.arctan2(dz_dy, -dz_dx)) + 360.0) % 360.0
    return {"elevation": round(float(dem[row, col]), 1),
            "slope_deg": round(float(slope), 2), "aspect_deg": round(float(aspect), 1)}


def slope_from_dem(raster: GridRaster, lat: float, lon: float) -> float:
    """向后兼容：仅返回坡度。"""
    return terrain_features(raster, lat, lon)["slope_deg"]


def texture_features(raster: GridRaster, lat: float, lon: float,
                     band: str | None = None, radius_px: int = 3) -> dict[str, float]:
    """局部窗口纹理（一阶统计：方差、标准差、对比度）。

    GLCM 等二阶纹理可在生产期接 scikit-image；首期一阶纹理已能区分
    均质林分与破碎/采伐斑块。
    """
    bi = 0 if band is None else raster.band_names.index(band)
    row, col = raster.index(lat, lon)
    r = radius_px
    r0, r1 = max(0, row - r), min(raster.height, row + r + 1)
    c0, c1 = max(0, col - r), min(raster.width, col + r + 1)
    win = raster.data[bi, r0:r1, c0:c1].astype("float64")
    valid = win[win != raster.nodata]
    if valid.size < 2:
        return {"tex_var": 0.0, "tex_std": 0.0, "tex_contrast": 0.0}
    var = float(valid.var())
    return {"tex_var": round(var, 5), "tex_std": round(var ** 0.5, 5),
            "tex_contrast": round(float(valid.max() - valid.min()), 5)}
