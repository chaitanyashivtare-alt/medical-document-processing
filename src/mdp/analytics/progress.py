"""Longitudinal progress for analysts: one patient across many visits, no identities.

What an analyst gets
  * a separate pseudonym (`AN-...`) derived with a different key domain from the `PT-...` ID that
    administrators and clinicians use, so the two cannot be matched from the outside;
  * visits as "day N since the first visit" and "N days before the latest visit": no calendar dates;
  * age as a group and gender, and only when enough patients share the combination (otherwise the
    value is generalised or left out);
  * lab values, medicines and symptoms per visit, and how each lab moved against the range PRINTED in
    the document.

What it is not: a clinical judgement. "Improving" means the value moved toward (or into) the printed
reference range between the first and the latest visit. A lab without a printed range is shown but gets
no direction ("unclear"). Nothing is filled in.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections import Counter, defaultdict
from datetime import date

from .compute import patient_age_group

ANALYST_ID_RE = re.compile(r"^AN-[0-9A-F]{12}$")
MIN_VISITS = 2
STABLE_BAND = 0.10          # moves smaller than 10% of the printed range width count as stable


def analyst_id(patient_id: str, secret: str) -> str:
    d = hmac.new(secret.encode(), f"analyst:{patient_id}".encode(), hashlib.sha256).hexdigest()
    return "AN-" + d[:12].upper()


def _iso(s: str | None) -> date | None:
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def _distance(v: float, low: float, high: float) -> float:
    """How far outside the printed range, as a share of the range width (0 = inside)."""
    width = (high - low) or max(abs(high), 1.0)
    return (max(low - v, 0.0) + max(v - high, 0.0)) / width


def assess(points: list[dict], rng: dict | None) -> str:
    """improving | worsening | stable | unclear  (first versus latest value, against the printed range)."""
    nums = [p for p in points if isinstance(p["value"], (int, float))]
    if len(nums) < 2:
        return "unclear"
    first, last = nums[0]["value"], nums[-1]["value"]
    if not rng or rng.get("low") is None or rng.get("high") is None:
        return "unclear"
    d0, d1 = _distance(first, rng["low"], rng["high"]), _distance(last, rng["low"], rng["high"])
    if d0 == 0 and d1 == 0:
        return "stable"
    if d0 > 0 and d1 == 0:
        return "improving"                      # moved into the printed range
    if d0 == 0 and d1 > 0:
        return "worsening"                      # moved out of the printed range
    if abs(d1 - d0) < STABLE_BAND:
        return "stable"
    return "improving" if d1 < d0 else "worsening"


def _visits(rec: dict) -> list[dict] | None:
    """Encounters ordered by their (shifted) date, with day offsets. None if dates are missing."""
    enc = [(e["document_id"], _iso(e.get("admission_date"))) for e in rec["encounters"]]
    if len(enc) < MIN_VISITS or any(d is None for _, d in enc):
        return None
    enc.sort(key=lambda x: (x[1], x[0]))
    first, last = enc[0][1], enc[-1][1]
    return [{"n": i + 1, "doc": doc, "day": (d - first).days, "days_before_latest": (last - d).days}
            for i, (doc, d) in enumerate(enc)]


def _timeline(rec: dict) -> dict | None:
    visits = _visits(rec)
    if not visits:
        return None
    by_doc = {v["doc"]: v for v in visits}
    for v in visits:
        v.update({"symptoms": [], "medications": [], "labs": [], "diagnoses": []})
    for s in rec["symptoms"]:
        for d in s["document_ids"]:
            if d in by_doc and s["certainty"] == "stated":
                by_doc[d]["symptoms"].append(s["name"])
    for dx in rec["diagnoses"]:
        for d in dx["document_ids"]:
            if d in by_doc and dx["certainty"] == "stated":
                by_doc[d]["diagnoses"].append(dx["name"])
    meds: dict[str, dict] = {}
    for m in rec["medications"]:
        for e in m["entries"]:
            v = by_doc.get(e["document_id"])
            if v is None:
                continue
            dose = e["dose"]["text"] if e.get("dose") else None
            freq = e["frequency"]["text"] if e.get("frequency") else None
            v["medications"].append({"name": m["name"], "dose": dose, "frequency": freq})
            meds.setdefault(m["name"], {"visits": {}})["visits"][v["n"]] = (dose, freq)
    # medication changes versus the previous visit that listed it
    for v in visits:
        for m in v["medications"]:
            seen = [n for n in sorted(meds[m["name"]]["visits"]) if n < v["n"]]
            if not seen:
                m["change"] = "started" if v["n"] > 1 else "listed"
            else:
                m["change"] = ("unchanged" if meds[m["name"]]["visits"][seen[-1]] == (m["dose"], m["frequency"])
                               else "changed")
    series: dict[str, dict] = {}
    for r in rec["lab_results"]:
        v = by_doc.get(r["document_id"])
        if v is None or r["value"] is None:
            continue
        if r.get("check"):          # a doubtful OCR reading must not drive a trend or a label
            v["labs_left_out"] = v.get("labs_left_out", 0) + 1
            continue
        s = series.setdefault(r["test"], {"test": r["test"], "unit": r.get("unit"),
                                          "range": r.get("reference_range"), "points": []})
        s["points"].append({"n": v["n"], "day": v["day"], "value": r["value"]})
        if s["range"] is None:
            s["range"] = r.get("reference_range")
    markers = []
    for s in series.values():
        s["points"].sort(key=lambda p: p["n"])
        rng = s["range"] if s["range"] and s["range"].get("low") is not None else None
        markers.append({"test": s["test"], "unit": s["unit"],
                        "ref_low": rng["low"] if rng else None, "ref_high": rng["high"] if rng else None,
                        "points": s["points"], "first": s["points"][0]["value"], "latest": s["points"][-1]["value"],
                        "assessment": assess(s["points"], rng)})
    markers.sort(key=lambda m: m["test"])
    # per-visit labs with change from the previous reading of the same test
    last_val: dict[str, float] = {}
    for v in visits:
        for m in markers:
            p = next((p for p in m["points"] if p["n"] == v["n"]), None)
            if p is None:
                continue
            prev = last_val.get(m["test"])
            v["labs"].append({"test": m["test"], "value": p["value"], "unit": m["unit"],
                              "ref_low": m["ref_low"], "ref_high": m["ref_high"],
                              "within_range": (None if m["ref_low"] is None else m["ref_low"] <= p["value"] <= m["ref_high"]),
                              "change": None if prev is None else round(p["value"] - prev, 3)})
            last_val[m["test"]] = p["value"]
    counts = Counter(m["assessment"] for m in markers)
    if not markers or counts["unclear"] == len(markers):
        overall = "unclear"
    elif counts["improving"] and not counts["worsening"]:
        overall = "improving"
    elif counts["worsening"] and not counts["improving"]:
        overall = "worsening"
    elif counts["improving"] and counts["worsening"]:
        overall = "mixed"
    else:
        overall = "stable"
    for v in visits:
        v["symptoms"] = list(dict.fromkeys(v["symptoms"]))
        v["diagnoses"] = list(dict.fromkeys(v["diagnoses"]))
        del v["doc"]                                  # no document IDs reach the analyst
    first_dx = next((d for v in visits for d in v["diagnoses"]), None)
    return {"visits": visits, "markers": markers, "overall": overall,
            "span_days": visits[-1]["day"], "condition": first_dx}


def _generalise(rows: list[dict], k: int) -> None:
    """Drop age group, then gender, from any patient whose combination is shared by fewer than k."""
    for key_fn, field in ((lambda r: (r["condition"], r["gender"], r["age_group"]), "age_group"),
                          (lambda r: (r["condition"], r["gender"]), "gender")):
        counts = Counter(key_fn(r) for r in rows)
        for r in rows:
            if counts[key_fn(r)] < k:
                r[field] = None


def build_progress(records: list[dict], *, secret: str, min_cell: int = 5) -> dict:
    rows, details, skipped = [], {}, 0
    for rec in records:
        t = _timeline(rec)
        if t is None:
            skipped += 1
            continue
        aid = analyst_id(rec["patient_id"], secret)
        g = rec["demographics"]["gender"]
        row = {"analyst_id": aid, "gender": g["value"] if g else None, "age_group": patient_age_group(rec),
               "condition": t["condition"], "visits": len(t["visits"]), "span_days": t["span_days"],
               "overall": t["overall"]}
        rows.append(row)
        details[aid] = {**row, **t}
    # a rare condition is shown as "Other", and age/gender are generalised, so combinations stay shared
    cond_counts = Counter(r["condition"] for r in rows)
    for r in rows:
        if r["condition"] is None or cond_counts[r["condition"]] < min_cell:
            r["condition"] = "Other conditions"
    _generalise(rows, min_cell)
    for r in rows:
        details[r["analyst_id"]].update({k: r[k] for k in ("condition", "gender", "age_group")})
    rows.sort(key=lambda r: r["analyst_id"])
    return {"min_cell_size": min_cell, "patients": rows, "details": details,
            "cohort_trends": _cohort_trends(details, min_cell),
            "overall_counts": _suppressed_counts([r["overall"] for r in rows], min_cell),
            "patients_skipped": skipped,
            "notes": ["Visits are shown as days since the first visit; calendar dates are not available to analysts.",
                      "Improving / worsening compares the first and latest value with the reference range printed in "
                      "the document. It is descriptive, not a clinical judgement.",
                      f"Averages and counts based on fewer than {min_cell} patients are not shown."]}


def _suppressed_counts(values: list[str], k: int) -> dict:
    c = Counter(values)
    return {name: (n if n >= k else f"<{k}") for name, n in sorted(c.items())}


def _cohort_trends(details: dict, k: int) -> list[dict]:
    """Mean value by visit number across patients, only where at least k patients have a reading."""
    acc: dict[str, dict] = defaultdict(lambda: {"unit": None, "low": None, "high": None, "by_visit": defaultdict(list)})
    for d in details.values():
        for m in d["markers"]:
            a = acc[m["test"]]
            a["unit"], a["low"], a["high"] = m["unit"], m["ref_low"], m["ref_high"]
            for p in m["points"]:
                if isinstance(p["value"], (int, float)):
                    a["by_visit"][p["n"]].append(p["value"])
    out = []
    for test, a in sorted(acc.items()):
        pts = [{"visit": n, "mean": round(sum(v) / len(v), 2), "patients": len(v)}
               for n, v in sorted(a["by_visit"].items()) if len(v) >= k]
        if len(pts) >= 2:
            out.append({"test": test, "unit": a["unit"], "ref_low": a["low"], "ref_high": a["high"], "points": pts})
    return out
