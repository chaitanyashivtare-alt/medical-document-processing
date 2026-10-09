import json

from make_sample_pdfs import render_pdf, scanned_pdf_bytes

from mdp.cli import main as cli_main
from mdp.ingestion import ingest_bytes, ingest_directory, ingest_path
from mdp.intake import ErrorCode


def test_txt_document_fields(sample_text):
    doc = ingest_bytes("patient_name.txt", sample_text.encode("utf-8"))
    assert doc.document_id.startswith("DOC-") and len(doc.document_id) == 16
    assert doc.text == sample_text  # synthetic text is already clean
    assert doc.source_type == "txt" and doc.page_count == 1


def test_document_id_is_content_based(sample_text):
    a = ingest_bytes("a.txt", sample_text.encode())
    b = ingest_bytes("totally_different_name.txt", sample_text.encode())
    assert a.document_id == b.document_id


def test_crlf_file_yields_same_text_as_lf(sample_text):
    crlf = sample_text.replace("\n", "\r\n").encode("utf-8")
    assert ingest_bytes("w.txt", crlf).text == sample_text


def test_pdf_cleaned_removes_page_footer(sample_text):
    doc = ingest_bytes("d.pdf", render_pdf(sample_text))
    assert "Page 1 of 1" not in doc.text
    assert doc.cleaning["page_artifacts_removed"] >= 1
    for needle in ("MEDICAL DISCHARGE SUMMARY", "Diagnosis:", "Treatment:"):
        assert needle in doc.text


def test_repr_and_summary_do_not_leak(sample_text):
    doc = ingest_bytes("John_Doe_discharge.txt", sample_text.encode())
    assert "John_Doe" not in repr(doc)
    first_line_name = sample_text.splitlines()[2].split(": ", 1)[1]
    assert first_line_name not in repr(doc)
    summary = json.dumps(doc.safe_summary())
    assert "John_Doe" not in summary and first_line_name not in summary


def test_directory_isolates_failures_and_flags_duplicates(tmp_path, sample_text):
    (tmp_path / "good1.txt").write_text(sample_text, encoding="utf-8")
    (tmp_path / "good1_copy.txt").write_text(sample_text, encoding="utf-8")
    (tmp_path / "good2.pdf").write_bytes(render_pdf(sample_text + "extra line\n"))
    (tmp_path / "scan.pdf").write_bytes(scanned_pdf_bytes())
    (tmp_path / "bad.docx").write_bytes(b"x")
    (tmp_path / ".hidden.txt").write_text("ignored")

    batch = ingest_directory(tmp_path)
    assert len(batch.documents) == 2
    codes = sorted(f.code for f in batch.failures)
    assert codes == sorted([ErrorCode.DUPLICATE_DOCUMENT, ErrorCode.NEEDS_OCR,
                            ErrorCode.UNSUPPORTED_TYPE])
    report = json.dumps(batch.to_report())
    for name in ("good1", "scan.pdf", "bad.docx", ".hidden"):
        assert name not in report  # no filenames in reports
    assert batch.summary()["by_source_type"] == {"txt": 1, "pdf": 1}


def test_ingest_path_missing(tmp_path):
    import pytest
    from mdp.intake import IntakeError
    with pytest.raises(IntakeError) as e:
        ingest_path(tmp_path / "nope.txt")
    assert e.value.code == ErrorCode.UNREADABLE


def test_all_synthetic_documents_ingest(synthetic):
    out, _ = synthetic
    batch = ingest_directory(out / "documents")
    assert len(batch.documents) == 200 and not batch.failures
    assert not any(d.warnings for d in batch.documents)


def test_cli_ingest_writes_safe_report(synthetic, tmp_path, capsys):
    out, _ = synthetic
    report = tmp_path / "r.json"
    rc = cli_main(["ingest", "--input", str(out / "documents"),
                   "--report", str(report)])
    assert rc == 0
    printed = capsys.readouterr().out
    assert "Documents ingested   : 200" in printed
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["summary"]["documents_ingested"] == 200
    assert "synthetic_medical" not in report.read_text(encoding="utf-8")


def test_cli_missing_input_returns_error(tmp_path, capsys):
    assert cli_main(["ingest", "--input", str(tmp_path / "nope")]) == 2
