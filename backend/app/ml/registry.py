"""模型注册表 + 样本池：数据飞轮的真正落点。

飞轮的关键不在"记录元数据"，而在**让每个项目的样地永久改进同生态区的模型**：

  1. 样本池 (sample pool)：按 eco_region 累积所有历史项目的
     (特征向量, 实测 AGB, forest_zone, 来源项目)。
  2. 每次新项目：先把新样地并入该生态区样本池，
     再在**整个累积池**上训练（而非仅当前项目 2 个点），
     模型精度随池增长单调提升。
  3. 模型工件 (model artifact)：训练好的权重落盘，版本递增，
     下一个同区项目可直接 load 复用 / 继续改进。

落盘结构（MVP 用文件系统，中期迁 MLflow / 对象存储）：
  artifacts/model_registry/
    registry.json              ← 模型版本元数据列表
    pools/<eco_region>.jsonl   ← 该生态区累积样本池
    models/<version>.json      ← 序列化模型工件
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from os import getenv
from pathlib import Path

from app.ml.biomass import BiomassModel

_DEFAULT_REGISTRY_DIR = Path(__file__).resolve().parents[3] / "artifacts" / "model_registry"


def _registry_root() -> Path:
    """飞轮存储根目录。可用 FORESTCARBON_REGISTRY_DIR 覆盖（demo/测试隔离用，
    每次读环境变量，故可运行时切换到临时目录而不污染生产池）。"""
    override = getenv("FORESTCARBON_REGISTRY_DIR")
    return Path(override) if override else _DEFAULT_REGISTRY_DIR


def _ensure_dir(*parts: str) -> Path:
    p = _registry_root()
    for part in parts:
        p = p / part
    p.mkdir(parents=True, exist_ok=True)
    return p


def _registry_file() -> Path:
    _ensure_dir()
    return _registry_root() / "registry.json"


def _atomic_write_text(path: Path, text: str) -> None:
    """写临时文件再 os.replace，避免并发/中断下 registry.json 被写坏（半截 JSON）。"""
    tmp = path.with_name(f"{path.name}.{id(text):x}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)  # 同目录 rename 原子替换


def _load_registry() -> list[dict]:
    f = _registry_file()
    if not f.exists():
        return []
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return []


# ----------------------------- 样本池（飞轮核心）-----------------------------

def _pool_file(eco_region: str) -> Path:
    return _ensure_dir("pools") / f"{eco_region}.jsonl"


def append_samples(eco_region: str, samples: list[dict]) -> int:
    """把新项目样地并入该生态区累积池。samples: [{x, y, forest_zone, project, plot_id}]。

    带去重：同 (project, plot_id) 不重复累积。返回并入后的池总样本数。
    """
    f = _pool_file(eco_region)
    existing_keys = set()
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
                existing_keys.add((rec.get("project"), rec.get("plot_id")))
            except Exception:  # noqa: BLE001  损坏行跳过但不静默——记 warning 以免样本悄悄丢
                import logging
                logging.getLogger("forestcarbon.registry").warning(
                    "跳过损坏的样本池记录行（%s）：%.80s", f.name, line)
                continue
    new_lines = []
    for s in samples:
        key = (s.get("project"), s.get("plot_id"))
        if key in existing_keys:
            continue
        existing_keys.add(key)
        new_lines.append(json.dumps(s, ensure_ascii=False))
    if new_lines:
        with f.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(new_lines) + "\n")
    return len(existing_keys)


def load_pool(eco_region: str) -> tuple[list[list[float]], list[float], list[str]]:
    """读取该生态区全部累积样本，返回 (X, y, forest_zones)。"""
    f = _pool_file(eco_region)
    X, y, zones = [], [], []
    if not f.exists():
        return X, y, zones
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except Exception:  # noqa: BLE001  损坏行跳过但不静默
            import logging
            logging.getLogger("forestcarbon.registry").warning(
                "load_pool 跳过损坏行（%s）：%.80s", f.name, line)
            continue
        X.append([float(v) for v in rec["x"]])
        y.append(float(rec["y"]))
        zones.append(rec.get("forest_zone", "unknown"))
    return X, y, zones


def pool_size(eco_region: str) -> int:
    X, _, _ = load_pool(eco_region)
    return len(X)


# ----------------------------- 模型工件 -----------------------------

def save_model_artifact(version: str, model: BiomassModel) -> str:
    path = _ensure_dir("models") / f"{version}.json"
    _atomic_write_text(path, json.dumps(model.to_blob(), ensure_ascii=False))
    return str(path)


def load_model_artifact(version: str) -> BiomassModel | None:
    path = _ensure_dir("models") / f"{version}.json"
    if not path.exists():
        return None
    return BiomassModel.from_blob(json.loads(path.read_text(encoding="utf-8")))


def get_latest_model_record(eco_region: str, scenario: str | None = None) -> dict | None:
    """该生态区（可选限定场景）最新模型版本记录（供复用判定）。"""
    recs = [r for r in _load_registry()
            if r.get("eco_region") == eco_region
            and (scenario is None or r.get("scenario", "carbon") == scenario)]
    return recs[-1] if recs else None


def load_reusable_model(eco_region: str, scenario: str | None = None) -> BiomassModel | None:
    """加载该生态区（可选场景）可复用的已训练模型（飞轮复用入口）。"""
    rec = get_latest_model_record(eco_region, scenario)
    if not rec or not rec.get("artifact_version"):
        return None
    return load_model_artifact(rec["artifact_version"])


# ----------------------------- 注册 -----------------------------

def register_model(*, project_name: str, eco_region: str, forest_zone: str,
                   model_backend: str, feature_backend: str,
                   metrics: dict, train_hash: str, n_samples: int,
                   pool_samples: int | None = None,
                   artifact_version: str | None = None,
                   scenario: str = "carbon") -> dict:
    records = _load_registry()
    version = f"{scenario}-{eco_region}-{forest_zone}-{len(records) + 1:04d}"
    record = {
        "registered_at": datetime.now(timezone.utc).isoformat(),
        "project_name": project_name,
        "scenario": scenario,            # 按场景管理：carbon / boundary / ...
        "eco_region": eco_region,
        "forest_zone": forest_zone,
        "model_backend": model_backend,
        "feature_backend": feature_backend,
        "metrics": metrics,
        "train_hash": train_hash,
        "n_samples": n_samples,
        "pool_samples": pool_samples if pool_samples is not None else n_samples,
        "version": version,
        "artifact_version": artifact_version or version,
    }
    records.append(record)
    _atomic_write_text(
        _registry_file(), json.dumps(records, ensure_ascii=False, indent=2)
    )
    return record


def registered_regions() -> set[str]:
    return {r["eco_region"] for r in _load_registry() if r.get("eco_region")}


def coverage_summary() -> dict:
    records = _load_registry()
    by_region: dict[str, int] = {}
    for r in records:
        key = f"{r.get('eco_region')}/{r.get('forest_zone')}"
        by_region[key] = max(by_region.get(key, 0), r.get("pool_samples", r.get("n_samples", 0)))
    return {"total_model_versions": len(records), "pool_samples_by_region_zone": by_region}
