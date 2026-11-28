"""空间外推 + 碳储量换算（碳眼引擎第三级：卫星遥感外推）。

把训练好的模型外推到整个项目区栅格（默认 30m），输出：
  - 预测量空间分布（按分层字段统计；林业=forest_type，泛化=stratum_key）
  - 碳储量换算（预测量 → 碳储量 → CO2e，**按领域碳画像 CarbonModel 可配置**）
  - 分层 RMSE / 不确定性区间
  - 低可信区域标记（特征外推 / 样本稀缺）

**碳换算已泛化为 pool-based（2026-07-09，多领域扩展 E3）**：
`CarbonModel` 画像把"预测量→碳"从林业硬编码抽象为领域可配置——
林业默认 `FORESTRY_BIOMASS`（AGB×0.47）数值与旧实现逐字节一致；
土壤碳汇 `SOIL_ORGANIC_CARBON`（预测量本身即碳，系数=1）；
滨海蓝碳 `BLUE_CARBON_MANGROVE`（生物量碳 + 沉积/土壤蓝碳池加成，系数待实测标定）。
换领域 = 传入不同 `carbon_model`，业务主链与报告字段不变。

MVP：栅格单元由调用方提供（来自 GEE 导出 / 国产平台 / 合成网格），
每个单元是一个标准特征字典。生产期把 grid_cells 换成真实栅格读取，接口不变。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

# CCER 默认换算系数（保留为模块常量，向后兼容旧导入）
CARBON_FRACTION = 0.47          # 生物量→碳，IPCC 缺省 0.47（方案可配 0.5）
CO2E_FACTOR = 44.0 / 12.0       # 碳→CO2 当量
DEFAULT_CELL_AREA_HA = 0.09     # 30m×30m ≈ 0.09 ha


@dataclass(frozen=True, slots=True)
class CarbonModel:
    """领域碳换算画像：把模型每公顷预测量换算成碳储量的规则。

    - `quantity_label` / `quantity_unit`：模型预测量的语义（报告展示用）。
      林业预测量是 AGB，土壤碳汇是 SOC 储量，蓝碳是红树林生物量。
    - `carbon_fraction`：预测量 → 碳系数。生物量取 IPCC 0.47；
      若预测量本身即碳（如 SOC 储量）则取 1.0。
    - `extra_carbon_mg_ha`：**非建模碳库**的每公顷固定碳加成（Mg C/ha），
      用于蓝碳沉积碳、土壤下层碳等模型未直接预测的碳库。默认 0（林业无加成）。
      **不虚标红线**：非零值须来自实测/文献定标，并写入 provenance/报告 note。
    - `stratum_key`：分层统计字段名。林业=forest_type，泛化为 habitat/land_use 等。
    """

    name: str
    quantity_label: str = "AGB"
    quantity_unit: str = "Mg/ha"
    carbon_fraction: float = CARBON_FRACTION
    co2e_factor: float = CO2E_FACTOR
    stratum_key: str = "forest_type"
    extra_carbon_mg_ha: float = 0.0
    note: str = ""


# —— 领域碳画像库（新领域在此加一项即可，业务主链不改）——
FORESTRY_BIOMASS = CarbonModel(
    name="forestry_biomass",
    quantity_label="AGB", quantity_unit="Mg/ha",
    carbon_fraction=CARBON_FRACTION, stratum_key="forest_type",
    note="地上生物量 × IPCC 碳系数 0.47；与本工具历史林业口径一致。",
)

SOIL_ORGANIC_CARBON = CarbonModel(
    name="soil_organic_carbon",
    quantity_label="SOC储量", quantity_unit="Mg C/ha",
    carbon_fraction=1.0, stratum_key="land_use",
    note="预测量为土壤有机碳储量（已是碳，系数=1）；SOC=容重×深度×有机碳%，须重地面采样锚点。",
)

BLUE_CARBON_MANGROVE = CarbonModel(
    name="blue_carbon_mangrove",
    quantity_label="AGB", quantity_unit="Mg/ha",
    carbon_fraction=CARBON_FRACTION, stratum_key="habitat",
    extra_carbon_mg_ha=0.0,  # 沉积/土壤蓝碳池加成，默认 0；试点须由实测标定后置入（不虚标）
    note="生物量碳 × 0.47 + 沉积/土壤蓝碳池加成；沉积碳系数待实测标定，未标定前加成=0。",
)


# 领域名 → 碳画像注册表（API/调用方用字符串选画像；别名归一到规范画像）。
# 新领域在此加一项即可被 resolve_carbon_model 解析。
CARBON_MODELS: dict[str, CarbonModel] = {
    "forestry": FORESTRY_BIOMASS,
    "forestry_biomass": FORESTRY_BIOMASS,
    "biomass": FORESTRY_BIOMASS,
    "soil": SOIL_ORGANIC_CARBON,
    "soc": SOIL_ORGANIC_CARBON,
    "soil_organic_carbon": SOIL_ORGANIC_CARBON,
    "bluecarbon": BLUE_CARBON_MANGROVE,
    "blue_carbon": BLUE_CARBON_MANGROVE,
    "mangrove": BLUE_CARBON_MANGROVE,
    "blue_carbon_mangrove": BLUE_CARBON_MANGROVE,
}


def resolve_carbon_model(spec: CarbonModel | str | None) -> CarbonModel:
    """把领域名 / 画像对象 / None 归一到 CarbonModel。

    - None / 空串 / 未知名 → 林业默认 FORESTRY_BIOMASS（向后兼容，不抛异常）。
    - 已是 CarbonModel → 原样返回（允许调用方传自定义标定画像）。
    - 字符串 → 大小写/连字符不敏感查注册表。
    """
    if isinstance(spec, CarbonModel):
        return spec
    if not spec:
        return FORESTRY_BIOMASS
    key = str(spec).strip().lower().replace("-", "_")
    return CARBON_MODELS.get(key, FORESTRY_BIOMASS)


@dataclass(slots=True)
class StratumStat:
    # 注：字段名沿用 forest_type 以保持报告/DB/schema 向后兼容；
    # 非林业领域此字段承载对应分层值（habitat/land_use…），语义见 CarbonModel.stratum_key。
    forest_type: str
    cell_count: int
    area_ha: float
    mean_agb_mg_ha: float          # 每公顷预测量均值（非林业时按 quantity_label 解读）
    total_agb_mg: float            # 项目区预测量总量（碳换算前）
    total_carbon_mg: float
    total_co2e_mg: float
    low_confidence_cells: int


@dataclass(slots=True)
class ExtrapolationResult:
    cell_count: int
    total_area_ha: float
    project_mean_agb_mg_ha: float
    total_agb_mg: float
    total_carbon_mg: float
    total_co2e_mg: float
    carbon_fraction: float
    co2e_factor: float
    strata: list[StratumStat] = field(default_factory=list)
    low_confidence_cells: int = 0
    notes: list[str] = field(default_factory=list)
    # —— 碳画像留痕（泛化后新增，向后兼容：林业默认亦填充）——
    carbon_model: str = FORESTRY_BIOMASS.name
    quantity_label: str = FORESTRY_BIOMASS.quantity_label
    extra_carbon_mg: float = 0.0   # 非建模碳库加成总量（林业=0）

    def to_dict(self) -> dict:
        d = asdict(self)
        d["strata"] = [asdict(s) for s in self.strata]
        return d


def _in_training_range(vec: list[float], train_X: list[list[float]]) -> bool:
    """判断该单元是否落在训练特征域内（外推标记：超域=低可信）。"""
    if not train_X:
        return False
    for j in range(len(vec)):
        col = [row[j] for row in train_X if j < len(row)]
        if not col:
            continue
        lo, hi = min(col), max(col)
        span = (hi - lo) or 1.0
        if vec[j] < lo - 0.25 * span or vec[j] > hi + 0.25 * span:
            return False
    return True


def extrapolate(model, grid_cells: list[dict], train_X: list[list[float]],
                feature_names: list[str], *,
                carbon_model: CarbonModel = FORESTRY_BIOMASS,
                carbon_fraction: float | None = None,
                co2e_factor: float | None = None,
                cell_area_ha: float = DEFAULT_CELL_AREA_HA) -> ExtrapolationResult:
    """model: 已训练模型；grid_cells: [{features:{...}, <stratum_key>:str}]。

    碳换算走 `carbon_model` 画像（默认林业 FORESTRY_BIOMASS）。
    `carbon_fraction` / `co2e_factor` 若显式传入则覆盖画像同名系数（向后兼容旧调用）。
    """
    # 显式系数覆盖画像（保持旧 kwargs 语义），否则用画像值
    frac = carbon_model.carbon_fraction if carbon_fraction is None else carbon_fraction
    c2e = carbon_model.co2e_factor if co2e_factor is None else co2e_factor
    extra_ha = carbon_model.extra_carbon_mg_ha
    skey = carbon_model.stratum_key

    if not grid_cells:
        return ExtrapolationResult(0, 0, 0, 0, 0, 0, frac, c2e,
                                   notes=["无栅格单元输入，跳过空间外推。"],
                                   carbon_model=carbon_model.name,
                                   quantity_label=carbon_model.quantity_label)

    X = [[c.get("features", {}).get(n, 0.0) for n in feature_names] for c in grid_cells]
    preds = model.predict(X)
    preds = [max(0.0, p) for p in preds]  # 预测量非负

    by_type: dict[str, list[int]] = {}
    low_conf_total = 0
    low_conf_flags: list[bool] = []
    for i, cell in enumerate(grid_cells):
        # 分层字段泛化：优先取画像指定 stratum_key，回落 forest_type，再回落 unknown
        ft = cell.get(skey, cell.get("forest_type", "unknown"))
        by_type.setdefault(ft, []).append(i)
        in_range = _in_training_range(X[i], train_X)
        low_conf_flags.append(not in_range)
        if not in_range:
            low_conf_total += 1

    strata: list[StratumStat] = []
    for ft, idxs in sorted(by_type.items()):
        agbs = [preds[i] for i in idxs]
        cells = len(idxs)
        area = cells * cell_area_ha
        total_agb = sum(a * cell_area_ha for a in agbs)
        carbon = total_agb * frac + area * extra_ha   # 建模碳库 + 非建模碳库加成
        strata.append(StratumStat(
            forest_type=ft, cell_count=cells, area_ha=round(area, 3),
            mean_agb_mg_ha=round(sum(agbs) / cells, 2),
            total_agb_mg=round(total_agb, 2),
            total_carbon_mg=round(carbon, 2),
            total_co2e_mg=round(carbon * c2e, 2),
            low_confidence_cells=sum(1 for i in idxs if low_conf_flags[i]),
        ))

    total_agb = sum(s.total_agb_mg for s in strata)
    total_area = sum(s.area_ha for s in strata)
    total_extra = total_area * extra_ha
    total_carbon = total_agb * frac + total_extra
    total_co2e = total_carbon * c2e
    mean_agb = (sum(preds) / len(preds)) if preds else 0.0

    ql = carbon_model.quantity_label
    if extra_ha:
        conv = (f"碳储量换算：{ql} × 碳系数 {frac} + 非建模碳库 {extra_ha} Mg C/ha × 面积 "
                f"= 碳储量；× {round(c2e, 4)} = CO2e。")
    else:
        conv = f"碳储量换算：{ql} × 碳系数 {frac} = 碳储量；× {round(c2e, 4)} = CO2e。"
    notes = [
        conv,
        f"碳画像：{carbon_model.name}。{carbon_model.note}",
        "本结果为辅助验证，法定碳汇量以地面实测为准。",
    ]
    if low_conf_total:
        notes.append(
            f"{low_conf_total}/{len(grid_cells)} 个栅格单元特征超出训练域，已标记为低可信外推区，建议人工核查。"
        )

    return ExtrapolationResult(
        cell_count=len(grid_cells), total_area_ha=round(total_area, 3),
        project_mean_agb_mg_ha=round(mean_agb, 2),
        total_agb_mg=round(total_agb, 2), total_carbon_mg=round(total_carbon, 2),
        total_co2e_mg=round(total_co2e, 2),
        carbon_fraction=frac, co2e_factor=round(c2e, 4),
        strata=strata, low_confidence_cells=low_conf_total, notes=notes,
        carbon_model=carbon_model.name, quantity_label=ql,
        extra_carbon_mg=round(total_extra, 2),
    )
