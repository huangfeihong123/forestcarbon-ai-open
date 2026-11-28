"""遥感证据服务（任务2 拳头功能）单元测试。

真拉 GEE 需授权、慢、非确定，CI/沙箱跑不了；此处用 **mock GEE**（假 adapter + 假 _sample + 假 ee 模块）
覆盖：纯几何 helper、build_evidence 检测逻辑、多小班（MultiPolygon）、报告渲染、3 个端点（含错误路径）。
需 numpy/PIL（真环境有；缺则 skip）。
"""

from __future__ import annotations

import io
import sys
import types

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("PIL")

from app.services import rs_evidence as rse  # noqa: E402

# ── 几何 helper（无需 GEE）───────────────────────────────────────────
_POLY = {"type": "Polygon", "coordinates": [[[127.58, 45.30], [127.61, 45.31],
         [127.60, 45.33], [127.575, 45.325], [127.58, 45.30]]]}
_FC_TWO = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {}, "geometry": _POLY},
    {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates":
        [[[127.63, 45.33], [127.66, 45.34], [127.655, 45.36], [127.625, 45.355], [127.63, 45.33]]]}},
]}
_MULTI = {"type": "MultiPolygon", "coordinates": [
    _POLY["coordinates"], [[[127.63, 45.33], [127.66, 45.34], [127.65, 45.36], [127.63, 45.33]]]]}


def test_all_rings_polygon():
    rings = rse._all_rings(_POLY)
    assert len(rings) == 1
    assert rings[0][0] == [127.58, 45.30]


def test_all_rings_multipolygon_and_featurecollection():
    assert len(rse._all_rings(_MULTI)) == 2            # 多分散地块
    assert len(rse._all_rings(_FC_TWO)) == 2           # 多 Feature（每小班一 Feature）
    # Feature 包裹
    assert len(rse._all_rings({"type": "Feature", "geometry": _POLY})) == 1


def test_all_rings_rejects_unsupported():
    with pytest.raises(ValueError):
        rse._all_rings({"type": "LineString", "coordinates": [[0, 0], [1, 1]]})


def test_bbox_union_covers_all_blocks():
    bbox = rse._bbox_of(rse._all_rings(_FC_TWO), buf=0.0)
    # 联合包围盒须含两地块的极值
    assert bbox[0] <= 127.58 and bbox[2] >= 127.66
    assert bbox[1] <= 45.30 and bbox[3] >= 45.36


def test_polygon_area_sums_blocks_and_is_positive():
    one = rse._polygon_area_ha(rse._all_rings(_POLY))
    two = rse._polygon_area_ha(rse._all_rings(_FC_TWO))
    assert one > 0
    assert two > one   # 两地块面积之和 > 单地块


def test_boundary_mask_inside_outside():
    # 环只占 bbox 左下 1/4 → 掩膜有内有外
    ring = [[0.0, 0.0], [0.5, 0.0], [0.5, 0.5], [0.0, 0.5], [0.0, 0.0]]
    bbox = [0.0, 0.0, 1.0, 1.0]
    mask = rse._boundary_mask([ring], bbox, 20, 20)
    assert mask.shape == (20, 20)
    assert mask.any() and not mask.all()


# ── build_evidence（mock GEE）────────────────────────────────────────
def _fake_ee():
    m = types.ModuleType("ee")
    m.Geometry = types.SimpleNamespace(Rectangle=lambda bbox: {"rect": bbox})
    return m


def _install_fake_sample(monkeypatch, *, drop=True):
    """基线 NDVI 高；监测在左上角一块骤降 → 可检出疑似毁林。"""
    def fake_sample(ee_, aoi, start, end, scale, cloud_pct):
        h = w = 64
        rgb = np.full((h, w, 3), 90, dtype="uint8")
        ndvi = np.full((h, w), 0.6, dtype="float32")
        if drop and "2024" in str(end):        # 监测期
            ndvi[0:24, 0:24] = 0.05             # 左上角骤降 ~ -0.55
        return rgb, ndvi
    monkeypatch.setattr(rse, "_sample", fake_sample)
    monkeypatch.setitem(sys.modules, "ee", _fake_ee())


def _ok_adapter():
    return types.SimpleNamespace(is_available=lambda: True, last_error="")


BASE = {"start": "2019-06-01", "end": "2019-09-15"}
MON = {"start": "2024-06-01", "end": "2024-09-15"}


def test_build_evidence_unavailable_returns_reason(monkeypatch):
    bad = types.SimpleNamespace(is_available=lambda: False, last_error="密钥缺失")
    ev = rse.build_evidence([0, 0, 1, 1], BASE, MON, adapter=bad)
    assert ev.ok is False
    assert "密钥缺失" in ev.reason


def test_build_evidence_rectangle_detects_drop(monkeypatch):
    _install_fake_sample(monkeypatch)
    ev = rse.build_evidence([127.5, 45.2, 127.7, 45.4], BASE, MON,
                            expect_afforestation=False, adapter=_ok_adapter())
    assert ev.ok
    assert ev.stats["n_anomaly"] >= 1                       # 左上角骤降被检出
    assert any(a["type"].startswith("疑似毁林") for a in ev.anomalies)
    assert ev.baseline_png and ev.annotated_png            # 出图
    assert "boundary_area_ha" not in ev.stats              # 无边界→无面积键
    assert ev.stats["extent"] == [round(v, 5) for v in [127.5, 45.2, 127.7, 45.4]]  # 影像地理范围
    assert ev.stats["scale_m"] == 30                       # 像元分辨率入 stats（供报告标注）


def test_build_evidence_with_multiblock_boundary(monkeypatch):
    _install_fake_sample(monkeypatch, drop=False)
    ev = rse.build_evidence(None, BASE, MON, expect_afforestation=False,
                            boundary_geojson=_FC_TWO, adapter=_ok_adapter())
    assert ev.ok
    assert ev.stats["boundary_blocks"] == 2                # 两小班都算上（P1 修复）
    assert ev.stats["boundary_area_ha"] > 0
    assert len(ev.boundary_rings) == 2
    assert "outside_change_cells" in ev.stats


def test_sar_corroboration_flags_optical_only_false_positive(monkeypatch):
    """仅光学 NDVI 下降、SAR VH 未同步下降 → 疑点标 optical_only（潮汐/物候假阳）。"""
    _install_fake_sample(monkeypatch, drop=True)
    # VH 两期几乎不变（dvh≈0 > 阈值 -1.5）→ 不佐证损毁
    monkeypatch.setattr(rse, "_sample_sar", lambda ee_, aoi, s, e, sc: np.full((64, 64), -12.0, dtype="float32"))
    ev = rse.build_evidence([127.5, 45.2, 127.7, 45.4], BASE, MON, expect_afforestation=False,
                            corroborate_sar=True, adapter=_ok_adapter())
    assert ev.ok and ev.anomalies
    loss = [a for a in ev.anomalies if a["ndvi_change"] < 0]
    assert loss and all(a["confidence"] == "optical_only" for a in loss)
    assert ev.stats.get("sar_corroborated_count") == 0
    assert "潮汐/物候" in ev.stats.get("sar_note", "")


def test_sar_corroboration_confirms_structural_loss(monkeypatch):
    """光学下降 + SAR VH 同步骤降(≤-1.5dB) → 疑点标 high（结构性损毁）。"""
    _install_fake_sample(monkeypatch, drop=True)

    def fake_vh(ee_, aoi, s, e, sc):
        vh = np.full((64, 64), -12.0, dtype="float32")
        if "2024" in str(e):
            vh[0:24, 0:24] = -18.0          # 监测期左上角 VH 骤降 -6dB（与 NDVI 骤降同区）
        return vh
    monkeypatch.setattr(rse, "_sample_sar", fake_vh)
    ev = rse.build_evidence([127.5, 45.2, 127.7, 45.4], BASE, MON, expect_afforestation=False,
                            corroborate_sar=True, adapter=_ok_adapter())
    corr = [a for a in ev.anomalies if a.get("sar_corroborated")]
    assert corr and all(a["confidence"] == "high" for a in corr)
    assert ev.stats.get("sar_corroborated_count", 0) >= 1


def test_sar_corroboration_graceful_when_s1_fails(monkeypatch):
    """SAR 采样失败不阻断主流程，留真因 note。"""
    _install_fake_sample(monkeypatch, drop=True)
    def boom(*a, **k): raise RuntimeError("no S1 coverage")
    monkeypatch.setattr(rse, "_sample_sar", boom)
    ev = rse.build_evidence([127.5, 45.2, 127.7, 45.4], BASE, MON, expect_afforestation=False,
                            corroborate_sar=True, adapter=_ok_adapter())
    assert ev.ok and "SAR 佐证不可用" in ev.stats.get("sar_note", "")


def test_build_evidence_reports_progress(monkeypatch):
    _install_fake_sample(monkeypatch)
    events = []
    ev = rse.build_evidence([127.5, 45.2, 127.7, 45.4], BASE, MON, expect_afforestation=False,
                            adapter=_ok_adapter(), on_progress=lambda s, t, lbl: events.append((s, t, lbl)))
    assert ev.ok
    assert events[0][0] == 0 and events[-1][0] == events[-1][1]   # 起于 0、终于 total（完成）
    assert any("监测" in lbl for _, _, lbl in events)             # 有阶段标签


def test_build_evidence_bad_boundary_returns_reason():
    ev = rse.build_evidence(None, BASE, MON,
                            boundary_geojson={"type": "LineString", "coordinates": [[0, 0]]},
                            adapter=_ok_adapter())
    assert ev.ok is False
    assert "边界解析失败" in ev.reason


# ── 报告渲染（纯函数，无 GEE）─────────────────────────────────────────
def test_render_report_has_standard_sections():
    payload = {
        "name": "测试造林项目", "meta": {"methodology": "CCER-14-001-V01"},
        "baseline": BASE, "monitoring": MON,
        "baseline_png": "", "monitoring_png": "", "annotated_png": "",
        "anomalies": [{"anomaly_id": "RS-27", "type": "疑似毁林/扰动", "risk_level": "high",
                       "ndvi_change": -0.2, "drop_frac": 0.3, "lat": 45.3, "lon": 127.6}],
        "stats": {"boundary_area_ha": 1200.0, "boundary_blocks": 2, "boundary_vertices": 10,
                  "px_w": 64, "px_h": 64, "ndvi_change_min": -0.6, "ndvi_change_max": 0.6,
                  "n_anomaly": 1, "outside_change_cells": 0,
                  "extent": [127.58, 45.30, 127.66, 45.36], "scale_m": 30},
        "boundary_rings": [[[127.58, 45.30], [127.61, 45.31]], [[127.63, 45.33], [127.66, 45.34]]],
    }
    html = rse.render_evidence_report_html(payload)
    # DOE 专用版 9 章公文结构（模版套用）+ §9 对齐 + 诚实占位
    for token in ("§9.3", "§9.4", "§9.8", "CCER-14-001-V01", "1200.0 公顷",
                  "2 地块", "RS-27", "不替代", "地块1", "地块2",
                  "遥感专项核查佐证报告", "声明与免责", "目 录", "签署页"):
        assert token in html, f"报告缺 {token}"
    # 九章标题 + 合规节 + 诚实占位（坐标系不虚标）
    for token in ("1 项目概况与核查依据", "2 数据源合规性说明", "3 数据处理技术路线与方法",
                  "4 专项遥感核查成果", "5 外业实地核查与精度验证", "6 合规性自检与风险提示",
                  "CGCS2000", "测绘成果专用章", "100% 现地核查", "待外业回填",
                  "公开开放授权（Copernicus，免采购合同"):
        assert token in html, f"报告缺合规节 {token}"


def test_carbon_eye_report_embeds_rs_imagery(tmp_path, monkeypatch):
    """主核验报告（carbon_eye）内嵌卫星影像证据——用户要点：影像要出现在主报告里。"""
    from pathlib import Path

    from app.reports.renderers import render_carbon_eye_html
    from app.schemas.common import StrictnessMode
    from app.services.carbon_eye import summarize_plots
    csv = Path(__file__).resolve().parents[2] / "data" / "real" / "heilongjiang_plots.csv"
    if not csv.is_file():
        pytest.skip("demo CSV 缺失")
    monkeypatch.setenv("FORESTCARBON_REGISTRY_DIR", str(tmp_path))   # 隔离，不污染生产池
    summary = summarize_plots("嵌图测试", StrictnessMode.STANDARD, str(csv))
    rs = {"annotated_png": "ANNOT", "baseline_png": "BASE", "monitoring_png": "MON",
          "stats": {"extent": [127.5, 45.2, 127.7, 45.4], "scale_m": 30, "n_anomaly": 1,
                    "ndvi_change_min": -0.6, "ndvi_change_max": 0.6,
                    "boundary_area_ha": 100.0, "boundary_blocks": 1},
          "anomalies": [{"anomaly_id": "RS-1", "type": "疑似毁林/扰动", "risk_level": "high",
                         "lat": 45.3, "lon": 127.6}]}
    html = render_carbon_eye_html(summary, rs)
    assert "卫星遥感变化证据" in html
    assert "data:image/png;base64,ANNOT" in html            # 标注图内嵌
    assert "影像四角与各疑点框均已注经纬度" in html          # 地理参照说明
    assert "RS-1" in html
    # 不传 rs → 主报告无影像段（保持向后兼容）
    assert "卫星遥感变化证据" not in render_carbon_eye_html(summary, None)


def test_render_report_backcompat_single_ring():
    """旧缓存只有 boundary_ring（单环）也能渲染。"""
    payload = {"name": "x", "baseline": BASE, "monitoring": MON, "anomalies": [],
               "stats": {"boundary_area_ha": 5.0}, "boundary_ring": [[127.6, 45.3], [127.61, 45.31]]}
    html = rse.render_evidence_report_html(payload)
    assert "遥感专项核查佐证报告" in html


# ── 端点（直接调路由函数，mock build_evidence / html_to_pdf；不碰真 GEE/WeasyPrint）──
@pytest.fixture()
def ce(monkeypatch, tmp_path):
    from app.api.routes import carbon_eye as _ce
    monkeypatch.setattr(_ce, "_REPO_ROOT", tmp_path)     # 缓存/报告落 tmp，不污染仓库

    def fake_build(aoi, baseline, monitoring, *, expect_afforestation=True,
                   boundary_geojson=None, **kw):
        return rse.RSEvidence(
            ok=True, baseline_png="b", monitoring_png="m", annotated_png="a",
            anomalies=[{"anomaly_id": "RS-00", "type": "疑似毁林/扰动", "risk_level": "high",
                        "ndvi_change": -0.2, "drop_frac": 0.3, "lat": 45.3, "lon": 127.6}],
            stats={"n_anomaly": 1, "boundary_area_ha": 100.0, "boundary_blocks": 1,
                   "boundary_vertices": 5, "px_w": 64, "px_h": 64,
                   "ndvi_change_min": -0.6, "ndvi_change_max": 0.6, "outside_change_cells": 0},
            boundary_rings=[[[127.58, 45.30], [127.61, 45.31]]])
    monkeypatch.setattr(rse, "build_evidence", fake_build)
    return _ce


def _upload_file(content: bytes):
    from starlette.datastructures import UploadFile
    return UploadFile(io.BytesIO(content), filename="b.geojson")


def test_endpoint_demo_bad_dataset_404(ce):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        ce.rs_evidence_demo("p", dataset="nope")
    assert ei.value.status_code == 404


def _geojson_bytes():
    import json
    return json.dumps({"type": "Polygon", "coordinates":
        [[[127.58, 45.3], [127.61, 45.31], [127.6, 45.33], [127.58, 45.3]]]}).encode()


def test_endpoint_upload_happy_and_cache(ce):
    kw = dict(project_name="我的项目", baseline_start="2019-06-01", baseline_end="2019-09-15",
              monitoring_start="2024-06-01", monitoring_end="2024-09-15",
              expect_afforestation=False, methodology="M1", crediting_period="", monitoring_period="",
              domain="forestry", authorization_ref="", project_data_source="")
    out = ce.rs_evidence_upload("p", boundary_file=_upload_file(_geojson_bytes()), **kw)
    assert out["ok"] and out["cache_key"].startswith("up_")
    assert out["cached"] is False
    # 同边界+窗口再传 → 命中缓存
    again = ce.rs_evidence_upload("p", boundary_file=_upload_file(_geojson_bytes()), **kw)
    assert again["cached"] is True
    assert again["cache_key"] == out["cache_key"]


def test_endpoint_report_happy_from_token(ce, monkeypatch):
    # 先造一条证据缓存
    out = ce.rs_evidence_upload(
        "p", boundary_file=_upload_file(_geojson_bytes()),
        project_name="我的项目", baseline_start="2019-06-01", baseline_end="2019-09-15",
        monitoring_start="2024-06-01", monitoring_end="2024-09-15",
        expect_afforestation=False, methodology="M1", crediting_period="", monitoring_period="",
        domain="forestry", authorization_ref="", project_data_source="")
    from app.reports import pdf as _pdf
    monkeypatch.setattr(_pdf, "html_to_pdf", lambda html, path: (path, "pdf"))
    rep = ce.rs_evidence_report("p", token=out["cache_key"])
    assert rep["ok"] and rep["filename"].endswith(".pdf")


def test_endpoint_upload_bad_geojson_422(ce):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        ce.rs_evidence_upload("p", boundary_file=_upload_file(b"not json{{{"),
                              project_name="x", baseline_start="2019-06-01", baseline_end="2019-09-15",
                              monitoring_start="2024-06-01", monitoring_end="2024-09-15",
                              expect_afforestation=False, methodology="", crediting_period="",
                              monitoring_period="")
    assert ei.value.status_code == 422


def test_endpoint_report_bad_token_404(ce):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        ce.rs_evidence_report("p", token="up_doesnotexist")
    assert ei.value.status_code == 404


def test_endpoint_pilot_metrics_tool_side(ce):
    """试点量化端点：从缓存 RS 证据算工具侧真值；无地面数据 → 验证指标为占位。"""
    import json
    cache = ce._rs_cache_dir() / "mangrove.json"
    cache.write_text(json.dumps({"ok": True, "name": "红树林", "anomalies": [
        {"anomaly_id": "RS-1", "risk_level": "high", "confidence": "high", "px": [0, 0, 30, 30]},
        {"anomaly_id": "RS-2", "risk_level": "medium", "confidence": "optical_only", "px": [0, 0, 30, 30]},
    ], "stats": {"scale_m": 30, "boundary_area_ha": 348.63}}), encoding="utf-8")
    out = ce.pilot_metrics("p", dataset="mangrove")
    assert out["n_anomaly"] == 2 and out["status"] == "tool_side_only"
    assert out["confidence_breakdown"]["optical_only"] == 1
    assert out["hit_rate_pct"] is None and out["person_days_saved"] is None  # 无真值不编造


def test_endpoint_pilot_metrics_bad_dataset_404(ce):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        ce.pilot_metrics("p", dataset="nope")
    assert ei.value.status_code == 404


# ── 蓝碳变化检测 demo：真高桥红树林边界配置 + 几何自洽（无 GEE）──────────
def test_mangrove_demo_config_registered_and_loss_focused():
    from app.api.routes.carbon_eye import _RS_DEMO
    cfg = _RS_DEMO["mangrove"]
    # 变化检测查损毁/退化（非造林核查），故 expect_afforestation=False
    assert cfg["expect_afforestation"] is False
    assert cfg["meta"]["domain"] == "bluecarbon"
    assert cfg["boundary"].endswith("data/real/mangrove/boundary.geojson")


def test_mangrove_real_boundary_parses_and_has_area():
    """真采样落盘的高桥红树林边界 geojson 能被 rs_evidence 几何层解析且面积为正。"""
    import json
    from pathlib import Path
    gj = Path(__file__).resolve().parents[2] / "data" / "real" / "mangrove" / "boundary.geojson"
    if not gj.is_file():
        pytest.skip("红树林边界 geojson 缺失（需先跑 scripts/fetch_mangrove_boundary.py）")
    boundary = json.loads(gj.read_text(encoding="utf-8"))
    rings = rse._all_rings(boundary)
    assert len(rings) >= 1                                  # 至少一个红树林地块
    assert rse._polygon_area_ha(rings) > 0                  # 面积为正
    bbox = rse._bbox_of(rings)
    # 落在湛江高桥红树林经纬度范围内（真数据地理自洽）
    assert 109.5 < bbox[0] < 110.0 and 21.3 < bbox[1] < 21.7


# ── P1a/P1b：逐景元数据真采 + CGCS2000 GeoTIFF 导出 ──────────────────
def test_capture_scene_meta_degrades_gracefully():
    """fake ee 无 ImageCollection → 基线/监测逐景元数据均优雅降级为 None（不崩、不编）。"""
    meta = rse._capture_scene_meta(_fake_ee(), {"rect": [0, 0, 1, 1]}, BASE, MON, 40)
    assert meta == {"cloud_pct_actual": None, "baseline_cloud_pct": None, "orbit": None}


def test_export_cgcs2000_geotiff_writes_epsg4490(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    rgb = np.zeros((8, 12, 3), dtype="uint8")
    rgb[2:5, 3:7] = 200
    out = str(tmp_path / "out_cgcs2000.tif")
    path, note = rse.export_cgcs2000_geotiff(rgb, [109.7, 21.5, 109.8, 21.6], out)
    assert path == out
    assert "4490" in note
    with rasterio.open(out) as ds:
        assert ds.crs.to_string() == "EPSG:4490"      # 真 CGCS2000 坐标系
        assert (ds.height, ds.width, ds.count) == (8, 12, 3)
        # 地理范围与传入 bbox 一致
        assert abs(ds.bounds.left - 109.7) < 1e-6 and abs(ds.bounds.top - 21.6) < 1e-6


def test_build_evidence_exports_geotiff_when_path_given(monkeypatch, tmp_path):
    """build_evidence 传 geotiff_out → stats.geotiff_cgcs2000 落地真 EPSG:4490 GeoTIFF。"""
    pytest.importorskip("rasterio")
    _install_fake_sample(monkeypatch)
    out = str(tmp_path / "ev_cgcs2000.tif")
    ev = rse.build_evidence([127.5, 45.2, 127.7, 45.4], BASE, MON, expect_afforestation=False,
                            adapter=_ok_adapter(), geotiff_out=out)
    assert ev.ok
    gt = ev.stats.get("geotiff_cgcs2000")
    assert gt and gt["path"] == out
    from pathlib import Path
    assert Path(out).is_file()


# ── P3：上传路径透传合规溯源（domain / 采购凭证 / 项目申报数据源）────────
def test_rs_parse_upload_enriches_compliance_meta():
    import io
    import types as _t
    from app.api.routes.carbon_eye import _rs_parse_upload
    gj = '{"type":"Polygon","coordinates":[[[110,21],[110.1,21],[110.1,21.1],[110,21]]]}'
    up = _t.SimpleNamespace(file=io.BytesIO(gj.encode("utf-8")))
    _, _, _, meta, key = _rs_parse_upload(up, "2019-01-01", "2019-04-30", "2024-01-01",
                                          "2024-04-30", False, "CCER-x", "", "",
                                          domain="bluecarbon", authorization_ref="HT-2024-001",
                                          project_data_source="地块识别:高分二号")
    assert meta["domain"] == "bluecarbon"
    assert meta["authorization_ref"] == "HT-2024-001"    # 归项目申报侧，不塞进 S2 记录
    assert "data_source" not in meta                      # 不覆盖工具 S2 记录（S2 免采购）
    assert meta["project_data_source"] == "地块识别:高分二号"
    assert key.startswith("up_")


def test_rs_parse_upload_omits_empty_compliance_fields():
    import io
    import types as _t
    from app.api.routes.carbon_eye import _rs_parse_upload
    gj = '{"type":"Polygon","coordinates":[[[110,21],[110.1,21],[110.1,21.1],[110,21]]]}'
    up = _t.SimpleNamespace(file=io.BytesIO(gj.encode("utf-8")))
    _, _, _, meta, _ = _rs_parse_upload(up, "2019-01-01", "2019-04-30", "2024-01-01",
                                        "2024-04-30", False, "", "", "")
    assert meta["domain"] == "forestry"                # 默认
    assert "data_source" not in meta                   # 未提供凭证→不塞空 override
    assert "project_data_source" not in meta


def test_report_renders_uploaded_authref_and_project_source():
    """上传方填的采购凭证覆盖占位、项目申报数据源进报告（与工具 S2 分列、诚实标注）。"""
    from dataclasses import asdict
    from app.compliance.data_source import resolve_source_template, assess_data_source
    src = resolve_source_template("sentinel-2")
    payload = {
        "name": "上传项目", "baseline": BASE, "monitoring": MON,
        "baseline_png": "", "monitoring_png": "", "annotated_png": "",
        "meta": {"domain": "forestry", "project_data_source": "地块识别:高分二号",
                 "authorization_ref": "HT-2024-001"},
        "anomalies": [],
        "stats": {"px_w": 64, "px_h": 64, "ndvi_change_min": -0.1, "ndvi_change_max": 0.1,
                  "n_anomaly": 0, "extent": [110, 21, 110.1, 21.1], "scale_m": 30,
                  "data_source": asdict(src), "compliance": asdict(assess_data_source(src))},
        "boundary_rings": [[[110, 21], [110.1, 21]]],
    }
    html = rse.render_evidence_report_html(payload)
    assert "HT-2024-001" in html                        # 采购凭证进项目申报侧
    assert "项目申报数据源" in html and "高分二号" in html
    assert "与本工具变化检测所用 Sentinel-2 分列" in html   # 诚实分列声明
    # S2 记录采购凭证行显示公开授权（免采购），不被项目采购号污染
    assert "公开开放授权（Copernicus，免采购合同" in html
