"""鉴权 + 多租户测试（真 JWT / pbkdf2 / 登录 / 注册 / 开关强制）。"""
import pytest
from fastapi.testclient import TestClient

from app.auth import store
from app.auth.security import (decode_token, encode_token, hash_password,
                               verify_password)
from app.core.config import settings


@pytest.fixture(autouse=True)
def _tmp_store(tmp_path, monkeypatch):
    """每测试用独立 JSON store，并显式配置只读演示用户。"""
    monkeypatch.setattr(settings, "auth_store_path", str(tmp_path / "users.json"))
    monkeypatch.setattr(settings, "auth_enabled", False)
    monkeypatch.setattr(settings, "auth_secret", "test-secret")
    monkeypatch.setattr(settings, "demo_username", "doe")
    monkeypatch.setattr(settings, "demo_password", "forest2026")
    yield


# ————— 口令哈希 —————
def test_password_hash_roundtrip():
    h = hash_password("forest2026")
    assert h.startswith("pbkdf2$")
    assert verify_password("forest2026", h)
    assert not verify_password("wrong", h)
    assert not verify_password("forest2026", "garbage")  # 坏格式不抛


def test_password_hash_salted_unique():
    assert hash_password("x") != hash_password("x")  # 随机盐


# ————— JWT —————
def test_token_roundtrip():
    t = encode_token({"sub": "doe", "tenant_id": "t_demo"}, "s", ttl_s=100, now=1000)
    p = decode_token(t, "s", now=1050)
    assert p["sub"] == "doe" and p["tenant_id"] == "t_demo" and p["exp"] == 1100


def test_token_expired_and_tampered():
    t = encode_token({"sub": "doe"}, "s", ttl_s=100, now=1000)
    assert decode_token(t, "s", now=2000) is None            # 过期
    assert decode_token(t, "other-secret", now=1050) is None  # 签名不符
    assert decode_token(t[:-2] + "xx", "s", now=1050) is None  # 篡改
    assert decode_token("not.a.jwt", "s") is None


# ————— store —————
def test_seed_and_authenticate():
    assert store.authenticate("doe", "forest2026")["tenant_id"] == "t_demo"
    assert store.authenticate("doe", "bad") is None
    assert store.authenticate("nobody", "x") is None
    assert "password" not in store.authenticate("doe", "forest2026")  # 脱敏


def test_create_user_rules():
    u = store.create_user("verifier2", "strongpass1", name="张三", tenant_id="t_demo")
    assert u["username"] == "verifier2" and u["role"] == "verifier"
    with pytest.raises(ValueError):
        store.create_user("verifier2", "strongpass1", name="dup", tenant_id="t_demo")  # 重名
    with pytest.raises(ValueError):
        store.create_user("shortpw", "123", name="", tenant_id="t_demo")  # 弱口令


# ————— 端点 —————
@pytest.fixture
def client():
    from app.main import app
    with TestClient(app) as test_client:
        yield test_client


def test_login_endpoint(client):
    r = client.post("/auth/login", json={"username": "doe", "password": "forest2026"})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["user"]["sub"] == "doe"
    assert body["user"]["tenant_id"] == "t_demo" and body["auth_enforced"] is False
    bad = client.post("/auth/login", json={"username": "doe", "password": "x"})
    assert bad.status_code == 401


def test_me_anonymous_when_auth_off(client):
    r = client.get("/auth/me")
    assert r.status_code == 200 and r.json()["user"].get("anonymous") is True


def test_register_endpoint(client):
    r = client.post("/auth/register", json={"username": "newdoe", "password": "strongpass1",
                                            "name": "李四", "tenant_id": "t_beta", "tenant_name": "Beta DOE"})
    assert r.status_code == 200 and r.json()["user"]["sub"] == "newdoe"
    weak = client.post("/auth/register", json={"username": "abc", "password": "123"})
    assert weak.status_code == 400


def test_project_api_open_when_auth_disabled(client):
    """auth 关（默认）→ demo 端点匿名可达（保持 133 测试/演示不破）。"""
    r = client.get("/projects/demo/audit/events?limit=1")
    assert r.status_code == 200


def test_project_api_enforced_when_auth_enabled(client, monkeypatch):
    """auth 开 → 无令牌 401，带有效令牌放行。"""
    monkeypatch.setattr(settings, "auth_enabled", True)
    assert client.get("/projects/demo/audit/events?limit=1").status_code == 401
    tok = client.post("/auth/login", json={"username": "doe", "password": "forest2026"}).json()["token"]
    ok = client.get("/projects/demo/audit/events?limit=1",
                    headers={"Authorization": f"Bearer {tok}"})
    assert ok.status_code == 200
    # SSE 场景：EventSource 无法设 header → 走 access_token query
    ok2 = client.get(f"/projects/demo/audit/events?limit=1&access_token={tok}")
    assert ok2.status_code == 200


def test_report_view_guarded_when_auth_enabled(client, monkeypatch):
    """报告查看端点鉴权开启时需令牌（防按文件名直取 demo 报告）。依赖先于文件检查 → 401。"""
    monkeypatch.setattr(settings, "auth_enabled", True)
    assert client.get("/reports/view/any.pdf").status_code == 401
    tok = client.post("/auth/login", json={"username": "doe", "password": "forest2026"}).json()["token"]
    # 带令牌但文件不存在 → 404（已过鉴权，到达处理器）
    assert client.get(f"/reports/view/nope.pdf?access_token={tok}").status_code == 404


def test_require_write_blocks_readonly_demo():
    """require_write：只读演示账号（readonly=True 或用户名 doe 兜底）禁写；普通用户放行。"""
    from fastapi import HTTPException

    from app.auth.guard import require_write
    with pytest.raises(HTTPException) as e1:
        require_write({"sub": "doe", "readonly": True})
    assert e1.value.status_code == 403
    with pytest.raises(HTTPException):          # 历史令牌无 readonly 字段 → 按用户名兜底
        require_write({"sub": "doe"})
    assert require_write({"sub": "alice", "readonly": False})["sub"] == "alice"  # 正式账号放行


def test_demo_upload_forbidden_when_auth_enabled(client, monkeypatch):
    """auth 开：演示账号（doe）登录令牌带 readonly，上传端点 → 403（可浏览不可写）。"""
    monkeypatch.setattr(settings, "auth_enabled", True)
    res = client.post("/auth/login", json={"username": "doe", "password": "forest2026"}).json()
    assert res["user"]["readonly"] is True
    tok = res["token"]
    r = client.post("/projects/demo/rs-evidence/upload",
                    files={"boundary_file": ("b.geojson", b'{"type":"FeatureCollection","features":[]}', "application/json")},
                    data={"project_name": "x"},
                    headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 403
