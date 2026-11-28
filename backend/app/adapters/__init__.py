"""多源遥感数据适配层。

设计哲学（继承 V1 蓝图 3.2，V2 强化）：
上层业务服务**永远不直接依赖某个卫星产品名**（Sentinel-2 / GEDI / 句芒号……），
而是只消费四类标准输出字段：

  - canopy_height   : 冠层高度类特征（GEDI / ICESat-2 / 句芒号）
  - biomass_anchor  : 生物量或近似锚点（GEDI L4B / 备源）
  - optical_features: 光学指数与纹理（Sentinel-2）
  - sar_features    : VV/VH/比值/纹理/时序（Sentinel-1）

这样 GEDI 停采、区域数据波动、国产替代，都只需替换 adapter 实现，
业务零改动。每个数据源带可用性探测与"主源 / 备源 / 降级"优先级。
"""

from app.adapters.base import (
    DataSourceAdapter,
    MultiSourceSample,
    SourceAvailability,
    StandardFeatureKind,
)
from app.adapters.registry import (
    AdapterRegistry,
    build_default_registry,
    resolve_sample,
)

__all__ = [
    "DataSourceAdapter",
    "MultiSourceSample",
    "StandardFeatureKind",
    "SourceAvailability",
    "AdapterRegistry",
    "build_default_registry",
    "resolve_sample",
]
