"""Sentence-level context for a matched term: negated? uncertain? past? family?

A small NegEx-style rule set. It errs on the side of NOT reporting a fact:
negated, family and uncertain mentions are never counted as the patient's
current findings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

AFFIRMED, NEGATED, UNCERTAIN = "affirmed", "negated", "uncertain"

_SENTENCE_END = re.compile(r"(?<!\d)\.(?=\s|$)|[;\n]")
_STOP = re.compile(r"\b(?:but|however|although|though|except|apart from|which|whereas)\b", re.I)

_PSEUDO_NEG = re.compile(
    r"\b(?:no|not)\s+(?:significant\s+|further\s+)?(?:improvement|improving|relief|change|further|"
    r"increase|worsening|reduction|response|better|only)\b", re.I)
_NEG_PRE = re.compile(
    r"\b(?:no|not|denies|denied|denying|without|negative for|absence of|absent|free of|nil|"
    r"never|ruled out|no evidence of|no history of|no signs of|no complaints of|"
    r"nor)\b", re.I)
_NEG_POST = re.compile(
    r"\b(?:ruled out|was negative|is negative|negative|not seen|not present|not detected|"
    r"absent|excluded|not found)\b", re.I)
_UNCERTAIN_PRE = re.compile(
    r"(?:\bsuspected\b|\bsuspicion of\b|\bpossible\b|\bpossibly\b|\bprobable\b|\bprobably\b|"
    r"\blikely\b|\bquery\b|\?|\br/o\b|\brule out\b|\bto rule out\b|\bdifferential\b|\bddx\b|"
    r"\bquestionable\b|\bmay have\b|\bcannot exclude\b|\bcould be\b)", re.I)
_HISTORY_PRE = re.compile(
    r"\b(?:history of|h/o|k/c/o|known case of|previous|previously|prior|old (?:MI|CVA|TB|infarct|fracture|stroke))\b", re.I)
_FAMILY = re.compile(
    r"\b(?:father|mother|brother|sister|grandfather|grandmother|grandparents?|parents?|uncle|"
    r"aunt|son|daughter|husband|wife|siblings?|family)\b", re.I)


@dataclass(frozen=True)
class Context:
    status: str        # affirmed | negated | uncertain
    historical: bool   # "history of ..."
    family: bool       # attributed to a relative


def _sentence(text: str, start: int, end: int) -> tuple[int, int]:
    s = 0
    for m in _SENTENCE_END.finditer(text, 0, start):
        s = m.end()
    m = _SENTENCE_END.search(text, end)
    return s, (m.start() if m else len(text))


def _window_before(text: str, sent_start: int, pos: int, words: int = 8) -> str:
    pre = text[sent_start:pos]
    stops = list(_STOP.finditer(pre))
    if stops:
        pre = pre[stops[-1].end():]
    pre = _PSEUDO_NEG.sub(" ", pre)
    tokens = re.findall(r"[A-Za-z/]+|\?", pre)
    return " ".join(tokens[-words:])


def assess(text: str, start: int, end: int) -> Context:
    s, e = _sentence(text, start, end)
    pre = _window_before(text, s, start)
    post = " ".join(re.findall(r"[A-Za-z]+", text[end:e])[:5])
    status = AFFIRMED
    if _NEG_PRE.search(pre) or _NEG_POST.search(post):
        status = NEGATED
    elif _UNCERTAIN_PRE.search(pre) or _UNCERTAIN_PRE.search(text[max(s, start - 3):start]):
        status = UNCERTAIN
    return Context(status, bool(_HISTORY_PRE.search(pre)), bool(_FAMILY.search(pre)))


def family_near(text: str, start: int) -> bool:
    s, _ = _sentence(text, start, start)
    return bool(_FAMILY.search(_window_before(text, s, start)))
