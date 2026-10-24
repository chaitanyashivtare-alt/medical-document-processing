"""Administrator-only care-team view: who the patient is and who is treating them.

The rest of the system never stores names. This module is the one deliberate exception
and it is kept apart on purpose:

  * names are read from the ORIGINAL text, from labelled lines only
    ("Patient Name:", "Attending Physician:", "Nurse:", "Lab Technician:" ...);
  * they are written to ONE separate file (`identity_vault.json`), never into the
    document items, patient records, analytics or exports;
  * the API returns them only to the `admin` role, and every read is audited.

The vault holds direct identifiers. Protect it like the original documents.
Nothing is guessed: a role that is not written in the document stays empty.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from ..pii.recognizers import (DOCTOR_LABELS, LAB_STAFF_LABELS, NURSE_LABELS, _NAME_VALUE)

_PATIENT_LABELS = r"(?:Patient(?:'s)?\s+)?Name"
_FIELDS = (("patient_name", _PATIENT_LABELS), ("doctors", DOCTOR_LABELS),
           ("nurses", NURSE_LABELS), ("lab_staff", LAB_STAFF_LABELS))
_COMPILED = {
    key: re.compile(rf"(?im)^[ \t]*{label}[ \t]*[:\-][ \t]*(?P<v>{_NAME_VALUE})")
    for key, label in _FIELDS}


def _clean(name: str) -> str:
    return " ".join(name.split()).strip(" ,.;")


def extract_care_team(text: str) -> dict:
    """Names from labelled lines of the ORIGINAL text. Missing roles stay empty."""
    out: dict = {"patient_name": None, "doctors": [], "nurses": [], "lab_staff": []}
    for key, rx in _COMPILED.items():
        found = [_clean(m.group("v")) for m in rx.finditer(text)]
        found = list(dict.fromkeys(n for n in found if n))      # unique, in order
        if key == "patient_name":
            out[key] = found[0] if found else None
        else:
            out[key] = found
    return out


class IdentityVault:
    """One JSON file: {document_id: {patient_id, patient_name, doctors, nurses, lab_staff}}."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _load(self) -> dict:
        if not self.path.is_file():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
        try:
            os.chmod(tmp, 0o600)          # owner only (best effort; ignored on Windows)
        except OSError:
            pass
        tmp.replace(self.path)

    def clear(self) -> None:
        with self._lock:
            if self.path.is_file():
                self.path.unlink()

    def put_many(self, entries: dict[str, dict]) -> None:
        if not entries:
            return
        with self._lock:
            data = self._load()
            data.update(entries)
            self._save(data)

    def for_patient(self, patient_id: str) -> dict:
        docs = {d: e for d, e in self._load().items() if e.get("patient_id") == patient_id}
        uniq = lambda key: list(dict.fromkeys(n for e in docs.values() for n in e.get(key, [])))  # noqa: E731
        names = list(dict.fromkeys(e["patient_name"] for e in docs.values() if e.get("patient_name")))
        return {"available": bool(docs), "patient_name": names[0] if names else None,
                "other_names_seen": names[1:], "doctors": uniq("doctors"),
                "nurses": uniq("nurses"), "lab_staff": uniq("lab_staff"),
                "documents": [{"document_id": d, "doctors": e.get("doctors", []),
                               "nurses": e.get("nurses", []), "lab_staff": e.get("lab_staff", [])}
                              for d, e in sorted(docs.items())]}

    def overview(self) -> dict:
        """patient_id -> {patient_name, doctors}, for the administrator's patient list."""
        out: dict = {}
        for e in self._load().values():
            row = out.setdefault(e["patient_id"], {"patient_name": None, "doctors": []})
            row["patient_name"] = row["patient_name"] or e.get("patient_name")
            row["doctors"] = list(dict.fromkeys([*row["doctors"], *e.get("doctors", [])]))
        return out
