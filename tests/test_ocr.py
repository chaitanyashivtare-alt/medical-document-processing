"""Scanned-PDF reading: clean, rotated, noisy, duplicate and no-engine cases (synthetic scans only)."""
from __future__ import annotations

import pytest
from scan_helpers import lab_scan, render_page, to_pdf

from mdp.api.app import create_app  # noqa: F401  (import check only)
from mdp.ingestion import ingest_bytes
from mdp.intake import ocr as ocr_mod
from mdp.intake.errors import ErrorCode, IntakeError
from mdp.pii import Deidentifier
from mdp.pipeline import process_documents

pytestmark = pytest.mark.skipif(ocr_mod.available_engine() is None, reason="no OCR engine installed")

TRUTH = {"Hemoglobin": 9.4, "HbA1c": 7.9, "Fasting Blood Glucose": 151, "Serum Creatinine": 1.9}


_DEID: list = []


def _items(doc):
    import tempfile
    if not _DEID:                      # one de-identifier for the module: each loads a large language model
        _DEID.append(Deidentifier())
    with tempfile.TemporaryDirectory() as t:
        return process_documents([doc], _DEID[0], t, key="test-key")[0]


def _values(item):
    return {l["test"]: l["value"] for l in item["extraction"]["lab_results"]}


def test_scanned_two_page_pdf_is_read_and_values_match_the_printed_ones():
    doc = ingest_bytes("scan.pdf", lab_scan(), ocr=True)
    assert doc.ocr["pages"] == 2 and doc.ocr["engine"]
    item = _items(doc)
    assert _values(item) == TRUTH                      # nothing invented, nothing altered
    assert item["ocr"]["needs_check"] is False and item["ocr"]["field_flags"] == []
    units = {l["test"]: l["unit"] for l in item["extraction"]["lab_results"]}
    assert units["Hemoglobin"] == "g/dL" and units["HbA1c"] == "%"
    ref = {l["test"]: l["reference_range"] for l in item["extraction"]["lab_results"]}
    assert ref["Serum Creatinine"]["low"] == 0.6 and ref["Serum Creatinine"]["high"] == 1.2


@pytest.mark.parametrize("degrees", [90, 180])
def test_rotated_scan_is_turned_upright(degrees):
    doc = ingest_bytes("rot.pdf", lab_scan(rotate=degrees), ocr=True)
    assert doc.ocr["rotated_pages"]                     # at least one page needed turning
    assert _values(_items(doc)) == TRUTH


def test_poor_quality_scan_never_reports_a_wrong_value_without_a_flag():
    doc = ingest_bytes("bad.pdf", lab_scan(blur=1.4, noise=60, skew=2.5), ocr=True)
    item = _items(doc)
    got = _values(item)
    flagged = {l["test"] for l in item["extraction"]["lab_results"] if l.get("check")}
    for test, value in got.items():
        # every reading is either the true value or carries a review flag
        assert value == TRUTH[test] or test in flagged, (test, value)
    assert item["ocr"]["needs_check"] is True
    assert item["ocr"]["field_flags"]


def test_dropped_decimal_is_flagged():
    from mdp.extraction.ocr_review import review_labs
    text = "Laboratory Results:\nSerum Creatinine: 19 mg/dL (Ref: 0.6-1.2)\n"
    labs = [{"test": "Serum Creatinine", "value": 19, "unit": "mg/dL", "comparator": None,
             "reference_range": {"low": 0.6, "high": 1.2, "text": "0.6-1.2"},
             "span": [text.index("Serum"), text.index("Serum") + 16]}]
    flags = review_labs(text, labs)
    assert labs[0]["check"] and "decimal" in flags[0]["reason"]


def test_digital_documents_are_not_marked_as_ocr():
    doc = ingest_bytes("note.txt", b"Patient Name: A B\nLaboratory Results:\nHbA1c: 7.0 % (Ref: 4.0-5.6)\n", ocr=True)
    assert doc.ocr is None and _items(doc)["ocr"] is None


def test_blank_scan_is_reported_not_invented():
    blank = to_pdf([render_page([])])
    with pytest.raises(IntakeError) as e:
        ingest_bytes("blank.pdf", blank, ocr=True)
    assert e.value.code == ErrorCode.NEEDS_OCR


def test_no_engine_gives_needs_ocr(monkeypatch):
    monkeypatch.setitem(ocr_mod._ENGINE_CACHE, "engine", None)
    with pytest.raises(IntakeError) as e:
        ingest_bytes("scan.pdf", lab_scan(), ocr=True)
    assert e.value.code == ErrorCode.NEEDS_OCR
    with pytest.raises(IntakeError) as e2:           # and without asking for OCR at all
        ingest_bytes("scan.pdf", lab_scan(), ocr=False)
    assert e2.value.code == ErrorCode.NEEDS_OCR
