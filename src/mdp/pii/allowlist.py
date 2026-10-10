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
    return bool(tokens) and all(t in words for t in tokens)
