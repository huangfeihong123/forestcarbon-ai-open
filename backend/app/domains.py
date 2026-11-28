"""领域画像聚合（多领域扩展的收口层）。

把一个碳汇领域需要的三个可配置维度聚合到一处：
  - `carbon_model`（E3）：预测量 → 碳储量的换算画像（ml/extrapolation）
  - `methodology`（E4）：方法学依据 / 碳库 / 法律声明（compliance/profiles）
  - `template_domain`（E5）：报告模板选择键（reports/registry）

上层（carbon_eye）只需 `resolve_domain_profile(domain)` 拿到一个 DomainProfile，
再把各维度分发给 extrapolate / 报告渲染，换领域=换一个 domain 名，业务主链不改。

**扩展新领域**：在 ml/extrapolation.CARBON_MODELS 与 compliance.profiles.METHODOLOGY_PROFILES
各加一项（同名 key），此处 resolve 即自动生效；无需改本文件。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.compliance.profiles import MethodologyProfile, resolve_methodology_profile
from app.ml.extrapolation import CarbonModel, resolve_carbon_model


@dataclass(frozen=True, slots=True)
class DomainProfile:
    domain: str                       # 规范领域名（取自碳画像 name，作为对外统一标识）
    carbon_model: CarbonModel
    methodology: MethodologyProfile
    template_domain: str              # 传给 reports.registry.get_carbon_eye_template


def resolve_domain_profile(spec: str | None) -> DomainProfile:
    """领域名 / None → DomainProfile。未知名/None → 林业默认（各维度 resolver 自带兜底）。"""
    cmodel = resolve_carbon_model(spec)
    methodology = resolve_methodology_profile(spec)
    # 规范领域名以碳画像 name 为准（forestry_biomass/soil_organic_carbon/blue_carbon_mangrove…），
    # 模板选择键沿用调用方传入的 domain（None 时回落规范名），由 registry 再兜底。
    template_domain = (spec or cmodel.name)
    return DomainProfile(
        domain=cmodel.name,
        carbon_model=cmodel,
        methodology=methodology,
        template_domain=str(template_domain),
    )


# ————————————————————————————————————————————————————————————————
# 产品分级目录（商业化用途）：把七领域按【复用档 A/B/C】+【CCER 方法学状态】+
# 【商业化成熟度】+【demo 可用性】暴露给前端，作为"碳汇领域垂直"目录的单一数据源。
# 诚实红线：tier 反映的是"技术栈复用度"，不是精度；status 如实标注方法学成熟度；
# demo 只对真接了数据的领域开放，其余标"待接样区数据"/"预研"。
# ————————————————————————————————————————————————————————————————

# 复用档：A=直接平移(同光学/SAR/GEE栈) B=中(需新特征+碳库模型) C=低(数据栈基本新建)
TIER_A, TIER_B, TIER_C = "A", "B", "C"

# 领域目录：顺序即产品展示顺序（分期路线）。`domain` 命中 registries 的则富化 live 方法学。
# stage=分期(1近期可商业化→4长期预研)；commercial=商业化成熟度一句话；
# demo={kind,dataset}=可跑的真 demo（None=待接数据/预研）。
_CATALOG = [
    {"domain": "forestry", "tier": TIER_A, "stage": 1,
     "commercial": "本工具主场景，真数据 + 全链报告已跑通",
     "demo": {"kind": "rs_evidence", "dataset": "heilongjiang"}},
    {"domain": "bluecarbon", "tier": TIER_A, "stage": 1,
     "commercial": "第二垂直 · 真红树林数据已接 · 变化检测 demo 就绪",
     "demo": {"kind": "rs_evidence", "dataset": "mangrove"}},
    {"domain": "silt_dam", "tier": TIER_A, "stage": 2,
     "commercial": "变化检测可直接复用 · 待接真样区边界",
     "demo": None},
    {"domain": "wetland", "tier": TIER_A, "stage": 2,
     "commercial": "面积/植被/淹水变化监测就绪 · 无全国方法学，先做筛查",
     "demo": None},
    {"domain": "soil", "tier": TIER_B, "stage": 3,
     "commercial": "引擎复用，需高光谱特征(E2)+SOC 剖面模型+重地面采样",
     "demo": None},
    # C 档：框架复用但数据栈/特征基本新建，尚无方法学画像，作预研占位（诚实标注）。
    {"domain": "ocean", "tier": TIER_C, "stage": 4, "placeholder": True,
     "name": "海洋碳汇（水色）", "pools": ("浮游植物/大型藻类/贝类固碳",),
     "commercial": "长期预研 · 水色卫星(OLCI/MODIS)反演，与陆地栈差异最大",
     "demo": None},
    {"domain": "permafrost", "tier": TIER_C, "stage": 4, "placeholder": True,
     "name": "冻土碳汇", "pools": ("冻土有机碳（融化释放）",),
     "commercial": "长期预研 · 被动微波 + InSAR 形变，数据栈特殊",
     "demo": None},
    {"domain": "geology", "tier": TIER_C, "stage": 4, "placeholder": True,
     "name": "地质碳汇（岩溶等）", "pools": ("岩溶作用无机碳",),
     "commercial": "长期探索 · 技术最复杂、商业化最远，建议押后",
     "demo": None},
]


def domain_catalog() -> list[dict]:
    """七领域分级目录（供产品前端渲染）。A/B 档富化 live 方法学画像；C 档为诚实预研占位。"""
    out = []
    for e in _CATALOG:
        item = {"domain": e["domain"], "tier": e["tier"], "stage": e["stage"],
                "commercial": e["commercial"],
                "demo": e["demo"], "runnable": e["demo"] is not None}
        if e.get("placeholder"):
            item.update({
                "name": e["name"], "methodology_status": "exploratory",
                "methodology_code": None, "carbon_pools": list(e.get("pools", ())),
                "carbon_model": None,
            })
        else:
            dp = resolve_domain_profile(e["domain"])
            item.update({
                "name": dp.methodology.methodology_name,
                "methodology_status": dp.methodology.methodology_status,
                "methodology_code": dp.methodology.methodology_code,
                "carbon_pools": list(dp.methodology.carbon_pools),
                "carbon_model": dp.carbon_model.name,
            })
        out.append(item)
    return out
