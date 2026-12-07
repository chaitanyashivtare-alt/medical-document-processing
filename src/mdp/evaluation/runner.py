"""Systems under test. Each factory returns predict(text) -> list[Pred]; models load lazily."""

from __future__ import annotations

from typing import Callable

from .metrics import Pred


def presidio_baseline() -> Callable[[str], list[Pred]]:
    """Stock Presidio + spaCy en_core_web_lg, no custom recognizers, default thresholds."""
    from mdp.pii.detector import _to_findings, build_analyzer, resolve_overlaps
    analyzer = build_analyzer(custom=False)

    def predict(text: str) -> list[Pred]:
        fs = resolve_overlaps(_to_findings(analyzer.analyze(text=text, language="en")))
        return [Pred(f.start, f.end, f.entity) for f in fs]
    return predict


def medsecure_rules() -> Callable[[str], list[Pred]]:
    """The full MedSecure rule stack: Presidio + spaCy + custom recognizers + residual checks."""
    from mdp.pii import Deidentifier
    deid = Deidentifier()

    def predict(text: str) -> list[Pred]:
        return [Pred(f.start, f.end, f.entity) for f in deid.run(text, shift_seed="eval").findings]
    return predict


SYSTEMS: dict[str, Callable[[], Callable[[str], list[Pred]]]] = {
    "presidio": presidio_baseline,
    "medsecure_rules": medsecure_rules,
}


def register(name: str, factory) -> None:
    SYSTEMS[name] = factory
