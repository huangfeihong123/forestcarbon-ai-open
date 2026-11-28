"""多领域画像收口层（E4 方法学 + E5 模板 + DomainProfile 聚合）单元测试。"""

from app.compliance.profiles import (
    FORESTRY_METHODOLOGY,
    STATUS_CCER,
    STATUS_NO_METHODOLOGY,
    resolve_methodology_profile,
)
from app.domains import resolve_domain_profile
from app.reports.registry import get_carbon_eye_template


def test_methodology_default_and_unknown_fall_back_to_forestry():
    assert resolve_methodology_profile(None) is FORESTRY_METHODOLOGY
    assert resolve_methodology_profile("") is FORESTRY_METHODOLOGY
    assert resolve_methodology_profile("nonsense") is FORESTRY_METHODOLOGY


def test_methodology_alias_normalization():
    # 大小写 / 连字符不敏感，别名归一到同一画像
    assert resolve_methodology_profile("Blue-Carbon").domain == "bluecarbon"
    assert resolve_methodology_profile("MANGROVE").domain == "bluecarbon"
    assert resolve_methodology_profile("soc").domain == "soil"
    assert resolve_methodology_profile("check_dam").domain == "silt_dam"


def test_methodology_status_honesty():
    # 已有全国方法学 vs 仅国家战略关注，须如实区分
    assert resolve_methodology_profile("forestry").methodology_status == STATUS_CCER
    assert resolve_methodology_profile("silt_dam").methodology_status == STATUS_CCER
    assert resolve_methodology_profile("wetland").methodology_status == STATUS_NO_METHODOLOGY


def test_domain_profile_aggregates_consistently():
    dp = resolve_domain_profile("bluecarbon")
    assert dp.carbon_model.name == "blue_carbon_mangrove"
    assert dp.methodology.domain == "bluecarbon"
    # soil 领域：碳画像系数=1（预测量即碳）且方法学对齐
    soil = resolve_domain_profile("soil")
    assert soil.carbon_model.carbon_fraction == 1.0
    assert soil.methodology.domain == "soil"


def test_domain_profile_default_is_forestry():
    dp = resolve_domain_profile(None)
    assert dp.carbon_model.name == "forestry_biomass"
    assert dp.methodology.domain == "forestry"


def test_carbon_eye_template_domain_fallback():
    # 未登记领域回落共享默认模板，不抛异常
    default = get_carbon_eye_template()
    assert default.path.endswith("carbon_eye_pack.html")
    assert get_carbon_eye_template("bluecarbon").path == default.path
    assert get_carbon_eye_template("nonsense").path == default.path
