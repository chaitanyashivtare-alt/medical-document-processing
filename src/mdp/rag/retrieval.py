"""Offline retrieval: BM25 + character n-gram TF-IDF, fused with reciprocal-rank fusion.

No model download is needed. Character n-grams make retrieval tolerant of OCR noise ("HbAlc"). An optional
dense embedder (sentence-transformers) can be passed in as `embedder`; it is not exercised in the sandbox.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

import numpy as np

from .chunking import Chunk, chunk_document, normalize_date

_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")
STOP = set("a an and are as at be by did do does for from had has have how i in is it its of on or that the there "
           "this to was were what when which who whom with".split())
GENERIC = STOP | set("patient patients visit visits record records date dated taking take took result results show "
                     "shown tell any given about".split())


def stem(w: str) -> str:
    for suf in ("ations", "ation", "ings", "ing", "ies", "es", "s", "ed"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokens(text: str) -> list[str]:
    return [stem(t) for t in _WORD.findall(text.lower()) if t not in STOP]


def _within_one_edit(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = edits = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1; j += 1
            continue
        edits += 1
        if edits > 1:
            return False
        if len(a) == len(b):
            i += 1
        j += 1
    return edits + (len(b) - j) + (len(a) - i) <= 1


def term_present(term: str, have: set[str]) -> bool:
    """Exact match, or (for words of 6+ letters, e.g. OCR/typing slips) within one edit and same first letter."""
    if term in have:
        return True
    if len(term) < 6 or not term.isalpha():
        return False
    return any(h[:1] == term[:1] and h.isalpha() and len(h) >= 5
               and (_within_one_edit(term, h) or h.startswith(term[:5]) or term.startswith(h[:5])) for h in have)


LATEST = re.compile(r"\b(latest|most recent|newest|last|current|currently|now)\b", re.I)
_TIME_WORDS = ("latest", "recent", "newest", "last", "current", "currently", "now")


def content_query(question: str) -> str:
    """The question without generic words and dates: what retrieval should score against."""
    q = re.sub(r"\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{4}-\d{2}-\d{2}", " ", question.lower())
    words = [w for w in _WORD.findall(q) if w not in GENERIC and w not in _TIME_WORDS]
    return " ".join(words) or question


def key_terms(question: str) -> list[str]:
    """Content words of a question: no stopwords/generic words/date parts."""
    q = re.sub(r"\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{4}-\d{2}-\d{2}", " ", question.lower())
    out = []
    for t in _WORD.findall(q):
        if t in GENERIC or t in _TIME_WORDS:
            continue
        out.append(stem(t))
    return list(dict.fromkeys(out))


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = np.array([len(d) for d in docs], dtype=float)
        self.avg = self.len.mean() if len(docs) else 1.0
        df = Counter(t for d in self.tf for t in d)
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, q: list[str]) -> np.ndarray:
        s = np.zeros(len(self.tf))
        for t in set(q):
            idf = self.idf.get(t)
            if idf is None:
                continue
            for i, tf in enumerate(self.tf):
                f = tf.get(t, 0)
                if f:
                    s[i] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        return s


def _rrf(rankings: list[np.ndarray], k: int = 60) -> np.ndarray:
    out = np.zeros(len(rankings[0]))
    for sc in rankings:
        order = np.argsort(-sc, kind="stable")
        for rank, i in enumerate(order):
            if sc[i] > 0:
                out[i] += 1.0 / (k + rank + 1)
    return out


class RagIndex:
    """Index of chunks. Retrieval is always restricted to the requested patient (access scope)."""

    def __init__(self, chunks: list[Chunk], mode: str = "fused", embedder=None):
        if mode not in ("bm25", "tfidf", "fused", "dense", "fused_dense"):
            raise ValueError(mode)
        self.chunks, self.mode, self.embedder = chunks, mode, embedder
        texts = [c.index_text for c in chunks]
        self.bm25 = BM25([tokens(t) for t in texts])
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), lowercase=True, sublinear_tf=True)
        self.mat = self.vec.fit_transform(texts) if texts else None
        self.dense = np.asarray(embedder.encode(texts)) if embedder is not None and texts else None

    # ------------------------------------------------------------------ building
    @classmethod
    def from_directory(cls, items_dir: str | Path, text_dir: str | Path, **kw) -> "RagIndex":
        """Only documents whose de-identification residual check was clean are indexed."""
        chunks = []
        for p in sorted(Path(items_dir).glob("DOC-*.json")):
            item = json.loads(p.read_text(encoding="utf-8"))
            if item.get("privacy", {}).get("residual_check") != "clean":
                continue
            t = Path(text_dir) / f"{item['document_id']}.txt"
            if t.exists():
                chunks += chunk_document(item["document_id"], item["patient_id"], t.read_text(encoding="utf-8"))
        return cls(chunks, **kw)

    # ------------------------------------------------------------------ search
    def search(self, question: str, patient_id: str | None = None, k: int = 4, date: str | None = None,
               latest: bool = False):
        """-> list[(Chunk, score)] best first. `date` ('YYYY-MM-DD') restricts to that visit when it exists;
        `latest` restricts to the patient's most recent visit date."""
        idx = [i for i, c in enumerate(self.chunks) if patient_id is None or c.patient_id == patient_id]
        if latest and idx:
            dates = [self.chunks[i].context_date for i in idx if self.chunks[i].context_date]
            if dates:
                newest = max(dates)
                idx = [i for i in idx if self.chunks[i].context_date == newest]
        if date:
            same = [i for i in idx if self.chunks[i].context_date == date]
            idx = same or idx
        if not idx:
            return []
        cq = content_query(question)
        q = tokens(cq)
        parts = []
        if self.mode in ("bm25", "fused", "fused_dense"):
            parts.append(self.bm25.scores(q)[idx])
        if self.mode in ("tfidf", "fused", "fused_dense"):
            sims = (self.mat[idx] @ self.vec.transform([cq]).T).toarray().ravel()
            parts.append(sims)
        if self.mode in ("dense", "fused_dense"):
            if self.dense is None:
                raise RuntimeError("dense retrieval needs an embedder")
            qv = np.asarray(self.embedder.encode([question]))[0]
            parts.append(self.dense[idx] @ qv)
        sc = parts[0] if len(parts) == 1 else _rrf(parts)
        order = np.argsort(-sc, kind="stable")[:k]
        return [(self.chunks[idx[i]], float(sc[i])) for i in order if sc[i] > 0]


def question_date(question: str) -> str | None:
    import re as _re
    m = _re.search(r"\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{4}-\d{2}-\d{2}", question)
    return normalize_date(m.group(0)) if m else None
