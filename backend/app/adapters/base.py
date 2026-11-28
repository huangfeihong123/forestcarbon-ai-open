"""适配层核心抽象：标准字段、样本结构、数据源 Protocol。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol, runtime_checkable


class StandardFeatureKind(str, Enum):
    """四类标准输出。上层只认这四类，不认产品名。"""

    CANOPY_HEIGHT = "canopy_height"
    BIOMASS_ANCHOR = "biomass_anchor"
    OPTICAL_FEATURES = "optical_features"
    SAR_FEATURES = "sar_features"


@dataclass(slots=True)
class SourceAvailability:
    """单个数据源的可用性探测结果。"""

    source_name: str
    kind: StandardFeatureKind
    available: bool
    priority: int  # 数值越小优先级越高：0=主源, 1=备源, 2=国产补充, 3=降级
    last_success: str | None = None
    note: str = ""


@dataclass(slots=True)
class MultiSourceSample:
    """一个空间点 / patch 经适配层归一后的标准样本。

    `features` 以标准字段名为 key，避免上层依赖产品名。
    `provenance` 记录每个标准字段实际由哪个数据源、哪个优先级提供，用于报告留痕。
    """

    lat: float
    lon: float
    features: dict[str, float] = field(default_factory=dict)
    provenance: dict[str, str] = field(default_factory=dict)
    availability_level: str = "unknown"  # 光学充足 / 光学受限SAR增强 / SAR主导
    # 大模型 backend 的影像 patch 引用（多波段 GeoTIFF 路径）。
    # 点位样地 CSV 通常无 patch（→ 降级手工特征）；GEE/国产平台导出栅格时填充。
    patch_path: str | None = None

    def get(self, name: str, default: float = 0.0) -> float:
        return self.features.get(name, default)

    def as_vector(self, feature_order: list[str]) -> list[float]:
        """按给定顺序导出特征向量，缺失补 0，保证模型输入维度稳定。"""
        return [self.features.get(name, 0.0) for name in feature_order]


@runtime_checkable
class DataSourceAdapter(Protocol):
    """每个卫星/激光雷达产品实现一个 adapter。

    实现者负责：把原始产品转成若干标准字段（写进 sample.features），
    并通过 probe() 暴露可用性。MVP 阶段允许从预导出的特征文件读取，
    生产阶段再替换为真实 GEE / 国产平台拉取，接口不变。
    """

    source_name: str
    kind: StandardFeatureKind
    priority: int

    def probe(self) -> SourceAvailability:
        """探测该数据源当前是否可用（不抛异常，返回结构化结果）。"""
        ...

    def enrich(self, sample: MultiSourceSample, raw: dict) -> None:
        """把本数据源贡献的标准字段写入 sample.features 与 provenance。"""
        ...
