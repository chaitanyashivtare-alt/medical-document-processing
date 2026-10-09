"""Error codes for document intake.

Messages describe the problem only; they never include document content.
"""

from __future__ import annotations

from enum import Enum


class ErrorCode(str, Enum):
    UNSUPPORTED_TYPE = "UNSUPPORTED_TYPE"      # not .txt / .pdf
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    EMPTY_FILE = "EMPTY_FILE"                  # zero bytes
    EMPTY_DOCUMENT = "EMPTY_DOCUMENT"          # no usable text
    INVALID_FORMAT = "INVALID_FORMAT"          # extension does not match content
    BINARY_CONTENT = "BINARY_CONTENT"          # .txt that is really binary
    ENCRYPTED_PDF = "ENCRYPTED_PDF"
    NEEDS_OCR = "NEEDS_OCR"                    # scanned / image-only PDF
    TOO_MANY_PAGES = "TOO_MANY_PAGES"
    UNREADABLE = "UNREADABLE"                  # corrupt or unparsable
    DUPLICATE_DOCUMENT = "DUPLICATE_DOCUMENT"  # identical bytes already ingested


class IntakeError(Exception):
    """Raised when a document cannot be ingested. Carries a stable code."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(f"{code.value}: {message}")
        self.code = code
        self.message = message
