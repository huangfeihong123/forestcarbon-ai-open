"""大模型底座配置（config 驱动选型，业务零改动切换底座）。

环境变量覆盖：
  FCAI_GFM_NAME      = prithvi_eo_v2_300 | olmoearth | kunyuan | bluesky
  FCAI_GFM_WEIGHTS   = 本地权重路径（留空则尝试在线 pretrained，离线生产需指定）
  FCAI_GFM_DEVICE    = cpu | cuda | cuda:0
  FCAI_GFM_BANDS     = 逗号分隔波段名（默认 HLS 6 波段）
"""

from __future__ import annotations

from dataclasses import dataclass, field
from os import getenv

# Prithvi-EO-2.0 预训练所用 HLS 6 波段顺序
PRITHVI_HLS_BANDS = ["BLUE", "GREEN", "RED", "NIR_NARROW", "SWIR_1", "SWIR_2"]


@dataclass(slots=True)
class FoundationConfig:
    name: str = "prithvi_eo_v2_300"     # 研发期默认 Prithvi-EO-2.0 300M
    framework: str = "terratorch"        # terratorch | transformers | onnx(国产)
    weights_path: str | None = None      # 离线/私有化必填
    device: str = "cpu"
    bands: list[str] = field(default_factory=lambda: list(PRITHVI_HLS_BANDS))
    patch_size: int = 224
    # 生产期国产底座切换示例（仅换这几项即可，业务代码不动）：
    #   name="bluesky", framework="onnx", weights_path="/opt/models/bluesky.onnx"

    @property
    def deployment_track(self) -> str:
        return "国产生产" if self.name in {"kunyuan", "bluesky"} else "开源研发"


def default_config() -> FoundationConfig:
    bands_env = getenv("FCAI_GFM_BANDS")
    return FoundationConfig(
        name=getenv("FCAI_GFM_NAME", "prithvi_eo_v2_300"),
        framework=getenv("FCAI_GFM_FRAMEWORK", "terratorch"),
        weights_path=getenv("FCAI_GFM_WEIGHTS"),
        device=getenv("FCAI_GFM_DEVICE", "cpu"),
        bands=bands_env.split(",") if bands_env else list(PRITHVI_HLS_BANDS),
        patch_size=int(getenv("FCAI_GFM_PATCH", "224")),
    )
