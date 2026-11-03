"""Stage 1 entry point: intake + cleaning, with per-file error isolation.

Privacy rules enforced here:
  * document text and source filenames are excluded from repr() so they do not
    leak into logs or tracebacks by accident;
  * reports built from `safe_summary()` never contain text or filenames
    (file names in real life often contain patient names);
  * nothing is written to disk by this module.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from .cleaning import clean_text
from .intake import ErrorCode, IntakeError, load_bytes, safe_basename
from .intake.loader import MAX_FILE_BYTES


@dataclass
class IngestedDocument:
    document_id: str                       # content-hash based, e.g. DOC-1A2B3C4D5E6F
    source_type: str                       # "txt" | "pdf"
    sha256: str
    size_bytes: int
    page_count: int
    text: str = field(repr=False)          # cleaned text, in memory only
    source_filename: str = field(repr=False)  # SENSITIVE: never put in reports
    warnings: list[str] = field(default_factory=list)
    cleaning: dict = field(default_factory=dict)
    ocr: dict | None = None                # OCR summary (engine, confidence) for scanned PDFs
    data: bytes = field(default=b"", repr=False)   # SENSITIVE: the original bytes, for the original store

    def safe_summary(self) -> dict:
        return {
            "document_id": self.document_id,
            "source_type": self.source_type,
            "size_bytes": self.size_bytes,
            "page_count": self.page_count,
            "characters": len(self.text),
            "warnings": list(self.warnings),
            "cleaning": dict(self.cleaning),
        }


@dataclass
class IngestFailure:
    file_ref: str                          # FILE-0001 (position in sorted listing)
    code: ErrorCode
    message: str
    filename: str = field(repr=False, default="")  # console use only

    def to_report(self) -> dict:
        return {"file_ref": self.file_ref, "code": self.code.value,
                "message": self.message}


@dataclass
class IngestBatch:
    documents: list[IngestedDocument] = field(default_factory=list)
    failures: list[IngestFailure] = field(default_factory=list)

    def summary(self) -> dict:
        by_type: dict[str, int] = {}
        for d in self.documents:
            by_type[d.source_type] = by_type.get(d.source_type, 0) + 1
        by_code: dict[str, int] = {}
        for f in self.failures:
            by_code[f.code.value] = by_code.get(f.code.value, 0) + 1
        return {
            "documents_ingested": len(self.documents),
            "documents_failed_or_skipped": len(self.failures),
            "by_source_type": by_type,
            "failures_by_code": by_code,
            "documents_with_warnings": sum(1 for d in self.documents if d.warnings),
            "total_characters": sum(len(d.text) for d in self.documents),
            "total_pages": sum(d.page_count for d in self.documents),
        }

    def to_report(self) -> dict:
        return {
            "summary": self.summary(),
            "documents": [d.safe_summary() for d in self.documents],
            "failures": [f.to_report() for f in self.failures],
        }


def ingest_bytes(filename: str, data: bytes, *,
                 max_bytes: int = MAX_FILE_BYTES, ocr: bool = False) -> IngestedDocument:
    """Validate, extract and clean one document. Raises IntakeError on failure."""
    raw = load_bytes(filename, data, max_bytes=max_bytes, ocr=ocr)
    cleaned = clean_text(raw.text)
    if not cleaned.text.strip():
        raise IntakeError(ErrorCode.EMPTY_DOCUMENT,
                          "no usable text remained after cleaning")
    digest = hashlib.sha256(data).hexdigest()
    return IngestedDocument(
        document_id=f"DOC-{digest[:12].upper()}",
        source_type=raw.source_type,
        sha256=digest,
        size_bytes=len(data),
        page_count=raw.page_count,
        text=cleaned.text,
        source_filename=safe_basename(filename),
        warnings=list(raw.warnings),
        cleaning=cleaned.stats,
        ocr=raw.ocr,
        data=data,
    )


def ingest_path(path: str | Path, *,
                max_bytes: int = MAX_FILE_BYTES, ocr: bool = False) -> IngestedDocument:
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError:
        raise IntakeError(ErrorCode.UNREADABLE,
                          "file not found or not accessible") from None
    if size > max_bytes:
        raise IntakeError(
            ErrorCode.FILE_TOO_LARGE,
            f"file is {size / 1_048_576:.1f} MB (limit "
            f"{max_bytes / 1_048_576:.0f} MB)")
    try:
        data = p.read_bytes()
    except OSError:
        raise IntakeError(ErrorCode.UNREADABLE, "file could not be read") from None
    return ingest_bytes(p.name, data, max_bytes=max_bytes, ocr=ocr)


def ingest_directory(directory: str | Path, *,
                     max_bytes: int = MAX_FILE_BYTES, ocr: bool = False) -> IngestBatch:
    """Ingest every non-hidden file in a directory; one bad file never stops the run."""
    d = Path(directory)
    if not d.is_dir():
        raise NotADirectoryError(f"not a directory: {d}")
    files = sorted(p for p in d.iterdir()
                   if p.is_file() and not p.name.startswith("."))
    batch = IngestBatch()
    seen: dict[str, str] = {}  # sha256 -> document_id
    for index, path in enumerate(files, start=1):
        ref = f"FILE-{index:04d}"
        try:
            doc = ingest_path(path, max_bytes=max_bytes, ocr=ocr)
            if doc.sha256 in seen:
                raise IntakeError(
                    ErrorCode.DUPLICATE_DOCUMENT,
                    f"identical content already ingested as {seen[doc.sha256]}")
            seen[doc.sha256] = doc.document_id
            batch.documents.append(doc)
        except IntakeError as err:
            batch.failures.append(
                IngestFailure(ref, err.code, err.message, filename=path.name))
        except Exception as err:  # noqa: BLE001 - last-resort isolation
            batch.failures.append(IngestFailure(
                ref, ErrorCode.UNREADABLE,
                f"unexpected error ({type(err).__name__})", filename=path.name))
    return batch
