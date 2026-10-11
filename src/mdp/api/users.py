"""User store: a JSON file with salted password hashes (never plain passwords)."""

from __future__ import annotations

import json
import re
import secrets
from pathlib import Path

from .security import ROLES, hash_password

_NAME = re.compile(r"^[a-z][a-z0-9_.-]{2,31}$")


def load_users(path: str | Path) -> dict[str, dict]:
    p = Path(path)
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def save_users(path: str | Path, users: dict[str, dict]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(users, indent=2), encoding="utf-8", newline="\n")


def add_user(path: str | Path, username: str, role: str, password: str) -> None:
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if not _NAME.match(username):
        raise ValueError("username: 3-32 chars, lowercase letters, digits, . _ -")
    if len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    users = load_users(path)
    users[username] = {"role": role, "password_hash": hash_password(password)}
    save_users(path, users)


def init_demo_users(path: str | Path) -> dict[str, str]:
    """Create one demo user per role with random passwords. Returns {username: password}
    ONCE so the caller can show them; only hashes are stored."""
    creds = {}
    for role in ROLES:
        pw = secrets.token_urlsafe(9)
        add_user(path, role, role, pw)
        creds[role] = pw
    return creds
