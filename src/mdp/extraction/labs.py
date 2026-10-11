"""Laboratory results: test name, numeric value, unit and stated reference range.

A result is only reported when a numeric value (or a clear qualitative word)
follows the test name. A unit that is not written stays null.
"""

from __future__ import annotations

import re
from datetime import date

from .context import NEGATED, assess
from .matcher import LexiconMatcher

_UNIT_MAP = {
    "g/dl": "g/dL", "gm/dl": "g/dL", "gms/dl": "g/dL", "mg/dl": "mg/dL", "mmol/l": "mmol/L",
    "mg/l": "mg/L", "ng/ml": "ng/mL", "pg/ml": "pg/mL", "u/l": "U/L", "iu/l": "IU/L",
    "meq/l": "mEq/L", "umol/l": "umol/L", "µmol/l": "umol/L", "µg/dl": "ug/dL", "ug/dl": "ug/dL",
    "mm/hr": "mm/hr", "mm/h": "mm/hr", "/cumm": "/cumm", "cells/cumm": "cells/cumm",
    "lakhs/cumm": "lakhs/cumm", "10^3/ul": "10^3/uL", "10^3/µl": "10^3/uL",
    "x10^3/ul": "10^3/uL", "x10^3/µl": "10^3/uL", "10^9/l": "10^9/L", "x10^9/l": "10^9/L",
    "10^6/ul": "10^6/uL", "10^12/l": "10^12/L", "%": "%", "fl": "fL", "pg": "pg",
}
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_VALUE = re.compile(
    rf"^[ \t]*(?:\([^)\n]*\))?[ \t]*(?:[:=\-]|is|was|of|level|levels|count)?[ \t]*"
    rf"(?P<cmp><=|>=|<|>|≤|≥)?[ \t]*(?P<val>{_NUM})"
    r"(?:[ \t]*(?P<unit>%|[A-Za-zµ0-9^]+(?:/[A-Za-zµ0-9^]+)+|fL|pg)(?![A-Za-z]))?", re.I)
_QUAL = re.compile(
    r"^[ \t]*(?:[:=\-]|is|was)?[ \t]*(?P<q>non-reactive|not detected|positive|negative|reactive|"
    r"detected|elevated|raised|normal|abnormal)\b", re.I)
_REF = re.compile(
    rf"^[ \t]*[(\[][ \t]*(?:ref(?:erence)?|normal|range|n|nr)?[ \t]*(?:range)?[ \t]*[:\-]?[ \t]*"
    rf"(?P<lo>\d+(?:\.\d+)?)[ \t]*(?:-|–|to)[ \t]*(?P<hi>\d+(?:\.\d+)?)[ \t]*[^)\]\n]{{0,15}}[)\]]", re.I)


def _num(s: str) -> float | int:
    f = float(s.replace(",", ""))
    return int(f) if f.is_integer() and "." not in s else f


def extract_labs(text: str, windows: list[tuple[str, int, int]], matcher: LexiconMatcher,
                 collected: date | None = None) -> tuple[list[dict], list[dict]]:
    results: list[dict] = []
    negated: list[dict] = []
    seen: set[tuple] = set()
    for key, w_start, w_end in windows:
        for m in matcher.find(text, w_start, w_end):
            line_end = text.find("\n", m.end)
            line_end = len(text) if line_end == -1 else line_end
            after = text[m.end:min(line_end, w_end, m.end + 70)]
            entry: dict | None = None
            if v := _VALUE.match(after):
                unit_raw = v["unit"]
                unit = _UNIT_MAP.get(unit_raw.lower(), unit_raw) if unit_raw else None
                value = _num(v["val"])
                cmp_ = v["cmp"].replace("≤", "<=").replace("≥", ">=") if v["cmp"] else None
                rest = after[v.end():]
                ref = None
                if r := _REF.match(rest):
                    lo, hi = float(r["lo"]), float(r["hi"])
                    ref = {"low": lo, "high": hi, "text": f"{r['lo']}-{r['hi']}"}
                within = None
                if ref and cmp_ is None:
                    within = ref["low"] <= float(value) <= ref["high"]
                entry = {"test": m.canonical, "value": value, "value_text": None,
                         "comparator": cmp_, "unit": unit, "reference_range": ref,
                         "within_stated_range": within}
            elif q := _QUAL.match(after):
                entry = {"test": m.canonical, "value": None, "value_text": q["q"].lower(),
                         "comparator": None, "unit": None, "reference_range": None,
                         "within_stated_range": None}
            if entry is None:
                continue
            if assess(text, m.start, m.end).status == NEGATED:
                negated.append({"category": "lab_result", "name": m.canonical, "section": key})
                continue
            sig = (entry["test"], entry["value"], entry["value_text"], entry["unit"])
            if sig in seen:
                continue
            seen.add(sig)
            entry.update({"collected_date": collected.isoformat() if collected else None,
                          "section": key, "span": [m.start, m.end]})
            results.append(entry)
    return results, negated
