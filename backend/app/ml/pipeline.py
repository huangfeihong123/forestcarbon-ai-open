"""特征管线：标准化 + 特征选择 + 降维（纯 numpy，可序列化）。

对应架构 Training/FeaturePipeline。fit 学习参数并固化，transform 在训练与
推理两端施加同一变换，参数随模型一起落盘，保证训推一致、可复核。

  1. 标准化：z-score（按训练集均值/方差）。
  2. 特征选择：方差阈值，剔除近似常数列（噪声/无信息特征）。
  3. 降维：可选 PCA（numpy SVD），高维大模型 embedding 时压缩。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass(slots=True)
class FeaturePipeline:
    variance_threshold: float = 1e-8
    pca_components: int | None = None
    # fit 后固化的参数
    keep_idx: list[int] = field(default_factory=list)
    mean_: list[float] = field(default_factory=list)
    std_: list[float] = field(default_factory=list)
    pca_mean_: list[float] = field(default_factory=list)
    pca_components_: list[list[float]] = field(default_factory=list)
    feature_names_in: list[str] = field(default_factory=list)
    feature_names_out: list[str] = field(default_factory=list)
    fitted: bool = False

    def fit(self, X: list[list[float]], feature_names: list[str] | None = None) -> FeaturePipeline:
        A = np.asarray(X, dtype="float64")
        if A.ndim != 2 or A.shape[0] == 0:
            self.fitted = True
            return self
        names = feature_names or [f"f{i}" for i in range(A.shape[1])]
        self.feature_names_in = list(names)
        # 1) 方差阈值特征选择
        var = A.var(axis=0)
        self.keep_idx = [int(i) for i in range(A.shape[1]) if var[i] > self.variance_threshold]
        if not self.keep_idx:
            self.keep_idx = list(range(A.shape[1]))
        S = A[:, self.keep_idx]
        kept_names = [names[i] for i in self.keep_idx]
        # 2) 标准化
        self.mean_ = S.mean(axis=0).tolist()
        std = S.std(axis=0)
        std[std < 1e-12] = 1.0
        self.std_ = std.tolist()
        Z = (S - np.asarray(self.mean_)) / np.asarray(self.std_)
        # 3) 可选 PCA
        if self.pca_components and self.pca_components < Z.shape[1] and Z.shape[0] > 1:
            self.pca_mean_ = Z.mean(axis=0).tolist()
            Zc = Z - np.asarray(self.pca_mean_)
            _, _, Vt = np.linalg.svd(Zc, full_matrices=False)
            comp = Vt[: self.pca_components]
            self.pca_components_ = comp.tolist()
            self.feature_names_out = [f"pc{i+1}" for i in range(self.pca_components)]
        else:
            self.feature_names_out = kept_names
        self.fitted = True
        return self

    def transform(self, X: list[list[float]]) -> list[list[float]]:
        A = np.asarray(X, dtype="float64")
        if not self.fitted or A.size == 0:
            return [list(map(float, r)) for r in A]
        S = A[:, self.keep_idx]
        Z = (S - np.asarray(self.mean_)) / np.asarray(self.std_)
        if self.pca_components_:
            Zc = Z - np.asarray(self.pca_mean_)
            Z = Zc @ np.asarray(self.pca_components_).T
        return Z.tolist()

    def fit_transform(self, X, feature_names=None) -> list[list[float]]:
        return self.fit(X, feature_names).transform(X)

    def to_blob(self) -> dict:
        return {k: getattr(self, k) for k in (
            "variance_threshold", "pca_components", "keep_idx", "mean_", "std_",
            "pca_mean_", "pca_components_", "feature_names_in", "feature_names_out", "fitted")}

    @classmethod
    def from_blob(cls, blob: dict) -> FeaturePipeline:
        p = cls()
        for k, v in blob.items():
            setattr(p, k, v)
        return p
