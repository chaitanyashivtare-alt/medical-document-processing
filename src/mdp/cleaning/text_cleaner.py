"""Deterministic, idempotent text cleaning.

Goals: make extracted text predictable for PII detection and extraction
without changing the meaning of any value. Cleaning NEVER removes content that
could be a clinical value or identifier; it only normalizes whitespace,
quotes/dashes, invisible characters, PDF artifacts and line endings.

Property relied on by evaluation: for already-clean text (such as the
synthetic documents) clean_text() is the identity, so character offsets in the
ground truth remain valid after cleaning.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_SPACE_CHARS = {
    " ", " ", " ", " ", " ", " ", " ",
    " ", " ", " ", " ", " ", " ", " ",
    " ", "　",
}
_INVISIBLE = {"​", "‌", "‍", "⁠", "﻿", "­"}
_PUNCT_MAP = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-",
    "—": "-", "−": "-",
    "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi",
    "ﬄ": "ffl",
}
_TRANSLATE = {ord(c): " " for c in _SPACE_CHARS}
_TRANSLATE.update({ord(c): None for c in _INVISIBLE})
_TRANSLATE.update({ord(k): v for k, v in _PUNCT_MAP.items()})

_HYPHEN_BREAK = re.compile(r"(?<=[a-z])-\n(?=[a-z])")
_PAGE_LINE = re.compile(
    r"(?i)(page\s*)?\d{1,3}\s*(of|/)\s*\d{1,3}|page\s+\d{1,3}")
_MULTI_SPACE = re.compile(r" {2,}")
_MULTI_BLANK = re.compile(r"\n{3,}")


@dataclass
class CleanResult:
    text: str
    stats: dict = field(default_factory=dict)


def clean_text(text: str) -> CleanResult:
    chars_before = len(text)
    text = unicodedata.normalize("NFC", text)

    # Line endings (Windows CRLF, old Mac CR, form feeds from PDFs).
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n\n")

    text = text.translate(_TRANSLATE)

    # Control characters (keep newline; tabs become a single space).
    text = text.replace("\t", " ")
    control_removed = sum(1 for ch in text
                          if ch != "\n" and unicodedata.category(ch) == "Cc")
    if control_removed:
        text = "".join(ch for ch in text
                       if ch == "\n" or unicodedata.category(ch) != "Cc")

    # Words split across lines by PDF hyphenation: "hemo-\nglobin".
    text, hyphen_fixed = _HYPHEN_BREAK.subn("", text)

    # Per-line whitespace and page-number artifacts.
    out_lines: list[str] = []
    artifacts = 0
    for line in text.split("\n"):
        line = _MULTI_SPACE.sub(" ", line).strip()
        if line and _PAGE_LINE.fullmatch(line):
            artifacts += 1
            continue
        out_lines.append(line)
    text = "\n".join(out_lines)

    text = _MULTI_BLANK.sub("\n\n", text).strip("\n")
    if text:
        text += "\n"

    return CleanResult(text, {
        "chars_before": chars_before,
        "chars_after": len(text),
        "control_chars_removed": control_removed,
        "hyphenated_breaks_fixed": hyphen_fixed,
        "page_artifacts_removed": artifacts,
    })
