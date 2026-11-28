"""特征底座：FeatureExtractor 统一接口 + 双 backend + 自动降级。

V2 核心升级：把"特征从哪来"抽象成可插拔 backend：
  - foundation  : 遥感大模型 embedding（Prithvi / OlmoEarth / 国产坤元/BlueSky）
  - handcrafted : NDVI/NBR/SAR 等手工特征（降级 + 对照基线，零重依赖）

上层（biomass / boundary）只调用 get_feature_extractor()，不感知底座是谁。
大模型 backend 依赖 torch/terratorch，缺失时 is_available()=False，
自动降级到手工特征，并在 backend 字段留痕，保证任何环境都能出结果。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from app.adapters.base import MultiSourceSample

# 手工特征的标准顺序（保证模型输入维度稳定）
HANDCRAFTED_FEATURE_ORDER: list[str] = [
    "optical_change",
    "optical_coverage",
    "ndvi",
    "nbr",
    "sar_change",
    "vv",
    "vh",
    "vh_vv_ratio",
    "canopy_height",
    "biomass_anchor",
]


@dataclass(slots=True)
class FeatureVector:
    values: list[float]
    backend: str
    names: list[str] = field(default_factory=list)


@runtime_checkable
class FeatureExtractor(Protocol):
    backend: str

    def is_available(self) -> bool: ...
    def extract(self, sample: MultiSourceSample) -> FeatureVector: ...


def discover_feature_schema(samples: list[MultiSourceSample],
                            base: list[str] | None = None) -> list[str]:
    """从一批已归一样本自动发现特征 schema（引擎垂直通用化的核心）。

    = 林业标准字段（base，保持顺序）+ 数据中出现的任意额外数值特征（排序追加）。
    同一引擎因此既能处理林业专用数据，也能处理任意垂直/通用数据集。
    """
    base = list(base if base is not None else HANDCRAFTED_FEATURE_ORDER)
    base_set = set(base)
    extra: set[str] = set()
    for s in samples:
        for k in s.features:
            if k not in base_set:
                extra.add(k)
    return base + sorted(extra)


class HandcraftedFeatureExtractor:
    """零重依赖的手工特征提取器。永远可用，作降级 + 对照基线。

    feature_order 可由 discover_feature_schema 动态注入，从而支持任意特征集。
    """

    backend = "handcrafted"

    def __init__(self, feature_order: list[str] | None = None) -> None:
        self.feature_order = feature_order or HANDCRAFTED_FEATURE_ORDER

    def is_available(self) -> bool:
        return True

    def set_schema(self, feature_order: list[str]) -> None:
        self.feature_order = list(feature_order)

    def extract(self, sample: MultiSourceSample) -> FeatureVector:
        return FeatureVector(
            values=sample.as_vector(self.feature_order),
            backend=self.backend,
            names=list(self.feature_order),
        )


class FoundationFeatureExtractor:
    """遥感大模型 embedding 提取器（研发期境外开源 / 生产期国产）。

    真实实现：加载 GFM 主干（Prithvi/OlmoEarth/国产），输入样地周边多波段
    影像 patch，前向得到 embedding 向量。逐样本若无 patch（点位 CSV 常见），
    则对该样本退回手工特征，保证流程不中断（backend 标记体现实际来源）。
    """

    backend = "foundation"

    def __init__(self, gfm_backend, config) -> None:
        self._gfm = gfm_backend
        self._config = config
        self._fallback = HandcraftedFeatureExtractor()

    def is_available(self) -> bool:
        return self._gfm is not None

    def set_schema(self, feature_order: list[str]) -> None:
        # 无影像 patch 时本提取器会逐样本降级到内部 handcrafted fallback；
        # 把发现的完整 schema（含额外数值列）转发下去，避免降级样本丢特征。
        self._fallback.set_schema(feature_order)

    def extract(self, sample: MultiSourceSample) -> FeatureVector:
        from app.ml.foundation.patch import read_patch

        patch = read_patch(sample, self._config)
        if patch is None:
            # 无影像 patch：该样本退回手工特征（如点位样地 CSV）
            fv = self._fallback.extract(sample)
            return FeatureVector(values=fv.values,
                                 backend="foundation→handcrafted(no-patch)",
                                 names=fv.names)
        emb = self._gfm.embed(patch)
        names = [f"emb_{i}" for i in range(len(emb))]
        return FeatureVector(values=list(emb), backend=self.backend, names=names)


def get_feature_extractor(prefer: str = "foundation",
                          config=None) -> FeatureExtractor:
    """优先返回大模型 backend，不可用则自动降级到手工特征。

    返回的 extractor.backend 字段即为本次任务实际使用的特征来源，
    必须被写进报告留痕（满足可复核原则）。
    """
    if prefer == "foundation":
        try:
            from app.ml.foundation.config import default_config
            from app.ml.foundation.loader import load_foundation_backend

            cfg = config or default_config()
            gfm = load_foundation_backend(cfg)
            if gfm is not None:
                return FoundationFeatureExtractor(gfm, cfg)
        except Exception:
            pass
    return HandcraftedFeatureExtractor()
