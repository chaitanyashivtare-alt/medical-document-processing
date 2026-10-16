"""Stage 5 tests: aggregation, small-cell suppression, exports."""

import csv
import json
from collections import defaultdict

import pytest

from mdp.analytics import compute_analytics, export_all
from mdp.analytics.compute import age_group
from mdp.analytics.export import _safe_cell


def rec(pid, dx=("Asthma",), meds=("Metformin",), age=40, gender="male", labs=(), docs=1, certainty="stated"):
    return {
        "patient_id": pid, "linked_by": "mrn_exact", "document_count": docs,
        "document_ids": [f"DOC-{pid}"],
        "demographics": {"gender": {"value": gender, "evidence": "stated"} if gender else None,
                         "age_by_document": [{"document_id": "D", "age_years": age}] if age is not None else []},
        "diagnoses": [{"name": d, "document_ids": ["D"], "certainty": certainty} for d in dx],
        "symptoms": [], "procedures": [], "past_history": [],
        "encounters": [{"document_id": "D", "length_of_stay_days": None}],
        "medications": [{"name": m, "document_ids": ["D"], "entries": []} for m in meds],
        "lab_results": [{"document_id": "D", "test": t, "value": v, "unit": u,
                         "within_stated_range": w} for t, v, u, w in labs],
        "missing_in_all_documents": ["lab_results"] if not labs else [], "warnings": [],
    }


def test_age_groups_boundaries():
    assert [age_group(a) for a in (0, 17, 18, 39, 40, 59, 60, 79, 80, 89, 90, 101, None)] == \
        ["0-17", "0-17", "18-39", "18-39", "40-59", "40-59", "60-79", "60-79", "80-89", "80-89", "90+", "90+", "unknown"]


def test_small_counts_are_suppressed_everywhere():
    recs = [rec(f"PT-{i}") for i in range(7)] + [rec("PT-X", dx=("Rare disease",), meds=("RareDrug",), age=95)]
    a = compute_analytics(recs, min_cell=5)
    dx = {d["name"]: d for d in a["diagnoses"]}
    assert dx["Asthma"]["patients"] == 7 and dx["Rare disease"]["patients"] == "<5"
    assert dx["Rare disease"]["percent"] is None
    assert {m["name"]: m["patients"] for m in a["medications"]}["RareDrug"] == "<5"
    assert {g["group"]: g["patients"] for g in a["age_groups"]}["90+"] == "<5"
    blob = json.dumps(a)
    assert '"patients": 1' not in blob and '"patients": 2' not in blob


def test_uncertain_diagnoses_are_not_counted():
    a = compute_analytics([rec(f"PT-{i}", certainty="uncertain") for i in range(8)])
    assert a["diagnoses"] == []


def test_missing_values_are_counted_not_filled():
    a = compute_analytics([rec(f"PT-{i}", age=None, gender=None) for i in range(6)])
    miss = {m["field"]: m["patients_missing"] for m in a["missing_fields"]}
    assert miss["age"] == 6 and miss["gender"] == 6
    assert {g["group"]: g["patients"] for g in a["age_groups"]}["unknown"] == 6


def test_lab_summary_stats_and_hidden_when_few_patients():
    labs = lambda v: [("Hemoglobin", v, "g/dL", v >= 12)]
    many = compute_analytics([rec(f"PT-{i}", labs=labs(10 + i)) for i in range(6)])
    row = many["lab_summary"][0]
    assert (row["min"], row["max"], row["median"]) == (10, 15, 12.5)
    assert row["with_stated_range"] == 6 and row["outside_stated_range"] == 2
    few = compute_analytics([rec(f"PT-{i}", labs=labs(10 + i)) for i in range(3)])
    assert few["lab_summary"][0]["mean"] is None and few["lab_summary"][0]["patients"] == "<5"


def test_mixed_units_are_not_averaged():
    recs = [rec(f"PT-{i}", labs=[("Glucose", 100, "mg/dL" if i % 2 else "mmol/L", None)]) for i in range(8)]
    row = compute_analytics(recs)["lab_summary"][0]
    assert row["mean"] is None and "mixed units" in row["note"]


def test_csv_formula_injection_is_neutralised():
    assert _safe_cell("=HYPERLINK(1)") == "'=HYPERLINK(1)" and _safe_cell("Asthma") == "Asthma"


def test_exports_written_and_csv_has_one_row_per_patient(tmp_path):
    recs = [rec(f"PT-{i}") for i in range(6)]
    paths = export_all(recs, compute_analytics(recs), tmp_path)
    rows = list(csv.DictReader(open(paths["master_csv"], encoding="utf-8-sig")))
    assert len(rows) == 6 and rows[0]["age_group"] == "40-59"
    from openpyxl import load_workbook
    wb = load_workbook(paths["analytics_xlsx"])
    assert {"Summary", "Diagnoses", "Lab summary"} <= set(wb.sheetnames)
    assert json.loads(open(paths["analytics_json"], encoding="utf-8").read())["totals"]["patients"] == 6


# ---------------- against the synthetic ground truth ----------------

def test_counts_match_ground_truth(synthetic, tmp_path):
    pytest.importorskip("presidio_analyzer")
    from mdp.ingestion import ingest_directory
    from mdp.pii import Deidentifier
    from mdp.pipeline import build_records_batch
    from mdp.analytics import load_patient_records
    out, records = synthetic
    src = tmp_path / "src"
    src.mkdir()
    subset = records[:80]
    for r in subset:
        (src / r["filename"]).write_text((out / "documents" / r["filename"]).read_text(encoding="utf-8"),
                                         encoding="utf-8")
    key = "k"
    build_records_batch(ingest_directory(src), Deidentifier(date_policy="shift", ner_hints=False, key=key),
                        tmp_path / "pt", key=key)
    a = compute_analytics(load_patient_records(tmp_path / "pt"), min_cell=1)
    truth = defaultdict(set)
    for r in subset:
        for d in r["extraction"]["diagnoses"]:
            truth[d].add(r["patient_key"])
    got = {d["name"]: d["patients"] for d in a["diagnoses"]}
    assert got == {k: len(v) for k, v in truth.items()}
    assert a["totals"]["patients"] == len({r["patient_key"] for r in subset})


def test_missing_fields_count_each_patient_once():
    # the extractor already lists age/gender in missing_in_all_documents; they must not be added twice
    r = rec("PT-1", age=None, gender=None)
    r["missing_in_all_documents"] = ["age", "gender", "lab_results"]
    a = compute_analytics([{**r, "patient_id": f"PT-{i}"} for i in range(6)])
    miss = {m["field"]: m["patients_missing"] for m in a["missing_fields"]}
    assert miss == {"age": 6, "gender": 6, "lab_results": 6}


def test_symptoms_procedures_and_length_of_stay():
    recs = []
    for i in range(6):
        r = rec(f"PT-{i}")
        r["symptoms"] = [{"name": "fever", "certainty": "stated"}, {"name": "cough", "certainty": "uncertain"}]
        r["procedures"] = [{"name": "Chest X-ray", "certainty": "stated"}]
        r["encounters"] = [{"document_id": "D", "length_of_stay_days": 2 + i}]
        recs.append(r)
    a = compute_analytics(recs)
    assert [s["name"] for s in a["symptoms"]] == ["fever"]          # uncertain not counted
    assert a["procedures"][0]["patients"] == 6
    assert (a["length_of_stay"]["min"], a["length_of_stay"]["max"], a["length_of_stay"]["median"]) == (2, 7, 4.5)
    assert a["documents_per_patient"] == [{"documents": 1, "patients": 6}]


def test_length_of_stay_unavailable_when_dates_removed():
    a = compute_analytics([rec(f"PT-{i}") for i in range(6)])      # encounters have no values
    assert a["length_of_stay"]["median"] is None and "not available" in a["length_of_stay"]["note"]


def test_age_90_plus_band_is_not_unknown():
    old = rec("PT-OLD")
    old["demographics"]["age_by_document"] = [{"document_id": "D", "age_years": None, "band": "90+"}]
    a = compute_analytics([old] + [rec(f"PT-{i}") for i in range(6)], min_cell=1)
    groups = {g["group"]: g["patients"] for g in a["age_groups"]}
    assert groups["90+"] == 1 and groups.get("unknown", 0) == 0
    assert "age" not in {m["field"] for m in a["missing_fields"]}


def test_cross_analytics_suppress_small_cells_and_skip_rare_diagnoses():
    recs = ([rec(f"PT-M{i}", dx=("Asthma",), meds=("Salbutamol",), age=45, gender="male") for i in range(6)]
            + [rec(f"PT-F{i}", dx=("Asthma",), meds=("Salbutamol", "Prednisolone"), age=25, gender="female") for i in range(3)]
            + [rec("PT-R", dx=("Rare disease",), meds=("RareDrug",), age=95)])
    a = compute_analytics(recs, min_cell=5)
    # a diagnosis below the minimum group size never appears in the cross tables
    assert [r["name"] for r in a["dx_by_age"]["rows"]] == ["Asthma"]
    row = a["dx_by_age"]["rows"][0]
    assert row["total"] == 9
    assert dict(zip(a["dx_by_age"]["age_groups"], row["cells"]))["40-59"] == 6
    assert dict(zip(a["dx_by_age"]["age_groups"], row["cells"]))["18-39"] == "<5"       # 3 patients hidden
    assert a["dx_by_gender"]["rows"][0]["cells"] == ["<5", 6]                             # female 3 hidden, male 6
    treat = a["treatment_patterns"][0]
    assert treat["diagnosis"] == "Asthma" and treat["patients"] == 9
    assert [m["name"] for m in treat["medications"]] == ["Salbutamol"]                   # Prednisolone: 3 < 5
    assert "RareDrug" not in json.dumps(a["treatment_patterns"])
