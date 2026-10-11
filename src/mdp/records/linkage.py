"""Stable pseudonymous patient IDs.

Documents are linked ONLY when they carry the same medical record number (after
trivial normalisation). Names, birth dates, ages and diagnoses are never used:
they are not reliable evidence that two documents belong to one person.

The ID is HMAC-SHA256(secret key, normalised MRN): the same MRN always gives the same
ID, but the MRN cannot be recovered from the ID without the key. The raw MRN is used
in memory only and is never stored.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from dataclasses import dataclass

LINK_MRN = "mrn_exact"
LINK_NONE = "none"


@dataclass(frozen=True)
class Linkage:
    patient_id: str
    linked_by: str                 # "mrn_exact" or "none"
    warning: str | None = None     # e.g. "multiple_mrn_found"

    @property
    def linked(self) -> bool:
        return self.linked_by == LINK_MRN


def _key(key: str | None) -> bytes:
    key = key if key is not None else os.environ.get("MDP_PSEUDONYM_KEY", "")
    if not key or key == "change-me":
        raise RuntimeError(
            "patient pseudonyms need a secret: run `python -m mdp.cli init-env` "
            "or set MDP_PSEUDONYM_KEY in .env")
    return key.encode()


def normalize_mrn(raw: str) -> str | None:
    """'MRN-181670', 'mrn 181670', '181670' -> '181670'. None if too short to trust."""
    s = re.sub(r"[^A-Za-z0-9]", "", raw).upper()
    s = re.sub(r"^MRN", "", s)
    return s if len(s) >= 4 else None


def _hmac(key: bytes, domain: str, value: str) -> str:
    return hmac.new(key, f"{domain}:{value}".encode(), hashlib.sha256).hexdigest()[:12].upper()


def derive_linkage(text: str, findings, document_id: str, *, key: str | None = None) -> Linkage:
    """Pseudonymous patient ID from the ORIGINAL text and its detected findings."""
    k = _key(key)
    mrns = {n for f in findings if f.entity == "MEDICAL_RECORD_NUMBER"
            if (n := normalize_mrn(text[f.start:f.end]))}
    if len(mrns) == 1:
        return Linkage("PT-" + _hmac(k, "mrn", next(iter(mrns))), LINK_MRN)
    warning = "multiple_mrn_found_not_linked" if len(mrns) > 1 else "no_mrn_found_not_linked"
    return Linkage("PTU-" + _hmac(k, "doc", document_id), LINK_NONE, warning)
