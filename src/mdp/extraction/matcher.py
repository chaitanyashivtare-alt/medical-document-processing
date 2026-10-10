"""Lexicon term matcher: aliases -> canonical term, longest match wins."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..lexicons import load_lexicon


@dataclass(frozen=True)
class Match:
    canonical: str
    start: int
    end: int


def _case_sensitive(term: str) -> bool:
    """Short or ALL-CAPS terms (CT, HTN, Hb) must match exactly, or 'ct'/'hb' in
    ordinary words and 'DM' vs 'dm' would produce false matches."""
    return len(term) <= 3 or term.isupper()


def _pattern(term: str) -> str:
    parts = [re.escape(p) for p in term.split()]
    return r"(?<![A-Za-z0-9])" + r"[ \t]+".join(parts) + r"(?![A-Za-z0-9])"


class LexiconMatcher:
    def __init__(self, *lexicon_names: str) -> None:
        self._alias_to_canonical: dict[str, str] = {}
        for name in lexicon_names:
            for canonical, aliases in load_lexicon(name).items():
                for alias in (canonical, *aliases):
                    self._alias_to_canonical.setdefault(alias, canonical)
        sensitive, insensitive = [], []
        for alias in sorted(self._alias_to_canonical, key=len, reverse=True):
            (sensitive if _case_sensitive(alias) else insensitive).append(alias)
        self._rx_s = re.compile("|".join(_pattern(a) for a in sensitive)) if sensitive else None
        self._rx_i = (re.compile("|".join(_pattern(a) for a in insensitive), re.I)
                      if insensitive else None)
        self._lower = {a.lower(): c for a, c in self._alias_to_canonical.items()}

    def _canonical(self, matched: str) -> str:
        norm = " ".join(matched.split())
        return self._alias_to_canonical.get(norm) or self._lower[norm.lower()]

    def find(self, text: str, start: int = 0, end: int | None = None) -> list[Match]:
        end = len(text) if end is None else end
        raw: list[Match] = []
        for rx in (self._rx_s, self._rx_i):
            if rx is None:
                continue
            for m in rx.finditer(text, start, end):
                raw.append(Match(self._canonical(m.group(0)), m.start(), m.end()))
        raw.sort(key=lambda x: (x.start, -(x.end - x.start)))
        out: list[Match] = []
        cursor = -1
        for m in raw:
            if m.start >= cursor:
                out.append(m)
                cursor = m.end
        return out
