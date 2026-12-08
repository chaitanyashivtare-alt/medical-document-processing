"""Offset-preserving tokenisation and BIO labelling shared by every sequence model."""

from __future__ import annotations

import re
from typing import NamedTuple

CLASSES = ("PERSON", "ORG", "ADDRESS", "DATE", "CONTACT", "ID")
LABELS = ["O"] + [f"{p}-{c}" for c in CLASSES for p in ("B", "I")]
LABEL2ID = {l: i for i, l in enumerate(LABELS)}

_TOKEN = re.compile(r"\w+(?:['’]\w+)*|[^\w\s]")


class Tok(NamedTuple):
    text: str
    start: int
    end: int
    line: int          # line number in the document
    pos: int           # position within the line
    line_len: int      # number of tokens on the line


def tokenize(text: str) -> list[Tok]:
    toks: list[Tok] = []
    offset = 0
    for ln, line in enumerate(text.split("\n")):
        found = [(m.group(), offset + m.start(), offset + m.end()) for m in _TOKEN.finditer(line)]
        for pos, (w, s, e) in enumerate(found):
            toks.append(Tok(w, s, e, ln, pos, len(found)))
        offset += len(line) + 1
    return toks


def bio_labels(toks: list[Tok], spans: list[dict]) -> list[str]:
    """Label each token with the coarse class of the gold span that contains it."""
    labels = ["O"] * len(toks)
    for sp in sorted(spans, key=lambda s: s["start"]):
        first = True
        for i, t in enumerate(toks):
            inside = min(t.end, sp["end"]) - max(t.start, sp["start"])
            if inside > 0 and inside >= 0.5 * (t.end - t.start):
                labels[i] = ("B-" if first else "I-") + sp["coarse"]
                first = False
    return labels


def decode_spans(toks: list[Tok], labels: list[str]) -> list[tuple[int, int, str]]:
    """BIO -> (start, end, class). A stray I- starts a new span; a class change closes the span."""
    out, cur = [], None
    for t, lab in zip(toks, labels):
        if lab == "O":
            if cur:
                out.append(tuple(cur)); cur = None
            continue
        tag, cls = lab.split("-", 1)
        if cur and tag == "I" and cur[2] == cls:
            cur[1] = t.end
        else:
            if cur:
                out.append(tuple(cur))
            cur = [t.start, t.end, cls]
    if cur:
        out.append(tuple(cur))
    return out
