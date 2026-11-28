"""底座选型工厂：按 config.name 返回就绪的 backend，否则 None。"""

from __future__ import annotations

from app.ml.foundation.backends import (
    OlmoEarthBackend,
    OnnxDomesticBackend,
    PrithviBackend,
)
from app.ml.foundation.config import FoundationConfig, default_config

_BACKENDS = {
    "prithvi_eo_v2_300": PrithviBackend,
    "prithvi": PrithviBackend,
    "olmoearth": OlmoEarthBackend,
    # 国产生产底座统一走 ONNX 封装
    "kunyuan": OnnxDomesticBackend,
    "bluesky": OnnxDomesticBackend,
}


def load_foundation_backend(config: FoundationConfig | None = None):
    """返回就绪的大模型 backend；依赖/权重缺失则 None（上层降级手工特征）。"""
    config = config or default_config()
    cls = _BACKENDS.get(config.name)
    if cls is None:
        return None
    backend = cls(config)
    try:
        if backend.is_ready():
            return backend
    except Exception:
        return None
    return None
