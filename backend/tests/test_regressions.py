"""本会话真跑/真数据暴露的 bug 的回归护栏。

这些 bug 的共性：**降级路径掩盖、只有真依赖/真数据才现形**（见
docs/工程问题梳理_全项目审计.md J 节）。故各钉一个最小回归，防退化。
"""

from __future__ import annotations

import pytest

from app.adapters.sources import _num


# ── bug ①：adapters 裸 float(raw[k]) 遇稀疏 GEDI 空串崩全链路 → _num 统一兜底 ──
def test_num_handles_sparse_empty_none_and_invalid():
    assert _num({"gedi_agbd": ""}, "gedi_agbd") is None      # 空串（真崩溃根因）
    assert _num({"gedi_agbd": None}, "gedi_agbd") is None
    assert _num({"gedi_agbd": "n/a"}, "gedi_agbd") is None   # 非数值
    assert _num({}, "gedi_agbd") is None                     # 缺键
    assert _num({"vh": "-16.0"}, "vh") == -16.0              # 正常数值串
    assert _num({"vh": -9.5}, "vh") == -9.5                  # 正常数值


# ── bug ②：foundation embed 池化把 (B,tokens,dim) 连特征维一起塌成标量 ──
#    只有真跑 Prithvi 才暴露；_pool_keep_features 必须**保留特征维**。
def test_foundation_pool_keeps_feature_dim_not_scalar():
    torch = pytest.importorskip("torch")
    from app.ml.foundation.backends import _pool_keep_features

    # ViT 令牌输出 (B, tokens, dim) → (B, dim)，绝不塌成 1 维
    vit = torch.randn(1, 197, 1024)
    out = _pool_keep_features(vit)
    assert tuple(out.shape) == (1, 1024), "ViT embedding 特征维被塌了（旧 bug 复发）"

    # CNN 特征图 (B, C, H, W) → (B, C)
    cnn = torch.randn(2, 768, 14, 14)
    assert tuple(_pool_keep_features(cnn).shape) == (2, 768)

    # 已是样本级 (B, dim) → 原样
    flat = torch.randn(3, 512)
    assert tuple(_pool_keep_features(flat).shape) == (3, 512)


# ── bug ③：Landsat 备源只在 S2 未提供时补位（已在 test_boundary_base，此处补 provenance 断言）──
def test_landsat_backup_priority_marks_source():
    from app.adapters.registry import resolve_sample

    s = resolve_sample({"lat": 45, "lon": 127, "landsat_ndvi": 0.5})
    assert s.features["ndvi"] == 0.5
    assert s.provenance["ndvi"].startswith("landsat")


# ── bug ④：gee_export 无桶/无 EE 明确降级（不假成功）──
def test_gee_export_explicit_degradation():
    from app.ingest.gee import GEEAdapter
    from app.ingest.gee_export import start_feature_export

    res = start_feature_export(GEEAdapter(key_path="/nope.json"),
                               aoi_bbox=[127.5, 45.2, 127.7, 45.4], prefix="t", bucket="")
    assert res["ok"] is False and "GCS 桶" in res["reason"]


# ── 上传校验：坏 CSV 早失败（422），不入队/不污染共享池——直接测校验器无副作用 ──
def test_upload_plots_validation(tmp_path):
    from fastapi import HTTPException

    from app.api.routes.carbon_eye import _validate_plots_csv

    good = tmp_path / "good.csv"
    good.write_text("plot_id,lat,lon,agb_mg_ha\nP1,45.3,127.6,90\n", encoding="utf-8")
    _validate_plots_csv(str(good))  # 不抛

    for content, why in [
        ("name,x\na,1\n", "缺必需列"),
        ("", "空"),
        ("lat,lon,agb_mg_ha\nx,y,z\n", "无可解析坐标"),
    ]:
        bad = tmp_path / "bad.csv"
        bad.write_text(content, encoding="utf-8")
        try:
            _validate_plots_csv(str(bad))
            raise AssertionError(f"应拒绝（{why}）却通过")
        except HTTPException as e:
            assert e.status_code == 422


# ── D1/SSE：碳眼进度回调按序发全 8 阶段（驱动实时进度条）──
def test_carbon_eye_progress_callback_fires_all_stages_in_order(tmp_path, monkeypatch):
    from pathlib import Path

    monkeypatch.setenv("FORESTCARBON_REGISTRY_DIR", str(tmp_path / "reg"))  # 隔离，不污染生产池
    from app.schemas.common import StrictnessMode
    from app.services.carbon_eye import CARBON_EYE_STAGES, summarize_plots

    plots = Path(__file__).resolve().parents[2] / "data" / "real" / "heilongjiang_plots.csv"
    seen: list[tuple[int, int, str]] = []
    summarize_plots("sse-progress-test", StrictnessMode.STANDARD, str(plots),
                    on_progress=lambda step, total, label: seen.append((step, total, label)))

    assert [s[0] for s in seen] == list(range(1, len(CARBON_EYE_STAGES) + 1))  # 1..8 顺序
    assert all(s[1] == len(CARBON_EYE_STAGES) for s in seen)                   # total 一致
    assert seen[0][2] == CARBON_EYE_STAGES[0] and seen[-1][2] == CARBON_EYE_STAGES[-1]
