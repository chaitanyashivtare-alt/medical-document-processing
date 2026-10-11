"""Password hashing, signed session tokens, login throttling (standard library only).

This is demo-grade authentication for a local project: salted PBKDF2 passwords,
HMAC-signed expiring cookies, and a lockout after repeated failures. It is not a
substitute for hospital SSO; see docs/LIMITATIONS.md.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict

PBKDF2_ROUNDS = 200_000
ROLES = ("admin", "clinician", "analyst")


def hash_password(password: str, *, rounds: int = PBKDF2_ROUNDS) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds)
    return f"pbkdf2_sha256${rounds}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, rounds, salt, digest = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(dk.hex(), digest)
    except (ValueError, TypeError):
        return False


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(username: str, role: str, secret: str, ttl_seconds: int, *, now: float | None = None) -> str:
    payload = _b64(json.dumps({"u": username, "r": role,
                               "exp": int((now or time.time()) + ttl_seconds)}).encode())
    sig = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def read_token(token: str | None, secret: str, *, now: float | None = None) -> dict | None:
    if not token or "." not in token:
        return None
    payload, sig = token.rsplit(".", 1)
    good = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, good):
        return None
    try:
        data = json.loads(_unb64(payload))
    except (ValueError, json.JSONDecodeError):
        return None
    if data.get("exp", 0) < (now or time.time()) or data.get("r") not in ROLES:
        return None
    return {"username": data["u"], "role": data["r"]}


class LoginThrottle:
    """Lock a username out for `lock_seconds` after `max_failures` failures in a row."""

    def __init__(self, max_failures: int = 5, lock_seconds: int = 300) -> None:
        self.max_failures, self.lock_seconds = max_failures, lock_seconds
        self._fails: dict[str, int] = defaultdict(int)
        self._locked_until: dict[str, float] = {}

    def is_locked(self, user: str, now: float | None = None) -> bool:
        return self._locked_until.get(user, 0) > (now or time.time())

    def failure(self, user: str, now: float | None = None) -> None:
        self._fails[user] += 1
        if self._fails[user] >= self.max_failures:
            self._locked_until[user] = (now or time.time()) + self.lock_seconds
            self._fails[user] = 0

    def success(self, user: str) -> None:
        self._fails.pop(user, None)
        self._locked_until.pop(user, None)
