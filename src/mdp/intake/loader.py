"""Load TXT and digital-PDF documents into raw text, with validation.

Nothing here writes text to disk or logs it. Callers receive the text in memory.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .errors import ErrorCode, IntakeError
from .pdf_reader import extract_pdf_text

SUPPORTED_EXTENSIONS = {".txt", ".pdf"}
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB


@dataclass
class RawDocument:
    source_type: str  # "txt" | "pdf"
    text: str
    page_count: int
    warnings: list[str] = field(default_factory=list)
    ocr: dict | None = None            # set when the text was read by OCR


def safe_basename(name: str) -> str:
    """Drop any directory part (both / and \\) so uploads cannot traverse paths."""
    return Path(name.replace("\\", "/")).name


def _decode_text(data: bytes) -> tuple[str, list[str]]:
    warnings: list[str] = []
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), warnings
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace"), warnings
    if b"\x00" in data:
        raise IntakeError(ErrorCode.BINARY_CONTENT,
                          "file contains NUL bytes; it is not a text file")
    try:
        return data.decode("utf-8"), warnings
    except UnicodeDecodeError:
        warnings.append("not valid UTF-8; decoded as Windows-1252 "
                        "(some characters may be wrong)")
        return data.decode("cp1252", errors="replace"), warnings


def load_bytes(filename: str, data: bytes, *,
               max_bytes: int = MAX_FILE_BYTES, ocr: bool = False) -> RawDocument:
    """Validate and extract text from an in-memory file (used by CLI and API)."""
    ext = Path(safe_basename(filename)).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise IntakeError(
            ErrorCode.UNSUPPORTED_TYPE,
            f"unsupported file type '{ext or '(none)'}'; "
            f"supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
    if len(data) == 0:
        raise IntakeError(ErrorCode.EMPTY_FILE, "file is empty (0 bytes)")
    if len(data) > max_bytes:
        raise IntakeError(
            ErrorCode.FILE_TOO_LARGE,
            f"file is {len(data) / 1_048_576:.1f} MB (limit "
            f"{max_bytes / 1_048_576:.0f} MB)")

    if ext == ".pdf":
        if not data.lstrip()[:5] == b"%PDF-":
            raise IntakeError(ErrorCode.INVALID_FORMAT,
                              "file has a .pdf extension but is not a PDF")
        pdf = extract_pdf_text(data, ocr=ocr)
        return RawDocument("pdf", pdf.text, pdf.page_count, pdf.warnings, pdf.ocr)

    text, warnings = _decode_text(data)
    if not text.strip():
        raise IntakeError(ErrorCode.EMPTY_DOCUMENT,
                          "file contains only whitespace")
    return RawDocument("txt", text, 1, warnings)


def load_path(path: str | Path, *, max_bytes: int = MAX_FILE_BYTES) -> RawDocument:
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError:
        raise IntakeError(ErrorCode.UNREADABLE, "file not found or not accessible") from None
    if size > max_bytes:  # check before reading the whole file into memory
        raise IntakeError(
            ErrorCode.FILE_TOO_LARGE,
            f"file is {size / 1_048_576:.1f} MB (limit {max_bytes / 1_048_576:.0f} MB)")
    try:
        data = p.read_bytes()
    except OSError:
        raise IntakeError(ErrorCode.UNREADABLE, "file could not be read") from None
    return load_bytes(p.name, data, max_bytes=max_bytes)
