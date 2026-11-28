"""Phase A 引擎深化 + 飞轮闭环测试。

用独立 eco_region 名（避免污染真实注册表）验证：
  - 样本池累积（飞轮）
  - 累积池训练后精度随池增长改善
  - 模型工件序列化/复用
  - 空间外推 + 碳储量换算
  - 变量重要性
  - 存证哈希链完整性
"""

from __future__ import annotations

import random
import shutil
import uuid
from pathlib import Path

from app.ml import provenance, registry
from app.ml.biomass import BiomassModel, feature_importance
from app.ml.extrapolation import (
    BLUE_CARBON_MANGROVE,
    FORESTRY_BIOMASS,
    SOIL_ORGANIC_CARBON,
    CarbonModel,
    extrapolate,
)


def _names():
    return ["a", "b", "c"]


def _samples(project, region, n=6, shift=0.0):
    out = []
    for i in range(n):
        x = [i / n, (i * 3 % 5) / 5.0, (i % 2)]
        y = 50 + 40 * x[0] + 15 * x[1] + shift
        out.append({"x": x, "y": y, "forest_zone": "z", "project": project, "plot_id": f"{project}-{i}"})
    return out


def test_pool_accumulates_and_dedupes():
    region = f"t-{uuid.uuid4().hex[:8]}"
    n1 = registry.append_samples(region, _samples("A", region, 6))
    assert n1 == 6
    n2 = registry.append_samples(region, _samples("A", region, 6))  # 同项目同 plot_id 去重
    assert n2 == 6
    n3 = registry.append_samples(region, _samples("B", region, 6))
    assert n3 == 12
    X, y, _ = registry.load_pool(region)
    assert len(X) == 12 and len(y) == 12


def _synth(n: int, seed: int, noise: float = 6.0):
    """生成带已知线性信号 + 可控噪声的合成样本（确定性）。"""
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        x = [rng.random(), rng.random(), rng.random()]
        y = 50.0 + 40.0 * x[0] + 15.0 * x[1] + 8.0 * x[2] + rng.gauss(0.0, noise)
        rows.append((x, y))
    return rows


def _pool_rows(project: str, rows, start: int = 0):
    return [
        {"x": x, "y": y, "forest_zone": "z", "project": project, "plot_id": f"{project}-{start + j}"}
        for j, (x, y) in enumerate(rows)
    ]


def test_flywheel_reuse_improves_across_projects():
    """飞轮闭环回归：三个连续项目并入同一生态区池 11→22→32，端到端更准 + 可复用。

    诚实边界：**不**断言逐步严格单调下降——真实小样本会抖动
    （帽儿山实测 n=22→32 时 RMSE 反从 7.4 升到 8.7）。可靠且有意义的
    飞轮不变量是：池规模严格增长、累积到更大池后对独立信号的端点误差更低、
    以及"下一个同区项目能取回已注册模型复用"。
    """
    region = f"fw-{uuid.uuid4().hex[:8]}"
    names = ["a", "b", "c"]
    projects = [("A", _synth(11, 1)), ("B", _synth(11, 2)), ("C", _synth(10, 3))]
    # 独立留出集：无噪声纯信号，衡量对真实关系的恢复程度
    test = _synth(60, 99, noise=0.0)
    Xt = [x for x, _ in test]
    yt = [y for _, y in test]

    sizes, rmses = [], []
    for proj, rows in projects:
        registry.append_samples(region, _pool_rows(proj, rows))
        X, y, _ = registry.load_pool(region)
        sizes.append(len(X))
        model = BiomassModel.fit(X, y, names)
        preds = model.predict(Xt)
        rmse = (sum((p - t) ** 2 for p, t in zip(preds, yt)) / len(yt)) ** 0.5
        rmses.append(rmse)
        ver = f"{region}-{proj}"
        registry.save_model_artifact(ver, model)
        registry.register_model(
            project_name=proj, eco_region=region, forest_zone="z",
            model_backend=model.backend, feature_backend="handcrafted",
            metrics={"rmse": round(rmse, 3)}, train_hash="h",
            n_samples=len(rows), pool_samples=len(X), artifact_version=ver,
        )

    # 1) 池规模随项目累积严格增长
    assert sizes == [11, 22, 32]
    # 2) 端点改善：最大池对独立信号的 RMSE 低于最小池（累积样本确有价值）
    assert rmses[-1] < rmses[0], f"飞轮未改善端点误差: {rmses}"
    # 3) 复用路径打通：同区下一个项目能取回已注册模型并预测
    reused = registry.load_reusable_model(region)
    assert reused is not None
    assert len(reused.predict(Xt)) == len(Xt)


def test_model_artifact_roundtrip():
    X = [[i / 10, (i % 3)] for i in range(20)]
    y = [10 + 5 * x[0] + 2 * x[1] for x in X]
    m = BiomassModel.fit(X, y, ["a", "b"])
    blob = m.to_blob()
    m2 = BiomassModel.from_blob(blob)
    p1, p2 = m.predict(X), m2.predict(X)
    assert max(abs(a - b) for a, b in zip(p1, p2)) < 1e-6


def test_extrapolation_carbon_stock():
    X = [[i / 10, (i % 3)] for i in range(20)]
    y = [80 + 5 * x[0] for x in X]
    m = BiomassModel.fit(X, y, ["a", "b"])
    grid = [{"features": {"a": 0.5, "b": 1}, "forest_type": "needleleaf"} for _ in range(10)]
    grid += [{"features": {"a": 0.3, "b": 0}, "forest_type": "mixed"} for _ in range(5)]
    res = extrapolate(m, grid, X, ["a", "b"])
    assert res.cell_count == 15
    assert res.total_co2e_mg > 0
    assert {s.forest_type for s in res.strata} == {"needleleaf", "mixed"}
    # CO2e = carbon * 44/12 > carbon
    assert res.total_co2e_mg > res.total_carbon_mg


def test_extrapolation_forestry_default_unchanged():
    """林业默认画像：碳系数仍为 IPCC 0.47，无非建模碳库加成（向后兼容红线）。"""
    X = [[i / 10, (i % 3)] for i in range(20)]
    y = [80 + 5 * x[0] for x in X]
    m = BiomassModel.fit(X, y, ["a", "b"])
    grid = [{"features": {"a": 0.5, "b": 1}, "forest_type": "needleleaf"} for _ in range(8)]
    res = extrapolate(m, grid, X, ["a", "b"])  # 默认 FORESTRY_BIOMASS
    assert res.carbon_fraction == 0.47
    assert res.carbon_model == "forestry_biomass"
    assert res.quantity_label == "AGB"
    assert res.extra_carbon_mg == 0.0
    # 碳 = AGB × 0.47（无加成）
    assert abs(res.total_carbon_mg - round(res.total_agb_mg * 0.47, 2)) < 0.01


def test_carbon_model_soil_soc_fraction_one():
    """土壤碳汇画像：预测量本身即碳（系数=1），碳储量≈预测量总量。"""
    X = [[i / 10, (i % 2)] for i in range(20)]
    y = [30 + 2 * x[0] for x in X]  # 预测量解读为 SOC 储量
    m = BiomassModel.fit(X, y, ["a", "b"])
    grid = [{"features": {"a": 0.4, "b": 1}, "land_use": "cropland"} for _ in range(10)]
    res = extrapolate(m, grid, X, ["a", "b"], carbon_model=SOIL_ORGANIC_CARBON)
    assert res.carbon_model == "soil_organic_carbon"
    assert res.carbon_fraction == 1.0
    assert abs(res.total_carbon_mg - res.total_agb_mg) < 0.01  # 系数=1
    assert {s.forest_type for s in res.strata} == {"cropland"}  # stratum_key=land_use


def test_carbon_model_bluecarbon_extra_pool_adds_carbon():
    """蓝碳画像：非建模沉积碳库加成使碳储量高于纯生物量碳。"""
    X = [[i / 10, 0.0] for i in range(20)]
    y = [40 + 3 * x[0] for x in X]
    m = BiomassModel.fit(X, y, ["a", "b"])
    grid = [{"features": {"a": 0.5, "b": 0}, "habitat": "mangrove"} for _ in range(10)]
    base = extrapolate(m, grid, X, ["a", "b"], carbon_model=BLUE_CARBON_MANGROVE)
    # 默认加成=0（未标定），碳=AGB×0.47
    assert base.extra_carbon_mg == 0.0
    assert {s.forest_type for s in base.strata} == {"mangrove"}  # stratum_key=habitat
    # 置入实测沉积碳系数后，碳储量应增加固定加成量
    with_pool = CarbonModel(name="bluecarbon_calibrated", stratum_key="habitat",
                            extra_carbon_mg_ha=120.0)
    res = extrapolate(m, grid, X, ["a", "b"], carbon_model=with_pool)
    assert res.extra_carbon_mg == round(res.total_area_ha * 120.0, 2)
    assert res.total_carbon_mg > base.total_carbon_mg
    # 碳 = AGB×0.47 + 面积×120
    expect = round(res.total_agb_mg * 0.47 + res.total_area_ha * 120.0, 2)
    assert abs(res.total_carbon_mg - expect) < 0.01


def test_carbon_fraction_kwarg_overrides_model():
    """显式 carbon_fraction 覆盖画像系数（向后兼容旧 kwargs 调用）。"""
    X = [[i / 10, 0.0] for i in range(20)]
    y = [50 + x[0] for x in X]
    m = BiomassModel.fit(X, y, ["a", "b"])
    grid = [{"features": {"a": 0.5, "b": 0}, "forest_type": "x"} for _ in range(5)]
    res = extrapolate(m, grid, X, ["a", "b"], carbon_fraction=0.5)
    assert res.carbon_fraction == 0.5


def test_extrapolation_flags_out_of_range_cells():
    X = [[0.1 * i, 0.0] for i in range(10)]  # a in [0,0.9]
    y = [50 + 10 * x[0] for x in X]
    m = BiomassModel.fit(X, y, ["a", "b"])
    grid = [{"features": {"a": 99.0, "b": 0.0}, "forest_type": "x"}]  # 远超训练域
    res = extrapolate(m, grid, X, ["a", "b"])
    assert res.low_confidence_cells == 1


def test_feature_importance_ranks():
    # y 只依赖 feature 0，重要性应以 a 居首
    X = [[i / 20, (i * 7 % 11) / 11.0] for i in range(40)]
    y = [3 * x[0] + 50 for x in X]
    imp = feature_importance(X, y, ["a", "b"])
    assert imp and imp[0]["feature"] == "a"


def test_provenance_chain_integrity():
    proj = f"prov-{uuid.uuid4().hex[:8]}"
    r1 = provenance.append_record(
        project_name=proj, model_version="v1", image_time_window={"s": "2023"},
        params_version="p1", plot_coords=[(45.0, 126.0)],
        model_backend="python-ridge", feature_backend="handcrafted")
    r2 = provenance.append_record(
        project_name=proj, model_version="v2", image_time_window={"s": "2024"},
        params_version="p1", plot_coords=[(45.1, 126.1)],
        model_backend="python-ridge", feature_backend="handcrafted")
    assert r2["prev_hash"] == r1["record_hash"]
    assert provenance.verify_chain(proj) is True
    # 篡改后应检测出
    f = Path(provenance._chain_file(proj))
    lines = f.read_text(encoding="utf-8").splitlines()
    lines[0] = lines[0].replace('"v1"', '"TAMPERED"')
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert provenance.verify_chain(proj) is False
    shutil.rmtree(f.parent, ignore_errors=True) if False else None
