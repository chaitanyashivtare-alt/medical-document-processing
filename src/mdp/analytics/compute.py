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


def compute_analytics(records: list[dict], *, min_cell: int = DEFAULT_MIN_CELL,
                      processing: dict | None = None) -> dict:
    k = min_cell
    n = len(records)
    docs = sum(r["document_count"] for r in records)

    dx, meds, genders, ages = Counter(), Counter(), Counter(), Counter()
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
        ages[age_group(_patient_age(r))] += 1
        for f in r["missing_in_all_documents"]:
            missing[f] += 1
        if not r["demographics"]["age_by_document"]:
            missing["age"] += 1
        if not g:
            missing["gender"] += 1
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
        "lab_summary": _lab_summary(lab_rows, k),
        "missing_fields": [{"field": f, "patients_missing": _supp(c, k)}
                           for f, c in sorted(missing.items())],
        "processing": processing or {},
        "notes": [
            "Counts are patients, not documents. Only 'stated' diagnoses are counted.",
            f"Values below {k} are shown as '<{k}' to protect individuals.",
            "Age group uses a stated age from one document per patient; it is not age today.",
            "Descriptive statistics only. Not diagnostic or clinical advice.",
        ],
    }
