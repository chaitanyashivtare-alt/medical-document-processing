"""Review flags for text that was read by OCR.

OCR confidence says how sure the engine is about its characters, not whether a number is right:
a dropped decimal point ("1.9" read as "19") or a broken range ("0.6-1.2" read as "0.61.2") can
come with high confidence. So each extracted result is also checked for the typical signs of a
misread, and anything doubtful is marked for a person to compare with the original scan.

Nothing is corrected or guessed here. A line that cannot be read is simply not reported.
What this CANNOT see: a line that OCR missed completely. That is why every OCR document is
shown next to its original and why the low-confidence pages are listed.
"""

from __future__ import annotations

import re

_REF_WORD = re.compile(r"\bref(?:erence)?\b|\(\s*[\d.]+\s*[-–]", re.I)
_DIGITS = re.compile(r"\d")
LOOSE_FACTOR = 5          # a value this many times outside the printed range looks like a misread


def _line_at(text: str, pos: int) -> str:
    a = text.rfind("\n", 0, pos) + 1
    b = text.find("\n", pos)
    return text[a:] if b == -1 else text[a:b]


def review_labs(text: str, labs: list[dict]) -> list[dict]:
    """Add `check` (a short reason) to every lab result that looks like it was misread.
    Returns the list of flags: {"item": "lab", "test", "value", "reason"}."""
    flags: list[dict] = []
    covered: set[str] = set()
    for lab in labs:
        span = lab.get("span")
        line = _line_at(text, span[0]) if span else ""
        if line:
            covered.add(line)
        reasons: list[str] = []
        ref = lab.get("reference_range")
        value = lab.get("value")
        if line and _REF_WORD.search(line) and not ref:
            reasons.append("printed reference range could not be read")
        if ref and ref["low"] >= ref["high"]:
            reasons.append("reference range looks wrong")
        if (ref and isinstance(value, (int, float)) and lab.get("comparator") is None and ref["high"] > 0
                and (value > LOOSE_FACTOR * ref["high"] or value * LOOSE_FACTOR < ref["low"])):
            reasons.append("value is far outside the printed range; a decimal point may have been lost")
        if isinstance(value, (int, float)) and not lab.get("unit"):
            reasons.append("unit was not read")
        if reasons:
            lab["check"] = "; ".join(reasons)
            flags.append({"item": "lab", "test": lab.get("test"), "value": value, "reason": lab["check"]})
    # a result line (it prints a reference range) that produced no result at all
    for line in text.splitlines():
        if line in covered or not _REF_WORD.search(line) or not _DIGITS.search(line):
            continue
        flags.append({"item": "line", "test": None, "value": None,
                      "reason": "a result line was read but could not be understood"})
    return flags


def review_ocr(text: str, labs: list[dict], ocr: dict) -> dict:
    """Return the OCR summary with `field_flags`, `needs_check` and plain-language `reasons`."""
    flags = review_labs(text, labs)
    low = list(ocr.get("low_confidence_pages") or [])
    reasons = []
    if low:
        reasons.append("low-confidence page(s): " + ", ".join(str(p) for p in low))
    if flags:
        reasons.append(f"{len(flags)} value(s) look misread")
    return {**ocr, "field_flags": flags, "needs_check": bool(low or flags), "reasons": reasons}
