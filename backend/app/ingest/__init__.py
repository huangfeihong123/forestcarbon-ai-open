"""真实卫星数据结构接入层。

回答"真实卫星数据不是 CSV"的工程现实：不同传感器结构完全不同——
  光学 (Sentinel-2)：多波段栅格 GeoTIFF，10m，反射率
  SAR  (Sentinel-1)：VV/VH 双极化栅格，dB 单位，几何不同
  GEDI (L2A/L4B)   ：稀疏足迹点（25m 光斑），不是栅格
  DEM  (SRTM/COP)  ：高程栅格

本层为每类传感器提供独立 reader，对同一样地点做 zonal 统计 / 空间连接，
统一产出"标准特征字典"，交给多源适配层（app.adapters）归一。
上层引擎只认标准字段，因此换林场、换传感器组合，引擎代码零改动。

生产：用 rasterio 读真实 GeoTIFF。本实现用 numpy 数组承载栅格
（zonal 统计数学与生产完全一致），并保留 rasterio 路径说明。
"""

from app.ingest.extract import SensorBundle, extract_features, load_bundle
from app.ingest.gedi import GediFootprints
from app.ingest.raster import GridRaster, optical_indices, sar_features, zonal_mean

__all__ = [
    "GridRaster", "optical_indices", "sar_features", "zonal_mean",
    "GediFootprints", "SensorBundle", "extract_features", "load_bundle",
]
