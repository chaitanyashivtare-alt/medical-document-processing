"""Combine rule-based findings with a learned model.

Modes (chosen *before* looking at the shifted test split; compared in the ablation):
  rules         MedSecure rule stack only
  crf           learned model only
  union         redact whatever either system finds (privacy-first: a miss by one is covered by the other)
  routed        rules own the structured classes (ID, CONTACT, DATE); the model owns PERSON/ORG/ADDRESS;
                where the other system also found a structured/free-text span it is still added if it
                does not overlap anything (so routing never *removes* a detection, only re-labels overlaps)
"""

from __future__ import annotations

from typing import Callable

from mdp.evaluation.metrics import Pred, to_coarse

STRUCTURED = {"ID", "CONTACT", "DATE"}


def _merge(spans: list[Pred]) -> list[Pred]:
    """Union overlapping/adjacent-by-zero spans; keep the label of the longest member."""
    out: list[Pred] = []
    for p in sorted(spans, key=lambda x: (x.start, -x.end)):
        if out and p.start < out[-1].end:
            last = out[-1]
            keep = last if (last.end - last.start) >= (p.end - p.start) else p
            out[-1] = Pred(last.start, max(last.end, p.end), keep.label)
        else:
            out.append(p)
    return out


def hybrid_predictor(rules: Callable[[str], list[Pred]], model: Callable[[str], list[Pred]], mode: str = "union"):
    if mode not in ("rules", "crf", "union", "routed"):
        raise ValueError(mode)

    def predict(text: str) -> list[Pred]:
        if mode == "rules":
            return rules(text)
        if mode == "crf":
            return model(text)
        r, m = rules(text), model(text)
        if mode == "union":
            return _merge(r + m)
        # routed: prefer the owner's span on overlap, but never drop a span the owner did not cover
        def overlaps(p, others):
            return any(min(p.end, o.end) > max(p.start, o.start) for o in others)
        owned = [p for p in r if to_coarse(p.label) in STRUCTURED] + [p for p in m if to_coarse(p.label) not in STRUCTURED]
        extra = [p for p in r + m if not overlaps(p, owned)]
        return _merge(owned + extra)
    return predict
