"""用户/租户存储（JSON 文件）+ 可选的本地演示账号。

多租户：每个 user 归属一个 tenant_id；上传/核查数据可按 tenant 命名空间隔离（见 audit actor 挂钩）。
生产可换 DB（SQLAlchemy 已在 app/db），此处 JSON 便于零依赖起步与私有化部署。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from app.auth.security import hash_password, verify_password
from app.core.config import settings

_LOCK = threading.Lock()

_SEED_TENANT = {"tenant_id": "t_demo", "name": "示范审定核查机构（DOE）"}


def _seed_user() -> dict | None:
    """仅在部署方显式提供用户名和口令时创建只读演示用户。"""
    if not settings.demo_username or len(settings.demo_password) < 8:
        return None
    return {"username": settings.demo_username, "password": settings.demo_password,
            "name": "本地演示核查员", "role": "verifier", "tenant_id": "t_demo",
            "readonly": True}


def _store_path() -> Path:
    return Path(settings.auth_store_path)


def _load() -> dict:
    p = _store_path()
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001  坏文件不静默吞——重播种但留旧文件备份
            p.rename(p.with_suffix(".corrupt.json"))
    data = {"tenants": {_SEED_TENANT["tenant_id"]: _SEED_TENANT}, "users": {}}
    seed = _seed_user()
    if seed:
        u = dict(seed)
        u["password"] = hash_password(u.pop("password"))
        data["users"][seed["username"]] = u
    _save(data)
    return data


def _save(data: dict) -> None:
    p = _store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def get_user(username: str) -> dict | None:
    key = (username or "").strip()
    with _LOCK:
        users = _load()["users"]          # 单次读盘
    return users.get(key) or users.get(key.lower())


# 抹平"用户不存在"与"口令错误"的时序差（防用户名枚举）：无此用户也跑一次等价 pbkdf2。
_DUMMY_HASH = hash_password("dummy-timing-equalizer")


def authenticate(username: str, password: str) -> dict | None:
    """校验凭证 → 返回脱敏 user（无口令哈希）。失败 None（用户不存在与口令错误耗时一致）。"""
    user = get_user(username)
    ok = verify_password(password, user["password"]) if user else verify_password(password, _DUMMY_HASH)
    if not user or not ok:
        return None
    return public_user(user)


def public_user(user: dict) -> dict:
    return {k: v for k, v in user.items() if k != "password"}


def create_user(username: str, password: str, *, name: str, tenant_id: str,
                tenant_name: str | None = None, role: str = "verifier") -> dict:
    """注册用户（口令强度 ≥8）。用户名占用则抛 ValueError。"""
    username = (username or "").strip()
    if len(username) < 3:
        raise ValueError("用户名至少 3 个字符")
    if len(password or "") < 8:
        raise ValueError("口令至少 8 个字符")
    with _LOCK:
        data = _load()
        if username in data["users"]:
            raise ValueError("用户名已存在")
        data["tenants"].setdefault(tenant_id, {"tenant_id": tenant_id,
                                               "name": tenant_name or tenant_id})
        rec = {"username": username, "password": hash_password(password),
               "name": name or username, "role": role, "tenant_id": tenant_id}
        data["users"][username] = rec
        _save(data)
        return public_user(rec)
