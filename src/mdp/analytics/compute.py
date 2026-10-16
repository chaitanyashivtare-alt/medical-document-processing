"""Aggregate statistics over patient records (never over raw text).

Small-cell suppression: any count below `min_cell` is replaced by "<min_cell" so a
rare diagnosis or an age band with one person cannot point at an individual.
Only facts the documents stated are counted: uncertain findings are excluded from
diagnosis counts, and missing values are counted as missing, never filled in.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ANALYTICS_SCHEMA_VERSION = "1.0"
DEFAULT_MIN_CELL = 5
AGE_GROUPS = ["0-17", "18-39", "40-59", "60-79", "80-89", "90+"]


def age_group(age: float | None) -> str:
    if age is None:
        return "unknown"
    for upper, label in ((18, "0-17"), (40, "18-39"), (60, "40-59"), (80, "60-79"), (90, "80-89")):
        if age < upper:
            return label
    return "90+"


def load_patient_records(folder: str | Path) -> list[dict]:
    recs = []
    for p in sorted(Path(folder).glob("PT*.json")):
        recs.append(json.loads(p.read_text(encoding="utf-8")))
    return recs


def _supp(n: int, k: int):
    return n if n >= k else f"<{k}"


def _ranked(counter: Counter, k: int, total: int) -> list[dict]:
    rows = []
    for name, n in sorted(counter.items(), key=lambda x: (-x[1], x[0].lower())):
        rows.append({"name": name, "patients": _supp(n, k),
                     "percent": round(100 * n / total, 1) if n >= k and total else None})
    return rows


def patient_age_group(rec: dict) -> str:
    """Age group of a record. A generalised 90+ age has no number but is not 'unknown'."""
    ages = rec["demographics"]["age_by_document"]
    if not ages:
        return "unknown"
    if ages[0]["age_years"] is None:
        return ages[0].get("band") or "unknown"
    return age_group(ages[0]["age_years"])


def _patient_age(rec: dict) -> float | None:
    """Age stated in the patient's earliest-listed document (documents are sorted by ID,
    not by date, so this is 'a stated age', not 'age today')."""
    ages = rec["demographics"]["age_by_document"]
    return ages[0]["age_years"] if ages else None


def _lab_summary(rows: list[dict], k: int) -> list[dict]:
    by_test: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_test[r["test"]].append(r)
    out = []
    for test, items in sorted(by_test.items()):
        numeric = [i for i in items if isinstance(i.get("value"), (int, float))]
        units = sorted({i["unit"] for i in numeric if i.get("unit")})
        patients = len({i["patient_id"] for i in numeric})
        row = {"test": test, "results": len(items), "numeric_results": len(numeric),
               "patients": _supp(patients, k), "units": units}
        if patients < k:
            row.update(min=None, median=None, mean=None, max=None, outside_stated_range=None,
                       with_stated_range=None, note=f"fewer than {k} patients: statistics hidden")
        elif len(units) > 1:
            row.update(min=None, median=None, mean=None, max=None, outside_stated_range=None,
                       with_stated_range=None, note="mixed units: statistics not computed")
        else:
            vals = [i["value"] for i in numeric]
            ranged = [i for i in numeric if i.get("within_stated_range") is not None]
            row.update(min=min(vals), median=round(statistics.median(vals), 2),
                       mean=round(statistics.fmean(vals), 2), max=max(vals),
                       with_stated_range=len(ranged),
                       outside_stated_range=sum(1 for i in ranged if i["within_stated_range"] is False),
                       note=None)
        out.append(row)
    return out


def _los_summary(values: list[int], k: int, encounters: int) -> dict:
    """Length of stay is shift-invariant, so it survives date shifting; with date
    redaction there are no values and the summary says so."""
    base = {"encounters": encounters, "encounters_with_value": len(values)}
    if len(values) < k:
        return {**base, "min": None, "median": None, "mean": None, "max": None,
                "note": ("not available: dates were removed or too few encounters"
                         if not values else f"fewer than {k} encounters: statistics hidden")}
    return {**base, "min": min(values), "median": statistics.median(values),
            "mean": round(statistics.fmean(values), 1), "max": max(values), "note": None}


def _cross_analytics(records: list[dict], k: int, top_dx: int = 6, top_meds: int = 4) -> dict:
    """Relationships between facts. Every cell is a patient count and goes through the same
    small-cell suppression; a diagnosis that cannot reach `k` patients is left out of these
    tables instead of being listed with a hidden number."""
    dx_sets = [{d["name"] for d in r["diagnoses"] if d["certainty"] == "stated"} for r in records]
    totals = Counter(name for s in dx_sets for name in s)
    common = [name for name, c in sorted(totals.items(), key=lambda x: (-x[1], x[0].lower()))
              if c >= k][:top_dx]
    ages = [patient_age_group(r) for r in records]
    sexes = [(r["demographics"]["gender"] or {}).get("value", "unknown") for r in records]
    med_sets = [{m["name"] for m in r["medications"]} for r in records]

    age_rows, sex_rows, treat_rows = [], [], []
    for name in common:
        idx = [i for i, s in enumerate(dx_sets) if name in s]
        age_rows.append({"name": name, "total": totals[name], "cells": [
            _supp(sum(1 for i in idx if ages[i] == g), k) for g in AGE_GROUPS]})
        sex_rows.append({"name": name, "total": totals[name], "cells": [
            _supp(sum(1 for i in idx if sexes[i] == g), k) for g in ("female", "male")]})
        meds = Counter(m for i in idx for m in med_sets[i])
        top = [{"name": m, "patients": c, "percent": round(100 * c / totals[name], 1)}
               for m, c in sorted(meds.items(), key=lambda x: (-x[1], x[0].lower())) if c >= k][:top_meds]
        treat_rows.append({"diagnosis": name, "patients": totals[name], "medications": top})
    return {"dx_by_age": {"age_groups": list(AGE_GROUPS), "rows": age_rows},
            "dx_by_gender": {"groups": ["female", "male"], "rows": sex_rows},
            "treatment_patterns": treat_rows}


def compute_analytics(records: list[dict], *, min_cell: int = DEFAULT_MIN_CELL,
                      processing: dict | None = None) -> dict:
    k = min_cell
    n = len(records)
    docs = sum(r["document_count"] for r in records)

    dx, meds, genders, ages = Counter(), Counter(), Counter(), Counter()
    symptoms, procedures, doc_counts = Counter(), Counter(), Counter()
    los: list[int] = []
    missing: Counter = Counter()
    lab_rows: list[dict] = []
    for r in records:
        for d in r["diagnoses"]:
            if d["certainty"] == "stated":
                dx[d["name"]] += 1
        for m in r["medications"]:
            meds[m["name"]] += 1
        g = r["demographics"]["gender"]
        genders[g["value"] if g else "unknown"] += 1
        ages[patient_age_group(r)] += 1
        gaps = set(r["missing_in_all_documents"])      # a set: each patient counts once per field
        if not r["demographics"]["age_by_document"]:
            gaps.add("age")
        if not g:
            gaps.add("gender")
        missing.update(gaps)
        for sym in r["symptoms"]:
            if sym["certainty"] == "stated":
                symptoms[sym["name"]] += 1
        for pr in r["procedures"]:
            procedures[pr["name"]] += 1
        los += [e["length_of_stay_days"] for e in r["encounters"]
                if isinstance(e.get("length_of_stay_days"), int)]
        doc_counts[r["document_count"]] += 1
        lab_rows += [{**lab, "patient_id": r["patient_id"]} for lab in r["lab_results"]]

    age_rows = [{"group": g, "patients": _supp(ages.get(g, 0), k)}
                for g in AGE_GROUPS + ["unknown"] if ages.get(g, 0) or g in AGE_GROUPS]
    return {
        "schema_version": ANALYTICS_SCHEMA_VERSION,
        "min_cell_size": k,
        "totals": {"patients": n, "documents": docs,
                   "patients_with_multiple_documents": _supp(
                       sum(1 for r in records if r["document_count"] > 1), k),
                   "patients_with_warnings": sum(1 for r in records if r["warnings"])},
        "diagnoses": _ranked(dx, k, n),
        "medications": _ranked(meds, k, n),
        "age_groups": age_rows,
        "gender": [{"group": g, "patients": _supp(c, k)} for g, c in sorted(genders.items())],
        "symptoms": _ranked(symptoms, k, n),
        "procedures": _ranked(procedures, k, n),
        "length_of_stay": _los_summary(los, k, sum(len(r["encounters"]) for r in records)),
        **_cross_analytics(records, k),
        "documents_per_patient": [{"documents": d, "patients": _supp(c, k)}
                                  for d, c in sorted(doc_counts.items())],
        "lab_summary": _lab_summary(lab_rows, k),
        "missing_fields": [{"field": f, "patients_missing": _supp(c, k)}
                           for f, c in sorted(missing.items())],
        "processing": processing or {},
        "notes": [
            "Counts are patients, not documents. Only 'stated' diagnoses and symptoms are counted.",
            f"Values below {k} are shown as '<{k}' to protect individuals.",
            "Age group uses a stated age from one document per patient; it is not age today.",
            "Descriptive statistics only. Not diagnostic or clinical advice.",
        ],
    }
