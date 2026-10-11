"""Allow-list: clinical terms that must never be redacted as PII.

NER models routinely mistake drug, test and procedure names for people or
organizations ("Chest X-ray" -> PERSON). A detection is dropped when its text
is a known clinical term, or when every word in it belongs to clinical terms.
"""

from __future__ import annotations

import re
from functools import lru_cache

from ..lexicons import all_terms

_WORD = re.compile(r"[A-Za-z][A-Za-z0-9+\-]*")
# Dosage-form words that prefix a drug in prescriptions ("Tab Salbutamol", "Inj. Ceftriaxone").
# A person is never recognised as clinical because of one of these.
_FORMS = frozenset({"tab", "tabs", "tablet", "tablets", "cap", "caps", "capsule", "inj", "injection",
                    "syp", "syrup", "susp", "suspension", "oint", "ointment", "cream", "gel",
                    "drops", "inhaler", "neb", "nebulizer", "iv", "po", "sc", "im"})


def _norm(text: str) -> str:
    return " ".join(text.lower().replace("’", "'").split()).strip(" .,:;()")


@lru_cache(maxsize=1)
def _terms() -> tuple[frozenset[str], frozenset[str]]:
    phrases = {_norm(t) for t in all_terms()}
    # Single words are only trusted when they ARE a whole lexicon entry
    # (e.g. "fever"), not fragments of longer ones (e.g. "blood", "count"),
    # so a person named "Blood" is not accidentally protected.
    words = {p for p in phrases if " " not in p}
    return frozenset(phrases), frozenset(words)


def is_clinical_term(text: str) -> bool:
    phrases, words = _terms()
    norm = _norm(text)
    if not norm:
        return False
    if norm in phrases:
        return True
    tokens = [t.lower() for t in _WORD.findall(text)]
    if not tokens or all(t in _FORMS for t in tokens):
        return bool(tokens) and len(tokens) == 1 and tokens[0] in _FORMS
    core = [t for t in tokens if t not in _FORMS]
    if len(core) < len(tokens):                 # "Tab Salbutamol": judge the drug, ignore the form
        return all(t in words for t in core) or " ".join(core) in phrases
    return all(t in words for t in tokens)
