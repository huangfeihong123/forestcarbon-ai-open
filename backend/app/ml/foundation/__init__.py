"""遥感大模型底座（Geospatial Foundation Models）真实集成。

双轨策略（V2 技术方案）：
  研发期（境外开源）：Prithvi-EO-2.0 (NASA-IBM) / OlmoEarth (AI2)
  生产期（国产私有化）：坤元 / BlueSky（同一接口，换 config + 权重即可）

对外只暴露 load_foundation_backend(config)，返回实现 embed(patch)->list[float]
的 backend，或在依赖/权重缺失时返回 None（由上层 get_feature_extractor 降级）。
"""

from app.ml.foundation.config import FoundationConfig, default_config
from app.ml.foundation.loader import load_foundation_backend

__all__ = ["FoundationConfig", "default_config", "load_foundation_backend"]
