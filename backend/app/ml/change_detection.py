"""变化检测打分（边界卫士与碳眼共用同一底座）。

蓝图 4.1：边界变化"首期优先阈值法 + 随机森林二分类，不先上深度学习"。
本模块即落地：
  - 冷启动（无标签）：阈值法 + 光学/SAR 双轨降级权重（保持原 _score_to_risk 数值）。
  - 有标签（feature 行带 change_label/is_change）：训练随机森林二分类器，
    概率作为 combined_score；sklearn 不可用时自动回退阈值法。
特征来自多源适配层归一后的标准字段，与碳眼引擎同源。
"""

from __future__ import annotations

from dataclasses import dataclass


def threshold_score(optical_change: float, sar_change: float, near_road: bool,
                    optical_coverage: float, planning_status: str = "missing",
                    road_excluded: bool = False) -> float:
    """阈值法综合分（保持与原 _score_to_risk 一致的数值与降级权重）。"""
    if optical_coverage >= 0.35:
        opt_w, sar_w = 0.5, 0.5
    elif optical_coverage >= 0.15:
        opt_w, sar_w = 0.2, 0.8
    else:
        opt_w, sar_w = 0.0, 1.0
    score = optical_change * opt_w + sar_change * sar_w + (0.1 if near_road else 0.0)
    if planning_status == "verified":
        score -= 0.05
    elif planning_status in {"pending", "manual-upload"}:
        score += 0.03
    elif planning_status == "missing":
        score += 0.06
    if near_road and road_excluded:
        score -= 0.08
    elif near_road and not road_excluded:
        score += 0.05
    return max(0.0, min(score, 1.0))


@dataclass(slots=True)
class ChangeScorer:
    """变化打分器：有模型走模型概率，否则走阈值法。"""

    model: object | None = None
    predict_proba=None
    feature_names: list[str] | None = None
    backend: str = "threshold"

    def score(self, features: dict, *, near_road: bool, optical_coverage: float,
              planning_status: str = "missing", road_excluded: bool = False) -> float:
        if self.model is not None and self.feature_names:
            vec = [float(features.get(n, 0.0)) for n in self.feature_names]
            try:
                return float(self.predict_proba(self.model, [vec])[0])
            except Exception as exc:  # noqa: BLE001  模型预测失败 → 降级阈值法，但不静默
                import logging
                logging.getLogger("forestcarbon.change_detection").warning(
                    "变化检测模型预测失败，降级阈值法：%s: %s", type(exc).__name__, str(exc)[:150])
        return threshold_score(
            float(features.get("optical_change", 0.0)),
            float(features.get("sar_change", 0.0)),
            near_road, optical_coverage, planning_status, road_excluded,
        )


def train_change_classifier(X: list[list[float]], labels: list[int],
                            feature_names: list[str]) -> ChangeScorer:
    """有标签时训练 RF 二分类器；sklearn 不可用或样本不足则回退阈值法。"""
    pos = sum(1 for v in labels if v)
    if len(set(labels)) < 2 or pos == 0 or len(labels) < 6:
        return ChangeScorer(backend="threshold")
    try:
        from sklearn.ensemble import RandomForestClassifier

        clf = RandomForestClassifier(n_estimators=200, random_state=42)
        clf.fit(X, labels)

        def proba(m, Xs):
            return [float(p[1]) for p in m.predict_proba(Xs)]

        return ChangeScorer(model=clf, predict_proba=proba,
                            feature_names=feature_names, backend="sklearn-rf")
    except Exception:
        return ChangeScorer(backend="threshold")


def risk_from_score(score: float) -> tuple[str, str, str]:
    """综合分 → (risk_level, reason, recommended_action)。"""
    if score >= 0.75:
        return ("high", "疑似显著变化且 SAR 信号强，需优先现场核查。",
                "优先核查并比对相邻时相影像与道路剔除结果。")
    if score >= 0.45:
        return ("medium", "存在中等强度扰动，建议结合人工判读确认。",
                "上传规划图层或道路矢量后重新复核。")
    return ("low", "变化信号较弱，更适合作为背景监测记录。", "保留为低优先级巡查点。")
