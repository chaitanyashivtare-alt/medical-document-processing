"""Stage 3 tests: clinical extraction rules (hand-written cases + synthetic ground truth)."""

import pytest

from mdp.extraction import ClinicalExtractor

NOTE = """Age/Sex: 47/F
Presenting Complaint:
Fever for 3 days. No chest pain. Possible dyspnoea. Denies vomiting.
Past History:
History of hypertension.
Family History:
Father had diabetes mellitus.
Allergies:
Penicillin
Diagnosis:
Pneumonia
Investigations:
Hb 9.8 g/dL (12-15.5)
HbA1c: 7.2%
WBC 11,500 /cumm
CRP: Positive
Chest X-ray done.
Treatment:
Tab Metformin 500mg BD x 5 days
Inj Ceftriaxone 1 g IV OD
Advice:
Avoid fever medicines like paracetamol.
"""


@pytest.fixture(scope="module")
def ex():
    return ClinicalExtractor()


@pytest.fixture(scope="module")
def r(ex):
    return ex.extract(NOTE, document_id="DOC-T")


def names(items):
    return [i["name"] for i in items]


def test_demographics_only_when_stated(r, ex):
    assert r["demographics"]["age"]["value"] == 47
    assert r["demographics"]["gender"]["value"] == "female"
    empty = ex.extract("Diagnosis:\nAsthma\n")
    assert empty["demographics"] == {"age": None, "gender": None}


def test_duration_is_not_read_as_age(ex):
    out = ex.extract("Presenting Complaint:\nKnown diabetic for 5 years, presented with fever.\nDiagnosis:\nPneumonia\n")
    assert out["demographics"]["age"] is None


def test_age_formats(ex):
    for text in ["Patient: 58 y/o male", "A 58-year-old male", "Age: 58"]:
        assert ex.extract(text + "\nDiagnosis:\nAsthma\n")["demographics"]["age"]["value"] == 58


def test_year_old_does_not_make_symptoms_historical(ex):
    out = ex.extract("Presenting Complaint:\nA 58-year-old male with fever.\nDiagnosis:\nPneumonia\n")
    assert names(out["symptoms"]) == ["fever"]


def test_negated_symptoms_are_not_current_findings(r):
    assert "chest pain" not in names(r["symptoms"]) and "vomiting" not in names(r["symptoms"])
    assert {m["name"] for m in r["negated_mentions"]} >= {"chest pain", "vomiting"}


def test_uncertain_is_labelled_not_asserted(r):
    sob = next(s for s in r["symptoms"] if s["name"] == "shortness of breath")
    assert sob["certainty"] == "uncertain"
    assert next(s for s in r["symptoms"] if s["name"] == "fever")["certainty"] == "stated"


def test_history_family_allergy_and_advice_are_not_current_findings(r):
    assert names(r["diagnoses"]) == ["Pneumonia"]
    assert "Hypertension" in names(r["past_history"])
    assert "diabetes mellitus" not in " ".join(names(r["diagnoses"])).lower()
    assert "Penicillin" not in names(r["medications"])
    assert "Paracetamol" not in names(r["medications"])


def test_medication_abbreviations(r):
    met = next(m for m in r["medications"] if m["name"] == "Metformin")
    assert met["dose"]["value"] == 500 and met["dose"]["unit"] == "mg"
    assert met["frequency"]["code"] == "BID" and met["duration"] == {"value": 5, "unit": "day"}
    cef = next(m for m in r["medications"] if m["name"] == "Ceftriaxone")
    assert cef["route"] == "intravenous" and cef["duration"] is None


def test_lab_formats(r):
    labs = {x["test"]: x for x in r["lab_results"]}
    hb = labs["Hemoglobin"]
    assert (hb["value"], hb["unit"]) == (9.8, "g/dL")
    assert hb["reference_range"]["low"] == 12.0 and hb["within_stated_range"] is False
    assert labs["HbA1c"]["value"] == 7.2 and labs["HbA1c"]["unit"] == "%"
    assert labs["WBC Count"]["value"] == 11500
    assert labs["C-Reactive Protein"]["value"] is None
    assert labs["C-Reactive Protein"]["value_text"] == "positive"
    assert labs["HbA1c"]["within_stated_range"] is None  # no range stated -> unknown


def test_missing_values_stay_missing_and_are_listed(r):
    assert r["encounter"]["admission_date"] is None
    assert "admission_date" in r["missing_fields"]


def test_empty_and_text_without_headings_do_not_crash(ex):
    assert ex.extract("")["diagnoses"] == []
    out = ex.extract("Patient admitted. Nothing else documented.")
    assert out["medications"] == [] and out["lab_results"] == []


def test_output_never_contains_text_beyond_terms(r):
    import json
    blob = json.dumps(r)
    assert "Avoid fever medicines" not in blob  # no free-text copying


# ---------------- synthetic ground truth ----------------

def test_synthetic_extraction_matches_ground_truth(synthetic):
    from mdp.pii import Deidentifier
    from mdp.cleaning.text_cleaner import clean_text
    out, records = synthetic
    deid, ex = Deidentifier(), ClinicalExtractor()
    bad = []
    for rec in records[:40]:
        text = clean_text((out / "documents" / rec["filename"]).read_text(encoding="utf-8")).text
        red = deid.run(text, shift_seed=rec["document_id"]).text
        res = ex.extract(red, document_id=rec["document_id"])
        truth = rec["extraction"]
        if not set(truth["diagnoses"]) <= set(names(res["diagnoses"])):
            bad.append((rec["document_id"], "diagnoses"))
        if not {m["name"] for m in truth["medications"]} <= set(names(res["medications"])):
            bad.append((rec["document_id"], "medications"))
    assert not bad, bad[:5]


# ---------------- CLI ----------------

def test_cli_extract_writes_deidentified_json(synthetic, tmp_path, capsys):
    import json as _json
    from mdp.cli import main
    out, _ = synthetic
    src = tmp_path / "in"
    src.mkdir()
    for p in sorted((out / "documents").glob("*.txt"))[:3]:
        (src / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    rc = main(["extract", "--input", str(src), "--out", str(tmp_path / "j"),
               "--report", str(tmp_path / "r.json"), "--no-ner-hints"])
    assert rc == 0
    files = list((tmp_path / "j").glob("DOC-*.json"))
    assert len(files) == 3
    rec = _json.loads(files[0].read_text(encoding="utf-8"))
    assert rec["schema_version"] == "1.0" and rec["privacy"]["deidentified"] is True
    assert "synthetic_medical" not in files[0].read_text(encoding="utf-8")


def test_cli_init_env_refuses_to_overwrite(tmp_path):
    from mdp.cli import main
    p = tmp_path / ".env"
    assert main(["init-env", "--path", str(p)]) == 0
    key = p.read_text(encoding="utf-8")
    assert key.startswith("MDP_PSEUDONYM_KEY=") and len(key.strip()) > 40
    assert main(["init-env", "--path", str(p)]) == 1
    assert p.read_text(encoding="utf-8") == key


def test_prescription_forms_do_not_hide_medications(ex):
    from mdp.pii import Deidentifier
    red = Deidentifier(ner_hints=False).run(
        "Patient Name: Test Person\nDiagnosis:\nAsthma\n\nTreatment:\nTab Salbutamol 2 puffs\nInj. Ceftriaxone 1 g IV OD\n").text
    assert "Salbutamol" in red and "Ceftriaxone" in red and "Test Person" not in red
    assert {m["name"] for m in ex.extract(red)["medications"]} >= {"Salbutamol inhaler", "Ceftriaxone"}
