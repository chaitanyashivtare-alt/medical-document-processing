"""Text extraction for DIGITAL (text-based) PDFs.

Scanned / image-only PDFs are detected and rejected with NEEDS_OCR; OCR is a
planned future extension and is deliberately not attempted here.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect

from .errors import ErrorCode, IntakeError

MAX_PDF_PAGES = 100
MIN_CHARS_PER_PAGE = 25  # below this average the PDF is treated as scanned


@dataclass
class PdfExtraction:
    text: str
    page_count: int
    pages_without_text: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ocr: dict | None = None            # OCR summary when the text came from OCR


def _root_cause(exc: BaseException) -> BaseException:
    """pdfplumber wraps pdfminer errors; unwrap to inspect the real cause."""
    while getattr(exc, "args", None) and isinstance(exc.args[0], BaseException):
        exc = exc.args[0]
    return exc


def extract_pdf_text(
    data: bytes,
    *,
    max_pages: int = MAX_PDF_PAGES,
    min_chars_per_page: int = MIN_CHARS_PER_PAGE,
    ocr: bool = False,
) -> PdfExtraction:
    pages_text: list[str] = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            page_count = len(pdf.pages)
            if page_count == 0:
                raise IntakeError(ErrorCode.EMPTY_DOCUMENT, "PDF has no pages")
            if page_count > max_pages:
                raise IntakeError(
                    ErrorCode.TOO_MANY_PAGES,
                    f"PDF has {page_count} pages (limit {max_pages})")
            for page in pdf.pages:
                pages_text.append(page.extract_text() or "")
    except IntakeError:
        raise
    except Exception as exc:  # noqa: BLE001 - map every parser failure
        cause = _root_cause(exc)
        if isinstance(cause, PDFPasswordIncorrect) or "password" in str(
                cause).lower():
            raise IntakeError(
                ErrorCode.ENCRYPTED_PDF,
                "PDF is password-protected; decrypt it first") from None
        raise IntakeError(
            ErrorCode.UNREADABLE,
            f"PDF could not be parsed ({type(cause).__name__})") from None

    pages_without_text = [i + 1 for i, t in enumerate(pages_text)
                          if not t.strip()]
    total_chars = sum(len(t.strip()) for t in pages_text)
    if total_chars == 0 or total_chars / page_count < min_chars_per_page:
        if ocr:                                  # scanned: read the page images instead
            from .ocr import ocr_pdf
            res = ocr_pdf(data)
            warns = ["text read by OCR: check values against the original"]
            if res.low_confidence_pages:
                warns.append(f"low OCR confidence on page(s) {res.low_confidence_pages}")
            if res.rotated_pages:
                warns.append(f"page(s) {res.rotated_pages} were rotated before reading")
            return PdfExtraction(text=res.text, page_count=res.page_count, warnings=warns,
                                 ocr=res.summary())
        raise IntakeError(
            ErrorCode.NEEDS_OCR,
            "PDF has little or no extractable text (scanned or image-only); "
            "OCR is not supported yet")

    warnings: list[str] = []
    if pages_without_text:
        warnings.append(
            f"{len(pages_without_text)} page(s) had no extractable text: "
            f"{pages_without_text}")
    return PdfExtraction(
        text="\n\n".join(pages_text),
        page_count=page_count,
        pages_without_text=pages_without_text,
        warnings=warnings,
    )
