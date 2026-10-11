"""Append-only audit log (JSON lines). Records who did what to which pseudonymous
object. It never stores document text, names or other identifiers.

Tamper evidence: every entry stores the SHA-256 of the previous entry and of itself,
so editing, deleting or re-ordering a line breaks the chain and `verify()` reports it.
This detects accidental or casual changes; it is not a substitute for write-once storage
because someone who can rewrite the whole file can rebuild the chain.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64


def _digest(prev: str, entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256((prev + json.dumps(body, sort_keys=True)).encode()).hexdigest()


class AuditLog:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _last_hash(self) -> str:
        if not self.path.is_file():
            return GENESIS
        for ln in reversed(self.path.read_text(encoding="utf-8").splitlines()):
            try:
                return json.loads(ln).get("hash") or GENESIS
            except json.JSONDecodeError:
                continue
        return GENESIS

    def write(self, user: str, role: str, action: str, target: str | None = None,
              outcome: str = "ok", detail: str | None = None) -> None:
        entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "user": user, "role": role, "action": action, "target": target,
                 "outcome": outcome}
        if detail:
            entry["detail"] = detail[:200]
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            entry["prev"] = self._last_hash()
            entry["hash"] = _digest(entry["prev"], entry)
            with self.path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(entry) + "\n")

    def _entries(self) -> list[dict]:
        if not self.path.is_file():
            return []
        out = []
        for ln in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                out.append({"_corrupt": True})
        return out

    def tail(self, limit: int = 200) -> list[dict]:
        rows = [e for e in self._entries() if not e.get("_corrupt")][-limit:]
        return [{k: v for k, v in e.items() if k not in ("prev", "hash")} for e in reversed(rows)]

    def verify(self) -> dict:
        """Walk the chain. Entries written before chaining existed (no hash) are skipped."""
        prev, checked, legacy = GENESIS, 0, 0
        for n, e in enumerate(self._entries(), 1):
            if e.get("_corrupt"):
                return {"ok": False, "checked": checked, "legacy_entries": legacy, "first_bad_line": n}
            if "hash" not in e:
                legacy += 1
                continue
            if e.get("prev") != prev or e["hash"] != _digest(prev, e):
                return {"ok": False, "checked": checked, "legacy_entries": legacy, "first_bad_line": n}
            prev, checked = e["hash"], checked + 1
        return {"ok": True, "checked": checked, "legacy_entries": legacy, "first_bad_line": None}
