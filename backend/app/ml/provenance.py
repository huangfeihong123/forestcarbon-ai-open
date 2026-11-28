"""存证留痕：哈希链（区块链存证接口的轻量实现）。

蓝图 2.2 "不先做复杂区块链系统，只保留哈希留痕接口"。本模块即该接口：
把每次核查任务的关键不可抵赖要素（影像时间窗、模型版本、参数文件版本、
样地坐标摘要、特征/模型 backend）打包成一条存证记录，并以 sha256 串成链
（每条引用前一条 hash），形成可追溯、防篡改的处理留痕。

后续如需真实上链，只需把 append_record 的落盘替换为链上写入，结构不变。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

_CHAIN_DIR = Path(__file__).resolve().parents[3] / "artifacts" / "provenance"


def _chain_file(project_name: str) -> Path:
    _CHAIN_DIR.mkdir(parents=True, exist_ok=True)
    return _CHAIN_DIR / f"{project_name}.jsonl"


def _coords_digest(coords: list[tuple[float, float]]) -> str:
    payload = json.dumps(sorted([[round(a, 6), round(b, 6)] for a, b in coords])).encode()
    return hashlib.sha256(payload).hexdigest()[:16]


def _hash_record(record: dict) -> str:
    payload = json.dumps(record, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(payload).hexdigest()


def _last_hash(project_name: str) -> str:
    f = _chain_file(project_name)
    if not f.exists():
        return "0" * 64  # genesis
    lines = [ln for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return "0" * 64
    return json.loads(lines[-1]).get("record_hash", "0" * 64)


def append_record(*, project_name: str, model_version: str,
                  image_time_window: dict, params_version: str,
                  plot_coords: list[tuple[float, float]],
                  model_backend: str, feature_backend: str,
                  extra: dict | None = None) -> dict:
    """追加一条存证记录到项目哈希链，返回该记录（含 record_hash）。"""
    body = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "project_name": project_name,
        "model_version": model_version,
        "image_time_window": image_time_window,
        "params_version": params_version,
        "plot_coords_digest": _coords_digest(plot_coords),
        "plot_count": len(plot_coords),
        "model_backend": model_backend,
        "feature_backend": feature_backend,
        "prev_hash": _last_hash(project_name),
    }
    if extra:
        body["extra"] = extra
    body["record_hash"] = _hash_record(body)

    with _chain_file(project_name).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(body, ensure_ascii=False) + "\n")
    return body


def verify_chain(project_name: str) -> bool:
    """校验哈希链完整性（每条 prev_hash 指向上一条 record_hash）。"""
    f = _chain_file(project_name)
    if not f.exists():
        return True
    prev = "0" * 64
    for line in f.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("prev_hash") != prev:
            return False
        body = {k: v for k, v in rec.items() if k != "record_hash"}
        if _hash_record(body) != rec.get("record_hash"):
            return False
        prev = rec["record_hash"]
    return True
