"""推理引擎（架构 Inference/Predictor）。

统一推理入口：按区域/场景自动选模型 → 批量预测 → 附蒙特卡洛不确定性
与 SHAP/置换重要性解释。训练与推理共用 FeaturePipeline，保证一致。

  Predictor.from_registry(eco_region, scenario) → 复用飞轮已注册模型
  Predictor(bundle)                            → 直接用刚训练的 TrainedBundle
  .predict(X_raw)                              → [{value, mc_low, mc_high}]
"""

from __future__ import annotations

from dataclasses import dataclass

from app.ml import registry
from app.ml.biomass import feature_importance, monte_carlo_intervals
from app.ml.trainer import TrainedBundle


@dataclass(slots=True)
class PredictionResult:
    values: list[float]
    intervals: list[dict]            # 逐样本蒙特卡洛区间 {mean, low, high}
    model_version: str | None
    backend: str
    explanation: list[dict]          # 变量重要性


class Predictor:
    """自动选模型 + 批量预测 + 不确定性 + 解释。"""

    def __init__(self, bundle: TrainedBundle | None = None,
                 model=None, pipeline=None, model_version: str | None = None) -> None:
        if bundle is not None:
            self._model = bundle.model
            self._pipe = bundle.pipeline
            self._version = None
            self._backend = bundle.algo
        else:
            self._model = model
            self._pipe = pipeline
            self._version = model_version
            self._backend = getattr(model, "backend", "unknown")

    @classmethod
    def from_registry(cls, eco_region: str, scenario: str = "carbon") -> Predictor | None:
        """按区域/场景自动选取飞轮中最新可复用模型。"""
        rec = registry.get_latest_model_record(eco_region, scenario)
        model = registry.load_reusable_model(eco_region, scenario)
        if model is None:
            return None
        return cls(model=model, pipeline=None,
                   model_version=rec.get("version") if rec else None)

    def predict(self, X_raw: list[list[float]], *,
                X_train: list[list[float]] | None = None,
                y_train: list[float] | None = None,
                feature_names: list[str] | None = None) -> PredictionResult:
        Xp = self._pipe.transform(X_raw) if self._pipe is not None else X_raw
        values = [max(0.0, v) for v in self._model.predict(Xp)]
        intervals, expl = [], []
        if X_train is not None and y_train is not None:
            Xt = self._pipe.transform(X_train) if self._pipe is not None else X_train
            intervals = monte_carlo_intervals(Xt, y_train, Xp)
            names = (self._pipe.feature_names_out if self._pipe is not None
                     else (feature_names or [])) or [f"f{i}" for i in range(len(Xt[0]) if Xt else 0)]
            expl = feature_importance(Xt, y_train, names)
        return PredictionResult(values=values, intervals=intervals,
                                model_version=self._version, backend=self._backend,
                                explanation=expl)
