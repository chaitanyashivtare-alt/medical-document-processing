import pytest
from make_sample_pdfs import render_pdf, scanned_pdf_bytes

from mdp.intake import ErrorCode, IntakeError, load_bytes, load_path, safe_basename


def code_of(fn, *args, **kwargs):
    with pytest.raises(IntakeError) as exc:
        fn(*args, **kwargs)
    return exc.value.code


# ---------------- TXT ----------------

def test_txt_utf8():
    d = load_bytes("a.txt", "Name: Aarav\nDiagnosis: Asthma\n".encode("utf-8"))
    assert d.source_type == "txt" and "Asthma" in d.text and not d.warnings


def test_txt_utf8_bom_and_crlf():
    d = load_bytes("a.txt", b"\xef\xbb\xbfLine1\r\nLine2\r\n")
    assert d.text.startswith("Line1")  # BOM stripped


def test_txt_utf16_with_bom():
    d = load_bytes("a.txt", "Diagnosis: Asthma".encode("utf-16"))
    assert "Asthma" in d.text


def test_txt_cp1252_fallback_warns():
    d = load_bytes("a.txt", "caf\xe9".encode("latin-1"))
    assert "caf\u00e9" in d.text and d.warnings


def test_txt_binary_rejected():
    assert code_of(load_bytes, "a.txt", b"ab\x00cd") == ErrorCode.BINARY_CONTENT


def test_empty_and_whitespace():
    assert code_of(load_bytes, "a.txt", b"") == ErrorCode.EMPTY_FILE
    assert code_of(load_bytes, "a.txt", b"  \n\t\n") == ErrorCode.EMPTY_DOCUMENT


def test_unsupported_extension():
    assert code_of(load_bytes, "a.docx", b"x") == ErrorCode.UNSUPPORTED_TYPE
    assert code_of(load_bytes, "noext", b"x") == ErrorCode.UNSUPPORTED_TYPE


def test_extension_case_insensitive():
    assert load_bytes("A.TXT", b"hello").source_type == "txt"


def test_file_too_large():
    assert code_of(load_bytes, "a.txt", b"x" * 100, max_bytes=50) == ErrorCode.FILE_TOO_LARGE


def test_safe_basename_blocks_traversal():
    assert safe_basename("../../etc/passwd.txt") == "passwd.txt"
    assert safe_basename("C:\\Users\\x\\note.txt") == "note.txt"


# ---------------- PDF ----------------

def test_pdf_digital_roundtrip(sample_text):
    pdf = render_pdf(sample_text)
    d = load_bytes("doc.pdf", pdf)
    assert d.source_type == "pdf" and d.page_count == 1
    got = [ln.strip() for ln in d.text.splitlines() if ln.strip()]
    expect = [ln.strip() for ln in sample_text.splitlines() if ln.strip()]
    # the footer "Page 1 of 1" is an extra line (removed later by the cleaner)
    assert got[: len(expect)] == expect


def test_pdf_multipage(sample_text):
    d = load_bytes("doc.pdf", render_pdf(sample_text, lines_per_page=20))
    assert d.page_count >= 3
    assert "MEDICAL DISCHARGE SUMMARY" in d.text


def test_pdf_scanned_needs_ocr():
    assert code_of(load_bytes, "s.pdf", scanned_pdf_bytes()) == ErrorCode.NEEDS_OCR


def test_pdf_encrypted(sample_text):
    pdf = render_pdf(sample_text, password="secret")
    assert code_of(load_bytes, "e.pdf", pdf) == ErrorCode.ENCRYPTED_PDF


def test_pdf_corrupt_and_fake():
    assert code_of(load_bytes, "c.pdf", b"%PDF-1.4\ngarbage") == ErrorCode.UNREADABLE
    assert code_of(load_bytes, "f.pdf", b"plain text") == ErrorCode.INVALID_FORMAT


def test_pdf_too_many_pages(sample_text, monkeypatch):
    import mdp.intake.pdf_reader as pr
    monkeypatch.setattr(pr, "MAX_PDF_PAGES", 1)
    pdf = render_pdf(sample_text, lines_per_page=10)
    # default arg was bound at definition time, so call the reader directly
    assert code_of(pr.extract_pdf_text, pdf, max_pages=1) == ErrorCode.TOO_MANY_PAGES


def test_load_path_errors(tmp_path):
    assert code_of(load_path, tmp_path / "missing.txt") == ErrorCode.UNREADABLE
    big = tmp_path / "big.txt"
    big.write_bytes(b"x" * 100)
    assert code_of(load_path, big, max_bytes=10) == ErrorCode.FILE_TOO_LARGE
