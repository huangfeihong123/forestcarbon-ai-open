"""统一模型训练器（架构 Training/ModelTrainer）。

把 FeaturePipeline + 模型 + 全套验证封装成一个接口，供两个产品共用：
  ModelTrainer(algo="auto").train(X, y, regions, feature_names) -> TrainedBundle

algo ∈ {auto, catboost, xgboost, rf, gbr, ridge}，按可用性自动降级。
产物 TrainedBundle 含：拟合好的 pipeline + model + 验证指标，可整体序列化，
随 ModelRegistry 落盘，推理端 from_blob 还原，训推一致。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.ml.biomass import (
    BiomassModel,
    BiomassResult,
    _make_regressor,
    train_biomass_model,
)
from app.ml.pipeline import FeaturePipeline


@dataclass(slots=True)
class TrainedBundle:
    pipeline: FeaturePipeline
    model: BiomassModel
    result: BiomassResult
    algo: str

    def predict(self, X_raw: list[list[float]]) -> list[float]:
        """端到端预测：原始特征 → pipeline 变换 → 模型预测。"""
        return self.model.predict(self.pipeline.transform(X_raw))

    def to_blob(self) -> dict:
        return {"pipeline": self.pipeline.to_blob(),
                "model": self.model.to_blob(),
                "algo": self.algo,
                "metrics": self.result.to_dict()}


class ModelTrainer:
    """统一训练入口。algo 选择底层算法，auto 按可用性降级。"""

    def __init__(self, algo: str = "auto", *, variance_threshold: float = 1e-8,
                 pca_components: int | None = None) -> None:
        self.algo = algo
        self.variance_threshold = variance_threshold
        self.pca_components = pca_components

    @property
    def backend(self) -> str:
        return _make_regressor(self.algo)[2]

    def train(self, X: list[list[float]], y: list[float], *,
              regions: list[str] | None = None,
              feature_backend: str = "handcrafted",
              feature_names: list[str] | None = None) -> TrainedBundle:
        # 1) 特征管线：标准化 + 选择 + 可选降维
        pipe = FeaturePipeline(variance_threshold=self.variance_threshold,
                               pca_components=self.pca_components)
        Xt = pipe.fit_transform(X, feature_names)
        out_names = pipe.feature_names_out
        # 2) 验证指标（K 折 / 跨区留一 / bootstrap CI）
        result = train_biomass_model(Xt, y, regions=regions,
                                     feature_backend=feature_backend, feature_names=out_names)
        # 3) 拟合可复用全量模型
        model = BiomassModel.fit(Xt, y, out_names)
        return TrainedBundle(pipeline=pipe, model=model, result=result, algo=self.backend)
