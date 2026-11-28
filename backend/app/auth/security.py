"""口令哈希 + JWT（HMAC-SHA256）——无外部依赖（hashlib/hmac/base64）。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

_PBKDF2_ITERS = 200_000


# ————— 口令哈希（pbkdf2-hmac-sha256）—————
def hash_password(password: str, *, salt: bytes | None = None) -> str:
    """返回 `pbkdf2$<iters>$<salt_hex>$<hash_hex>`。salt 每次随机（token_bytes 通过 hashlib）。"""
    if salt is None:
        # 无需 secrets 依赖：用 os.urandom
        import os
        salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERS)
    return f"pbkdf2${_PBKDF2_ITERS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """常数时间校验口令。格式不符则 False（不抛）。"""
    try:
        scheme, iters_s, salt_hex, hash_hex = stored.split("$")
        if scheme != "pbkdf2":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 bytes.fromhex(salt_hex), int(iters_s))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:  # noqa: BLE001
        return False


# ————— JWT（紧凑 JWS，HS256）—————
def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sign(signing_input: bytes, secret: str) -> str:
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return _b64url(sig)


def encode_token(payload: dict, secret: str, *, ttl_s: int, now: int | None = None) -> str:
    """签发 JWT（HS256）。自动加 iat/exp。"""
    now = int(now if now is not None else time.time())
    body = {**payload, "iat": now, "exp": now + int(ttl_s)}
    header = {"alg": "HS256", "typ": "JWT"}
    h = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    b = _b64url(json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signing_input = f"{h}.{b}".encode("ascii")
    return f"{h}.{b}.{_sign(signing_input, secret)}"


def decode_token(token: str, secret: str, *, now: int | None = None) -> dict | None:
    """校验签名与 exp。任何不合法（篡改/过期/格式）→ None（不抛，调用方决定 401）。"""
    try:
        h, b, sig = token.split(".")
        signing_input = f"{h}.{b}".encode("ascii")
        if not hmac.compare_digest(sig, _sign(signing_input, secret)):
            return None
        payload = json.loads(_b64url_decode(b))
        now = int(now if now is not None else time.time())
        if int(payload.get("exp", 0)) < now:
            return None
        return payload
    except Exception:  # noqa: BLE001
        return None
