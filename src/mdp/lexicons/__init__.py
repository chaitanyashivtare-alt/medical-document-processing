"""Clinical lexicons shipped with the package (plain-text, one term per line).

Format: `canonical|alias|alias`. Lines starting with `#` are comments.
Used by the PII allow-list (so drug / test / diagnosis names are not mistaken
for people or places) and, in Stage 3, by the clinical extractor.
"""

from __future__ import annotations

from functools import lru_cache
from importlib import resources

LEXICON_NAMES = ("medications", "diagnoses", "lab_tests", "procedures",
                 "symptoms", "generic_terms")


@lru_cache(maxsize=None)
def load_lexicon(name: str) -> dict[str, tuple[str, ...]]:
    """Return {canonical term: (aliases...)} for one lexicon."""
    if name not in LEXICON_NAMES:
        raise ValueError(f"unknown lexicon '{name}'")
    text = (resources.files(__package__) / f"{name}.txt").read_text(encoding="utf-8")
    entries: dict[str, tuple[str, ...]] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        canonical, *aliases = [p.strip() for p in line.split("|") if p.strip()]
        entries[canonical] = tuple(aliases)
    return entries


def all_terms(*names: str) -> set[str]:
    """Every canonical term and alias (original case) from the given lexicons."""
    out: set[str] = set()
    for name in names or LEXICON_NAMES:
        for canonical, aliases in load_lexicon(name).items():
            out.add(canonical)
            out.update(aliases)
    return out
