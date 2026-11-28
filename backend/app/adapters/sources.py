"""具体数据源 adapter 实现。

MVP 阶段：从已导出的特征字典 / 文件读取标准字段（与现有 boundary_guard
特征导出格式兼容）。生产阶段：把 enrich() 内部替换为真实 GEE / 国产平台
拉取逻辑，对外接口与上层调用完全不变。

每个 adapter 声明 (source_name, kind, priority)：
    priority 0 = 主源, 1 = 备源, 2 = 国产补充, 3 = 降级
"""

from __future__ import annotations

from app.adapters.base import (
    MultiSourceSample,
    SourceAvailability,
    StandardFeatureKind,
)
from app.compliance.data_source import DataSourceRecord, resolve_source_template


class _ComplianceAware:
    """给卫星/激光雷达 adapter 提供合规参数模板（验收条件①「数据来源合法可溯源」）。

    据 `source_name` 解析该源的标准合规参数（卫星型号/分辨率/授权类型/坐标系/预处理），
    供 provenance 与报告「数据源合规参数表」携带。未登记源名不抛异常（返 unknown 占位）。
    """

    source_name: str

    def compliance_descriptor(self) -> DataSourceRecord:
        return resolve_source_template(self.source_name)


def _num(raw: dict, key: str) -> float | None:
    """从 raw 取数值：缺失 / 空串 / None / 非数值一律返回 None（视作未提供）。

    真实数据里稀疏特征（如 GEDI 足迹点上常缺）会写成空串 ''，
    裸 `float('')` 会抛 ValueError 使全链路塌；统一在此兜住，让上层"缺就跳过"。
    """
    if key not in raw:
        return None
    val = raw[key]
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


class Sentinel2Adapter(_ComplianceAware):
    """光学主源：optical_features。"""

    source_name = "sentinel-2"
    kind = StandardFeatureKind.OPTICAL_FEATURES
    priority = 0

    def probe(self) -> SourceAvailability:
        return SourceAvailability(self.source_name, self.kind, True, self.priority,
                                  note="Copernicus 免费，10m，无云时段主力")

    def enrich(self, sample: MultiSourceSample, raw: dict) -> None:
        # 标准光学字段：变化分、植被指数、有效观测覆盖率
        for std_key, raw_key in (
            ("optical_change", "optical_change"),
            ("optical_coverage", "optical_coverage"),
            ("ndvi", "ndvi"),
            ("nbr", "nbr"),
        ):
            val = _num(raw, raw_key)
            if val is not None:
                sample.features[std_key] = val
                sample.provenance[std_key] = f"{self.source_name}(p{self.priority})"


class LandsatAdapter(_ComplianceAware):
    """光学备源（Landsat）：optical_features 的补位源，priority 1（低于 S2 主源）。

    价值：Landsat 归档回溯到 1984，覆盖 S2（2015 起）够不到的**旧样地/AGB 时相**，
    以及 Sentinel-1B 停采造成的覆盖空洞年份——对"时相对齐"是关键补充。
    只在主源（S2）未提供该光学字段时补位（据 `std_key not in sample.features`），
    故与 S2 的注册顺序无关，主源永远优先。raw 键以 `landsat_` 前缀区分来源。
    """

    source_name = "landsat"
    kind = StandardFeatureKind.OPTICAL_FEATURES
    priority = 1

    def probe(self) -> SourceAvailability:
        return SourceAvailability(self.source_name, self.kind, True, self.priority,
                                  note="Landsat C2 L2，30m，深档期（1984-）光学备源")

    def enrich(self, sample: MultiSourceSample, raw: dict) -> None:
        for std_key, raw_key in (
            ("ndvi", "landsat_ndvi"),
            ("nbr", "landsat_nbr"),
            ("optical_change", "landsat_optical_change"),
            ("optical_coverage", "landsat_optical_coverage"),
        ):
            val = _num(raw, raw_key)
            if val is not None and std_key not in sample.features:
                sample.features[std_key] = val
                sample.provenance[std_key] = f"{self.source_name}(p{self.priority})"


class Sentinel1Adapter(_ComplianceAware):
    """SAR 主力（黑龙江云覆盖区不再是补充源）：sar_features。"""

    source_name = "sentinel-1"
    kind = StandardFeatureKind.SAR_FEATURES
    priority = 0

    def probe(self) -> SourceAvailability:
        return SourceAvailability(self.source_name, self.kind, True, self.priority,
                                  note="云雨期主力，VV/VH 极化")

    def enrich(self, sample: MultiSourceSample, raw: dict) -> None:
        for std_key, raw_key in (
            ("sar_change", "sar_change"),
            ("vv", "vv"),
            ("vh", "vh"),
            ("vh_vv_ratio", "vh_vv_ratio"),
        ):
            val = _num(raw, raw_key)
            if val is not None:
                sample.features[std_key] = val
                sample.provenance[std_key] = f"{self.source_name}(p{self.priority})"
        # 若未直接给出比值但有 vv/vh，则派生
        if "vh_vv_ratio" not in sample.features and {"vv", "vh"} <= sample.features.keys():
            vv = sample.features["vv"] or 1e-6
            sample.features["vh_vv_ratio"] = sample.features["vh"] / vv
            sample.provenance["vh_vv_ratio"] = f"{self.source_name}(derived)"


class GediAdapter(_ComplianceAware):
    """生物量锚点主源 + 冠层高度：biomass_anchor / canopy_height。

    注意 GEDI 已停采，仅作历史锚点。probe() 可被配置为不可用以触发备源。
    """

    source_name = "gedi"
    kind = StandardFeatureKind.BIOMASS_ANCHOR
    priority = 0

    def __init__(self, available: bool = True) -> None:
        self._available = available

    def probe(self) -> SourceAvailability:
        return SourceAvailability(self.source_name, self.kind, self._available, self.priority,
                                  note="历史锚点；已停采，单一产品不写死业务流")

    def enrich(self, sample: MultiSourceSample, raw: dict) -> None:
        if not self._available:
            return
        for std_key, raw_key in (
            ("biomass_anchor", "gedi_agbd"),
            ("canopy_height", "gedi_rh98"),
        ):
            val = _num(raw, raw_key)
            if val is not None:
                sample.features[std_key] = val
                sample.provenance[std_key] = f"{self.source_name}(p{self.priority})"


class ICESat2Adapter(_ComplianceAware):
    """GEDI 停采后的冠层高度 / 生物量锚点备源。

    ATL08 只有冠层高度、没有直接生物量产品。缺主锚点时，用冠层高度 ×
    异速生长系数作**近似**锚点占位——这是占位近似（非实测、非文献定标），
    系数可配置（默认取 settings.icesat2_biomass_coef），且在 provenance
    明确标注 `approx,coef=k`，杜绝隐藏魔数（旧实现硬编码 *5.0）。
    """

    source_name = "icesat-2"
    kind = StandardFeatureKind.CANOPY_HEIGHT
    priority = 1

    def __init__(self, biomass_coef: float | None = None) -> None:
        # 显式传入优先；否则读集中配置，保持可配置且默认行为不变。
        if biomass_coef is None:
            from app.core.config import settings
            biomass_coef = settings.icesat2_biomass_coef
        self.biomass_coef = float(biomass_coef)

    def probe(self) -> SourceAvailability:
        return SourceAvailability(self.source_name, self.kind, True, self.priority,
                                  note="ATL08，GEDI 备源/替代")

    def enrich(self, sample: MultiSourceSample, raw: dict) -> None:
        # 仅当主源未提供 canopy_height 时补位
        h = _num(raw, "atl08_canopy_h")
        if h is not None and "canopy_height" not in sample.features:
            sample.features["canopy_height"] = h
            sample.provenance["canopy_height"] = f"{self.source_name}(p{self.priority})"
        if h is not None and "biomass_anchor" not in sample.features:
            # 备源缺直接生物量时，用冠层高度 × 可配置系数作近似锚点占位（全程留痕）
            sample.features["biomass_anchor"] = h * self.biomass_coef
            sample.provenance["biomass_anchor"] = f"{self.source_name}(approx,coef={self.biomass_coef:g})"


class RawNumericAdapter:
    """通用数值透传：把输入里任意数值字段（非元数据/标签）纳入特征。

    这是引擎"垂直通用化"的关键——同一引擎既能吃林业专用字段，
    也能吃任意垂直/通用数据集的数值列，无需改代码。最低优先级，
    只在不覆盖已映射标准字段时补位。
    """

    source_name = "raw-numeric"
    kind = StandardFeatureKind.OPTICAL_FEATURES  # 名义归类，不影响透传
    priority = 9

    # 元数据/标签/坐标列不作为特征
    EXCLUDE = {
        "lat", "lon", "id", "plot_id", "forest_type", "eco_region",
        "forest_zone", "data_source_level", "agb_mg_ha", "label",
        "change_label", "is_change", "name",
    }

    def probe(self) -> SourceAvailability:
        return SourceAvailability(self.source_name, self.kind, True, self.priority,
                                  note="任意数值字段透传，支持垂直/通用数据")

    def enrich(self, sample: MultiSourceSample, raw: dict) -> None:
        for key, value in raw.items():
            if key in self.EXCLUDE or key in sample.features:
                continue
            try:
                fval = float(value)
            except (TypeError, ValueError):
                continue
            sample.features[key] = fval
            sample.provenance[key] = f"{self.source_name}(passthrough)"


class JumangAdapter(_ComplianceAware):
    """国产补充源（句芒号）：canopy_height / biomass_anchor。

    生产期国产化与数据安全的关键一环，优先级低于主备源但高于纯降级。
    """

    source_name = "jumang"
    kind = StandardFeatureKind.BIOMASS_ANCHOR
    priority = 2

    def __init__(self, available: bool = False) -> None:
        self._available = available

    def probe(self) -> SourceAvailability:
        return SourceAvailability(self.source_name, self.kind, self._available, self.priority,
                                  note="国产林业遥感补充，规避数据跨境")

    def enrich(self, sample: MultiSourceSample, raw: dict) -> None:
        if not self._available:
            return
        agb = _num(raw, "jumang_agb")
        if agb is not None and "biomass_anchor" not in sample.features:
            sample.features["biomass_anchor"] = agb
            sample.provenance["biomass_anchor"] = f"{self.source_name}(p{self.priority})"
