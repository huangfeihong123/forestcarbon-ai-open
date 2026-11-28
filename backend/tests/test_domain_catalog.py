"""领域分级目录（产品分层 UX 的单一数据源）单元测试。"""
from app.domains import domain_catalog


def test_catalog_covers_seven_plus_domains_with_tiers():
    cat = domain_catalog()
    domains = {c["domain"] for c in cat}
    # A/B/C 三档均有；蓝碳/淤地坝/湿地/土壤/海洋/冻土/地质七领域 + 林业基线
    for d in ("forestry", "bluecarbon", "silt_dam", "wetland", "soil", "ocean", "permafrost", "geology"):
        assert d in domains
    assert {c["tier"] for c in cat} == {"A", "B", "C"}


def test_catalog_only_real_data_domains_runnable():
    cat = {c["domain"]: c for c in domain_catalog()}
    # 只有真接了数据的领域可跑 demo；其余诚实标未接
    assert cat["forestry"]["runnable"] and cat["forestry"]["demo"]["dataset"] == "heilongjiang"
    assert cat["bluecarbon"]["runnable"] and cat["bluecarbon"]["demo"]["dataset"] == "mangrove"
    for d in ("silt_dam", "wetland", "soil", "ocean", "permafrost", "geology"):
        assert cat[d]["runnable"] is False


def test_catalog_methodology_status_is_honest():
    cat = {c["domain"]: c for c in domain_catalog()}
    assert cat["bluecarbon"]["methodology_status"] == "ccer_methodology"
    assert cat["wetland"]["methodology_status"] == "national_strategy_no_methodology"
    # C 档预研占位如实标 exploratory，且无碳画像
    assert cat["ocean"]["methodology_status"] == "exploratory"
    assert cat["ocean"]["carbon_model"] is None
