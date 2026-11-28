"""真实卫星数据结构接入层测试（栅格 zonal 统计 + GEDI 空间连接）。"""

from __future__ import annotations

import numpy as np

from app.ingest.extract import SensorBundle, extract_features
from app.ingest.gedi import GediFootprints
from app.ingest.raster import GridRaster, optical_indices, sar_features, zonal_mean


def _optical():
    # 3 波段 RED/NIR/SWIR2，10x10；高 NIR 低 RED → 高 NDVI
    data = np.zeros((3, 10, 10), dtype="float32")
    data[0] = 0.08   # RED
    data[1] = 0.40   # NIR
    data[2] = 0.15   # SWIR2
    return GridRaster(data=data, transform=(100.0, 0.01, 23.0, -0.01),
                      band_names=["RED", "NIR", "SWIR2"], nodata=0.0)


def test_index_maps_lonlat_to_rowcol():
    r = _optical()
    row, col = r.index(22.95, 100.05)  # 5格南、5格东
    assert (row, col) == (5, 5)


def test_zonal_mean_and_coverage():
    r = _optical()
    means, cov = zonal_mean(r, 22.95, 100.05, radius_px=2)
    assert abs(means["NIR"] - 0.40) < 1e-5
    assert cov == 1.0  # 无 nodata


def test_zonal_coverage_drops_with_cloud():
    r = _optical()
    r.data[:, 4:7, 4:7] = 0.0  # 一片云洞
    means, cov = zonal_mean(r, 22.95, 100.05, radius_px=2)
    assert cov < 1.0  # 覆盖率下降


def test_optical_indices_ndvi():
    idx = optical_indices({"RED": 0.08, "NIR": 0.40, "SWIR2": 0.15})
    assert idx["ndvi"] > 0.6  # (0.40-0.08)/(0.48)
    assert "nbr" in idx


def test_sar_features_ratio():
    f = sar_features({"VV": -10.0, "VH": -16.0})
    assert f["vv"] == -10.0 and f["vh"] == -16.0
    assert "vh_vv_ratio" in f


def test_optical_indices_full_set():
    idx = optical_indices({"BLUE": 0.06, "RED": 0.08, "NIR": 0.40, "SWIR2": 0.15})
    for k in ("ndvi", "nbr", "evi", "nirv"):
        assert k in idx


def test_sar_includes_rvi():
    f = sar_features({"VV": -10.0, "VH": -16.0})
    assert "rvi" in f and 0.0 <= f["rvi"] <= 4.0


def test_terrain_features():
    import numpy as np

    from app.ingest.raster import terrain_features
    dem = np.zeros((1, 10, 10), dtype="float32")
    for r in range(10):
        dem[0, r, :] = r * 10.0  # 南北高程梯度
    g = GridRaster(data=dem, transform=(100.0, 0.01, 23.0, -0.01), band_names=["elev"], nodata=-999.0)
    t = terrain_features(g, 22.95, 100.05)
    assert "elevation" in t and "slope_deg" in t and "aspect_deg" in t
    assert t["slope_deg"] > 0  # 有梯度→有坡度


def test_gedi_spatial_join():
    g = GediFootprints(points=[
        {"lat": 23.0, "lon": 100.0, "agbd": 120.0, "rh98": 20.0},
        {"lat": 23.5, "lon": 100.5, "agbd": 60.0, "rh98": 10.0},
    ])
    out = g.query(23.001, 100.001, radius_m=500)
    assert out["gedi_agbd"] == 120.0   # 命中近点
    assert out["gedi_rh98"] == 20.0


def test_extract_features_unifies_heterogeneous_sensors():
    r = _optical()
    sar = GridRaster(data=np.stack([np.full((10, 10), -10.0, "float32"),
                                    np.full((10, 10), -16.0, "float32")]),
                     transform=(100.0, 0.01, 23.0, -0.01), band_names=["VV", "VH"], nodata=-999.0)
    gedi = GediFootprints(points=[{"lat": 22.95, "lon": 100.05, "agbd": 100.0, "rh98": 18.0}])
    feats = extract_features(22.95, 100.05, SensorBundle(optical=r, sar=sar, gedi=gedi))
    # 来自不同传感器结构的特征被统一到一个标准字典
    assert "ndvi" in feats and "vv" in feats and "gedi_agbd" in feats
    assert feats["optical_coverage"] == 1.0


def test_extract_handles_missing_sensor():
    # 缺 SAR 与 GEDI（仅光学）：不报错，只产出光学特征
    feats = extract_features(22.95, 100.05, SensorBundle(optical=_optical()))
    assert "ndvi" in feats
    assert "vv" not in feats and "gedi_agbd" not in feats
