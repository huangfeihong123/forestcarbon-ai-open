"""Training 层 (FeaturePipeline/ModelTrainer) + Inference 层 (Predictor/MC) 测试。"""

from __future__ import annotations

import random

from app.ml.biomass import audit_label_leakage, monte_carlo_intervals, train_biomass_model
from app.ml.pipeline import FeaturePipeline
from app.ml.predictor import Predictor
from app.ml.trainer import ModelTrainer


def _synth(n=40):
    rng = random.Random(3)
    X, y, names = [], [], ["a", "b", "const", "noise"]
    for i in range(n):
        a, b = i / n, (i * 7 % 13) / 13
        X.append([a, b, 1.0, rng.uniform(0, 0.01)])
        y.append(60 + 50 * a + 18 * b)
    return X, y, names


def test_pipeline_drops_constant_column():
    X, y, names = _synth()
    pipe = FeaturePipeline().fit(X, names)
    assert "const" not in pipe.feature_names_out
    assert "a" in pipe.feature_names_out


def test_pipeline_standardizes():
    X, y, names = _synth()
    pipe = FeaturePipeline()
    Z = pipe.fit_transform(X, names)
    # 标准化后每列均值≈0
    import statistics
    col0 = [r[0] for r in Z]
    assert abs(statistics.fmean(col0)) < 1e-6


def test_pipeline_pca_reduces_dim():
    X, y, names = _synth()
    pipe = FeaturePipeline(pca_components=2)
    Z = pipe.fit_transform(X, names)
    assert len(Z[0]) == 2
    assert pipe.feature_names_out == ["pc1", "pc2"]


def test_pipeline_serialization_roundtrip():
    X, y, names = _synth()
    pipe = FeaturePipeline().fit(X, names)
    p2 = FeaturePipeline.from_blob(pipe.to_blob())
    assert p2.transform(X[:3]) == pipe.transform(X[:3])


def test_trainer_end_to_end():
    X, y, names = _synth()
    tb = ModelTrainer(algo="auto").train(X, y, regions=["r"] * len(y), feature_names=names)
    assert tb.result.cv_metrics.rounded().r2 > 0.8
    preds = tb.predict(X[:5])
    assert len(preds) == 5


def test_trainer_blob():
    X, y, names = _synth()
    tb = ModelTrainer().train(X, y, feature_names=names)
    blob = tb.to_blob()
    assert "pipeline" in blob and "model" in blob and "metrics" in blob


def test_monte_carlo_intervals_bracket_mean():
    X, y, _ = _synth()
    iv = monte_carlo_intervals(X, y, X[:4], n_boot=20)
    assert len(iv) == 4
    for d in iv:
        assert d["low"] <= d["mean"] <= d["high"]


def test_predictor_batch_with_uncertainty_and_explanation():
    X, y, names = _synth()
    tb = ModelTrainer().train(X, y, feature_names=names)
    pr = Predictor(bundle=tb).predict(X[:6], X_train=X, y_train=y, feature_names=names)
    assert len(pr.values) == 6
    assert len(pr.intervals) == 6
    assert pr.explanation and "feature" in pr.explanation[0]


def test_audit_label_leakage_flags_near_label_feature():
    # 一列≈label（近似 label 代理），一列纯噪声；只应标记前者
    y = [float(v) for v in range(20)]
    leaky = [v + 0.01 * ((-1) ** i) for i, v in enumerate(y)]  # corr≈1
    noise = [float((i * 7) % 5) for i in range(20)]
    X = [[leaky[i], noise[i]] for i in range(20)]
    flagged = audit_label_leakage(X, y, ["anchor", "noise"])
    assert [d["feature"] for d in flagged] == ["anchor"]
    assert flagged[0]["corr"] >= 0.95
    # 且训练 notes 会显式带出泄漏告警（诚实不隐藏）
    res = train_biomass_model(X, y, feature_names=["anchor", "noise"])
    assert any("泄漏" in n for n in res.notes)
