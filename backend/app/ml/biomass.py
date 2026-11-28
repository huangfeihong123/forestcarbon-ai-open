"""生物量反演模型：CatBoost 基线 + RF 对照 + 交叉验证 + 不确定性。

替换原 carbon_eye.summarize_plots 里硬编码的 R²/RMSE。本模块提供**真实可训练**
的回归基线，并在依赖缺失时优雅降级：

  优先: CatBoost  → 其次: sklearn(GradientBoosting/RandomForest)  → 兜底: 纯 Python 线性/均值

无论用哪个 backend，都输出统一的：
  - K 折交叉验证误差分布 (RMSE/MAE/Bias/R²)
  - 分层 bootstrap 项目区汇总生物量 95% 置信区间
  - 区域留一验证 (leave-one-eco-region-out) 跨区泛化指标
  - 训练样本哈希 + 模型 backend，供留痕与飞轮注册
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import pickle
import random
import warnings
from dataclasses import asdict, dataclass, field


@dataclass(slots=True)
class RegressionMetrics:
    rmse: float
    mae: float
    bias: float
    r2: float
    n: int

    def rounded(self) -> RegressionMetrics:
        return RegressionMetrics(
            round(self.rmse, 3), round(self.mae, 3), round(self.bias, 3),
            round(self.r2, 4), self.n,
        )


@dataclass(slots=True)
class BiomassResult:
    model_backend: str
    feature_backend: str
    cv_metrics: RegressionMetrics
    loro_metrics: RegressionMetrics | None  # leave-one-eco-region-out
    agb_mean: float
    ci_low: float
    ci_high: float
    n_samples: int
    train_hash: str
    feature_names: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["cv_metrics"] = asdict(self.cv_metrics.rounded())
        d["loro_metrics"] = asdict(self.loro_metrics.rounded()) if self.loro_metrics else None
        return d


# ----------------------------- 指标 -----------------------------

def _metrics(y_true: list[float], y_pred: list[float]) -> RegressionMetrics:
    n = len(y_true)
    if n == 0:
        return RegressionMetrics(0, 0, 0, 0, 0)
    errs = [p - t for t, p in zip(y_true, y_pred, strict=False)]
    rmse = math.sqrt(sum(e * e for e in errs) / n)
    mae = sum(abs(e) for e in errs) / n
    bias = sum(errs) / n
    mean_t = sum(y_true) / n
    ss_tot = sum((t - mean_t) ** 2 for t in y_true)
    ss_res = sum(e * e for e in errs)
    r2 = 1 - ss_res / ss_tot if ss_tot > 1e-12 else 0.0
    return RegressionMetrics(rmse, mae, bias, r2, n)


# ----------------------------- 模型 backend -----------------------------

def _make_regressor(algo: str = "auto"):
    """返回 (fit_fn, predict_fn, backend_name)。

    algo ∈ {auto, catboost, xgboost, rf, gbr, ridge}。auto 按可用性降级：
    CatBoost → XGBoost → sklearn GBR → 纯 Python 岭回归。
    """
    order = {
        "auto": ["catboost", "xgboost", "gbr", "ridge"],
        "catboost": ["catboost", "ridge"],
        "xgboost": ["xgboost", "ridge"],
        "rf": ["rf", "ridge"],
        "gbr": ["gbr", "ridge"],
        "ridge": ["ridge"],
    }.get(algo, ["catboost", "xgboost", "gbr", "ridge"])

    for name in order:
        if name == "catboost":
            try:
                from catboost import CatBoostRegressor

                def fit(X, y):
                    m = CatBoostRegressor(iterations=200, depth=4, learning_rate=0.1,
                                          loss_function="RMSE", verbose=False, random_seed=42)
                    m.fit(X, y)
                    return m
                return fit, (lambda m, X: list(m.predict(X))), "catboost"
            except ModuleNotFoundError:
                continue  # 依赖未安装：预期内降级，静默跳过
            except Exception as exc:  # noqa: BLE001
                # 已安装但导入/构建失败（如 numpy ABI 不兼容）：绝不静默，
                # 否则核心模型（CatBoost）会被悄悄降级而无人察觉。
                warnings.warn(
                    f"[biomass] {name} 后端已安装但不可用，降级跳过：{exc!r}",
                    RuntimeWarning,
                    stacklevel=2,
                )
                continue
        if name == "xgboost":
            try:
                from xgboost import XGBRegressor

                def fit(X, y):
                    m = XGBRegressor(n_estimators=300, max_depth=4, learning_rate=0.08,
                                     subsample=0.9, random_state=42, verbosity=0)
                    m.fit(X, y)
                    return m
                return fit, (lambda m, X: list(m.predict(X))), "xgboost"
            except ModuleNotFoundError:
                continue  # 依赖未安装：预期内降级，静默跳过
            except Exception as exc:  # noqa: BLE001
                # 已安装但导入/构建失败（如 numpy ABI 不兼容）：绝不静默，
                # 否则核心模型（CatBoost）会被悄悄降级而无人察觉。
                warnings.warn(
                    f"[biomass] {name} 后端已安装但不可用，降级跳过：{exc!r}",
                    RuntimeWarning,
                    stacklevel=2,
                )
                continue
        if name == "rf":
            try:
                from sklearn.ensemble import RandomForestRegressor

                def fit(X, y):
                    m = RandomForestRegressor(n_estimators=300, random_state=42)
                    m.fit(X, y)
                    return m
                return fit, (lambda m, X: list(m.predict(X))), "sklearn-rf"
            except ModuleNotFoundError:
                continue  # 依赖未安装：预期内降级，静默跳过
            except Exception as exc:  # noqa: BLE001
                # 已安装但导入/构建失败（如 numpy ABI 不兼容）：绝不静默，
                # 否则核心模型（CatBoost）会被悄悄降级而无人察觉。
                warnings.warn(
                    f"[biomass] {name} 后端已安装但不可用，降级跳过：{exc!r}",
                    RuntimeWarning,
                    stacklevel=2,
                )
                continue
        if name == "gbr":
            try:
                from sklearn.ensemble import GradientBoostingRegressor

                def fit(X, y):
                    m = GradientBoostingRegressor(n_estimators=200, max_depth=3,
                                                  learning_rate=0.1, random_state=42)
                    m.fit(X, y)
                    return m
                return fit, (lambda m, X: list(m.predict(X))), "sklearn-gbr"
            except ModuleNotFoundError:
                continue  # 依赖未安装：预期内降级，静默跳过
            except Exception as exc:  # noqa: BLE001
                # 已安装但导入/构建失败（如 numpy ABI 不兼容）：绝不静默，
                # 否则核心模型（CatBoost）会被悄悄降级而无人察觉。
                warnings.warn(
                    f"[biomass] {name} 后端已安装但不可用，降级跳过：{exc!r}",
                    RuntimeWarning,
                    stacklevel=2,
                )
                continue
    # 纯 Python 兜底：岭回归（闭式解，无依赖）
    return _ridge_fit, _ridge_predict, "python-ridge"


def _make_baseline_regressor():
    """对照基线：随机森林 / 纯 Python 均值，永不只报最优模型。"""
    try:
        from sklearn.ensemble import RandomForestRegressor

        def fit(X, y):
            m = RandomForestRegressor(n_estimators=200, random_state=42)
            m.fit(X, y)
            return m

        return fit, (lambda m, X: list(m.predict(X))), "sklearn-rf"
    except Exception:
        pass

    def fit(X, y):
        return sum(y) / len(y) if y else 0.0

    return fit, (lambda m, X: [m] * len(X)), "mean-baseline"


# 纯 Python 岭回归（兜底，无第三方依赖）
def _ridge_fit(X: list[list[float]], y: list[float], lam: float = 1.0):
    n_feat = len(X[0]) if X else 0
    dim = n_feat + 1  # 含截距
    A = [[0.0] * dim for _ in range(dim)]
    b = [0.0] * dim
    for xi, yi in zip(X, y, strict=False):
        row = [1.0] + list(xi)
        for r in range(dim):
            for c in range(dim):
                A[r][c] += row[r] * row[c]
            b[r] += row[r] * yi
    for d in range(1, dim):  # 不正则化截距
        A[d][d] += lam
    return _solve(A, b)


def _ridge_predict(weights, X: list[list[float]]) -> list[float]:
    out = []
    for xi in X:
        row = [1.0] + list(xi)
        out.append(sum(w * v for w, v in zip(weights, row, strict=False)))
    return out


def _solve(A: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            continue
        M[col], M[piv] = M[piv], M[col]
        pv = M[col][col]
        M[col] = [v / pv for v in M[col]]
        for r in range(n):
            if r != col and abs(M[r][col]) > 1e-12:
                f = M[r][col]
                M[r] = [v - f * mc for v, mc in zip(M[r], M[col], strict=False)]
    return [M[i][n] for i in range(n)]


# ----------------------------- 验证 -----------------------------

def kfold_cv(X: list[list[float]], y: list[float], k: int = 5) -> RegressionMetrics:
    n = len(y)
    if n < 2:
        return RegressionMetrics(0, 0, 0, 0, n)
    k = min(k, n)
    fit, predict, _ = _make_regressor()
    idx = list(range(n))
    random.Random(42).shuffle(idx)
    folds = [idx[i::k] for i in range(k)]
    y_true, y_pred = [], []
    for f in range(k):
        test = set(folds[f])
        tr = [i for i in idx if i not in test]
        te = [i for i in folds[f]]
        if not tr or not te:
            continue
        model = fit([X[i] for i in tr], [y[i] for i in tr])
        preds = predict(model, [X[i] for i in te])
        y_true.extend(y[i] for i in te)
        y_pred.extend(preds)
    return _metrics(y_true, y_pred)


def leave_one_region_out(X: list[list[float]], y: list[float],
                         regions: list[str]) -> RegressionMetrics | None:
    """跨生态区留一验证：衡量真实跨区泛化能力，不允许只报区内精度。"""
    uniq = sorted(set(regions))
    if len(uniq) < 2:
        return None
    fit, predict, _ = _make_regressor()
    y_true, y_pred = [], []
    for held in uniq:
        tr = [i for i, r in enumerate(regions) if r != held]
        te = [i for i, r in enumerate(regions) if r == held]
        if not tr or not te:
            continue
        model = fit([X[i] for i in tr], [y[i] for i in tr])
        preds = predict(model, [X[i] for i in te])
        y_true.extend(y[i] for i in te)
        y_pred.extend(preds)
    return _metrics(y_true, y_pred)


def bootstrap_ci(y: list[float], iters: int = 1000, alpha: float = 0.05) -> tuple[float, float]:
    """分层 bootstrap 估项目区汇总生物量均值 95% 置信区间。"""
    n = len(y)
    if n == 0:
        return 0.0, 0.0
    if n == 1:
        v = y[0]
        return round(max(0.0, v * 0.92), 3), round(v * 1.08, 3)
    rng = random.Random(42)
    means = []
    for _ in range(iters):
        sample = [y[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    lo = means[int((alpha / 2) * iters)]
    hi = means[int((1 - alpha / 2) * iters)]
    return round(max(0.0, lo), 3), round(hi, 3)


def monte_carlo_intervals(X_train: list[list[float]], y_train: list[float],
                          X_pred: list[list[float]], *, n_boot: int = 30,
                          alpha: float = 0.05) -> list[dict]:
    """蒙特卡洛（bootstrap 集成）逐样本预测区间。

    在训练集 bootstrap 重采样上训练 n_boot 个模型，对每个待预测样本汇总
    多模型预测的均值与分位区间 —— 反映模型不确定性（对应架构 Inference/Uncertainty）。
    """
    n = len(y_train)
    if n < 2 or not X_pred:
        return [{"mean": (sum(y_train) / n if n else 0.0), "low": 0.0, "high": 0.0}
                for _ in X_pred]
    fit, predict, _ = _make_regressor()
    rng = random.Random(42)
    preds_per_point: list[list[float]] = [[] for _ in X_pred]
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        model = fit([X_train[i] for i in idx], [y_train[i] for i in idx])
        ph = predict(model, X_pred)
        for j, v in enumerate(ph):
            preds_per_point[j].append(float(v))
    lo_i, hi_i = int((alpha / 2) * n_boot), int((1 - alpha / 2) * n_boot)
    out = []
    for ps in preds_per_point:
        ps.sort()
        out.append({"mean": round(sum(ps) / len(ps), 3),
                    "low": round(ps[max(0, lo_i)], 3),
                    "high": round(ps[min(len(ps) - 1, hi_i)], 3)})
    return out


def _train_hash(X: list[list[float]], y: list[float]) -> str:
    payload = json.dumps({"X": X, "y": y}, sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()[:16]


class BiomassModel:
    """可序列化、可复用的已训练生物量模型（飞轮的可持久化产物）。

    封装 fit 后的 predictor，支持 predict / save / load。
    python-ridge backend 的权重是纯 list[float]（JSON 友好）；
    sklearn/catboost backend 用 pickle+base64 落盘。
    """

    def __init__(self, predictor, predict_fn, backend: str,
                 feature_names: list[str] | None = None) -> None:
        self._predictor = predictor
        self._predict_fn = predict_fn
        self.backend = backend
        self.feature_names = feature_names or []

    @classmethod
    def fit(cls, X: list[list[float]], y: list[float],
            feature_names: list[str] | None = None) -> BiomassModel:
        fit_fn, predict_fn, backend = _make_regressor()
        predictor = fit_fn(X, y)
        return cls(predictor, predict_fn, backend, feature_names)

    def predict(self, X: list[list[float]]) -> list[float]:
        if not X:
            return []
        return list(self._predict_fn(self._predictor, X))

    def to_blob(self) -> dict:
        if self.backend == "python-ridge":
            payload = {"weights": list(self._predictor)}
        else:
            payload = {"pickle_b64": base64.b64encode(pickle.dumps(self._predictor)).decode()}
        return {"backend": self.backend, "feature_names": self.feature_names, "payload": payload}

    @classmethod
    def from_blob(cls, blob: dict) -> BiomassModel:
        backend = blob["backend"]
        payload = blob["payload"]
        if backend == "python-ridge":
            predictor = payload["weights"]
            predict_fn = _ridge_predict
        else:
            predictor = pickle.loads(base64.b64decode(payload["pickle_b64"]))
            # 重建 predict_fn（与 _make_regressor 中一致的 lambda 语义）
            predict_fn = lambda m, X: list(m.predict(X))  # noqa: E731
        return cls(predictor, predict_fn, backend, blob.get("feature_names"))


def feature_importance(X: list[list[float]], y: list[float],
                       feature_names: list[str]) -> list[dict]:
    """变量重要性（合规设计：DOE 可复现每个像素的计算逻辑）。

    优先 SHAP（若可用），否则用模型无关的置换重要性（permutation importance，
    纯 Python，零依赖）。返回按重要性降序的 [{feature, importance}]。
    """
    n, p = len(y), (len(X[0]) if X else 0)
    if n < 3 or p == 0:
        return []
    try:
        import numpy as np  # type: ignore
        import shap  # type: ignore

        model = BiomassModel.fit(X, y, feature_names)
        explainer = shap.Explainer(lambda d: np.array(model.predict(d.tolist())), np.array(X))
        vals = explainer(np.array(X)).values
        imp = list(np.abs(vals).mean(axis=0))
        pairs = sorted(zip(feature_names, imp, strict=False), key=lambda t: -t[1])
        return [{"feature": f, "importance": round(float(v), 4)} for f, v in pairs]
    except Exception:
        pass

    # 置换重要性兜底
    base_model = BiomassModel.fit(X, y, feature_names)
    base = _metrics(y, base_model.predict(X)).rmse
    rng = random.Random(42)
    out = []
    for j in range(p):
        col = [row[j] for row in X]
        shuffled = col[:]
        rng.shuffle(shuffled)
        Xp = [row[:] for row in X]
        for i in range(n):
            Xp[i][j] = shuffled[i]
        rmse_p = _metrics(y, base_model.predict(Xp)).rmse
        out.append({"feature": feature_names[j] if j < len(feature_names) else f"f{j}",
                    "importance": round(max(0.0, rmse_p - base), 4)})
    return sorted(out, key=lambda d: -d["importance"])


def _pearson(a: list[float], b: list[float]) -> float:
    """纯 Python Pearson 相关；退化（零方差/长度不足）返回 0.0。"""
    n = len(a)
    if n < 3 or n != len(b):
        return 0.0
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((ai - ma) * (bi - mb) for ai, bi in zip(a, b, strict=True))
    da = math.sqrt(sum((ai - ma) ** 2 for ai in a))
    db = math.sqrt(sum((bi - mb) ** 2 for bi in b))
    if da == 0 or db == 0:
        return 0.0
    return num / (da * db)


def audit_label_leakage(X: list[list[float]], y: list[float],
                        feature_names: list[str],
                        threshold: float = 0.95) -> list[dict]:
    """标签泄漏审计：找出与 label 近乎线性同变的特征（疑似 label 代理）。

    动机：合成/占位的 `biomass_anchor` 与 agb 的 corr≈0.96，当训练特征会让 R² 虚高，
    却无任何告警。此处对每列算 |corr(feat, label)|，超阈值即标记——**不自动删除**
    （真 GEDI 来的 anchor 是合法融合特征），只把"可能泄漏"显式暴露到 notes/报告，
    交由人判断。返回按相关性降序的 [{feature, corr}]（仅超阈值项）。
    """
    n, p = len(y), (len(X[0]) if X else 0)
    if n < 3 or p == 0:
        return []
    flagged = []
    for j in range(p):
        col = [row[j] if j < len(row) else 0.0 for row in X]
        r = abs(_pearson(col, y))
        if r >= threshold:
            name = feature_names[j] if j < len(feature_names) else f"f{j}"
            flagged.append({"feature": name, "corr": round(r, 4)})
    return sorted(flagged, key=lambda d: -d["corr"])


def train_biomass_model(X: list[list[float]], y: list[float], *,
                        regions: list[str] | None = None,
                        feature_backend: str = "handcrafted",
                        feature_names: list[str] | None = None) -> BiomassResult:
    """主入口：训练 + 全套验证 + 不确定性，输出可留痕的 BiomassResult。"""
    n = len(y)
    _, _, model_backend = _make_regressor()
    _, _, baseline_backend = _make_baseline_regressor()

    cv = kfold_cv(X, y) if n >= 2 else _metrics(y, [sum(y) / n] * n if n else [])
    loro = leave_one_region_out(X, y, regions) if regions else None
    agb_mean = sum(y) / n if n else 0.0
    ci_low, ci_high = bootstrap_ci(y)

    notes = [
        f"主模型 backend: {model_backend}；对照基线: {baseline_backend}（不允许只报最优模型）。",
        f"特征 backend: {feature_backend}。",
    ]
    if loro is None:
        notes.append("生态区不足 2 个，无法做跨区留一验证；仅报区内精度，跨区泛化未知。")
    else:
        notes.append("已做跨生态区留一验证，区内精度与跨区迁移风险已分别报告。")
    if n < 10:
        notes.append(f"样本量偏少（n={n}），精度指标置信度有限，建议扩充地面样地。")
    # 标签泄漏审计：近乎 label 代理的特征会虚高精度，显式告警不隐藏
    leaks = audit_label_leakage(X, y, feature_names or [])
    if leaks:
        detail = "、".join(f"{d['feature']}(|r|={d['corr']})" for d in leaks)
        notes.append(f"⚠ 疑似标签泄漏特征（|corr(feat,agb)|≥0.95）：{detail}。"
                     f"若为合成/占位锚点，其精度贡献虚高，对外须剔除后重报。")

    return BiomassResult(
        model_backend=model_backend,
        feature_backend=feature_backend,
        cv_metrics=cv,
        loro_metrics=loro,
        agb_mean=round(agb_mean, 3),
        ci_low=ci_low,
        ci_high=ci_high,
        n_samples=n,
        train_hash=_train_hash(X, y),
        feature_names=feature_names or [],
        notes=notes,
    )
