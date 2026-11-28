"""边界卫士升级到同一底座的测试。"""

from __future__ import annotations

from app.adapters import resolve_sample
from app.ml.change_detection import (
    ChangeScorer,
    risk_from_score,
    threshold_score,
    train_change_classifier,
)
from app.ml.feature_base import discover_feature_schema, get_feature_extractor


def test_threshold_sar_dominant_when_optical_limited():
    # 光学受限（coverage<0.15）时 SAR 主导，强 SAR 变化应判 high
    s = threshold_score(0.1, 0.9, near_road=True, optical_coverage=0.1)
    assert risk_from_score(s)[0] == "high"


def test_threshold_low_signal_is_low_risk():
    s = threshold_score(0.1, 0.15, near_road=False, optical_coverage=0.8)
    assert risk_from_score(s)[0] == "low"


def test_risk_bands():
    assert risk_from_score(0.8)[0] == "high"
    assert risk_from_score(0.5)[0] == "medium"
    assert risk_from_score(0.2)[0] == "low"


def test_scorer_discriminates_change_vs_stable():
    rows = []
    for i in range(40):
        chg = i % 2 == 0
        rows.append({
            "lat": 45 + 0.01 * i, "lon": 126,
            "optical_change": 0.7 if chg else 0.15,
            "sar_change": 0.8 if chg else 0.2,
            "optical_coverage": 0.6, "near_road": False,
            "change_label": 1 if chg else 0,
        })
    res = [resolve_sample(dict(r)) for r in rows]
    ext = get_feature_extractor(prefer="foundation")
    ext.set_schema(discover_feature_schema(res))
    schema = discover_feature_schema(res)
    X = [ext.extract(s).values for s in res]
    labels = [r["change_label"] for r in rows]
    scorer = train_change_classifier(X, labels, schema)
    assert scorer.backend in {"sklearn-rf", "threshold"}
    hi = scorer.score(res[0].features, near_road=False, optical_coverage=0.6)
    lo = scorer.score(res[1].features, near_road=False, optical_coverage=0.6)
    assert hi > lo  # 变化斑块分数应高于稳定斑块


def test_cold_start_returns_threshold_scorer():
    s = ChangeScorer()
    assert s.backend == "threshold"
    val = s.score({"optical_change": 0.6, "sar_change": 0.6}, near_road=False, optical_coverage=0.6)
    assert 0.0 <= val <= 1.0


def test_landsat_optical_backup_only_fills_when_s2_absent():
    # S2 主源存在 → Landsat 备源不覆盖，provenance 记 sentinel-2
    s_with_s2 = resolve_sample({"lat": 45, "lon": 127, "ndvi": 0.8, "landsat_ndvi": 0.3})
    assert s_with_s2.features["ndvi"] == 0.8
    assert s_with_s2.provenance["ndvi"].startswith("sentinel-2")
    # S2 缺失 → Landsat 补位（深档期/覆盖空洞场景），provenance 记 landsat
    s_no_s2 = resolve_sample({"lat": 45, "lon": 127, "landsat_ndvi": 0.3, "landsat_nbr": 0.2})
    assert s_no_s2.features["ndvi"] == 0.3
    assert s_no_s2.provenance["ndvi"].startswith("landsat")
    assert s_no_s2.features["nbr"] == 0.2
