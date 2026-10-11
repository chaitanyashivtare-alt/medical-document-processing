"""Medication mentions with dose, frequency, route and duration, if stated."""

from __future__ import annotations

import re

from .context import AFFIRMED, NEGATED, assess
from .matcher import LexiconMatcher, Match

_FORM = re.compile(r"(Tab(?:let)?|Cap(?:sule)?|Inj(?:ection)?|Syp|Syrup|Oint(?:ment)?|Susp(?:ension)?|Drops?)\.?[ \t]*$", re.I)
_DOSE = re.compile(r"^[ \t,:\-(]*(?P<v>\d+(?:\.\d+)?)[ \t]*(?P<u>mg|mcg|µg|ug|g|ml|mL|IU|iu|units?|%)\b")

_FREQ_ABBR = [  # case-sensitive abbreviations
    (re.compile(r"\b(?:OD|QD)\b"), "once daily", "QD"),
    (re.compile(r"\b(?:BD|BID|BDS)\b"), "twice daily", "BID"),
    (re.compile(r"\b(?:TDS|TID)\b"), "three times daily", "TID"),
    (re.compile(r"\bQID\b"), "four times daily", "QID"),
    (re.compile(r"\b(?:HS|nocte)\b"), "at night", "HS"),
    (re.compile(r"\b(?:PRN|SOS)\b"), "as required", "PRN"),
    (re.compile(r"\bq(\d{1,2})h\b"), "every {0} hours", "Q{0}H"),
]
_FREQ_WORDS = [
    (re.compile(r"\bonce (?:a day|daily)\b", re.I), "once daily", "QD"),
    (re.compile(r"\btwice (?:a day|daily)\b", re.I), "twice daily", "BID"),
    (re.compile(r"\b(?:thrice|three times) (?:a day|daily)\b", re.I), "three times daily", "TID"),
    (re.compile(r"\bfour times (?:a day|daily)\b", re.I), "four times daily", "QID"),
    (re.compile(r"\b(?:at night|at bedtime)\b", re.I), "at night", "HS"),
    (re.compile(r"\b(?:as required|as needed|when needed|if needed)\b", re.I), "as required", "PRN"),
    (re.compile(r"\bevery (\d{1,2}) hours?\b", re.I), "every {0} hours", "Q{0}H"),
    (re.compile(r"\b(?:once weekly|weekly)\b", re.I), "once weekly", "QW"),
]
_DURATION = re.compile(r"\b(?:for|x)\s*(\d{1,3})\s*(days?|weeks?|months?)\b", re.I)
_ROUTE = re.compile(r"\b(oral(?:ly)?|PO|IV|intravenous(?:ly)?|IM|intramuscular|SC|subcutaneous|topical|inhaled)\b")
_ROUTE_MAP = {"oral": "oral", "orally": "oral", "PO": "oral", "IV": "intravenous",
              "intravenous": "intravenous", "intravenously": "intravenous", "IM": "intramuscular",
              "intramuscular": "intramuscular", "SC": "subcutaneous", "subcutaneous": "subcutaneous",
              "topical": "topical", "inhaled": "inhaled"}
_DISCONTINUE = re.compile(r"\b(?:stopped|discontinued|stop|withheld|held|omitted|avoid)\b", re.I)


def _tail(text: str, end: int, limit: int) -> str:
    seg = text[end:min(limit, end + 90)]
    cut = re.search(r"(?<!\d)\.(?=\s|$)|[;\n]", seg)
    return seg[:cut.start()] if cut else seg


def _frequency(tail: str) -> dict | None:
    for rx, label, code in _FREQ_ABBR + _FREQ_WORDS:
        m = rx.search(tail)
        if m:
            g = m.groups()
            return {"text": label.format(*g), "code": code.format(*g)}
    return None


def extract_medications(text: str, windows: list[tuple[str, int, int]],
                        matcher: LexiconMatcher) -> tuple[list[dict], list[dict], int]:
    meds: list[dict] = []
    negated: list[dict] = []
    family_skipped = 0
    seen: set[str] = set()
    for key, w_start, w_end in windows:
        found: list[Match] = matcher.find(text, w_start, w_end)
        for i, m in enumerate(found):
            ctx = assess(text, m.start, m.end)
            if ctx.family:
                family_skipped += 1
                continue
            if ctx.status == NEGATED:
                negated.append({"category": "medication", "name": m.canonical, "section": key})
                continue
            limit = found[i + 1].start if i + 1 < len(found) else w_end
            tail = _tail(text, m.end, limit)
            dose = None
            if d := _DOSE.match(tail):
                v = float(d["v"])
                dose = {"value": int(v) if v.is_integer() else v, "unit": d["u"].replace("µg", "mcg"),
                        "text": f"{d['v']} {d['u']}"}
            form = None
            if f := _FORM.search(text[max(w_start, m.start - 12):m.start]):
                form = f.group(1).lower()
            duration = None
            if du := _DURATION.search(tail):
                duration = {"value": int(du.group(1)), "unit": du.group(2).lower().rstrip("s")}
            route = None
            if r := _ROUTE.search(tail):
                route = _ROUTE_MAP.get(r.group(1), _ROUTE_MAP.get(r.group(1).lower()))
            pre = text[max(w_start, m.start - 25):m.start]
            status = "discontinued" if _DISCONTINUE.search(pre) else "prescribed"
            sig = (m.canonical, status)
            if sig in seen:
                continue
            seen.add(sig)
            meds.append({
                "name": m.canonical, "dose": dose, "frequency": _frequency(tail),
                "route": route, "form": form, "duration": duration, "status": status,
                "certainty": "stated" if ctx.status == AFFIRMED else "uncertain",
                "section": key, "span": [m.start, m.end]})
    return meds, negated, family_skipped
