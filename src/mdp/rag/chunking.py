"""Section-aware chunking of de-identified text.

A chunk is one section ("Laboratory Results:", "Medications:" ...) of one document. Every chunk also
carries a context line (the visit/collection date found in the document) that is used for retrieval
and shown to the user, so "HbA1c on 04/02/2026" can find the right visit even though the date sits in a
different section of the note.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_CHARS = 700
_HEADING = re.compile(r"^\s*([A-Z][A-Za-z /&()\-]{2,60}):\s*$")
_DATE = re.compile(r"\b(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{4}-\d{2}-\d{2})\b")
_DATE_LINE = re.compile(r"(visit|collection|admission|encounter|report|date)", re.I)


@dataclass(frozen=True)
class Chunk:
    id: str
    doc_id: str
    patient_id: str
    section: str
    text: str
    context_date: str | None = None

    @property
    def index_text(self) -> str:
        return f"{self.section} {self.context_date or ''} {self.text}"


def normalize_date(s: str) -> str | None:
    """-> 'YYYY-MM-DD' for the formats the pipeline emits, else None."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return s
    m = re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", s)
    if not m:
        return None
    d, mo, y = m.groups()
    y = f"20{y}" if len(y) == 2 else y
    return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"


def find_context_date(text: str) -> str | None:
    for line in text.splitlines():
        if _DATE_LINE.search(line):
            m = _DATE.search(line)
            if m and normalize_date(m.group(1)):
                return normalize_date(m.group(1))
    return None


def chunk_document(doc_id: str, patient_id: str, text: str) -> list[Chunk]:
    ctx = find_context_date(text)
    sections: list[tuple[str, list[str]]] = [("Header", [])]
    for line in text.splitlines():
        h = _HEADING.match(line)
        if h:
            sections.append((h.group(1).strip(), []))
        elif line.strip():
            sections[-1][1].append(line.strip())
    chunks: list[Chunk] = []
    for section, lines in sections:
        if not lines:
            continue
        buf: list[str] = []
        for line in lines:
            if buf and sum(len(x) + 1 for x in buf) + len(line) > MAX_CHARS:
                chunks.append(Chunk(f"{doc_id}#{len(chunks)}", doc_id, patient_id, section, "\n".join(buf), ctx))
                buf = []
            buf.append(line)
        if buf:
            chunks.append(Chunk(f"{doc_id}#{len(chunks)}", doc_id, patient_id, section, "\n".join(buf), ctx))
    return chunks
