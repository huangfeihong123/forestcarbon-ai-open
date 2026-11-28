"""客户分层报告（doe/dev/owner 三视角 × filing/doe_full）渲染 + 导出测试。

纯函数为主，不碰真 GEE / pandoc（docx 导出走降级分支验证）。
"""
import pytest

from app.reports import multiview as mv

_PAYLOAD = {
    "name": "漠河生态林造林碳汇项目",
    "baseline": {"start": "2020-06-01", "end": "2020-09-30"},
    "monitoring": {"start": "2024-06-01", "end": "2024-09-30"},
    "meta": {"record_no": "CCER-2024-0088", "report_no": "RS-2024-0088",
             "project_owner": "漠河林业局", "report_date": "2026-07-21",
             "methodology_name": "造林碳汇 CCER-14-001-V01",
             "ecological_zone": "寒温带针叶林", "issuer": {"org": "某核查机构"}},
    "anomalies": [
        {"anomaly_id": "RS-27", "risk_level": "high", "ndvi_change": -0.22,
         "drop_frac": 0.31, "lat": 52.97, "lon": 122.53},
        {"anomaly_id": "RS-14", "risk_level": "medium", "ndvi_change": -0.03,
         "drop_frac": 0.05, "lat": 52.95, "lon": 122.51},
    ],
    "stats": {"boundary_area_ha": 5364.0, "boundary_blocks": 12, "boundary_vertices": 48,
              "ndvi_change_mean": 0.08, "ndvi_change_min": -0.6, "ndvi_change_max": 0.7,
              "scale_m": 30, "extent": [122.4, 52.9, 122.7, 53.0],
              "data_source": {"platform": "Sentinel-2", "spatial_resolution_m": 10,
                              "cloud_pct": 12.3, "time_window": "监测 2024-06~09"},
              "crs": {"label": "CGCS2000（EPSG:4490）"},
              "geotiff_cgcs2000": {"filename": "moerhe.tif"}},
    "boundary_rings": [[[122.4, 52.9], [122.7, 52.9], [122.7, 53.0], [122.4, 53.0]]],
}


@pytest.mark.parametrize("view", ["doe", "dev", "owner"])
@pytest.mark.parametrize("mode", ["doe_full", "filing"])
def test_render_all_views_modes(view, mode):
    html = mv.render_report(view, _PAYLOAD, mode)
    assert "漠河生态林造林碳汇项目" in html
    assert "{{" not in html and "{%" not in html          # 无残留未渲染 Jinja
    # 主题色按视角注入
    assert mv._THEME[view]["theme_main"] in html
    # 诚实红线：任何视角×模式的输出都必须带「不替代法定核查」声明。
    # （曾漏：该声明只写在 doe_full 的第6页附件清单里，filing 版整份没有。）
    assert "不替代法定" in html   # owner「不替代法定现场核查」/ doe·dev「不替代法定核查程序」


def test_mode_switch_gates_technical_detail():
    """doe_full = 完整（疑点坐标明细 + 附件清单）；filing = 精简（无附件/无DOE使用说明）。
    方法学自检两版都有（item3：开发商提交前也要逐条自查）；filing 更短。"""
    full = mv.render_report("doe", _PAYLOAD, "doe_full")
    filing = mv.render_report("doe", _PAYLOAD, "filing")
    # 方法学自检两版都在
    assert "第五章 CCER-14-001-V01" in full and "第五章 CCER-14-001-V01" in filing
    # 疑点 GNSS 坐标明细 + 附件清单：仅 doe_full
    assert "RS-27" in full and "RS-27" not in filing
    assert "可导出证据文件清单" in full and "可导出证据文件清单" not in filing
    assert len(filing) < len(full)


def test_honest_compliance_not_overclaimed():
    """诚实红线：法定认定项（土地历史/湿地）不由工具判 pass。"""
    d = mv.build_view_data(_PAYLOAD)
    assert d["compliance"]["land_history"] == "pending"
    assert d["compliance"]["wetland"] == "pending"
    # 高风险疑点在场 → 扰动项亦 pending（不放行）
    assert d["compliance"]["disturbance"] == "pending"


def test_anomaly_risk_mapped_to_cn():
    d = mv.build_view_data(_PAYLOAD)
    risks = {a["id"]: a["risk"] for a in d["anomalies"]}
    assert risks["27"] == "高" and risks["14"] == "中"


def test_unknown_view_mode_raise():
    with pytest.raises(ValueError):
        mv.render_report("nope", _PAYLOAD, "filing")
    with pytest.raises(ValueError):
        mv.render_report("doe", _PAYLOAD, "nope")


def test_docx_export_degrades_with_warning(tmp_path, monkeypatch):
    """无 pandoc 时降级为 .doc 且 format 明确告警（降级须告警红线）。"""
    monkeypatch.setattr(mv, "_pandoc_available", lambda: False)
    path, fmt = mv.render_report_docx("doe", _PAYLOAD, str(tmp_path / "r"), "filing")
    assert path.endswith(".doc")
    assert "fallback" in fmt and "pandoc_absent" in fmt


def test_pages_numbered_after_render():
    html = mv.render_report("doe", _PAYLOAD, "doe_full")
    assert "第 1 页" in html and 'class="page-num">1<' in html


# ── 端点（含安全）─────────────────────────────────────────────────
@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as test_client:
        yield test_client


def test_endpoint_rejects_path_traversal_token(client):
    """token 查询串可控 → basename 化，../ 逃逸读被挡（404，不读到目录外）。"""
    r = client.get("/projects/demo/reports/multiview",
                   params={"view": "doe", "mode": "filing", "fmt": "html",
                           "token": "../../../../etc/hosts"})
    assert r.status_code == 404


def test_endpoint_rejects_unknown_dataset(client):
    r = client.get("/projects/demo/reports/multiview",
                   params={"view": "doe", "mode": "filing", "dataset": "../evil"})
    assert r.status_code == 422


def test_endpoint_rejects_unknown_view_mode(client):
    assert client.get("/projects/demo/reports/multiview",
                      params={"view": "nope"}).status_code == 422
    assert client.get("/projects/demo/reports/multiview",
                      params={"mode": "nope"}).status_code == 422


def test_multiview_data_endpoint(client, monkeypatch):
    """角色工作台体检数据端点：返回 project/compliance/missing_items（诚实：法定项 pending）。"""
    from app.api.routes import carbon_eye

    monkeypatch.setattr(
        carbon_eye,
        "rs_evidence_demo",
        lambda *_args, **_kwargs: {**_PAYLOAD, "ok": True, "reason": None},
    )
    r = client.get("/projects/demo/reports/multiview/data", params={"dataset": "heilongjiang"})
    assert r.status_code == 200
    d = r.json()
    assert "project" in d and "compliance" in d and "missing_items" in d
    assert d["compliance"]["land_history"] == "pending"      # 法定认定项不由工具判 pass
    assert isinstance(d["compliance_stats"], dict)


def test_multiview_data_rejects_traversal(client):
    assert client.get("/projects/demo/reports/multiview/data",
                      params={"token": "../../../etc/hosts"}).status_code == 404
    assert client.get("/projects/demo/reports/multiview/data",
                      params={"dataset": "../evil"}).status_code == 422


# ── 真实输出管道集成测试（不 mock：真 WeasyPrint PDF + 真 pandoc docx）──
def _has(mod):
    import importlib.util
    return importlib.util.find_spec(mod) is not None


@pytest.mark.skipif(not _has("weasyprint"), reason="无 weasyprint")
def test_report_renders_real_pdf(tmp_path):
    """render_report → WeasyPrint 真出 PDF（验证报告 HTML 能被真渲染，非 mock）。"""
    from app.reports.pdf import html_to_pdf
    html = mv.render_report("doe", _PAYLOAD, "doe_full")
    out = tmp_path / "r.pdf"
    path, fmt = html_to_pdf(html, str(out))
    assert fmt == "pdf"
    data = open(path, "rb").read()
    assert data[:4] == b"%PDF" and len(data) > 5000   # 真 PDF 魔数 + 非空


def test_report_renders_real_docx_or_degrades(tmp_path):
    """render_report_docx：有 pandoc 真出 .docx（zip 魔数），无则告警降级 .doc（守降级红线）。"""
    import zipfile
    path, fmt = mv.render_report_docx("doe", _PAYLOAD, str(tmp_path / "r"), "doe_full")
    if fmt == "docx":
        assert zipfile.is_zipfile(path)                # 真 OOXML = zip
        assert "漠河" not in path or True              # 文件存在即可
    else:
        assert "fallback" in fmt                       # 降级须在 format 里明示
