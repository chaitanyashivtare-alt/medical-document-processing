"""Store of ORIGINAL uploaded documents, for administrators and clinicians.

The de-identified pipeline never keeps original text. This store is the one deliberate place the
original files live, so staff can open the real report. It is kept apart on purpose:

  * every file and the index are encrypted at rest (Fernet = AES-128-CBC + HMAC-SHA256), with a key
    derived from the system secret, so copying the folder without the secret reveals nothing;
  * nothing here is ever read by analytics, exports or the analyst role;
  * the API serves a file only to `admin` and `clinician`, and every open or download is audited.

Protect the secret (`MDP_PSEUDONYM_KEY`) like the files themselves.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

DOC_ID_RE = re.compile(r"^DOC-[0-9A-F]{12}$")

_CATEGORIES = (            # (words looked for in the first lines, category)
    (("LAB REPORT", "LABORATORY REPORT", "PATHOLOGY", "BLOOD TEST", "HAEMATOLOGY", "HEMATOLOGY"), "Laboratory report"),
    (("PRESCRIPTION", "RX"), "Prescription"),
    (("RADIOLOGY", "X-RAY", "XRAY", "MRI", "CT SCAN", "ULTRASOUND", "SONOGRAPHY"), "Radiology report"),
    (("DISCHARGE",), "Discharge summary"),
    (("FOLLOW-UP", "FOLLOW UP", "OUTPATIENT", "CONSULTATION", "PROGRESS NOTE"), "Follow-up note"),
)


def classify_document(text: str) -> str:
    """Category from the title lines of the document ("Medical report" if none matches)."""
    head = " ".join(ln.strip() for ln in text.splitlines()[:4]).upper()
    for words, category in _CATEGORIES:
        if any(re.search(rf"\b{re.escape(w)}\b", head) for w in words):
            return category
    return "Medical report"


def _fernet(secret: str) -> Fernet:
    key = hmac.new(secret.encode(), b"mdp-original-store-v1", hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _clean_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ -]", "_", Path(name).name)[:120] or "document"


class OriginalStore:
    def __init__(self, directory: str | Path, secret: str) -> None:
        if not secret or secret == "change-me":
            raise RuntimeError("the original store needs the system secret (MDP_PSEUDONYM_KEY)")
        self.dir = Path(directory)
        self._f = _fernet(secret)
        self._lock = threading.Lock()

    # ---------------- index ----------------
    @property
    def _index_path(self) -> Path:
        return self.dir / "index.enc"

    def _load(self) -> dict:
        if not self._index_path.is_file():
            return {}
        try:
            return json.loads(self._f.decrypt(self._index_path.read_bytes()))
        except (InvalidToken, ValueError):
            raise RuntimeError("the original store index cannot be read: wrong secret key?") from None

    def _write(self, path: Path, blob: bytes) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(blob)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(path)

    # ---------------- write ----------------
    def clear(self) -> None:
        with self._lock:
            if self.dir.is_dir():
                for f in self.dir.glob("*.enc"):
                    f.unlink()

    def has(self, doc_id: str) -> bool:
        return doc_id in self._load()

    def put_many(self, docs: list, links: dict[str, str]) -> None:
        """docs: ingested documents (with .data); links: document_id -> patient_id."""
        if not docs:
            return
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock:
            self.dir.mkdir(parents=True, exist_ok=True)
            index = self._load()
            for d in docs:
                self._write(self.dir / f"{d.document_id}.enc", self._f.encrypt(d.data))
                index[d.document_id] = {
                    "document_id": d.document_id, "patient_id": links[d.document_id],
                    "category": classify_document(d.text), "filename": _clean_name(d.source_filename),
                    "source_type": d.source_type, "size_bytes": d.size_bytes, "pages": d.page_count,
                    "uploaded_at": now, "ocr": d.ocr}
            self._write(self._index_path, self._f.encrypt(json.dumps(index).encode()))

    # ---------------- read ----------------
    def get(self, doc_id: str) -> tuple[bytes, dict] | None:
        if not DOC_ID_RE.match(doc_id):
            return None
        meta = self._load().get(doc_id)
        path = self.dir / f"{doc_id}.enc"
        if meta is None or not path.is_file():
            return None
        return self._f.decrypt(path.read_bytes()), meta

    def for_patient(self, patient_id: str) -> list[dict]:
        rows = [m for m in self._load().values() if m["patient_id"] == patient_id]
        return sorted(rows, key=lambda m: (m["uploaded_at"], m["document_id"]))

    def overview(self) -> dict:
        out: dict = {}
        for m in self._load().values():
            row = out.setdefault(m["patient_id"], {"count": 0, "categories": [], "latest_upload": ""})
            row["count"] += 1
            if m["category"] not in row["categories"]:
                row["categories"].append(m["category"])
            row["latest_upload"] = max(row["latest_upload"], m["uploaded_at"])
        return out
