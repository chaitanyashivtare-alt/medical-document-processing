"""PII detection: Presidio AnalyzerEngine + custom recognizers + post-processing.

Post-processing steps (all deterministic):
  1. drop NER detections that are really clinical terms (allow-list),
  2. propagate: every other occurrence of a detected person's name token is also
     flagged (catches "Aarav was monitored" after "Patient Name: Aarav Khan"),
  3. resolve overlaps by taking the UNION of overlapping spans, so no fragment
     of an identifier is left behind.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from presidio_analyzer import AnalyzerEngine, RecognizerRegistry, RecognizerResult
from presidio_analyzer.nlp_engine import NlpEngineProvider

from .allowlist import is_clinical_term
from .recognizers import ENTITIES, build_custom_recognizers

DEFAULT_MODEL = "en_core_web_lg"
DEFAULT_THRESHOLD = 0.4
_TITLES = {"dr", "mr", "mrs", "ms", "miss", "prof", "shri", "smt", "master"}
_NER_FILTERED = {"PERSON", "LOCATION"}
_PROPAGATION_SOURCES = {"LabelValueRecognizer", "TitledNameRecognizer"}


@dataclass(frozen=True)
class Finding:
    """A detected identifier. Holds offsets only, never the identifier text."""
    entity: str
    start: int
    end: int
    score: float
    source: str

    @property
    def length(self) -> int:
        return self.end - self.start


def model_name() -> str:
    return os.environ.get("MDP_SPACY_MODEL", DEFAULT_MODEL)


def build_analyzer(model: str | None = None, *, custom: bool = True) -> AnalyzerEngine:
    """Create the Presidio analyzer. `custom=False` gives the stock baseline."""
    model = model or model_name()
    config = {"nlp_engine_name": "spacy",
              "models": [{"lang_code": "en", "model_name": model}]}
    try:
        nlp = NlpEngineProvider(nlp_configuration=config).create_engine()
    except OSError as exc:
        raise RuntimeError(
            f"spaCy model '{model}' is not installed. Run:\n"
            f"    python -m spacy download {model}") from exc
    registry = RecognizerRegistry()
    registry.load_predefined_recognizers(nlp_engine=nlp)
    if custom:
        for rec in build_custom_recognizers():
            registry.add_recognizer(rec)
    return AnalyzerEngine(nlp_engine=nlp, registry=registry,
                          supported_languages=["en"])


def _to_findings(results: list[RecognizerResult]) -> list[Finding]:
    out = []
    for r in results:
        meta = r.recognition_metadata or {}
        source = meta.get(RecognizerResult.RECOGNIZER_NAME_KEY, "unknown")
        out.append(Finding(r.entity_type, r.start, r.end, float(r.score), source))
    return out


def _name_tokens(name: str) -> list[str]:
    tokens = []
    for tok in re.findall(r"[A-Za-z][A-Za-z'\-]+", name):
        if tok.lower() in _TITLES or len(tok) < 3 or is_clinical_term(tok):
            continue
        tokens.append(tok)
    return tokens


def split_multiline(text: str, findings: list[Finding]) -> list[Finding]:
    """NER spans sometimes swallow a line break plus the next line's first word
    ("Karan Khan\nPatient"). Names, places and IDs never span lines, so split
    such spans and judge each line segment on its own."""
    out: list[Finding] = []
    for f in findings:
        span = text[f.start:f.end]
        if "\n" not in span:
            out.append(f)
            continue
        offset = f.start
        for line in span.split("\n"):
            stripped = line.strip()
            if stripped and f.entity in _NER_FILTERED and is_clinical_term(stripped):
                pass  # heading word such as "Patient": not an identifier
            elif stripped:
                lead = len(line) - len(line.lstrip())
                out.append(Finding(f.entity, offset + lead,
                                   offset + lead + len(stripped), f.score, f.source))
            offset += len(line) + 1
    return out


def _plausible(text: str, f: Finding) -> bool:
    """Reject detections that are obviously not what their label says."""
    span = text[f.start:f.end]
    if f.entity == "PHONE_NUMBER":
        # lab values such as "16.4 10^3/uL" look like short phone numbers
        return sum(c.isdigit() for c in span) >= 8 and "." not in span
    if f.entity in _NER_FILTERED and ":" in span:
        return False  # a form label ("Date of Birth:"), not a name or place
    return True


def propagate_names(text: str, findings: list[Finding]) -> list[Finding]:
    """Flag other occurrences of already-detected person-name tokens."""
    tokens: set[str] = set()
    for f in findings:
        # Only structured, high-confidence names seed propagation; a single
        # NER mistake must not spread to every occurrence of a common word.
        if f.entity == "PERSON" and f.source in _PROPAGATION_SOURCES:
            tokens.update(_name_tokens(text[f.start:f.end]))
    extra: list[Finding] = []
    for tok in tokens:
        for variant in {tok, tok.upper()}:
            for m in re.finditer(rf"(?<![A-Za-z0-9]){re.escape(variant)}(?![A-Za-z0-9])", text):
                extra.append(Finding("PERSON", m.start(), m.end(), 0.6, "name_propagation"))
    return findings + extra


def resolve_overlaps(findings: list[Finding]) -> list[Finding]:
    """Merge overlapping findings into their union; keep the strongest label."""
    out: list[Finding] = []
    cluster: list[Finding] = []
    cluster_end = -1
    for f in sorted(findings, key=lambda x: (x.start, -x.end)):
        if cluster and f.start < cluster_end:
            cluster.append(f)
            cluster_end = max(cluster_end, f.end)
            continue
        if cluster:
            out.append(_merge(cluster))
        cluster, cluster_end = [f], f.end
    if cluster:
        out.append(_merge(cluster))
    return out


def _merge(cluster: list[Finding]) -> Finding:
    # Structured recognizers (labels, patterns, gazetteers) outrank the generic NER
    # model: spaCy tags "05/03/2026" as LOCATION at the same score as our date rule.
    structured = [c for c in cluster if c.source != "SpacyRecognizer"]
    best = max(structured or cluster, key=lambda x: (x.score, x.length))
    return Finding(best.entity, min(c.start for c in cluster),
                   max(c.end for c in cluster), best.score, best.source)


class Detector:
    def __init__(self, analyzer: AnalyzerEngine | None = None, *,
                 score_threshold: float = DEFAULT_THRESHOLD,
                 propagate: bool = True) -> None:
        self.analyzer = analyzer or build_analyzer()
        self.score_threshold = score_threshold
        self.propagate = propagate

    def detect(self, text: str) -> list[Finding]:
        results = self.analyzer.analyze(
            text=text, language="en", entities=ENTITIES,
            score_threshold=self.score_threshold)
        findings = split_multiline(text, _to_findings(results))
        findings = [f for f in findings
                    if _plausible(text, f)
                    and not (f.entity in _NER_FILTERED
                             and is_clinical_term(text[f.start:f.end]))]
        if self.propagate:
            findings = propagate_names(text, findings)
        return resolve_overlaps(findings)
