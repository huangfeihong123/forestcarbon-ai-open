"""试点量化引擎单元测试：工具侧真值 + 验证指标(需真值) + 诚实占位。"""

from app.services.pilot_metrics import (
    CostModel,
    GroundTruth,
    compute_pilot_metrics,
)

_RS = {
    "anomalies": [
        {"anomaly_id": "RS-1", "risk_level": "high", "confidence": "high",
         "px": [0, 0, 30, 30]},
        {"anomaly_id": "RS-2", "risk_level": "medium", "confidence": "optical_only",
         "px": [10, 10, 40, 40]},
        {"anomaly_id": "RS-3", "risk_level": "medium", "confidence": "optical_only",
         "px": [0, 0, 30, 30]},
    ],
    "stats": {"scale_m": 30, "boundary_area_ha": 348.63, "n_anomaly": 3},
}


def test_tool_side_metrics_are_real_without_ground_truth():
    m = compute_pilot_metrics(_RS)
    assert m.status == "tool_side_only" and m.validated is False
    assert m.n_anomaly == 3
    assert m.risk_breakdown == {"high": 1, "medium": 2, "low": 0}
    assert m.confidence_breakdown == {"sar_corroborated": 1, "optical_only": 2, "na": 0}
    assert m.targeted_area_ha > 0
    assert m.targeting_ratio_pct is not None
    # 无真值 → 命中率/省人天必须为 None（绝不编造）
    assert m.hit_rate_pct is None and m.person_days_saved is None and m.roi_multiple is None


def test_optical_only_false_positive_warning_present():
    m = compute_pilot_metrics(_RS)
    assert any("潮汐/物候" in n for n in m.notes)


def test_rs_person_days_from_cost_model_assumption():
    cm = CostModel(project_area_ha=348.63, field_days_per_anomaly=0.5, base_mobilization_days=2.0)
    m = compute_pilot_metrics(_RS, cost_model=cm)
    # 仍无地面真值 → tool_side_only，但靶向人天可估
    assert m.status == "tool_side_only"
    assert m.rs_assisted_person_days == 2.0 + 3 * 0.5


def test_validated_metrics_with_ground_truth_and_costs():
    cm = CostModel(project_area_ha=348.63, manual_field_person_days=20.0,
                   manual_cycle_days=30.0, person_day_cost_yuan=2000.0,
                   field_days_per_anomaly=0.5, base_mobilization_days=2.0,
                   tool_cost_yuan=10000.0)
    gt = GroundTruth(confirmed_ids=["RS-1", "RS-2"], flagged_ids=["RS-1", "RS-2", "RS-3"],
                     missed_count=1, provided=True)
    m = compute_pilot_metrics(_RS, cost_model=cm, ground_truth=gt)
    assert m.validated and m.status == "validated"
    # 命中 2/3 ≈ 66.7%；漏检 1/(2+1) ≈ 33.3%；召回 2/3
    assert m.hit_rate_pct == 66.7
    assert m.miss_rate_pct == 33.3
    assert m.recall_pct == 66.7
    # 省人天：20 - (2 + 3*0.5)=16.5 → 82.5%
    assert m.person_days_saved == 16.5
    assert m.person_day_saving_pct == 82.5
    assert m.cost_saved_yuan == 16.5 * 2000
    assert m.roi_multiple == round(16.5 * 2000 / 10000, 2)
    # 门槛：省人天 82.5%≥40% 达标；命中 66.7%<70% 未达标（诚实反映）
    assert m.meets_saving_threshold is True
    assert m.meets_hit_threshold is False


def test_ground_truth_without_costs_still_pending_person_days():
    gt = GroundTruth(confirmed_ids=["RS-1"], flagged_ids=["RS-1", "RS-2", "RS-3"],
                     missed_count=0, provided=True)
    # cost_model=None → 无法算省人天/ROI，但也没 ground truth+cost 组合 → tool_side_only
    m = compute_pilot_metrics(_RS, ground_truth=gt)
    assert m.status == "tool_side_only"
    assert m.person_days_saved is None
