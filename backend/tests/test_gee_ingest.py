"""GEE 接入的降级 + 映射契约测试（无需真实 EE 授权即可跑）。

真拉路径需真实 EE 授权，无法在 CI/沙箱跑；此处覆盖：
1) 不可用时明确降级、保留真实原因、rows 原样返回（降级不隐藏）。
2) 可用时（用 fake adapter）标准键正确合并进 rows、标签列不丢。
"""

from __future__ import annotations

from app.ingest.gee import GEE_CORE_KEYS, GEE_LANDSAT_KEYS, GEE_RAW_KEYS, GEEAdapter
from app.services.gee_ingest import enrich_rows_with_gee


def test_gee_unavailable_degrades_with_reason():
    # 指向不存在的密钥 → is_available False，原因明确
    adapter = GEEAdapter(key_path="/nonexistent/key.json")
    assert adapter.is_available() is False
    assert "密钥缺失" in adapter.last_error

    rows = [{"lat": 45.3, "lon": 127.6, "agb_mg_ha": "90", "forest_type": "mixed"}]
    out, meta = enrich_rows_with_gee(rows, adapter=adapter)
    assert meta["source"] == "local-fallback"
    assert meta["available"] is False
    assert meta["reason"]  # 保留真实原因
    assert out == rows  # 降级：原样返回，不静默造数据


class _FakeAdapter(GEEAdapter):
    """模拟 EE 可用：绕过认证，返回构造的标准特征。"""

    def is_available(self) -> bool:  # noqa: D401
        return True

    def fetch_features(self, points, window=None):
        out = []
        for p in points:
            merged = dict(p)
            merged.update({
                "ndvi": 0.7, "nbr": 0.4, "optical_change": 0.05, "optical_coverage": 0.8,
                "vv": -9.5, "vh": -16.0, "vh_vv_ratio": 1.68, "sar_change": 0.3,
                "gedi_agbd": 88.0, "gedi_rh98": 17.5,
            })
            out.append(merged)
        return out


def test_gee_available_merges_standard_keys_and_keeps_labels():
    adapter = _FakeAdapter(key_path="/whatever")
    rows = [{"lat": 45.3, "lon": 127.6, "agb_mg_ha": "90", "forest_type": "mixed"}]
    out, meta = enrich_rows_with_gee(rows, adapter=adapter)
    assert meta["source"] == "gee"
    row = out[0]
    # 核心标准键齐全（Landsat 备源键为可选，use_landsat=False 时不并出）
    for k in GEE_CORE_KEYS:
        assert k in row
    for k in GEE_LANDSAT_KEYS:
        assert k not in row
    assert set(GEE_RAW_KEYS) == set(GEE_CORE_KEYS) | set(GEE_LANDSAT_KEYS)
    # 标签列不丢
    assert row["agb_mg_ha"] == "90"
    assert row["forest_type"] == "mixed"


def test_gee_export_degrades_without_bucket_or_ee():
    from app.ingest.gee_export import start_feature_export

    # 未配 GCS 桶 → 明确降级，不假成功
    ok_bucketless = start_feature_export(
        _FakeAdapter(key_path="/x"), aoi_bbox=[127.5, 45.2, 127.7, 45.4],
        prefix="test", bucket="")
    assert ok_bucketless["ok"] is False
    assert "GCS 桶" in ok_bucketless["reason"]

    # 有桶但 EE 不可用（密钥缺失）→ 降级并保留真实原因
    res = start_feature_export(
        GEEAdapter(key_path="/nonexistent/key.json"),
        aoi_bbox=[127.5, 45.2, 127.7, 45.4], prefix="test", bucket="my-bucket")
    assert res["ok"] is False
    assert "GEE 不可用" in res["reason"]
