"""试点量化引擎：把"遥感辅助靶向核查"的价值算成可对外讲的 ROI 指标。

诚实红线（对齐 docs/试点方案与ROI案例模板.md）：
  - **工具侧指标**（疑点数/风险/SAR 置信/靶向面积/理论人天）**始终是真值**——从 RS 证据直接算。
  - **验证指标**（命中率/漏检率/省人天/周期压缩/成本节省/ROI）**须真实平行跑地面数据**才成立；
    未提供地面真值/成本基线时，返回 status="pending_field" 占位，**绝不编造命中率**。
  - 成本模型里的单价/每疑点人天是**示意默认值**，可配置；对外用真项目实测替换。

用法见 scripts/pilot_quantify.py。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

# 对外可讲的成功门槛（模板既定）
THRESHOLD_PERSON_DAY_SAVING = 0.40   # 现场人天节省 ≥40%
THRESHOLD_HIT_RATE = 0.70            # 疑点命中率 ≥70%


@dataclass(slots=True)
class CostModel:
    """现场核查成本模型。A(传统全面踏查) 为真值待采；B(工具靶向) 由疑点数推。

    单价/每疑点人天为**示意默认**，须用真项目实测替换（可配置）。
    """

    project_area_ha: float
    manual_field_person_days: float | None = None   # A：传统全面踏查人天（真值待采）
    manual_cycle_days: float | None = None           # A：传统周期（天，真值待采）
    person_day_cost_yuan: float = 2000.0             # 现场人天单价（人力+差旅，示意）
    field_days_per_anomaly: float = 0.5              # B：每疑点现场核实人天（示意）
    base_mobilization_days: float = 2.0              # B：进场固定人天（示意）
    tool_cost_yuan: float | None = None              # 工具单项目成本（算 ROI 倍数用，可选）


@dataclass(slots=True)
class GroundTruth:
    """地面平行跑真值（DOE 现场核实后回填）。未提供则验证指标为占位。

    - `confirmed_ids`：现场证实为真问题的疑点 id 集合。
    - `flagged_ids`：工具标出的全部疑点 id（算命中率分母；缺省用 RS 证据里的全部）。
    - `missed_count`：现场发现但工具**未标**的问题数（算漏检率，诚实必报）。
    """

    confirmed_ids: list[str] = field(default_factory=list)
    flagged_ids: list[str] = field(default_factory=list)
    missed_count: int = 0
    provided: bool = False


def load_pilot_inputs(dataset_dir) -> tuple[CostModel | None, GroundTruth | None]:
    """从数据集目录读试点输入（脚本/端点共用）：
      pilot_config.json     → CostModel（+ missed_count）
      pilot_ground_truth.csv → GroundTruth（anomaly_id,confirmed）
    两者缺则返回 (None/成本, None)，据此走工具侧占位。`dataset_dir` 为 pathlib.Path。
    """
    import csv as _csv
    import json as _json

    cfg_p = dataset_dir / "pilot_config.json"
    gt_p = dataset_dir / "pilot_ground_truth.csv"
    cost = gt = None
    missed = 0
    if cfg_p.is_file():
        cfg = _json.loads(cfg_p.read_text(encoding="utf-8"))
        fields = set(CostModel.__dataclass_fields__)
        cost = CostModel(**{k: v for k, v in cfg.items() if k in fields})
        missed = int(cfg.get("missed_count", 0))
    if gt_p.is_file():
        confirmed, flagged = [], []
        for r in _csv.DictReader(gt_p.open(encoding="utf-8")):
            flagged.append(r["anomaly_id"])
            if str(r.get("confirmed", "")).strip() in ("1", "true", "True", "yes"):
                confirmed.append(r["anomaly_id"])
        gt = GroundTruth(confirmed_ids=confirmed, flagged_ids=flagged,
                         missed_count=missed, provided=True)
    return cost, gt


def _anomaly_area_ha(anomalies: list[dict], scale_m: float) -> float:
    """疑点栅格框面积之和（ha）；px 框 × 像元地面尺度。工具侧真值（栅格足迹上界）。"""
    px_area = 0
    for a in anomalies:
        box = a.get("px")
        if box and len(box) == 4:
            px_area += max(0, box[2] - box[0]) * max(0, box[3] - box[1])
    return round(px_area * (scale_m ** 2) / 10000.0, 2)


def _pct(x: float | None) -> float | None:
    return None if x is None else round(x * 100, 1)


@dataclass(slots=True)
class PilotMetrics:
    # —— 工具侧（真值，从 RS 证据直接算）——
    n_anomaly: int
    risk_breakdown: dict           # {high, medium, low}
    confidence_breakdown: dict     # {sar_corroborated, optical_only, na}
    targeted_area_ha: float
    boundary_area_ha: float | None
    targeting_ratio_pct: float | None       # 靶向收窄率 = 疑点足迹/项目边界
    rs_assisted_person_days: float          # B：工具靶向估算人天（据成本模型假设）
    # —— 验证指标（需地面真值/成本；否则 pending）——
    validated: bool
    hit_rate_pct: float | None = None          # 命中率 precision
    miss_rate_pct: float | None = None         # 漏检率 = 1 - recall
    recall_pct: float | None = None
    manual_person_days: float | None = None
    person_days_saved: float | None = None
    person_day_saving_pct: float | None = None
    cost_saved_yuan: float | None = None
    cycle_compression_pct: float | None = None
    roi_multiple: float | None = None
    # —— 门槛达成判定（仅在验证指标可算时）——
    meets_saving_threshold: bool | None = None
    meets_hit_threshold: bool | None = None
    status: str = "tool_side_only"             # tool_side_only | validated
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def compute_pilot_metrics(rs_payload: dict,
                          cost_model: CostModel | None = None,
                          ground_truth: GroundTruth | None = None) -> PilotMetrics:
    """rs_payload：rs_evidence 缓存 dict（含 anomalies + stats）。

    只传 rs_payload → 工具侧指标 + 理论靶向人天（成本模型给假设时）。
    传 ground_truth(provided=True) + cost_model(含 A 基线) → 补齐验证指标。
    """
    anomalies = rs_payload.get("anomalies", []) or []
    stats = rs_payload.get("stats", {}) or {}
    scale_m = float(stats.get("scale_m", 30) or 30)

    risk = {"high": 0, "medium": 0, "low": 0}
    conf = {"sar_corroborated": 0, "optical_only": 0, "na": 0}
    for a in anomalies:
        risk[a.get("risk_level", "medium")] = risk.get(a.get("risk_level", "medium"), 0) + 1
        c = a.get("confidence")
        if c == "high":
            conf["sar_corroborated"] += 1
        elif c == "optical_only":
            conf["optical_only"] += 1
        else:
            conf["na"] += 1

    n = len(anomalies)
    targeted_area = _anomaly_area_ha(anomalies, scale_m)
    boundary_area = stats.get("boundary_area_ha")
    # 面积靶向率只在疑点足迹 < 边界时有意义；疑点栅格框在影像 bbox 空间，
    # 与项目边界多边形非同一量纲，密集/小项目会 >100%（假象）→ 此时不报面积率，
    # 靶向价值改以【疑点点位数 N】计（现场按 N 个 GNSS 点靶向，替代全域踏查）。
    ratio_meaningful = bool(boundary_area) and targeted_area <= boundary_area
    targeting_ratio = _pct(targeted_area / boundary_area) if ratio_meaningful else None

    cm = cost_model
    rs_days = None
    if cm is not None:
        rs_days = round(cm.base_mobilization_days + n * cm.field_days_per_anomaly, 2)

    notes = [
        "工具侧指标（疑点/风险/SAR 置信/靶向面积）为 RS 证据真值；"
        "验证指标须真实地面平行跑数据，未回填前为占位，勿对外当结论。",
    ]
    if boundary_area and not ratio_meaningful:
        notes.append(
            f"面积靶向率不适用（疑点栅格足迹在影像 bbox 空间，与项目边界非同域）；"
            f"靶向价值以疑点点位数计：现场按 {n} 个 GNSS 点靶向核实，替代全域踏查。"
        )
    if conf["optical_only"]:
        notes.append(
            f"SAR 佐证提示：{conf['optical_only']} 处疑点仅光学下降、无 SAR 佐证，"
            "疑似潮汐/物候假阳——现场核实前不应计入'真问题'。"
        )

    m = PilotMetrics(
        n_anomaly=n, risk_breakdown=risk, confidence_breakdown=conf,
        targeted_area_ha=targeted_area, boundary_area_ha=boundary_area,
        targeting_ratio_pct=targeting_ratio, rs_assisted_person_days=rs_days or 0.0,
        validated=False, notes=notes,
    )

    gt = ground_truth
    if gt is None or not gt.provided or cm is None:
        m.status = "tool_side_only"
        m.notes.append("未提供地面真值/成本基线：仅输出工具侧靶向指标；命中率/省人天/ROI 待真实平行跑。")
        return m

    # —— 验证指标（有真值）——
    flagged = set(gt.flagged_ids) or {a.get("anomaly_id") for a in anomalies}
    n_flagged = len(flagged)
    confirmed = len(set(gt.confirmed_ids) & flagged)
    hit_rate = (confirmed / n_flagged) if n_flagged else None
    denom_recall = confirmed + gt.missed_count
    recall = (confirmed / denom_recall) if denom_recall else None
    miss_rate = (gt.missed_count / denom_recall) if denom_recall else None

    m.hit_rate_pct = _pct(hit_rate)
    m.recall_pct = _pct(recall)
    m.miss_rate_pct = _pct(miss_rate)

    if cm.manual_field_person_days:
        saved = cm.manual_field_person_days - (rs_days or 0.0)
        m.manual_person_days = cm.manual_field_person_days
        m.person_days_saved = round(saved, 2)
        m.person_day_saving_pct = _pct(saved / cm.manual_field_person_days)
        m.cost_saved_yuan = round(saved * cm.person_day_cost_yuan, 2)
        if cm.tool_cost_yuan:
            m.roi_multiple = round((saved * cm.person_day_cost_yuan) / cm.tool_cost_yuan, 2)
    if cm.manual_cycle_days:
        # RS 靶向周期近似 = 靶向人天（单人计），示意
        rs_cycle = rs_days or 0.0
        m.cycle_compression_pct = _pct((cm.manual_cycle_days - rs_cycle) / cm.manual_cycle_days)

    if m.person_day_saving_pct is not None:
        m.meets_saving_threshold = m.person_day_saving_pct >= THRESHOLD_PERSON_DAY_SAVING * 100
    if m.hit_rate_pct is not None:
        m.meets_hit_threshold = m.hit_rate_pct >= THRESHOLD_HIT_RATE * 100

    m.validated = True
    m.status = "validated"
    m.notes.append(
        f"验证指标基于地面真值：命中 {confirmed}/{n_flagged}、漏检 {gt.missed_count}。"
        "漏检率为诚实必报指标，人工兜底不可省。"
    )
    return m
