"""Stage 2 tests: PII detection, anonymization, residual check, CLI.

These need Presidio and a spaCy model; they are skipped (not failed) when those
are not installed so Stage 0/1 tests still run on a minimal setup.
"""

import json
import re
from pathlib import Path

import pytest

pytest.importorskip("presidio_analyzer")
spacy = pytest.importorskip("spacy")

from mdp.pii import Deidentifier  # noqa: E402
from mdp.pii.allowlist import is_clinical_term  # noqa: E402
from mdp.pii.anonymizer import (anonymize, shift_date_text,  # noqa: E402
                                shift_offset_days)
from mdp.pii.detector import Finding, resolve_overlaps, split_multiline  # noqa: E402

DATA = Path(__file__).parent / "data"
MODEL = "en_core_web_lg"
if not spacy.util.is_package(MODEL):  # pragma: no cover
    pytest.skip(f"spaCy model {MODEL} not installed "
                f"(python -m spacy download {MODEL})", allow_module_level=True)


@pytest.fixture(scope="module")
def deid():
    return Deidentifier()


def leaked(text, items):
    return [i for i in items if i in text]


# ---------------- pure functions ----------------

def test_allowlist_protects_clinical_terms_only():
    for term in ["Chest X-ray", "CT scan", "Metformin", "C-Reactive Protein", "HbA1c"]:
        assert is_clinical_term(term)
    for name in ["Rohit Gupta", "Savita", "Khan"]:
        assert not is_clinical_term(name)


def test_overlaps_merge_to_union_and_keep_best_label():
    fs = [Finding("PERSON", 0, 10, 0.6, "a"), Finding("ADDRESS", 5, 20, 0.95, "b"),
          Finding("PHONE_NUMBER", 30, 40, 0.8, "c")]
    out = resolve_overlaps(fs)
    assert [(f.start, f.end, f.entity) for f in out] == [(0, 20, "ADDRESS"), (30, 40, "PHONE_NUMBER")]


def test_structured_recognizer_beats_ner_on_a_score_tie():
    # spaCy called "05/03/2026" a LOCATION at the same score as our date rule
    fs = [Finding("LOCATION", 0, 10, 0.85, "SpacyRecognizer"),
          Finding("DATE", 0, 10, 0.85, "DateRecognizer")]
    assert resolve_overlaps(fs)[0].entity == "DATE"


def test_multiline_span_is_split_and_heading_word_dropped():
    text = "Karan Khan\nPatient ID: X"
    out = split_multiline(text, [Finding("PERSON", 0, 18, 0.85, "SpacyRecognizer")])
    assert [(text[f.start:f.end]) for f in out] == ["Karan Khan"]


def test_anonymize_numbers_people_consistently_without_merging_neighbours():
    text = "Aarav Khan Meera Khan met Aarav."
    fs = [Finding("PERSON", 0, 10, 0.9, "x"), Finding("PERSON", 11, 21, 0.9, "x"),
          Finding("PERSON", 26, 31, 0.9, "x")]
    assert anonymize(text, fs) == "[PERSON_1] [PERSON_2] met [PERSON_1]."


@pytest.mark.parametrize("raw, days, expected", [
    ("2026-05-13", -30, "2026-04-13"),
    ("13/05/2026", -30, "13/04/2026"),
    ("13 May 2026", -13, "30 April 2026"),
    ("May 13, 2026", -13, "April 30, 2026"),
    ("5-Mar-1988", -5, "29-Feb-1988"),  # 1988 is a leap year
    ("13 Mar 2026", -13, "28 Feb 2026"),
])
def test_date_shift_preserves_format(raw, days, expected):
    assert shift_date_text(raw, days) == expected


def test_date_shift_keeps_intervals_and_rejects_garbage():
    a, b = shift_date_text("2026-05-13", -100), shift_date_text("2026-05-16", -100)
    from datetime import date
    assert (date.fromisoformat(b) - date.fromisoformat(a)).days == 3
    assert shift_date_text("31/02/2026", -5) is None
    assert shift_date_text("not a date", -5) is None


def test_shift_offset_is_stable_secret_dependent_and_requires_key(monkeypatch):
    assert shift_offset_days("p1", key="k1") == shift_offset_days("p1", key="k1")
    assert shift_offset_days("p1", key="k1") != shift_offset_days("p1", key="k2")
    assert -365 <= shift_offset_days("p1", key="k1") <= -30
    monkeypatch.delenv("MDP_PSEUDONYM_KEY", raising=False)
    with pytest.raises(RuntimeError):
        shift_offset_days("p1")


# ---------------- end to end on text ----------------

def test_never_returns_original_values_in_summary(deid):
    r = deid.run("Patient Name: Karan Khan\nPhone: 9785079252\nDiagnosis: Asthma\n")
    blob = json.dumps(r.summary())
    assert "Karan" not in blob and "9785079252" not in blob
    assert "[PERSON_1]" in r.text and "[PHONE]" in r.text and "Asthma" in r.text


def test_name_propagates_to_later_mentions(deid):
    r = deid.run("Patient Name: Karan Khan\nKaran was monitored overnight. Mr. Khan improved.\n")
    assert not leaked(r.text, ["Karan", "Khan"])


def test_age_over_89_is_generalized_but_normal_age_kept(deid):
    assert "[AGE_90+]" in deid.run("Age: 93\nDiagnosis: Asthma\n").text
    assert "Age: 58" in deid.run("Age: 58\nDiagnosis: Asthma\n").text


def test_clinical_text_survives(deid):
    text = ("Prescribed Metformin 500 mg BD. HbA1c 7.2 %. Chest X-ray and CT scan normal. "
            "WBC Count 16.4 10^3/uL.")
    assert deid.run(text).text == text


def test_residual_check_flags_a_leaking_output():
    from mdp.pii.residual import check_residual
    rep = check_residual("orig", "call 9785079252 or x@y.com", [], analyzer=None)
    assert rep.status == "review" and rep.hard.get("PHONE_NUMBER") and rep.hard.get("EMAIL_ADDRESS")


def test_residual_check_ignores_placeholders():
    from mdp.pii.residual import check_residual
    rep = check_residual("o", "Hospital: [FACILITY]\nPhone: [PHONE]\n", [], analyzer=None)
    assert rep.status == "clean"


# ---------------- regression suites (hand-written cases) ----------------

@pytest.mark.parametrize("suite", ["hard_cases.json", "held_out_cases.json"])
def test_hand_written_cases(deid, suite):
    cases = json.loads((DATA / suite).read_text(encoding="utf-8"))
    problems = []
    for c in cases:
        out = deid.run(c["text"]).text
        miss = leaked(out, c["pii"])
        lost = [k for k in c["keep"] if k not in out]
        if miss or lost:
            problems.append((c["id"], miss, lost))
    assert not problems, problems


# ---------------- synthetic corpus (ground truth) ----------------

def test_synthetic_ground_truth_no_leaks_and_clinical_content_kept(deid, synthetic):
    out, records = synthetic
    subset = records[:50]
    leaks, lost_terms = [], []
    for rec in subset:
        text = (out / "documents" / rec["filename"]).read_text(encoding="utf-8")
        red = deid.run(text, shift_seed=rec["document_id"])
        for s in rec["pii_spans"]:
            if len(s["text"]) >= 3 and re.search(
                    rf"(?<![A-Za-z0-9]){re.escape(s['text'])}(?![A-Za-z0-9])", red.text):
                leaks.append((rec["document_id"], s["type"]))
        e = rec["extraction"]
        for term in e["diagnoses"] + e["symptoms"] + e["procedures"] + [m["name"] for m in e["medications"]]:
            if term.lower() not in red.text.lower():
                lost_terms.append((rec["document_id"], term))
        assert red.residual.status == "clean", (rec["document_id"], red.residual)
    assert not leaks, leaks[:5]
    assert not lost_terms, lost_terms[:5]


def test_shift_mode_removes_original_dates_but_keeps_interval(synthetic, monkeypatch):
    monkeypatch.setenv("MDP_PSEUDONYM_KEY", "test-key")
    out, records = synthetic
    # the generator mixes date styles; pick a document that uses ISO dates
    rec = next(r for r in records if re.search(
        r"Admission Date: \d{4}-", (out / "documents" / r["filename"]).read_text(encoding="utf-8")))
    text = (out / "documents" / rec["filename"]).read_text(encoding="utf-8")
    red = Deidentifier(date_policy="shift").run(text, shift_seed="P0001").text
    e = rec["extraction"]
    assert e["admission_date"] not in red and e["discharge_date"] not in red
    from datetime import date
    m = re.search(r"Admission Date: (\S+)\nDischarge Date: (\S+)", red)
    assert m, "dates should be shifted, not redacted"
    shifted = (date.fromisoformat(m[2]) - date.fromisoformat(m[1])).days
    original = (date.fromisoformat(e["discharge_date"]) - date.fromisoformat(e["admission_date"])).days
    assert shifted == original
    assert "[DOB]" in red  # DOB is never shifted, always removed


# ---------------- CLI ----------------

def test_cli_anonymize_writes_redacted_files_and_counts_only_report(synthetic, tmp_path, capsys):
    from mdp.cli import main
    out, _ = synthetic
    src = tmp_path / "in"
    src.mkdir()
    for p in sorted((out / "documents").glob("*.txt"))[:5]:
        (src / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    rc = main(["anonymize", "--input", str(src), "--out", str(tmp_path / "red"),
               "--report", str(tmp_path / "rep.json")])
    assert rc == 0
    files = list((tmp_path / "red").glob("DOC-*.txt"))
    assert len(files) == 5
    assert not any("synthetic_medical" in f.name for f in files)  # no source names
    report = (tmp_path / "rep.json").read_text(encoding="utf-8")
    assert "synthetic_medical" not in report and "@example.com" not in report
    assert not (tmp_path / "red" / "SENSITIVE_id_map.json").exists()
    assert "Documents processed  : 5" in capsys.readouterr().out


def test_cli_id_map_is_opt_in(synthetic, tmp_path):
    from mdp.cli import main
    out, _ = synthetic
    f = sorted((out / "documents").glob("*.txt"))[0]
    rc = main(["anonymize", "--input", str(f), "--out", str(tmp_path / "r"),
               "--report", "", "--write-id-map", "--no-ner-hints"])
    assert rc == 0 and (tmp_path / "r" / "SENSITIVE_id_map.json").exists()
