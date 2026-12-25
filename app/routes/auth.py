"""
auth.py — Stateless HMAC-signed token authentication and hashed agent password verification.

How it works:
  - Agent password is verified against `AGENT_PASSWORD_HASH` (PBKDF2-HMAC-SHA256)
    from the environment using constant-time `hmac.compare_digest`.
  - `POST /api/auth/login` issues a compact signed token:
        base64url(payload_json) + "." + base64url(hmac_sha256_signature)
    signed with `SECRET_KEY` and carrying an `exp` timestamp.
  - Because verification is cryptographic rather than stored in process memory,
    valid agent sessions survive server restarts and work across multiple workers.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(prefix="/api/auth", tags=["auth"])

PBKDF2_ITERATIONS = 260_000
# Precomputed PBKDF2-SHA256 hash of "agent123" for zero-config local development.
# Override in production via AGENT_PASSWORD_HASH in environment variables.
DEFAULT_DEV_PASSWORD_HASH = (
    "pbkdf2_sha256$260000$737570706f72745f63726d5f73616c74$"
    "ee1e2a4a12326f738810c2d31377918f482f9d92ceedeb9a9cb7b1e6d61d6292"
)
DEFAULT_DEV_SECRET_KEY = "dev-secret-key-replace-in-production-via-env"

# Best-effort revocation list for tokens explicitly logged out in this process.
_REVOKED_JTIS: set[str] = set()


class LoginRequest(BaseModel):
    password: str


class LoginResponse(BaseModel):
    token: str


class LogoutRequest(BaseModel):
    token: str = ""


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def _get_secret_key() -> bytes:
    secret = os.getenv("SECRET_KEY", "").strip() or DEFAULT_DEV_SECRET_KEY
    return secret.encode("utf-8")


def _get_token_ttl_seconds() -> int:
    raw_minutes = os.getenv("TOKEN_EXPIRE_MINUTES", "480").strip()
    try:
        minutes = max(1, int(raw_minutes))
    except ValueError:
        minutes = 480
    return minutes * 60


def hash_password(password: str, salt_hex: Optional[str] = None) -> str:
    """
    Hash a plaintext password with PBKDF2-HMAC-SHA256.

    Can be run from the CLI to generate `AGENT_PASSWORD_HASH`:
        python -c "from app.routes.auth import hash_password; print(hash_password('my-secret'))"
    """
    salt = salt_hex or secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${derived.hex()}"


def verify_password(plain_password: str, configured_target: str) -> bool:
    """
    Verify `plain_password` against a `pbkdf2_sha256$iterations$salt$hash` string
    (or a plaintext fallback if `AGENT_PASSWORD` was set directly).
    """
    if configured_target.startswith("pbkdf2_sha256$"):
        parts = configured_target.split("$")
        if len(parts) != 4:
            return False
        _, iter_str, salt_hex, expected_hex = parts
        try:
            iterations = int(iter_str)
            salt_bytes = bytes.fromhex(salt_hex)
        except ValueError:
            return False
        derived = hashlib.pbkdf2_hmac(
            "sha256",
            plain_password.encode("utf-8"),
            salt_bytes,
            iterations,
        )
        return hmac.compare_digest(derived.hex(), expected_hex)

    return hmac.compare_digest(plain_password, configured_target)


def _get_configured_password_target() -> str:
    env_hash = os.getenv("AGENT_PASSWORD_HASH", "").strip()
    if env_hash:
        return env_hash
    env_plain = os.getenv("AGENT_PASSWORD", "").strip()
    if env_plain:
        return env_plain
    return DEFAULT_DEV_PASSWORD_HASH


def create_access_token(subject: str = "agent", ttl_seconds: Optional[int] = None) -> str:
    """Create an HMAC-SHA256 signed token containing `sub`, `iat`, `exp`, and `jti`."""
    now = int(time.time())
    ttl = ttl_seconds if ttl_seconds is not None else _get_token_ttl_seconds()
    payload = {
        "sub": subject,
        "iat": now,
        "exp": now + ttl,
        "jti": secrets.token_hex(8),
    }
    payload_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    )
    sig = hmac.new(
        _get_secret_key(), payload_b64.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_access_token(token: str) -> Optional[dict]:
    """
    Validate signature, expiry, and revocation status of an HMAC-signed token.

    Returns the decoded payload dict if valid, or None otherwise.
    """
    if not token or "." not in token:
        return None
    parts = token.split(".")
    if len(parts) != 2:
        return None
    payload_b64, sig_b64 = parts

    expected_sig = hmac.new(
        _get_secret_key(), payload_b64.encode("ascii"), hashlib.sha256
    ).digest()
    try:
        provided_sig = _b64url_decode(sig_b64)
    except Exception:
        return None

    if not hmac.compare_digest(provided_sig, expected_sig):
        return None

    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None

    if not isinstance(payload, dict):
        return None
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or exp <= time.time():
        return None
    jti = payload.get("jti")
    if jti and jti in _REVOKED_JTIS:
        return None
    return payload


@router.post("/login", response_model=LoginResponse)
def agent_login(payload: LoginRequest):
    """Validate agent credentials and issue a signed HMAC session token."""
    target = _get_configured_password_target()
    if not verify_password(payload.password, target):
        raise HTTPException(status_code=401, detail="Incorrect password.")

    return LoginResponse(token=create_access_token())


@router.post("/logout")
def agent_logout(payload: LogoutRequest):
    """Revoke the supplied token's JTI in the local process (clients also discard it)."""
    decoded = verify_access_token(payload.token)
    if decoded and decoded.get("jti"):
        if len(_REVOKED_JTIS) > 10_000:
            _REVOKED_JTIS.clear()
        _REVOKED_JTIS.add(decoded["jti"])
    return {"success": True}
