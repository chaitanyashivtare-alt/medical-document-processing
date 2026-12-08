"""Answer generation with cite-or-abstain and a faithfulness guard.

Rules, applied to EVERY answer whether it comes from the extractive fallback or an LLM:
  1. every sentence carries a citation to a retrieved chunk;
  2. every number in a sentence appears in a cited chunk;
  3. at least `min_support` of a sentence's content words appear in the cited chunk(s);
  4. before any answer is attempted, the retrieved evidence must cover enough of the question's key terms.
Anything that fails is replaced by an explicit abstention. The point is that the system says "not in the
records" instead of producing a fluent guess; this is a guard, not a proof of medical correctness.
"""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from .retrieval import LATEST, RagIndex, key_terms, question_date, term_present, tokens

ABSTAIN_TEXT = "I can't find that in this patient's de-identified records."
_CITE = re.compile(r"\[(S\d+)\]")
_NUM = re.compile(r"\d+(?:\.\d+)?")


@dataclass
class Answer:
    text: str
    abstained: bool
    reason: str = ""
    citations: list[dict] = field(default_factory=list)
    retrieved: list[dict] = field(default_factory=list)
    coverage: float = 0.0


def term_coverage(terms: list[str], chunk_text: str) -> float:
    if not terms:
        return 0.0
    have = set(tokens(chunk_text))
    return sum(1 for t in terms if term_present(t, have)) / len(terms)


def verify_answer(text: str, sources: dict[str, str], min_support: float = 0.7) -> tuple[bool, str]:
    """Check a cited answer against its sources. `sources` maps 'S1' -> chunk text."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?\n])\s+", text) if s.strip()]
    if not sentences:
        return False, "empty answer"
    for s in sentences:
        cited = _CITE.findall(s)
        if not cited:
            return False, f"uncited sentence: {s[:60]}"
        if any(c not in sources for c in cited):
            return False, "cites a source that was not retrieved"
        body = " ".join(sources[c] for c in cited)
        content = _CITE.sub("", s)
        for n in _NUM.findall(content):
            if n not in _NUM.findall(body):
                return False, f"number {n} not found in cited source"
        words = [w for w in tokens(content) if not w.isdigit()]
        if words:
            have = set(tokens(body))
            support = sum(1 for w in words if w in have) / len(words)
            if support < min_support:
                return False, f"unsupported wording ({support:.0%} of words in source)"
    return True, "ok"


# ------------------------------------------------------------------ answerers
def extractive_answerer(question: str, hits: list) -> str:
    """Compose the answer from lines copied out of the retrieved chunks (cannot invent content)."""
    terms = key_terms(question)
    picks = []
    for n, (chunk, _score) in enumerate(hits[:4], 1):
        sect_match = any(term_present(t, set(tokens(chunk.section))) for t in terms)
        lines = chunk.text.splitlines()
        if sect_match:
            picked = lines[:6]
        else:
            scored = [(term_coverage(terms, ln), ln) for ln in lines]
            top = max((s for s, _ in scored), default=0.0)
            picked = [ln for s, ln in scored if s == top and s > 0][:3]
        if picked:
            picks.append((n, chunk, picked, sect_match))
    if picks and not any(p[3] for p in picks):
        picks = picks[:1]                  # a line-level match: the single best line is the answer
    picks = sorted(picks[:3], key=lambda p: p[1].context_date or "")   # oldest visit first
    dates = {c.context_date for _, c, _, _ in picks}
    out = []
    for n, chunk, picked, _ in picks:
        body = "; ".join(p.rstrip(".") for p in picked)
        # several visits matched (no date in the question): say which visit each line comes from
        out.append(f"{'On ' + chunk.context_date + ': ' if len(dates) > 1 and chunk.context_date else ''}{body} [S{n}].")
    return " ".join(out)


def ollama_answerer(model: str = "llama3.1", url: str = "http://localhost:11434/api/generate",
                    timeout: int = 120, post: Callable | None = None):
    """LLM answerer for a local Ollama server. NOT run in the development sandbox (no Ollama there).
    `post(url, payload) -> dict` can be injected for tests."""
    def _post(u, payload):
        req = urllib.request.Request(u, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 (local URL by design)
            return json.loads(r.read())
    send = post or _post

    def answer(question: str, hits: list) -> str:
        src = "\n\n".join(f"[S{i}] ({c.section}, {c.context_date or 'no date'})\n{c.text}" for i, (c, _) in enumerate(hits, 1))
        prompt = ("You answer questions about a patient using ONLY the numbered sources. Every sentence must end with the "
                  "source tags it relies on, like [S1]. Copy numbers exactly. If the sources do not contain the answer, "
                  "reply exactly: INSUFFICIENT.\n\nSOURCES:\n" + src + f"\n\nQUESTION: {question}\nANSWER:")
        r = send(url, {"model": model, "prompt": prompt, "stream": False, "options": {"temperature": 0}})
        return r.get("response", "").strip()
    return answer


# ------------------------------------------------------------------ pipeline
def answer_question(index: RagIndex, question: str, patient_id: str, *, k: int = 4, min_coverage: float = 0.6,
                    answerer: Callable | None = None) -> Answer:
    answerer = answerer or extractive_answerer
    hits = index.search(question, patient_id=patient_id, k=k, date=question_date(question),
                        latest=bool(LATEST.search(question)) and not question_date(question))
    retrieved = [{"chunk_id": c.id, "doc_id": c.doc_id, "section": c.section, "score": round(s, 4)} for c, s in hits]
    terms = key_terms(question)
    best = max((term_coverage(terms, f"{c.section} {c.text}") for c, _ in hits), default=0.0)
    # coverage is judged over the evidence as a whole: each key term must be found in some retrieved chunk
    if not hits or not terms:
        return Answer(ABSTAIN_TEXT, True, "no evidence retrieved", retrieved=retrieved, coverage=0.0)
    if max(best, 0.0) < min_coverage:
        return Answer(ABSTAIN_TEXT, True, f"evidence covers only {best:.0%} of the question's key terms",
                      retrieved=retrieved, coverage=best)
    text = answerer(question, hits)
    if not text or text.strip().upper().startswith("INSUFFICIENT"):
        return Answer(ABSTAIN_TEXT, True, "answerer found nothing to cite", retrieved=retrieved, coverage=best)
    sources = {f"S{i}": f"{c.context_date or ''} {c.text}" for i, (c, _) in enumerate(hits, 1)}
    ok, why = verify_answer(text, sources)
    if not ok:
        return Answer(ABSTAIN_TEXT, True, f"failed faithfulness check: {why}", retrieved=retrieved, coverage=best)
    used = sorted(set(_CITE.findall(text)), key=lambda s: int(s[1:]))
    cites = [{"source": s, "chunk_id": hits[int(s[1:]) - 1][0].id, "doc_id": hits[int(s[1:]) - 1][0].doc_id,
              "section": hits[int(s[1:]) - 1][0].section, "date": hits[int(s[1:]) - 1][0].context_date,
              "quote": hits[int(s[1:]) - 1][0].text} for s in used]
    return Answer(text, False, "ok", cites, retrieved, best)
