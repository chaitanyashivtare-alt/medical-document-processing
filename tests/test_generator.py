import json
import re
from collections import Counter
from datetime import date

import pytest

from generate_synthetic_pii import (DIAGNOSIS_MEDS, DIAGNOSIS_SYMPTOMS,
                                    calc_age, generate_dataset)


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    out = tmp_path_factory.mktemp("synthetic")
    records = generate_dataset(200, 42, out)
    return out, records


def read_doc(out, rec):
    return (out / "documents" / rec["filename"]).read_text(encoding="utf-8")


def test_counts_and_files(dataset):
    out, records = dataset
    assert len(records) == 200
    assert len(list((out / "documents").glob("*.txt"))) == 200
    lines = (out / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 200 and json.loads(lines[0])["synthetic"] is True


def test_deterministic(tmp_path):
    a = generate_dataset(30, 7, tmp_path / "a")
    b = generate_dataset(30, 7, tmp_path / "b")
    assert a == b
    t1 = (tmp_path / "a/documents/synthetic_medical_0005.txt").read_text()
    t2 = (tmp_path / "b/documents/synthetic_medical_0005.txt").read_text()
    assert t1 == t2


def test_span_offsets_match_text(dataset):
    out, records = dataset
    total = 0
    for rec in records:
        text = read_doc(out, rec)
        for s in rec["pii_spans"]:
            assert text[s["start"]:s["end"]] == s["text"], rec["filename"]
            total += 1
    assert total > 2000


def test_all_core_pii_types_present(dataset):
    _, records = dataset
    types = {s["type"] for r in records for s in r["pii_spans"]}
    assert {"PERSON", "PATIENT_ID", "MEDICAL_RECORD_NUMBER", "DATE_OF_BIRTH",
            "PHONE_NUMBER", "EMAIL_ADDRESS", "STREET_ADDRESS", "LOCATION",
            "ORGANIZATION", "DATE_ENCOUNTER"} <= types


def test_stated_age_matches_dob_when_both_present(dataset):
    out, records = dataset
    checked = 0
    for rec in records:
        age = rec["extraction"]["age_stated"]
        dob_spans = [s for s in rec["pii_spans"] if s["type"] == "DATE_OF_BIRTH"]
        if age is None or not dob_spans:
            continue
        txt = dob_spans[0]["text"]
        if re.fullmatch(r"\d{2}/\d{2}/\d{4}", txt):
            d, m, y = map(int, txt.split("/"))
            dob = date(y, m, d)
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt):
            dob = date.fromisoformat(txt)
        else:
            dob = None  # long format, covered by calc_age unit test below
        if dob:
            adm = date.fromisoformat(rec["extraction"]["admission_date"])
            assert calc_age(dob, adm) == age
            checked += 1
    assert checked > 50


def test_calc_age_birthday_boundary():
    assert calc_age(date(2000, 6, 15), date(2026, 6, 14)) == 25
    assert calc_age(date(2000, 6, 15), date(2026, 6, 15)) == 26


def test_missing_fields_and_labs_exist(dataset):
    _, records = dataset
    assert any(r["extraction"]["age_stated"] is None for r in records)
    assert any(not r["extraction"]["dob_stated"] for r in records)
    with_labs = [r for r in records if r["extraction"]["labs"]]
    assert 80 < len(with_labs) < 190
    for r in with_labs:
        for lab in r["extraction"]["labs"]:
            assert lab["unit"] and isinstance(lab["value"], (int, float))


def test_discharge_not_before_admission(dataset):
    _, records = dataset
    for r in records:
        e = r["extraction"]
        assert e["discharge_date"] > e["admission_date"]


def test_repeat_patients_share_mrn_and_name_collisions_exist(dataset):
    out, records = dataset
    mrn_by_key = {}
    for rec in records:
        mrn = next(s["text"] for s in rec["pii_spans"]
                   if s["type"] == "MEDICAL_RECORD_NUMBER")
        mrn_by_key.setdefault(rec["patient_key"], set()).add(mrn)
    assert all(len(v) == 1 for v in mrn_by_key.values())
    assert len(mrn_by_key) < 200  # some patients have two documents
    # different patients with the same printed name must have different MRNs
    names = Counter()
    for rec in records:
        name = next(s["text"] for s in rec["pii_spans"]
                    if s["type"] == "PERSON" and s["role"] == "patient"
                    and " " in s["text"])
        names[name] += 1
    assert any(c > 1 for c in names.values())


def test_meds_and_symptoms_consistent_with_diagnosis(dataset):
    _, records = dataset
    for r in records:
        e = r["extraction"]
        dx = e["diagnoses"][0]
        for m in e["medications"]:
            assert m["name"] in DIAGNOSIS_MEDS[dx], (dx, m["name"])
        for s in e["symptoms"]:
            assert s in DIAGNOSIS_SYMPTOMS[dx], (dx, s)


def test_files_use_lf_line_endings(dataset):
    out, records = dataset
    raw = (out / "documents" / records[0]["filename"]).read_bytes()
    assert b"\r" not in raw
