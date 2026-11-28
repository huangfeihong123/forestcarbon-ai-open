"""合规重构单测：数据源门禁（合法性/涉密）+ CGCS2000 坐标系 + 外业核查方案。

对齐国家审查机构 4 项验收硬条件里工具能校验的部分；诚实红线（工具给不了的项标占位、
坐标系不虚标、拿不到不编）在报告渲染测试（test_rs_evidence.py）与本文件共同守。
"""

from __future__ import annotations

from app.compliance import crs
from app.compliance.data_source import (
    CLASS_CLASSIFIED,
    LICENSE_PUBLIC,
    DataSourceRecord,
    assess_data_source,
    is_banned,
    resolve_source_template,
)
from app.compliance.field_verification import field_check_plan


# ── 数据源合法性门禁（条件①）───────────────────────────────────────
def test_legal_source_passes_with_params():
    rec = resolve_source_template("sentinel-2")
    v = assess_data_source(rec)
    assert v.legal is True
    assert v.classified is False
    assert rec.platform == "Sentinel-2 A/B"
    assert rec.spatial_resolution_m == 10.0
    assert rec.license_type == LICENSE_PUBLIC
    assert "辐射定标（产品级）" in rec.preprocessing


def test_source_name_aliases_resolve():
    assert resolve_source_template("s2").name == "sentinel-2"
    assert resolve_source_template("GF-2").name == "gaofen"
    assert resolve_source_template("吉林一号").name == "jilin-1"


def test_unknown_source_does_not_crash():
    rec = resolve_source_template("某未知卫星")
    assert rec.name == "某未知卫星"
    v = assess_data_source(rec)
    assert v.legal is True                     # 未知≠禁用，放行但记待核实
    assert any("待核实" in w for w in v.warnings)


def test_banned_sources_hard_blocked():
    for bad in ("google_earth screenshot", "百度地图截图", "高德影像", "网络免费拼接影像"):
        assert is_banned(bad)
        v = assess_data_source(DataSourceRecord(name=bad))
        assert v.legal is False, f"{bad} 应硬阻断"
        assert v.banned_hit
        assert any("禁用数据源" in w for w in v.warnings)


def test_legal_source_not_banned():
    for good in ("sentinel-2", "landsat", "gaofen", "jilin-1"):
        assert is_banned(good) is None


# ── 涉密门禁（优于 0.5m）────────────────────────────────────────────
def test_classified_below_half_meter():
    rec = DataSourceRecord(name="worldview", platform="WorldView-3", spatial_resolution_m=0.31)
    v = assess_data_source(rec)
    assert v.classified is True
    assert rec.classification == CLASS_CLASSIFIED
    assert any("涉密" in w for w in v.warnings)


def test_not_classified_at_or_above_half_meter():
    # 0.8m（高分二号全色）未优于 0.5m → 非涉密（诚实：不误标涉密）
    v = assess_data_source(resolve_source_template("gaofen"))
    assert v.classified is False
    # 吉林一号 0.75m 同理非涉密
    assert assess_data_source(resolve_source_template("jilin-1")).classified is False


def test_missing_traceability_fields_flagged():
    rec = resolve_source_template("sentinel-2")   # 模板无 imaging_date/cloud_pct/orbit
    v = assess_data_source(rec)
    assert "imaging_date" in v.missing_fields
    assert "orbit" in v.missing_fields


# ── CGCS2000 坐标系（条件②）────────────────────────────────────────
def test_to_cgcs2000_reprojects_when_pyproj_available():
    lon, lat, reprojected = crs.to_cgcs2000(110.0, 21.0)
    assert reprojected is crs.reproject_available()
    # 中国境内 4326↔4490 数值级差异 <1m（经纬度 ~1e-5 度），不应大幅偏移
    assert abs(lon - 110.0) < 0.001
    assert abs(lat - 21.0) < 0.001


def test_to_cgcs2000_degrades_without_pyproj(monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_pyproj(name, *a, **k):
        if name == "pyproj":
            raise ImportError("pyproj 不可用（模拟）")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_pyproj)
    lon, lat, reprojected = crs.to_cgcs2000(110.0, 21.0)
    assert reprojected is False               # 优雅降级
    assert (lon, lat) == (110.0, 21.0)        # 原值透传，不阻断
    assert "境内等价" in crs.datum_declaration()   # 诚实声明，不虚标"已是 CGCS2000"


def test_datum_declaration_honest():
    decl = crs.datum_declaration()
    assert "CGCS2000" in decl and ("EPSG:4490" in decl)


# ── 外业核查方案（条件③）───────────────────────────────────────────
def test_field_plan_change_patches_100pct():
    fp = field_check_plan(5, domain="forestry")
    assert fp["change_patches_to_verify"] == 5          # 变化图斑 100%
    assert fp["stable_sample_rate"] == 0.08             # 林业稳定区 ≥8%


def test_field_plan_complex_terrain_and_cropland():
    assert field_check_plan(0, domain="forestry", complex_terrain=True)["stable_sample_rate"] == 0.10
    assert field_check_plan(0, domain="cropland")["stable_sample_rate"] == 0.05
    assert field_check_plan(0, domain="cropland", complex_terrain=True)["stable_sample_rate"] == 0.10


def test_field_plan_stable_count_ceils():
    fp = field_check_plan(0, domain="forestry", stable_patch_count=100)
    assert fp["stable_patches_to_verify"] == 8          # ceil(100 * 0.08)


def test_field_plan_is_honest_placeholder_only():
    fp = field_check_plan(3, domain="forestry")
    assert fp["overall_accuracy"] is None               # 不编精度
    assert fp["confusion_matrix"] is None               # 不编混淆矩阵
    assert fp["status"] == "tool_side_plan_only"
    assert "驳回" in fp["disclaimer"]


# ── LiDAR 源生命周期过渡 + 分辨率适配诚实提示（合规风险点清单）──────────
def test_lidar_lifecycle_status():
    from app.compliance.data_source import LC_OPERATIONAL, LC_PENDING, LC_RETIRED
    assert resolve_source_template("gedi").lifecycle == LC_RETIRED         # 已停采→历史锚点
    assert resolve_source_template("icesat-2").lifecycle == LC_OPERATIONAL  # 运行中→接替
    assert resolve_source_template("icesat2").name == "icesat-2"            # 别名
    assert resolve_source_template("jumang").lifecycle == LC_PENDING        # 待接入


def test_lidar_transition_note_mentions_all_three():
    from app.compliance.data_source import lidar_transition_note
    note = lidar_transition_note()
    assert "GEDI" in note and "2023" in note
    assert "ICESat-2" in note
    assert "句芒号" in note
    assert "不影响本工具变化筛查连续性" in note      # 诚实：变化检测不依赖 LiDAR


def test_resolution_adequacy_note_triggers_above_threshold():
    from app.compliance.data_source import resolution_adequacy_note
    assert resolution_adequacy_note(2.0) is None       # 2m 足够，无需提示
    assert resolution_adequacy_note(0.8) is None
    note = resolution_adequacy_note(10.0)              # S2 10m → 提示
    assert note and "GF-2" in note and "本工具不代拉" in note
    assert resolution_adequacy_note(None) is None
