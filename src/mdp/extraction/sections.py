"""Split a document into labelled sections using its own headings.

Headings are recognised by name ("Diagnosis:", "Laboratory Results:" ...), not by
layout, because PDF extraction drops blank lines. Text before the first heading
is the "header" section. Unknown "Label:" lines are NOT headings and stay inside
the current section.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEADINGS: dict[str, tuple[str, ...]] = {
    "complaints": ("presenting complaint", "presenting complaints", "chief complaint",
                   "chief complaints", "complaints", "history of present illness", "hpi",
                   "presenting illness", "reason for admission", "symptoms"),
    "history": ("past medical history", "past history", "medical history", "pmh",
                "history", "surgical history", "past surgical history"),
    "family_history": ("family history",),
    "allergies": ("allergies", "allergy", "drug allergies", "known allergies"),
    "findings": ("clinical findings", "examination", "on examination", "physical examination",
                 "findings", "clinical examination", "general examination"),
    "diagnosis": ("diagnosis", "diagnoses", "final diagnosis", "provisional diagnosis",
                  "discharge diagnosis", "working diagnosis", "impression"),
    "labs": ("laboratory results", "lab results", "laboratory findings", "lab findings",
             "laboratory investigations", "laboratory tests", "lab investigations"),
    "investigations": ("investigations", "investigation", "tests", "imaging"),
    "procedures": ("procedure", "procedures", "procedures performed", "procedure performed"),
    "treatment": ("treatment", "treatment given", "medications", "medication",
                  "discharge medications", "medications on discharge", "rx", "prescription",
                  "drugs", "treatment advised"),
    "course": ("hospital course", "course in hospital", "clinical course", "course"),
    "instructions": ("discharge instructions", "advice", "advice on discharge", "follow up",
                     "follow-up", "instructions", "discharge advice"),
}
HEADING_KEYS = {name: key for key, names in _HEADINGS.items() for name in names}

_COLON = re.compile(r"^[ \t]*(?P<h>[A-Za-z][A-Za-z /&()\-]{1,45}?)[ \t]*:(?P<rest>[^\n]*)$")
_BARE = re.compile(r"^[ \t]*(?P<h>[A-Z][A-Z /&\-]{2,40})[ \t]*$")


@dataclass(frozen=True)
class Section:
    key: str
    start: int   # first character of the section body
    end: int


def _norm(h: str) -> str:
    return " ".join(h.lower().split())


def split_sections(text: str) -> list[Section]:
    marks: list[tuple[str, int, int]] = []  # (key, heading_line_start, body_start)
    pos = 0
    for line in text.split("\n"):
        key = body = None
        if m := _COLON.match(line):
            key = HEADING_KEYS.get(_norm(m["h"]))
            body = pos + m.start("rest")
        elif m := _BARE.match(line):
            key = HEADING_KEYS.get(_norm(m["h"]))
            body = pos + len(line)
        if key:
            marks.append((key, pos, body))
        pos += len(line) + 1
    sections: list[Section] = []
    first = marks[0][1] if marks else len(text)
    sections.append(Section("header", 0, first))
    for i, (key, _line_start, body) in enumerate(marks):
        end = marks[i + 1][1] if i + 1 < len(marks) else len(text)
        sections.append(Section(key, body, end))
    return sections


def ranges(sections: list[Section], keys: set[str]) -> list[tuple[str, int, int]]:
    return [(s.key, s.start, s.end) for s in sections if s.key in keys]


def section_at(sections: list[Section], pos: int) -> str:
    for s in sections:
        if s.start <= pos < s.end:
            return s.key
    return "header"
