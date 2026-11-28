"""分生态区模型路由器。

替换 carbon_eye.summarize_plots 里的硬编码 if-else（eco_region=="northeast" → 写死 R²）。
按 V2 三层架构：
  L1 EcoRegionRouter : 按 eco_region 标签路由到生态区模型
  L2 ForestTypeModel : 生态区内按林型选子模型（此处由 biomass.train 承载）
  L3 UnifiedOutput   : 统一指标 + 状态标记（verified 区内验证 / migration_trial 迁移试运行）

路由依据"是否已为该生态区注册过模型 + 样本是否充足"，而非把精度写死。
"""

from __future__ import annotations

from dataclasses import dataclass

# 已具备区内验证能力的生态区（随飞轮积累而扩充；初始仅东北）
VERIFIED_ECO_REGIONS = {"northeast"}
MIN_SAMPLES_FOR_VERIFIED = 5


@dataclass(slots=True)
class RouteDecision:
    eco_region: str
    model_status: str          # "verified" | "migration_trial"
    model_status_label: str
    reason: str


def route(eco_region: str | None, n_samples: int,
          registered_regions: set[str] | None = None) -> RouteDecision:
    """决定该项目走"区内验证"还是"迁移试运行"。

    registered_regions：模型注册表里已沉淀的生态区（数据飞轮的产物）。
    一个生态区一旦积累足够样本并注册，就从 migration_trial 升为 verified。
    """
    region = (eco_region or "unknown").strip().lower()
    verified = set(VERIFIED_ECO_REGIONS)
    if registered_regions:
        verified |= {r.lower() for r in registered_regions}

    if region in verified and n_samples >= MIN_SAMPLES_FOR_VERIFIED:
        return RouteDecision(
            eco_region=region,
            model_status="verified",
            model_status_label="区内验证精度",
            reason=f"生态区 [{region}] 已注册且样本充足（n={n_samples}），走区内验证。",
        )
    if region in verified:
        return RouteDecision(
            eco_region=region,
            model_status="migration_trial",
            model_status_label="迁移试运行（样本不足）",
            reason=f"生态区 [{region}] 已注册但样本不足（n={n_samples} < {MIN_SAMPLES_FOR_VERIFIED}），降级迁移试运行。",
        )
    return RouteDecision(
        eco_region=region,
        model_status="migration_trial",
        model_status_label="迁移试运行（跨区迁移风险）",
        reason=f"生态区 [{region}] 尚未注册区内模型，采用跨区迁移路由器，精度有显著下降风险。",
    )
