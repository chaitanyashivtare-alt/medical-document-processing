"""Stage 4 tests: pseudonymous patient IDs, linking rules, patient records."""

import json
import re
from datetime import date

import pytest

pytest.importorskip("presidio_analyzer")

from mdp.pii.detector import Finding  # noqa: E402
from mdp.records import build_patient_records, derive_linkage  # noqa: E402
from mdp.records.linkage import normalize_mrn  # noqa: E402

KEY = "unit-test-key"


def f(text, needle, entity="MEDICAL_RECORD_NUMBER"):
    i = text.index(needle)
    return Finding(entity, i, i + len(needle), 0.9, "t")


def test_mrn_normalisation():
    assert normalize_mrn("MRN-181670") == normalize_mrn("mrn 181670") == normalize_mrn("181670") == "181670"
    assert normalize_mrn("12") is None


def test_same_mrn_same_id_and_id_hides_mrn():
    a = "MRN: MRN-181670 name"
    b = "Record No 181670"
    la = derive_linkage(a, [f(a, "MRN-181670")], "DOC-1", key=KEY)
    lb = derive_linkage(b, [f(b, "181670")], "DOC-2", key=KEY)
    assert la.patient_id == lb.patient_id and la.linked_by == "mrn_exact"
    assert "181670" not in la.patient_id
    other = derive_linkage(a, [f(a, "MRN-181670")], "DOC-1", key="another-key")
    assert other.patient_id != la.patient_id          # key dependent


def test_no_or_conflicting_mrn_is_not_linked():
    t = "MRN-111111 and MRN-222222"
    none = derive_linkage("no ids", [], "DOC-9", key=KEY)
    multi = derive_linkage(t, [f(t, "MRN-111111"), f(t, "MRN-222222")], "DOC-9", key=KEY)
    assert none.linked_by == multi.linked_by == "none"
    assert none.patient_id.startswith("PTU-") and multi.warning == "multiple_mrn_found_not_linked"
    # unlinked documents never merge with each other
    assert derive_linkage("x", [], "DOC-A", key=KEY).patient_id != none.patient_id


def test_name_alone_never_links():
    # same name, no MRN: two separate records
    a = derive_linkage("Karan Khan", [Finding("PERSON", 0, 10, 0.9, "t")], "DOC-1", key=KEY)
    b = derive_linkage("Karan Khan", [Finding("PERSON", 0, 10, 0.9, "t")], "DOC-2", key=KEY)
    assert a.patient_id != b.patient_id


def test_missing_key_is_an_error(monkeypatch):
    monkeypatch.delenv("MDP_PSEUDONYM_KEY", raising=False)
    with pytest.raises(RuntimeError):
        derive_linkage("x", [], "DOC-1")


def _item(doc, pid, gender="male", age=40, dx=("Asthma",), labs=()):
    ex = {"demographics": {"gender": {"value": gender, "evidence": "stated"} if gender else None,
                           "age": {"value": age, "unit": "years", "age_years": age, "evidence": "stated"}},
          "encounter": {"admission_date": None, "discharge_date": None, "length_of_stay_days": None,
                        "dates_shifted": False, "dates_redacted": True},
          "diagnoses": [{"name": n, "certainty": "stated", "section": "diagnosis", "span": [0, 1]} for n in dx],
          "symptoms": [], "procedures": [], "past_history": [],
          "medications": [{"name": "Metformin", "dose": {"value": 500}, "section": "treatment", "span": [0, 1]}],
          "lab_results": [{"test": t, "value": v, "unit": "g/dL", "section": "labs", "span": [0, 1]} for t, v in labs],
          "missing_fields": ["admission_date", "discharge_date"], "warnings": []}
    return {"document_id": doc, "patient_id": pid, "linked_by": "mrn_exact", "link_warning": None,
            "extraction": ex, "privacy": {"residual_check": "clean", "date_policy": "redact"}}


def test_records_group_by_patient_and_keep_provenance():
    recs = build_patient_records([
        _item("DOC-1", "PT-A", labs=[("Hemoglobin", 9.8)]),
        _item("DOC-2", "PT-A", dx=("Asthma", "Pneumonia"), labs=[("Hemoglobin", 11.0)]),
        _item("DOC-3", "PT-B"),
    ])
    a = next(r for r in recs if r["patient_id"] == "PT-A")
    assert a["document_count"] == 2 and len(recs) == 2
    asthma = next(d for d in a["diagnoses"] if d["name"] == "Asthma")
    assert asthma["document_ids"] == ["DOC-1", "DOC-2"]
    assert [x["value"] for x in a["lab_results"]] == [9.8, 11.0]   # timeline kept, not averaged
    assert all("span" not in x for x in a["lab_results"])
    assert a["medications"][0]["document_ids"] == ["DOC-1", "DOC-2"]


def test_conflicting_gender_is_reported_not_resolved():
    a = build_patient_records([_item("DOC-1", "PT-A", gender="male"),
                               _item("DOC-2", "PT-A", gender="female")])[0]
    assert a["demographics"]["gender"] is None
    assert "conflicting_gender_across_documents" in a["warnings"]


def test_missing_gender_stays_null():
    a = build_patient_records([_item("DOC-1", "PT-A", gender=None)])[0]
    assert a["demographics"]["gender"] is None and a["warnings"] == []


# ---------------- synthetic corpus ----------------

@pytest.fixture(scope="module")
def built(synthetic, tmp_path_factory):
    from mdp.ingestion import ingest_directory
    from mdp.pii import Deidentifier
    from mdp.pipeline import build_records_batch
    out, records = synthetic
    src = tmp_path_factory.mktemp("src")
    counts = {}
    for r in records:
        counts[r["patient_key"]] = counts.get(r["patient_key"], 0) + 1
    repeats = [r for r in records if counts[r["patient_key"]] > 1]
    singles = [r for r in records if counts[r["patient_key"]] == 1][:20]
    subset = repeats + singles          # make sure linking is actually exercised
    assert repeats, "synthetic data should contain repeat patients"
    for r in subset:
        (src / r["filename"]).write_text((out / "documents" / r["filename"]).read_text(encoding="utf-8"),
                                         encoding="utf-8")
    dest = tmp_path_factory.mktemp("patients")
    summary = build_records_batch(ingest_directory(src), Deidentifier(date_policy="shift", ner_hints=False, key=KEY),
                                  dest, key=KEY)
    return subset, summary, dest


def test_grouping_matches_ground_truth(built):
    subset, summary, dest = built
    assert summary["patient_records"] == len({r["patient_key"] for r in subset})
    assert summary["documents_not_linked"] == 0
    multi = sum(1 for n in _counts(subset).values() if n > 1)
    assert summary["records_with_multiple_documents"] == multi


def _counts(subset):
    c = {}
    for r in subset:
        c[r["patient_key"]] = c.get(r["patient_key"], 0) + 1
    return c


def test_patient_files_contain_no_identifiers(built):
    subset, _, dest = built
    blob = "\n".join(p.read_text(encoding="utf-8") for p in dest.glob("PT-*.json"))
    for r in subset:
        for s in r["pii_spans"]:
            if s["type"] in ("MEDICAL_RECORD_NUMBER", "PATIENT_ID", "PHONE_NUMBER", "EMAIL_ADDRESS"):
                assert s["text"] not in blob, s["type"]
    assert "synthetic_medical" not in blob


def test_shifted_dates_keep_interval_between_a_patients_documents(built, synthetic):
    subset, _, dest = built
    iso = re.compile(r"\d{4}-\d{2}-\d{2}")
    truth = {}
    for r in subset:
        e = r["extraction"]
        if iso.fullmatch(e["admission_date"] or ""):
            truth.setdefault(r["patient_key"], []).append(date.fromisoformat(e["admission_date"]))
    checked = 0
    for p in dest.glob("PT-*.json"):
        rec = json.loads(p.read_text(encoding="utf-8"))
        shifted = [e["admission_date"] for e in rec["encounters"]]
        if rec["document_count"] != 2 or not all(iso.fullmatch(x or "") for x in shifted):
            continue
        got = sorted(date.fromisoformat(x) for x in shifted)
        match = [sorted(v) for v in truth.values() if len(v) == 2 and (v[1] - v[0]) and
                 abs((v[1] - v[0]).days) == (got[1] - got[0]).days]
        assert match, "interval between a patient's documents changed"
        checked += 1
    assert checked >= 1


def test_cli_records(synthetic, tmp_path, monkeypatch, capsys):
    from mdp.cli import main
    monkeypatch.setenv("MDP_PSEUDONYM_KEY", KEY)
    out, _ = synthetic
    src = tmp_path / "in"
    src.mkdir()
    for p in sorted((out / "documents").glob("*.txt"))[:4]:
        (src / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    assert main(["records", "--input", str(src), "--out", str(tmp_path / "p"), "--report", "",
                 "--no-ner-hints"]) == 0
    assert list((tmp_path / "p").glob("PT-*.json"))
    assert "Patient records written" in capsys.readouterr().out
    monkeypatch.setenv("MDP_PSEUDONYM_KEY", "")
    assert main(["records", "--input", str(src), "--out", str(tmp_path / "q"), "--report", ""]) == 3


def test_generalised_age_band_survives_into_the_patient_record():
    item = _item("DOC-1", "PT-A")
    item["extraction"]["demographics"]["age"] = {"value": None, "unit": "years", "age_years": None,
                                                 "band": "90+", "evidence": "stated_generalized"}
    rec = build_patient_records([item])[0]
    assert rec["demographics"]["age_by_document"] == [{"document_id": "DOC-1", "age_years": None, "band": "90+"}]
