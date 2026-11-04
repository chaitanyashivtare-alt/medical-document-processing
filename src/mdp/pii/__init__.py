"""PII detection and anonymization (Stage 2).

    from mdp.pii import Deidentifier
    deid = Deidentifier()                       # loads spaCy once; reuse it
    result = deid.run(cleaned_text)
    result.text      # redacted text
    result.summary() # counts only, safe to log/store
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field

from .anonymizer import DATE_POLICIES, anonymize, shift_offset_days
from .detector import Detector, Finding, build_analyzer, model_name
from .residual import ResidualReport, check_residual

__all__ = ["Deidentifier", "DeidResult", "Finding", "Detector", "build_analyzer",
           "anonymize", "check_residual", "ResidualReport"]


@dataclass
class DeidResult:
    text: str = field(repr=False)
    findings: list[Finding]
    residual: ResidualReport
    date_policy: str

    def counts(self) -> dict[str, int]:
        return dict(sorted(Counter(f.entity for f in self.findings).items()))

    def summary(self) -> dict:
        """Counts and status only: no text, no offsets, no identifier values."""
        return {
            "entities_removed": sum(self.counts().values()),
            "by_type": self.counts(),
            "date_policy": self.date_policy,
            "residual": self.residual.to_dict(),
        }


_ANALYZERS: dict = {}


class Deidentifier:
    def __init__(self, *, model: str | None = None, date_policy: str = "redact",
                 score_threshold: float = 0.4, ner_hints: bool = True,
                 key: str | None = None) -> None:
        if date_policy not in DATE_POLICIES:
            raise ValueError(f"date_policy must be one of {DATE_POLICIES}")
        self.date_policy = date_policy
        self.key = key
        self.ner_hints = ner_hints
        # the analyzer holds a large language model; one process shares one copy
        key_ = model or model_name()
        analyzer = _ANALYZERS.get(key_)
        if analyzer is None:
            analyzer = _ANALYZERS[key_] = build_analyzer(model)
        self.detector = Detector(analyzer, score_threshold=score_threshold)

    def run(self, text: str, *, shift_seed=None) -> DeidResult:
        """`shift_seed` may be a string or a callable (text, findings) -> str, so the
        date offset can depend on a patient pseudonym found during detection."""
        findings = self.detector.detect(text)
        shift_days = None
        if self.date_policy == "shift":
            if callable(shift_seed):
                shift_seed = shift_seed(text, findings)
            seed = shift_seed or hashlib.sha256(text.encode()).hexdigest()
            shift_days = shift_offset_days(seed, self.key)
        redacted = anonymize(text, findings, date_policy=self.date_policy,
                             shift_days=shift_days)
        residual = check_residual(
            text, redacted, findings,
            analyzer=self.detector.analyzer if self.ner_hints else None,
            date_policy=self.date_policy)
        return DeidResult(redacted, findings, residual, self.date_policy)
