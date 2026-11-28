"""适配器注册表 + 样本归一 + 数据可用性分级。

resolve_sample() 是适配层的对外主入口：
喂进一个原始观测字典（来自特征导出 / GEE / 国产平台），
按 adapter 优先级依次 enrich，输出标准化的 MultiSourceSample，
并据光学有效观测覆盖率给出数据可用性等级（驱动 SAR 降级）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.adapters.base import (
    DataSourceAdapter,
    MultiSourceSample,
    SourceAvailability,
)
from app.adapters.sources import (
    GediAdapter,
    ICESat2Adapter,
    JumangAdapter,
    LandsatAdapter,
    RawNumericAdapter,
    Sentinel1Adapter,
    Sentinel2Adapter,
)

# 光学有效观测覆盖率阈值（继承 GEE 脚本 opticalAvailabilityThreshold=0.35）
OPTICAL_AVAILABILITY_THRESHOLD = 0.35


@dataclass(slots=True)
class AdapterRegistry:
    adapters: list[DataSourceAdapter] = field(default_factory=list)

    def register(self, adapter: DataSourceAdapter) -> None:
        self.adapters.append(adapter)

    def probe_all(self) -> list[SourceAvailability]:
        return [a.probe() for a in sorted(self.adapters, key=lambda x: x.priority)]

    def enrich(self, sample: MultiSourceSample, raw: dict) -> MultiSourceSample:
        # 低优先级 adapter 后跑，只在主源未填字段时补位
        for adapter in sorted(self.adapters, key=lambda x: x.priority):
            if adapter.probe().available:
                adapter.enrich(sample, raw)
        return sample


def build_default_registry(*, gedi_available: bool = True,
                           jumang_available: bool = False,
                           icesat2_biomass_coef: float | None = None) -> AdapterRegistry:
    """默认注册：S2 + S1 主源，GEDI 主锚点，ICESat-2 备源，句芒号国产补充。

    icesat2_biomass_coef：ICESat-2 近似生物量锚点系数（None → 走集中配置默认）。
    """
    reg = AdapterRegistry()
    reg.register(Sentinel2Adapter())
    reg.register(LandsatAdapter())         # 光学备源：仅补 S2 未提供的字段（深档期/覆盖空洞）
    reg.register(Sentinel1Adapter())
    reg.register(GediAdapter(available=gedi_available))
    reg.register(ICESat2Adapter(biomass_coef=icesat2_biomass_coef))
    reg.register(JumangAdapter(available=jumang_available))
    reg.register(RawNumericAdapter())  # 最低优先级：通用数值透传
    return reg


def classify_availability(optical_coverage: float) -> str:
    """据光学有效观测覆盖率给出数据可用性等级（黑龙江云覆盖降级策略）。"""
    if optical_coverage >= 0.6:
        return "光学充足"
    if optical_coverage >= OPTICAL_AVAILABILITY_THRESHOLD:
        return "光学受限SAR增强"
    return "SAR主导"


def resolve_sample(raw: dict, registry: AdapterRegistry | None = None) -> MultiSourceSample:
    """适配层主入口：原始观测 → 标准化样本（含可用性等级与 provenance）。"""
    registry = registry or build_default_registry()
    sample = MultiSourceSample(lat=float(raw.get("lat", 0.0)), lon=float(raw.get("lon", 0.0)))
    registry.enrich(sample, raw)
    sample.availability_level = classify_availability(sample.features.get("optical_coverage", 0.0))
    return sample
