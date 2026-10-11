"""Replace detected identifiers with placeholders (or shifted dates).

Why this is custom code rather than presidio-anonymizer: its engine merges
adjacent same-type entities ("Aarav Khan Meera Khan" became one token) and
applies operators right-to-left, so placeholder numbering was unpredictable.
We need stable numbering ([PERSON_1] is the same person everywhere in a
document) and per-finding date shifting, so replacement is done here, left to
right, on the non-overlapping spans produced by the detector.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from datetime import date, timedelta

from .detector import Finding, _name_tokens

PLACEHOLDERS = {
    "PHONE_NUMBER": "[PHONE]",
    "EMAIL_ADDRESS": "[EMAIL]",
    "DATE": "[DATE]",
    "DATE_OF_BIRTH": "[DOB]",
    "AGE_90_PLUS": "[AGE_90+]",
    "PATIENT_ID": "[PATIENT_ID]",
    "MEDICAL_RECORD_NUMBER": "[MRN]",
    "GOVERNMENT_ID": "[GOVT_ID]",
    "REFERENCE_ID": "[REF_ID]",
    "POSTAL_CODE": "[POSTAL_CODE]",
    "STREET_ADDRESS": "[ADDRESS]",
    "ADDRESS": "[ADDRESS]",
    "FACILITY": "[FACILITY]",
    "LOCATION": "[LOCATION]",
    "URL": "[URL]",
    "IP_ADDRESS": "[IP]",
}

DATE_POLICIES = ("redact", "shift")
_MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
                "August", "September", "October", "November", "December"]
_MONTH_INDEX = {m[:3].lower(): i + 1 for i, m in enumerate(_MONTH_NAMES)}

_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_NUMERIC = re.compile(r"(\d{1,2})([/\-.])(\d{1,2})\2(\d{4}|\d{2})")
_DMY_NAME = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?([\s\-])([A-Za-z]{3,9})\.?,?\2(\d{2,4})")
_MDY_NAME = re.compile(r"([A-Za-z]{3,9})\.?\s(\d{1,2})(?:st|nd|rd|th)?,\s(\d{4})")


def shift_offset_days(seed: str, key: str | None = None) -> int:
    """Stable per-seed offset of -30..-365 days (HMAC, so it cannot be guessed)."""
    key = key if key is not None else os.environ.get("MDP_PSEUDONYM_KEY", "")
    if not key or key == "change-me":
        raise RuntimeError(
            "date_policy='shift' needs a secret: set MDP_PSEUDONYM_KEY in .env "
            "(see .env.example).")
    digest = hmac.new(key.encode(), seed.encode(), hashlib.sha256).digest()
    return -(30 + int.from_bytes(digest[:4], "big") % 336)


def _is_abbreviated(token: str, month: int) -> bool:
    """'Mar' is abbreviated, 'May' (a full name that is also 3 letters) is not."""
    return token.lower() != _MONTH_NAMES[month - 1].lower()


def _year(y: str) -> int:
    return int(y) if len(y) == 4 else 2000 + int(y)


def shift_date_text(text: str, days: int) -> str | None:
    """Shift a date string by `days`, preserving its format. None if unparsable."""
    delta = timedelta(days=days)
    try:
        if m := _ISO.fullmatch(text):
            d = date(int(m[1]), int(m[2]), int(m[3])) + delta
            return d.isoformat()
        if m := _NUMERIC.fullmatch(text):  # day-first (Indian convention)
            d = date(_year(m[4]), int(m[3]), int(m[1])) + delta
            sep, width = m[2], len(m[1])
            year = f"{d.year}" if len(m[4]) == 4 else f"{d.year % 100:02d}"
            return f"{d.day:0{width}d}{sep}{d.month:0{max(len(m[3]), 1)}d}{sep}{year}"
        if m := _DMY_NAME.fullmatch(text):
            mon = _MONTH_INDEX[m[3][:3].lower()]
            d = date(_year(m[4]), mon, int(m[1])) + delta
            name = _MONTH_NAMES[d.month - 1]
            name = name[:3] if _is_abbreviated(m[3], mon) else name
            return f"{d.day:02d}{m[2]}{name}{m[2]}{d.year}"
        if m := _MDY_NAME.fullmatch(text):
            mon = _MONTH_INDEX[m[1][:3].lower()]
            d = date(int(m[3]), mon, int(m[2])) + delta
            name = _MONTH_NAMES[d.month - 1]
            name = name[:3] if _is_abbreviated(m[1], mon) else name
            return f"{name} {d.day}, {d.year}"
    except (ValueError, KeyError, OverflowError):
        return None
    return None


def parse_date_text(text: str) -> date | None:
    """Parse a date string in any format the detector recognises (day-first)."""
    text = text.strip().rstrip(".,;")
    try:
        if m := _ISO.fullmatch(text):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := _NUMERIC.fullmatch(text):
            return date(_year(m[4]), int(m[3]), int(m[1]))
        if m := _DMY_NAME.fullmatch(text):
            return date(_year(m[4]), _MONTH_INDEX[m[3][:3].lower()], int(m[1]))
        if m := _MDY_NAME.fullmatch(text):
            return date(int(m[3]), _MONTH_INDEX[m[1][:3].lower()], int(m[2]))
    except (ValueError, KeyError):
        return None
    return None


class _PersonNumbering:
    """[PERSON_n] numbering: same full name -> same number; a later lone
    first/last name reuses the number of the full name it belongs to."""

    def __init__(self) -> None:
        self._by_name: dict[str, int] = {}
        self._by_token: dict[str, int] = {}
        self._next = 1

    def token_for(self, raw: str) -> str:
        toks = [t.lower() for t in _name_tokens(raw)] or [raw.lower().strip()]
        full = " ".join(toks)
        if len(toks) > 1:
            n = self._by_name.get(full)
            if n is None:
                n = self._new()
                self._by_name[full] = n
            for t in toks:
                self._by_token.setdefault(t, n)
        else:
            n = self._by_token.get(toks[0]) or self._by_name.get(full)
            if n is None:
                n = self._new()
                self._by_name[full] = n
                self._by_token[toks[0]] = n
        return f"[PERSON_{n}]"

    def _new(self) -> int:
        n, self._next = self._next, self._next + 1
        return n


def anonymize(text: str, findings: list[Finding], *, date_policy: str = "redact",
              shift_days: int | None = None) -> str:
    """Return `text` with every (non-overlapping) finding replaced."""
    if date_policy not in DATE_POLICIES:
        raise ValueError(f"date_policy must be one of {DATE_POLICIES}")
    if date_policy == "shift" and shift_days is None:
        raise ValueError("shift_days is required when date_policy='shift'")
    people = _PersonNumbering()
    parts: list[str] = []
    cursor = 0
    for f in sorted(findings, key=lambda x: x.start):
        if f.start < cursor:  # defensive: detector guarantees no overlap
            continue
        parts.append(text[cursor:f.start])
        raw = text[f.start:f.end]
        if f.entity == "PERSON":
            repl = people.token_for(raw)
        elif f.entity == "DATE" and date_policy == "shift":
            repl = shift_date_text(raw, shift_days) or PLACEHOLDERS["DATE"]
        else:
            repl = PLACEHOLDERS.get(f.entity, f"[{f.entity}]")
        parts.append(repl)
        cursor = f.end
    parts.append(text[cursor:])
    return "".join(parts)
