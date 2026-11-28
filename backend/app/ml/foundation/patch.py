"""影像 patch 读取：把样地 (lat,lon) 周边的多波段栅格切成模型输入。

生产期：patch_path 指向 GEE / 国产平台导出的多波段 GeoTIFF，
用 rasterio 在样地点周围裁 patch_size×patch_size 窗口。
依赖（rasterio/numpy）缺失或无 patch_path 时返回 None，触发降级。
"""

from __future__ import annotations

from app.adapters.base import MultiSourceSample
from app.ml.foundation.config import FoundationConfig


def read_patch(sample: MultiSourceSample, config: FoundationConfig):
    """返回 (C,H,W) ndarray，或 None（无 patch / 依赖缺失 → 上层降级）。"""
    if not sample.patch_path:
        return None
    try:
        import numpy as np
        import rasterio
        from rasterio.windows import Window
    except Exception:
        return None

    try:
        with rasterio.open(sample.patch_path) as ds:
            row, col = ds.index(sample.lon, sample.lat)
            half = config.patch_size // 2
            window = Window(col - half, row - half, config.patch_size, config.patch_size)
            arr = ds.read(window=window, boundless=True, fill_value=0)
            return np.asarray(arr, dtype="float32")
    except Exception:
        return None
