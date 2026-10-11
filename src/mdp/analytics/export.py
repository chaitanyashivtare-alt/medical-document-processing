"""Exports: master CSV (one row per patient), analytics JSON, Excel workbook.

The master CSV contains pseudonymous IDs and extracted facts only; it is NOT
small-cell protected (it is patient-level), so treat it like the patient JSON.
The analytics JSON and Excel workbook contain only suppressed aggregates.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from .compute import _patient_age, patient_age_group

MASTER_COLUMNS = ["patient_id", "linked_by", "document_count", "gender", "age_years", "age_group",
                  "diagnoses", "symptoms", "procedures", "medications", "lab_result_count",
                  "abnormal_labs_vs_stated_range", "warnings"]


def _safe_cell(v) -> str:
    """Neutralise spreadsheet formula injection in text cells."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


def master_rows(records: list[dict]) -> list[dict]:
    rows = []
    for r in records:
        age = _patient_age(r)
        g = r["demographics"]["gender"]
        labs = r["lab_results"]
        rows.append({
            "patient_id": r["patient_id"], "linked_by": r["linked_by"],
            "document_count": r["document_count"], "gender": g["value"] if g else "",
            "age_years": "" if age is None else age, "age_group": patient_age_group(r),
            "diagnoses": "; ".join(d["name"] for d in r["diagnoses"] if d["certainty"] == "stated"),
            "symptoms": "; ".join(d["name"] for d in r["symptoms"] if d["certainty"] == "stated"),
            "procedures": "; ".join(d["name"] for d in r["procedures"]),
            "medications": "; ".join(m["name"] for m in r["medications"]),
            "lab_result_count": len(labs),
            "abnormal_labs_vs_stated_range": sum(1 for x in labs if x.get("within_stated_range") is False),
            "warnings": "; ".join(r["warnings"]),
        })
    return rows


def write_master_csv(records: list[dict], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:   # BOM: opens cleanly in Excel
        w = csv.DictWriter(fh, fieldnames=MASTER_COLUMNS)
        w.writeheader()
        for row in master_rows(records):
            w.writerow({k: _safe_cell(v) if isinstance(v, str) else v for k, v in row.items()})


def write_excel(analytics: dict, path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Metric", "Value"])
    for k, v in analytics["totals"].items():
        ws.append([k.replace("_", " "), v])
    ws.append([])
    for note in analytics["notes"]:
        ws.append([note])

    def sheet(title: str, rows: list[dict]):
        s = wb.create_sheet(title)
        if not rows:
            s.append(["no data"])
            return
        cols = list(rows[0].keys())
        s.append(cols)
        for r in rows:
            s.append([_safe_cell(r[c]) if isinstance(r[c], str) else
                      (", ".join(r[c]) if isinstance(r[c], list) else r[c]) for c in cols])

    for title, key in (("Diagnoses", "diagnoses"), ("Medications", "medications"),
                       ("Age groups", "age_groups"), ("Gender", "gender"),
                       ("Symptoms", "symptoms"), ("Procedures", "procedures"),
                       ("Lab summary", "lab_summary"), ("Missing fields", "missing_fields")):
        sheet(title, analytics[key])
    sheet("Length of stay", [analytics["length_of_stay"]])
    if analytics.get("processing"):
        sheet("Processing", [{"metric": k, "value": json.dumps(v) if isinstance(v, (dict, list)) else v}
                             for k, v in analytics["processing"].items()])
    for s in wb.worksheets:
        for c in s[1]:
            c.font = Font(bold=True)
        for col in s.columns:
            s.column_dimensions[col[0].column_letter].width = min(
                60, max(12, *(len(str(c.value or "")) for c in col)))
    wb.save(path)


def export_all(records: list[dict], analytics: dict, out_dir: str | Path) -> dict[str, str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {"master_csv": out / "patients_master.csv", "analytics_json": out / "analytics.json",
             "analytics_xlsx": out / "analytics.xlsx", "summary_pdf": out / "cohort_summary.pdf"}
    write_master_csv(records, paths["master_csv"])
    paths["analytics_json"].write_text(json.dumps(analytics, indent=2, ensure_ascii=False),
                                       encoding="utf-8", newline="\n")
    write_excel(analytics, paths["analytics_xlsx"])
    from .report_pdf import write_summary_pdf
    write_summary_pdf(analytics, paths["summary_pdf"])
    return {k: str(v) for k, v in paths.items()}
