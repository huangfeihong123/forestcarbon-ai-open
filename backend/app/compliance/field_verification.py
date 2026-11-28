"""外业实地核查方案（对齐验收硬性条件③「配套野外实地核查」——一票否决项）。

国家林草局森林督查 / 卫片执法 + 农田监测国标的强制外业核查规则（本模块把它算成可进报告的方案）：
- **变化图斑 100% 现地核查**：采伐迹地、毁林占地、新增造林、火灾/病虫害、公益林调整等所有异动小班，
  必须全部实地核验（GNSS 定位 + 时间戳照片 + 核查记录表）；执法类项目解译图斑全部现场举证。
- **稳定（无变化）区抽样**：林业稳定林地 ≥8%，山区/林区腹地/地类破碎区 ≥10%；
  农田常规 ≥5%，破碎/复杂种植结构 ≥10%。
- **精度**：混淆矩阵验证，总体分类精度 ≥95% 为合格；面积误差控制在行业允许范围内。
- **附件**：外业核查点位坐标表、带坐标时间戳现场照片、精度验证报告——缺失直接驳回。

**诚实红线**：本工具只能产出**核查方案骨架**（应查多少、抽样比例、点位表/混淆矩阵/照片附件占位），
真实外业照片、点位实测、混淆矩阵数值须由具资质出具主体线下回填；工具留占位不代替，不编命中率/精度。
"""

from __future__ import annotations

ACCURACY_THRESHOLD = 0.95   # 总体分类精度合格线

# 领域 → (稳定区抽样比例, 复杂地形抽样比例)
_STABLE_SAMPLE_RATE = {
    "forestry": (0.08, 0.10),
    "bluecarbon": (0.08, 0.10),   # 林/湿参照林草从严
    "wetland": (0.08, 0.10),
    "cropland": (0.05, 0.10),
    "soil": (0.05, 0.10),
}
_DEFAULT_RATE = (0.08, 0.10)     # 未知领域从严（按林草口径）


def field_check_plan(anomaly_count: int, domain: str | None = None,
                     complex_terrain: bool = False,
                     stable_patch_count: int | None = None) -> dict:
    """按国标算外业核查方案骨架。

    - `anomaly_count`：遥感检出的变化/疑点图斑数 → 100% 现地核查。
    - `domain`：领域，决定稳定区抽样比例。
    - `complex_terrain`：山区/林区腹地/地类破碎 → 用更高抽样比例。
    - `stable_patch_count`：稳定（无变化）图斑总数（未知则只给比例，不给绝对数）。
    """
    key = (domain or "forestry").strip().lower()
    low, high = _STABLE_SAMPLE_RATE.get(key, _DEFAULT_RATE)
    stable_rate = high if complex_terrain else low

    plan: dict = {
        "change_patch_count": int(anomaly_count),
        "change_patch_rule": "变化/疑点图斑 100% 现地核查（GNSS 定位 + 时间戳照片 + 核查记录表）",
        "change_patches_to_verify": int(anomaly_count),   # 100%
        "stable_sample_rate": stable_rate,
        "stable_sample_rate_pct": round(stable_rate * 100, 1),
        "stable_terrain": "复杂地形/破碎区（≥10%）" if complex_terrain else "常规稳定区",
        "accuracy_threshold": ACCURACY_THRESHOLD,
        # —— 以下为工具留占位、须外业回填的附件（缺失则驳回）——
        "confusion_matrix": None,                 # 混淆矩阵（外业回填）
        "overall_accuracy": None,                 # 总体分类精度（外业回填，须 ≥95%）
        "area_error_pct": None,                   # 面积误差（外业回填）
        "gnss_photo_appendix": "待外业回填：带 GNSS 坐标与时间戳的现场照片集",
        "point_table_appendix": "待外业回填：外业核查点位坐标表（CGCS2000）",
        "status": "tool_side_plan_only",          # 仅方案骨架，未含真实外业结果
        "disclaimer": "外业实地核查为验收一票否决项；上列点位表/混淆矩阵/精度/现场照片须由具资质"
                      "出具主体线下完成并回填，缺失直接驳回。本工具仅生成核查方案骨架，不代替外业。",
    }
    if stable_patch_count is not None:
        import math
        plan["stable_patch_count"] = int(stable_patch_count)
        plan["stable_patches_to_verify"] = int(math.ceil(stable_patch_count * stable_rate))
    return plan
