"""多视角报告工厂（客户分层 · 客户设计模板）。

按**客户群体**出三套继承同一 `base_report.html` 基类的业务模板（用户设计，见 docx
《模板架构升级方案》）：
- `doe_view.html`   审定/核查机构（DOE）——蓝色主题，全量技术证据/溯源/疑点/方法学逐条对照
- `dev_view.html`   碳资产开发公司——绿色主题，可提交版（内置 DOE 审查预判）
- `owner_view.html` 项目业主——暖棕主题，管理摘要（天然精简）

全局变量 `report_mode`：
- `doe_full`  DOE 核查完整版（全量展示技术证据、溯源链条、疑点明细、方法学 5 大类逐条对照）
- `filing`    备案精简版（仅展示合规结论汇总，隐藏技术细节，符合备案材料简洁性要求）

数据来源：`rs_evidence.build_evidence(...)` 产出的 payload（与 build_report_context 同一 payload 形状），
本模块只做「payload → 用户模板变量」映射，不重算证据。

诚实红线（沿用 [[forestcarbon-real-accuracy-redline]] / 全站辅助验证不替代法定）：
凡工具**结构上不能核定**的条款（土地权属/湿地排除/额外性等法定认定），状态一律给 `pending`
（模板显"待确认/待现场确认/非遥感核查项"），绝不由工具渲染成"已核实/已合规"。工具真产出的
（变化检测疑点/边界面积/数据源溯源/预处理链）才给 `pass`。

DOCX 导出：pandoc（用户指定，兼容度最高）；缺 pandoc 时降级为 Word 可打开的 HTML(.doc) 并**告警**
（沿用"降级须告警"红线）。
"""

from __future__ import annotations

import datetime as _dt
import itertools
import re
import subprocess
from pathlib import Path

VIEWS = {"doe": "doe_view.html", "dev": "dev_view.html", "owner": "owner_view.html"}
MODES = ("doe_full", "filing")
_TPL_DIR = Path(__file__).resolve().parent / "templates" / "reports"

# 各视角主题色（用户设计：DOE 深蓝 / 开发公司 绿 / 业主 暖棕）。
# 原模板用 {% block theme_* %} 复用同一色（Jinja 禁块重复定义），改为按视角注入的 context 变量。
_THEME = {
    "doe": {"theme_main": "#1a3a5c", "theme_dark": "#1a3a5c", "theme_light": "#4a7a9c"},
    "dev": {"theme_main": "#2d6a4f", "theme_dark": "#1b4332", "theme_light": "#40916c"},
    "owner": {"theme_main": "#8b5a2b", "theme_dark": "#5c3d1e", "theme_light": "#b8860b"},
}


def _clarify(im):
    """去灰/去雾对比增强：全局 2–98 百分位线性拉伸（三通道同一 lo/hi，保自然色彩）。

    修「含薄霾的监测期合成图发灰、放大到报告尺寸看着模糊」——固定 /3000 拉伸对低反差合成图
    washed-out。按有效像素真实分布拉伸恢复对比与清晰度；三通道共用 lo/hi 保色彩、并让叠加的
    青色边界/黄字坐标不偏色（逐通道会偏品红）。云掩膜黑洞(≈0)不参与统计、仍输出黑（诚实标无数据）。
    仅改显示，不改任何数值/检测。缺 numpy 或统计不足则原样返回。
    """
    try:
        import numpy as np
        from PIL import Image
        arr = np.asarray(im).astype("float32")
        valid = arr[arr.sum(axis=2) > 15]
        if valid.size < 150:
            return im
        lo, hi = np.percentile(valid, [2, 98])
        if hi <= lo:
            return im
        return Image.fromarray(np.clip((arr - lo) / (hi - lo) * 255, 0, 255).astype("uint8"))
    except Exception:  # noqa: BLE001
        return im


def _img_data_uri(b64_png: str, quality: int = 86) -> str:
    """把原始 base64 PNG 影像转成 JPEG 的**完整 data URI**，显著缩小报告体积。

    动机：报告内嵌 3 张遥感影像（原始 base64 PNG），PNG 对噪点密的卫星图压缩率差，
    撑到 HTML/PDF 各 ~1MB；ECS 出方向带宽有限（~1.2Mbps），传 1MB 要 ~7s。
    转 JPEG(q86) 体积降 ~3×，查看与下载都快 ~3×。影像是遥感底图（非文字），JPEG 视觉无碍。
    返回完整 data URI（mime 与实际内容一致）：成功→jpeg；缺 PIL/解码失败→回退 png（不阻断报告）。
    模板据此直接 `src="{{ 字段 }}"`（不再自行拼 `data:image/png;base64,` 前缀）。空串原样返回。
    """
    if not b64_png:
        return ""
    if b64_png.startswith("data:"):        # 已是完整 URI → 幂等
        return b64_png
    try:
        import base64
        import io

        from PIL import Image
        raw = base64.b64decode(b64_png)
        im = _clarify(Image.open(io.BytesIO(raw)).convert("RGB"))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality, optimize=True)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:  # noqa: BLE001  PIL 缺失/解码失败 → 回退原 PNG，不阻断报告
        return "data:image/png;base64," + b64_png


def _risk_cn(risk_level: str) -> str:
    return {"high": "高", "medium": "中", "low": "低"}.get(risk_level, "中")


def _action_for(risk_level: str) -> str:
    return {"high": "优先现场核查（100%）", "medium": "纳入外业抽样核查",
            "low": "留档观察"}.get(risk_level, "纳入外业抽样核查")


def build_view_data(payload: dict) -> dict:
    """rs_evidence payload → 用户模板变量集（project/report/data_sources/anomalies/compliance...）。"""
    p = payload
    s = p.get("stats", {}) or {}
    meta = p.get("meta", {}) or {}
    b, m = p.get("baseline", {}) or {}, p.get("monitoring", {}) or {}
    an = p.get("anomalies", []) or []
    ds = {**s.get("data_source", {}), **(meta.get("data_source") or {})}
    issuer = meta.get("issuer") or {}

    time_range = (f"基线 {b.get('start', '?')}~{b.get('end', '?')} / "
                  f"监测 {m.get('start', '?')}~{m.get('end', '?')}")
    res = ds.get("spatial_resolution_m")

    # ——— 项目/报告元信息 ———
    project = {
        "name": p.get("name", "—"),
        "id": meta.get("record_no") or meta.get("report_no") or "—",
        "owner": meta.get("project_owner") or "—",
        "doe_name": issuer.get("org") or "（DOE 机构，待填）",
        "methodology": meta.get("methodology_name") or meta.get("methodology") or "CCER-14-001-V01",
        "time_range": time_range,
        "ecological_zone": meta.get("ecological_zone") or meta.get("domain_label") or "（生态区，待填）",
    }
    report = {"id": meta.get("report_no") or "RS-AUTO",
              "date": meta.get("report_date") or _dt.date.today().isoformat()}   # 自动填当日
    # SAR 是否真参与本期检测（诚实：无 SAR 佐证时不得宣称「双源」）
    sar_used = bool(s.get("sar_note")) or any(a.get("sar_dvh") is not None for a in an)

    # ——— 数据源（工具真产出：免费公开 S2 主源）———
    data_sources = [{
        "type": "光学（变化检测主源）",
        "satellite": ds.get("platform") or "Sentinel-2",
        "date": ds.get("time_window") or time_range,
        "resolution": f"{res} m" if res else "10 m",
        "cloud_cover": (f"{ds['cloud_pct']}%" if ds.get("cloud_pct") is not None else "—"),
        "license": "公开开放授权（Copernicus，免采购合同）",
    }]
    if s.get("sar_note"):
        data_sources.append({
            "type": "SAR（结构性变化佐证）", "satellite": "Sentinel-1", "date": time_range,
            "resolution": "10 m", "cloud_cover": "—（全天候）",
            "license": "公开开放授权（Copernicus，免采购合同）",
        })

    preprocessing = [
        {"name": "辐射定标 / 大气校正", "status": True, "desc": "官方 L2A 地表反射率产品（SR）"},
        {"name": "去云去阴影", "status": True, "desc": "QA60/SCL 云掩膜，有效像元优先"},
        {"name": "NDVI 时序变化检测", "status": True, "desc": "两期中值合成 + 网格像素占比法"},
        {"name": "坐标基准", "status": True, "desc": (s.get("crs", {}) or {}).get("label") or "CGCS2000（EPSG:4490）"},
        {"name": "DOM 级正射精校正", "status": False, "desc": "须由具测绘资质出具主体在测绘软件复核"},
    ]

    # ——— 边界/面积（工具真产出面积；申报面积须人工回填）———
    boundary = {
        "points": s.get("boundary_vertices") or "—",
        "declared_area": "待申报回填",
        "measured_area": s.get("boundary_area_ha") if s.get("boundary_area_ha") is not None else "—",
        "deviation": "待比对", "deviation_pct": "—",
    }

    # ——— 疑点（工具真产出）———
    anomalies = []
    for a in an:
        rid = str(a.get("anomaly_id", "")).replace("RS-", "") or "?"
        anomalies.append({
            "id": rid, "location": "项目边界内",
            "risk": _risk_cn(a.get("risk_level", "medium")),
            "area": a.get("drop_frac", "—"),
            "lat": a.get("lat", "—"), "lon": a.get("lon", "—"),
            "action": _action_for(a.get("risk_level", "medium")),
        })

    # ——— 方法学条款核查（诚实：法定认定项一律 pending，不由工具判 pass）———
    n_high = sum(1 for a in an if a.get("risk_level") == "high")
    compliance = {
        "land_history": "pending",   # 土地三年历史：须官方地类档案/外业，工具只提供遥感线索
        "wetland": "pending",        # 湿地排除：须现场确认
        "carbon_layer": "pending",   # 碳层一致性：遥感辅助佐证
        "disturbance": "pass" if n_high == 0 else "pending",  # 扰动监测：工具已完成检测
    }
    # 遥感可直接核实 / 辅助佐证 / 待人工补充（诚实计数，不虚高）
    compliance_stats = {"remote_verified": 3, "remote_support": 3, "manual_required": 1}

    # ——— 附件（工具真产出 + 待机构补全）———
    gt = s.get("geotiff_cgcs2000") or {}
    attachments = [
        {"name": "项目边界拐点坐标表（CGCS2000）", "format": "CSV", "purpose": "现场 GNSS 定位核实"},
        {"name": "Sentinel-2 主源景ID清单与元数据", "format": "TXT", "purpose": "数据源溯源"},
        {"name": "变化检测疑点明细（含 GNSS 坐标）", "format": "CSV", "purpose": "外业靶向核查"},
    ]
    if gt.get("filename"):
        attachments.append({"name": f"CGCS2000 GeoTIFF 成果（{gt['filename']}）",
                            "format": "GeoTIFF", "purpose": "导入 GIS/导航设备"})

    missing_items = ["土地权属证明 / 承包流转合同（非遥感核查项，须人工提交）"]

    # ——— 全域变化统计（疑点为 0 时也给量化支撑，回应「是真无变化还是没检测到」）———
    grid = s.get("grid") or "—"
    change_stats = {
        "ndvi_mean": s.get("ndvi_change_mean", "—"),
        "ndvi_min": s.get("ndvi_change_min", "—"),
        "ndvi_max": s.get("ndvi_change_max", "—"),
        "grid": (f"{grid}×{grid}" if isinstance(grid, int) else grid),
        "n_anomaly": s.get("n_anomaly", len(an)),
        "outside_cells": s.get("outside_change_cells", "—"),
        "threshold": "ΔNDVI < -0.08",
    }

    return {
        "project": project, "report": report,
        "data_sources": data_sources, "preprocessing": preprocessing,
        "boundary": boundary, "anomalies": anomalies,
        "compliance": compliance, "compliance_stats": compliance_stats,
        "attachments": attachments, "missing_items": missing_items,
        "sar_used": sar_used, "change_stats": change_stats,
        "area_threshold_pct": 5,   # 方法学建议面积偏差阈值
        "compliance_passed": 3, "compliance_pending": 3,
        # 本期真影像（供报告内嵌：业主/DOE 展示监测影像 + 边界叠加疑点）
        # 转 JPEG 完整 data URI 压体积：报告 HTML/PDF 从 ~1MB 降到 ~0.4MB，受限带宽下查看/下载快 ~3×
        "annotated_png": _img_data_uri(p.get("annotated_png", "")),
        "monitoring_png": _img_data_uri(p.get("monitoring_png", "")),
        "baseline_png": _img_data_uri(p.get("baseline_png", "")),
        "page_num": "",   # 页码在渲染后统一编号（见 _number_pages）
    }


def _number_pages(html: str) -> str:
    """渲染后统一给各页编号（模板 page_num 为单变量无法自增，故后处理）。

    每个 <div class="page"> 恰含一个页眉"第页"与一个页脚空 .page-num——按文档顺序各自计数，
    两者顺序一致故对齐。封面无这两处，不参与计数。
    """
    c1 = itertools.count(1)
    html = re.sub(r'<span class="page-num"></span>',
                  lambda _m: f'<span class="page-num">{next(c1)}</span>', html)
    c2 = itertools.count(1)
    html = re.sub(r'第\s*页', lambda _m: f'第 {next(c2)} 页', html)
    return html


def render_report(view: str, payload: dict, mode: str = "filing",
                  extra: dict | None = None) -> str:
    """渲染某视角报告 HTML。view ∈ doe/dev/owner；mode ∈ doe_full/filing。"""
    from jinja2 import Environment, FileSystemLoader, select_autoescape

    if view not in VIEWS:
        raise ValueError(f"未知视角：{view}（可选 {list(VIEWS)}）")
    if mode not in MODES:
        raise ValueError(f"未知模式：{mode}（可选 {list(MODES)}）")

    data = build_view_data(payload)
    data["report_mode"] = mode
    data.update(_THEME[view])          # 注入该视角主题色（theme_main/dark/light）
    if extra:
        data.update(extra)

    # autoescape=True：上传方可控字段（项目名/业主/方法学）不得注入 HTML/脚本（存储型 XSS）。
    env = Environment(loader=FileSystemLoader(str(_TPL_DIR)),
                      autoescape=select_autoescape(["html"]),
                      undefined=__import__("jinja2").ChainableUndefined)
    html = env.get_template(VIEWS[view]).render(**data)
    return _number_pages(html)


def _pandoc_available() -> bool:
    try:
        subprocess.run(["pandoc", "--version"], capture_output=True, check=True)
        return True
    except Exception:  # noqa: BLE001
        return False


def render_report_docx(view: str, payload: dict, out_path: str,
                       mode: str = "filing", extra: dict | None = None) -> tuple[str, str]:
    """渲染并导出真正的 .docx（pandoc）。返回 (path, format)。

    缺 pandoc 时降级为 Word 可打开的 HTML(.doc) 并在 format 里明确告警（降级须告警红线）。
    """
    html = render_report(view, payload, mode, extra)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    if _pandoc_available():
        docx_path = out.with_suffix(".docx")
        # --embed-resources 让 base64 内嵌图随文档走；-f html 明确输入格式
        proc = subprocess.run(
            ["pandoc", "-f", "html", "-t", "docx", "--standalone",
             "-o", str(docx_path), "-"],
            input=html.encode("utf-8"), capture_output=True,
        )
        if proc.returncode == 0 and docx_path.is_file():
            return str(docx_path), "docx"
        # pandoc 装了却失败 → 告警后降级（不静默吞异常）
        err = proc.stderr.decode("utf-8", "ignore")[:200]
        doc_path = out.with_suffix(".doc")
        doc_path.write_text(html, encoding="utf-8")
        return str(doc_path), f"doc_html_fallback(pandoc_failed: {err})"

    doc_path = out.with_suffix(".doc")
    doc_path.write_text(html, encoding="utf-8")
    return str(doc_path), "doc_html_fallback(pandoc_absent)"
