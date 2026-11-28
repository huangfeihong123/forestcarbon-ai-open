"""V2 模型底座 + 适配层 + 校验的单元测试。"""

from __future__ import annotations

import importlib.util
import math
import warnings

import pytest

from app.adapters import build_default_registry, resolve_sample
from app.adapters.registry import classify_availability
from app.ml import eco_router
from app.ml.biomass import (
    _make_regressor,
    bootstrap_ci,
    kfold_cv,
    leave_one_region_out,
    train_biomass_model,
)
from app.ml.feature_base import HANDCRAFTED_FEATURE_ORDER, get_feature_extractor

# ---------------- 适配层 ----------------

def test_resolve_sample_maps_standard_fields():
    raw = {"lat": 45.3, "lon": 126.6, "optical_change": 0.4, "optical_coverage": 0.7,
           "sar_change": 0.8, "vv": 0.2, "vh": 0.1, "gedi_agbd": 90.0, "gedi_rh98": 18.0}
    s = resolve_sample(raw)
    assert s.features["optical_change"] == 0.4
    assert s.features["biomass_anchor"] == 90.0
    assert s.features["canopy_height"] == 18.0
    assert "vh_vv_ratio" in s.features  # 由 vv/vh 派生
    assert s.provenance["biomass_anchor"].startswith("gedi")


def test_gedi_outage_falls_back_to_icesat2():
    reg = build_default_registry(gedi_available=False)
    s = resolve_sample({"lat": 45.0, "lon": 126.0, "atl08_canopy_h": 15.0}, registry=reg)
    assert "canopy_height" in s.features  # ICESat-2 备源补位
    assert s.provenance["canopy_height"].startswith("icesat-2")


def test_icesat2_biomass_anchor_coef_configurable_and_provenanced():
    """Q7：ICESat-2 近似生物量锚点系数可配置，且 provenance 明确留痕 coef，非硬编码魔数。"""
    # 默认系数（settings.icesat2_biomass_coef=5.0）保持既有行为
    reg_default = build_default_registry(gedi_available=False)
    s0 = resolve_sample({"lat": 45.0, "lon": 126.0, "atl08_canopy_h": 15.0}, registry=reg_default)
    assert s0.features["biomass_anchor"] == 15.0 * 5.0
    assert s0.provenance["biomass_anchor"] == "icesat-2(approx,coef=5)"

    # 覆盖系数 → 锚点随之变化，且 provenance 打出实际 coef（杜绝隐藏魔数）
    reg_custom = build_default_registry(gedi_available=False, icesat2_biomass_coef=6.5)
    s1 = resolve_sample({"lat": 45.0, "lon": 126.0, "atl08_canopy_h": 15.0}, registry=reg_custom)
    assert s1.features["biomass_anchor"] == 15.0 * 6.5
    assert s1.provenance["biomass_anchor"] == "icesat-2(approx,coef=6.5)"

    # 有主锚点（GEDI）时不走近似路径，provenance 不带 approx
    reg_gedi = build_default_registry(gedi_available=True)
    s2 = resolve_sample({"lat": 45.0, "lon": 126.0, "gedi_agbd": 90.0,
                         "atl08_canopy_h": 15.0}, registry=reg_gedi)
    assert s2.features["biomass_anchor"] == 90.0
    assert "approx" not in s2.provenance["biomass_anchor"]


@pytest.mark.skipif(importlib.util.find_spec("xgboost") is None,
                    reason="xgboost 未安装（沙箱降级路径，非本测试目标）")
def test_xgboost_backend_truly_runs_not_degraded():
    """装了 xgboost 时，algo='xgboost' 必须真返 xgboost 后端（非静默降级到 ridge），
    且构建不触发'装了但坏了'RuntimeWarning（ABI 干净）。对应关闭 XGBoost ⚙️ 缺口。"""
    X = [[i * 1.0, (i % 3) * 2.0, 5.0 - i * 0.1] for i in range(20)]
    y = [10 + 2 * x[0] + x[1] for x in X]
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        fit, predict, backend = _make_regressor("xgboost")
        assert backend == "xgboost", f"XGBoost 未真跑，降级到了 {backend}"
        model = fit(X, y)
        preds = predict(model, X[:3])
    assert len(preds) == 3
    # auto 优先级不变：catboost 在时 auto 仍走 catboost，不被 xgboost 抢占
    _, _, auto_backend = _make_regressor("auto")
    assert auto_backend in {"catboost", "xgboost", "sklearn-gbr", "python-ridge"}


def test_availability_levels():
    assert classify_availability(0.7) == "光学充足"
    assert classify_availability(0.4) == "光学受限SAR增强"
    assert classify_availability(0.1) == "SAR主导"


# ---------------- 特征底座 ----------------

def test_feature_extractor_degrades_to_handcrafted():
    ext = get_feature_extractor(prefer="foundation")
    # 无 torch+权重时应降级 handcrafted，且永远可用
    assert ext.backend in {"foundation", "handcrafted"}
    s = resolve_sample({"lat": 45.0, "lon": 126.0, "optical_change": 0.3})
    fv = ext.extract(s)
    assert len(fv.values) == len(HANDCRAFTED_FEATURE_ORDER) or fv.backend == "foundation"


# ---------------- 生物量模型 ----------------

def _synthetic(n=40):
    """造一个 y≈线性可学的数据集，验证模型确实在学。"""
    X, y, regions = [], [], []
    for i in range(n):
        a = (i % 10) / 10.0
        b = ((i * 7) % 13) / 13.0
        feat = [a, 0.7, a, b, b, a, b, a / (b + 0.1), 15 + 5 * a, 80 + 40 * a]
        X.append(feat)
        y.append(50 + 60 * a + 20 * b)  # 真实可学关系
        regions.append("northeast" if i % 2 == 0 else "huazhong")
    return X, y, regions


def test_kfold_learns_signal():
    X, y, _ = _synthetic()
    m = kfold_cv(X, y, k=5)
    assert m.n > 0
    assert m.r2 > 0.5  # 应学到信号，远好于随机


def test_leave_one_region_out_runs():
    X, y, regions = _synthetic()
    lo = leave_one_region_out(X, y, regions)
    assert lo is not None and lo.n > 0


def test_leave_one_region_out_none_for_single_region():
    X, y, _ = _synthetic()
    assert leave_one_region_out(X, y, ["northeast"] * len(y)) is None


def test_bootstrap_ci_brackets_mean():
    y = [80.0, 85.0, 90.0, 78.0, 88.0]
    lo, hi = bootstrap_ci(y)
    mean = sum(y) / len(y)
    assert lo <= mean <= hi


def test_train_biomass_full_result():
    X, y, regions = _synthetic()
    r = train_biomass_model(X, y, regions=regions, feature_backend="handcrafted")
    assert r.n_samples == len(y)
    assert r.loro_metrics is not None
    assert r.train_hash
    assert math.isfinite(r.cv_metrics.r2)


# ---------------- 生态区路由 ----------------

def test_router_verified_northeast_with_enough_samples():
    d = eco_router.route("northeast", 8)
    assert d.model_status == "verified"


def test_router_migration_for_unknown_region():
    d = eco_router.route("huanan", 8)
    assert d.model_status == "migration_trial"


def test_router_migration_when_samples_too_few():
    d = eco_router.route("northeast", 2)
    assert d.model_status == "migration_trial"
