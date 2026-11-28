from dataclasses import dataclass

from app.schemas.common import StrictnessMode


@dataclass(frozen=True, slots=True)
class ComplianceProfile:
    standard: str
    strictness_mode: StrictnessMode
    include_method_mapping: bool
    include_manual_review_warnings: bool
    include_full_appendix: bool


def get_ccer_profile(strictness_mode: StrictnessMode) -> ComplianceProfile:
    if strictness_mode is StrictnessMode.LITE:
        return ComplianceProfile(
            standard="CCER",
            strictness_mode=strictness_mode,
            include_method_mapping=False,
            include_manual_review_warnings=True,
            include_full_appendix=False,
        )

    return ComplianceProfile(
        standard="CCER",
        strictness_mode=strictness_mode,
        include_method_mapping=True,
        include_manual_review_warnings=True,
        include_full_appendix=True,
    )


# ————————————————————————————————————————————————————————————————
# 多领域方法学画像（E4）：把"方法学依据/碳库/法律声明"从林业硬编码抽象为
# 按领域可配置。与 ml/extrapolation.CARBON_MODELS、reports/registry 共同
# 构成 DomainProfile（见 app/domains.py）。**诚实红线**：status 如实标注
# 该领域是否已有全国 CCER 方法学，勿把"国家战略关注"误写成"已有方法学"。
# ————————————————————————————————————————————————————————————————

# 方法学状态取值
STATUS_CCER = "ccer_methodology"                       # 已有全国 CCER 方法学
STATUS_NO_METHODOLOGY = "national_strategy_no_methodology"  # 国家战略关注但无全国方法学
STATUS_EXPLORATORY = "exploratory"                     # 长期探索方向

_DEFAULT_DISCLAIMER = (
    "本工具为 DOE 辅助验证工具，输出仅作遥感风险筛查 / 靶向核查参考，"
    "不替代法定地面实测；法定碳汇量以地面实测为准。"
)


@dataclass(frozen=True, slots=True)
class MethodologyProfile:
    """一个碳汇领域的方法学合规画像（报告与合规留痕用）。

    - `methodology_status`：如实标注该领域方法学成熟度（见 STATUS_*）。
      无全国方法学的领域（湿地/海洋/冻土）不得对外称"已核证"，只做监测筛查。
    - `carbon_pools`：该领域纳入的碳库，与 CarbonModel 的换算口径对应。
    - `legal_basis`：核查依据条款 / 规范（报告"核验依据"节引用）。
    """

    domain: str
    methodology_name: str
    standard: str = "CCER"
    methodology_code: str | None = None
    methodology_status: str = STATUS_CCER
    carbon_pools: tuple[str, ...] = ()
    legal_basis: tuple[str, ...] = ()
    disclaimer: str = _DEFAULT_DISCLAIMER
    note: str = ""


FORESTRY_METHODOLOGY = MethodologyProfile(
    domain="forestry",
    methodology_name="林业碳汇（造林/森林经营）",
    methodology_code="CCER-林业首批",
    methodology_status=STATUS_CCER,
    carbon_pools=("地上生物量", "地下生物量（异速推算）"),
    legal_basis=("CEC《CCER 审定与核查实施细则》§9", "IPCC 2006/2019 生物量-碳换算"),
    note="本工具历史主场景；生物量反演为辅助参考，法定以地面实测为准。",
)

BLUE_CARBON_METHODOLOGY = MethodologyProfile(
    domain="bluecarbon",
    methodology_name="红树林营造（滨海蓝碳）",
    methodology_code="CCER 首批方法学之一",
    methodology_status=STATUS_CCER,
    carbon_pools=("红树林生物量碳", "沉积/土壤蓝碳（待实测标定）"),
    legal_basis=("CCER 红树林营造方法学", "CEC《CCER 审定与核查实施细则》§9"),
    note="淹水期光学受限，重 SAR/水色；沉积碳系数须实测标定后方可计入。",
)

SOIL_CARBON_METHODOLOGY = MethodologyProfile(
    domain="soil",
    methodology_name="农业 / 土壤有机碳（SOC）",
    methodology_code=None,
    methodology_status=STATUS_CCER,
    carbon_pools=("土壤有机碳储量（SOC=容重×深度×有机碳%）",),
    legal_basis=("CCER 农业/土壤碳汇方向", "SOC 遥感反演须重地面采样锚点"),
    note="SOC 遥感为弱信号，须强地面采样锚点；先做长势/土地利用变化筛查。",
)

SILT_DAM_METHODOLOGY = MethodologyProfile(
    domain="silt_dam",
    methodology_name="淤地坝碳汇（水土保持）",
    methodology_code="CCER 第五批方法学",
    methodology_status=STATUS_CCER,
    carbon_pools=("拦沙稳定的土壤有机碳", "植被恢复生物量碳"),
    legal_basis=("CCER 淤地坝方法学（第五批）",),
    note="监测水土流失/植被恢复/土地利用变化；拦沙→SOC 稳定因果链需地面标定。",
)

WETLAND_METHODOLOGY = MethodologyProfile(
    domain="wetland",
    methodology_name="内陆湿地碳汇",
    methodology_code=None,
    methodology_status=STATUS_NO_METHODOLOGY,
    carbon_pools=("湿地植被生物量碳", "湿地土壤碳"),
    legal_basis=("国家碳达峰碳中和意见（湿地碳汇监测重点）",),
    note="尚无全国方法学：只做面积/植被/淹水变化监测与筛查，不得对外称已核证。",
)

# 领域名 → 方法学画像（别名与 CARBON_MODELS 对齐）
METHODOLOGY_PROFILES: dict[str, MethodologyProfile] = {
    "forestry": FORESTRY_METHODOLOGY,
    "forestry_biomass": FORESTRY_METHODOLOGY,
    "biomass": FORESTRY_METHODOLOGY,
    "bluecarbon": BLUE_CARBON_METHODOLOGY,
    "blue_carbon": BLUE_CARBON_METHODOLOGY,
    "mangrove": BLUE_CARBON_METHODOLOGY,
    "blue_carbon_mangrove": BLUE_CARBON_METHODOLOGY,
    "soil": SOIL_CARBON_METHODOLOGY,
    "soc": SOIL_CARBON_METHODOLOGY,
    "soil_organic_carbon": SOIL_CARBON_METHODOLOGY,
    "silt_dam": SILT_DAM_METHODOLOGY,
    "silt-dam": SILT_DAM_METHODOLOGY,
    "check_dam": SILT_DAM_METHODOLOGY,
    "yudiba": SILT_DAM_METHODOLOGY,
    "wetland": WETLAND_METHODOLOGY,
    "inland_wetland": WETLAND_METHODOLOGY,
}


def resolve_methodology_profile(spec: "MethodologyProfile | str | None") -> MethodologyProfile:
    """领域名 / 画像对象 / None → MethodologyProfile。未知名/None → 林业默认（不抛异常）。"""
    if isinstance(spec, MethodologyProfile):
        return spec
    if not spec:
        return FORESTRY_METHODOLOGY
    key = str(spec).strip().lower().replace("-", "_")
    return METHODOLOGY_PROFILES.get(key, FORESTRY_METHODOLOGY)
