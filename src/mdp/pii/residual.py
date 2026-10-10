"""Second-pass check for identifiers that survived anonymization.

This is a safety net, not a guarantee. It reports COUNTS only (never values):
  hard         identifier-shaped strings (phone, email, IDs, DOB, URLs...) still
               present, found by the deterministic recognizers
  name_leaks   name tokens detected earlier that still appear in the output
  ner_hints    names/places the NER model still sees (possible misses; noisy)
Status is "review" when any of them is non-zero, otherwise "clean". "clean"
means "nothing found by these checks", not "provably anonymous".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from presidio_analyzer import AnalyzerEngine

from .allowlist import is_clinical_term
from .detector import Finding, _name_tokens
from .recognizers import build_custom_recognizers

_PLACEHOLDER = re.compile(r"^\[[A-Z0-9_+]+\]$")
_HARD_ENTITIES = [
    "PHONE_NUMBER", "EMAIL_ADDRESS", "PATIENT_ID", "MEDICAL_RECORD_NUMBER",
    "GOVERNMENT_ID", "REFERENCE_ID", "DATE_OF_BIRTH", "POSTAL_CODE", "URL", "IP_ADDRESS",
    "AGE_90_PLUS",
]


@dataclass
class ResidualReport:
    status: str = "clean"
    hard: dict[str, int] = field(default_factory=dict)
    name_leaks: int = 0
    ner_hints: int = 0

    def to_dict(self) -> dict:
        return {"status": self.status, "hard": dict(self.hard),
                "name_leaks": self.name_leaks, "ner_hints": self.ner_hints}


_REGEX_RECOGNIZERS = None


def _regex_recognizers():
    global _REGEX_RECOGNIZERS
    if _REGEX_RECOGNIZERS is None:
        from presidio_analyzer.predefined_recognizers import (
            EmailRecognizer, IpRecognizer, UrlRecognizer)
        # Presidio's own pattern recognizers cover email/URL/IP, which the
        # custom set does not define; they are regex-only (no NER needed).
        _REGEX_RECOGNIZERS = list(build_custom_recognizers()) + [
            EmailRecognizer(), UrlRecognizer(), IpRecognizer()]
    return _REGEX_RECOGNIZERS


def check_residual(original: str, redacted: str, findings: list[Finding], *,
                   analyzer: AnalyzerEngine | None = None,
                   date_policy: str = "redact") -> ResidualReport:
    report = ResidualReport()
    entities = list(_HARD_ENTITIES) + (["DATE"] if date_policy == "redact" else [])

    # 1. identifier-shaped strings (regex recognizers only: fast, no NER)
    for rec in _regex_recognizers():
        wanted = [e for e in rec.supported_entities if e in entities]
        if not wanted:
            continue
        for r in rec.analyze(redacted, wanted, None):
            if _PLACEHOLDER.match(redacted[r.start:r.end].strip()):
                continue
            report.hard[r.entity_type] = report.hard.get(r.entity_type, 0) + 1

    # 2. name tokens detected in the original but still present
    tokens: set[str] = set()
    for f in findings:
        if f.entity == "PERSON":
            tokens.update(_name_tokens(original[f.start:f.end]))
    for tok in tokens:
        report.name_leaks += len(re.findall(
            rf"(?<![A-Za-z0-9]){re.escape(tok)}(?![A-Za-z0-9])", redacted, flags=re.I))

    # 3. NER hints (optional)
    if analyzer is not None:
        for r in analyzer.analyze(text=redacted, language="en",
                                  entities=["PERSON", "LOCATION"], score_threshold=0.6):
            span = redacted[r.start:r.end]
            if _PLACEHOLDER.match(span.strip()) or "[" in span or "]" in span:
                continue
            if is_clinical_term(span):
                continue
            report.ner_hints += 1

    flagged = sum(report.hard.values()) + report.name_leaks + report.ner_hints
    report.status = "review" if flagged else "clean"
    return report
