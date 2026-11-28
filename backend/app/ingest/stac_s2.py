"""境内可达的 Sentinel-2 取数（替代 GEE，绕开 Google 封锁 / 计算迁境内）。

源 = **微软 Planetary Computer**（Azure blob，实测对境内 ~1MB/s 可用；AWS us-west-2 数据带宽对境内太慢）。
流程：PC STAC 检索 S2 L2A 场景 → 每个 COG 资产 URL 经 PC **SAS 签名** → rasterio /vsicurl **WarpedVRT 按 AOI 窗口**读
（只下 AOI 那一小块）→ SCL 云掩膜 + 中值合成 → RGB(uint8) + NDVI(float)。

接口对齐 GEE `rs_evidence._sample`：`sample(bbox,start,end,cloud_pct,scale_m) -> (rgb,ndvi)`，
故 rs_evidence 变化检测逻辑零改动即可切境内源。计算全在境内 ECS 完成（合规）。
"""
from __future__ import annotations

STAC_SEARCH_URL = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
SIGN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/sign"
S2_COLLECTION = "sentinel-2-l2a"
# 逻辑波段名 → PC 资产键
_BANDS = {"red": "B04", "green": "B03", "blue": "B02", "nir": "B08", "scl": "SCL"}
# SCL 场景分类里判为"坏像元"（掩膜掉）：0=无数据 1=缺陷 3=云影 8=中云 9=高云 10=薄卷云 11=雪冰
# （保留 2=暗像元/4=植被/5=裸土/6=水/7=未分类）
_SCL_BAD = {0, 1, 3, 8, 9, 10, 11}
_MIN_VALID_OBS = 2   # 每像素至少 N 次晴空观测才算有效；不足→NaN（不参与变化检测），防单景残云假变化


def search_scenes(bbox: list[float], start: str, end: str, cloud_pct: float,
                  limit: int = 30) -> list[dict]:
    """PC STAC 检索 S2 L2A 场景（bbox=WGS84，日期 YYYY-MM-DD）。"""
    import requests
    body = {
        "collections": [S2_COLLECTION],
        "bbox": bbox,
        "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
        "query": {"eo:cloud_cover": {"lt": cloud_pct}},
        "limit": limit,
    }
    r = requests.post(STAC_SEARCH_URL, json=body, timeout=40)
    r.raise_for_status()
    return r.json().get("features", [])


def _sign(href: str, _cache: dict) -> str | None:
    """把 PC 的 blob 资产 URL 换成带 SAS token 的可下载 URL（缓存去重）。"""
    if href in _cache:
        return _cache[href]
    import requests
    try:
        r = requests.get(SIGN_URL, params={"href": href}, timeout=20)
        r.raise_for_status()
        signed = r.json().get("href")
        _cache[href] = signed
        return signed
    except Exception:  # noqa: BLE001
        return None


def _target_grid(bbox: list[float], scale_m: int):
    """AOI 目标网格（EPSG:3857 等距，与 GEE 一致）。"""
    from rasterio.transform import from_bounds
    from rasterio.warp import transform_bounds
    dst_crs = "EPSG:3857"
    left, bottom, right, top = transform_bounds("EPSG:4326", dst_crs, *bbox)
    w = max(16, min(1200, int(round((right - left) / scale_m))))
    h = max(16, min(1200, int(round((top - bottom) / scale_m))))
    return dst_crs, from_bounds(left, bottom, right, top, w, h), w, h


def _read_warped(url: str, dst_crs, transform, w, h, resampling, dtype="float32"):
    """WarpedVRT 把远程 COG 的 AOI 窗口重投影读到统一网格（只取 AOI 块）。"""
    import rasterio
    from rasterio.vrt import WarpedVRT
    with rasterio.open(url) as src:
        with WarpedVRT(src, crs=dst_crs, transform=transform, width=w, height=h,
                       resampling=resampling) as vrt:
            return vrt.read(1).astype(dtype)


def sample(bbox: list[float], start: str, end: str, cloud_pct: int = 40,
           scale_m: int = 30, max_scenes: int = 8):
    """取一期 S2 中值合成 RGB(uint8) + NDVI(float)。接口/量纲对齐 GEE `_sample`。

    取云量最低的前 max_scenes 景（多景中值抗残云）；每景按 AOI 窗口读 4 波段(10m)+SCL(20m)，
    SCL 掩膜坏像元；跨景 nanmedian 合成。**每像素要求 ≥_MIN_VALID_OBS 次晴空观测，否则 NDVI=NaN**
    （无数据/多云像素不参与变化检测，防假变化）。RGB=可见光/3000*255，NDVI=(nir-red)/(nir+red)。
    """
    import numpy as np
    from rasterio.enums import Resampling

    feats = search_scenes(bbox, start, end, cloud_pct)
    if not feats:
        raise RuntimeError(f"PC 无 Sentinel-2 场景（{start}~{end}, 云<{cloud_pct}%）")
    feats = sorted(feats, key=lambda f: f["properties"].get("eo:cloud_cover", 100))[:max_scenes]

    dst_crs, transform, w, h = _target_grid(bbox, scale_m)
    sign_cache: dict = {}

    def _one_scene(f):
        """读一景 → SCL 掩膜后的 {red,green,blue,nir}（失败返回 None）。远程 I/O 密集，供线程并发。"""
        try:
            assets = f.get("assets") or {}
            urls = {lg: (_sign(assets[key]["href"], sign_cache) if assets.get(key) else None)
                    for lg, key in _BANDS.items()}
            if not all(urls.values()):
                return None
            scl = _read_warped(urls["scl"], dst_crs, transform, w, h, Resampling.nearest)
            bad = np.isin(scl.astype("int16"), list(_SCL_BAD))
            out = {}
            for k in ("red", "green", "blue", "nir"):
                band = _read_warped(urls[k], dst_crs, transform, w, h, Resampling.bilinear)
                band[bad] = np.nan
                band[band <= 0] = np.nan
                out[k] = band
            return out
        except Exception:  # noqa: BLE001  单景失败跳过，不阻断合成
            return None

    from concurrent.futures import ThreadPoolExecutor
    stacks = {"red": [], "green": [], "blue": [], "nir": []}
    with ThreadPoolExecutor(max_workers=max(2, min(6, len(feats)))) as ex:
        for res in ex.map(_one_scene, feats):
            if res:
                for k in stacks:
                    stacks[k].append(res[k])
    if not stacks["red"]:
        raise RuntimeError("PC 场景均读取失败（签名/网络/COG 不可达）")

    def _median_count(k):
        arr = np.stack(stacks[k], axis=0)               # (n,h,w)，坏像元为 NaN
        cnt = np.sum(~np.isnan(arr), axis=0)            # 每像素晴空观测数
        with np.errstate(all="ignore"):
            m = np.nanmedian(arr, axis=0)
        return m, cnt

    red_m, red_c = _median_count("red")
    nir_m, nir_c = _median_count("nir")
    green_m, _ = _median_count("green")
    blue_m, _ = _median_count("blue")

    red0, nir0 = np.nan_to_num(red_m), np.nan_to_num(nir_m)
    denom = nir0 + red0
    # 有效像素：red&nir 都 ≥MIN 次晴空观测 且有反射；否则 NDVI=NaN（不参与变化检测）
    valid = (red_c >= _MIN_VALID_OBS) & (nir_c >= _MIN_VALID_OBS) & (denom > 1e-6)
    ndvi = np.where(valid, (nir0 - red0) / np.where(denom > 0, denom, 1.0), np.nan).astype("float32")
    # RGB 显示的对比增强（去灰/去雾）统一放到报告嵌入时做（multiview._clarify），
    # 这样对已缓存证据也生效、无需重拉（重拉会引入 STAC 合成噪声/过检）。此处保持原始 /3000。
    rgb = np.clip(np.stack([red0, np.nan_to_num(green_m), np.nan_to_num(blue_m)], axis=-1) / 3000.0 * 255,
                  0, 255).astype("uint8")
    return rgb, ndvi


def scenes_cloud_mean(bbox: list[float], start: str, end: str, cloud_pct: int) -> float | None:
    """窗内场景逐景云量均值（供报告合规参数，对齐 GEE 的 _s2_mean_cloud）。"""
    feats = search_scenes(bbox, start, end, cloud_pct)
    cc = [f["properties"].get("eo:cloud_cover") for f in feats if f["properties"].get("eo:cloud_cover") is not None]
    return round(sum(cc) / len(cc), 1) if cc else None
