#!/usr/bin/env python
"""Evaluate retrieval and cite-or-abstain answering on synthetic longitudinal notes.

    python scripts/evaluate_rag.py --patients 12 --visits 6
All records are fictional and de-identified before indexing. Writes data/output/eval/rag.json.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from mdp.rag.evaluate import build_world, evaluate_rag


def f(res, k):
    v = res.get(k)
    ci = res.get(k + "_ci")
    return f"{v * 100:5.1f}" + (f" [{ci[0] * 100:4.1f},{ci[1] * 100:4.1f}]" if ci else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--patients", type=int, default=12)
    ap.add_argument("--visits", type=int, default=6)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--out", default="data/output/eval/rag.json")
    a = ap.parse_args()
    w = build_world(a.patients, a.visits, a.seed)
    print(f"{w.n_docs} documents, {w.n_patients} patients, {len(w.questions)} questions\n")
    runs = []
    cfgs = [("bm25", False, 0.6), ("tfidf", False, 0.6), ("fused", False, 0.6),
            ("bm25", True, 0.6), ("tfidf", True, 0.6), ("fused", True, 0.6),
            ("fused", False, 0.0)]
    print(f"{'retrieval':<8}{'typos':<7}{'gate':<6}{'recall@4':>16}{'MRR':>8}{'correct':>16}{'cited ok':>16}{'halluc.':>16}{'wrongly abst.':>15}")
    for mode, typos, gate in cfgs:
        r = evaluate_rag(w, mode=mode, typos=typos, min_coverage=gate)
        runs.append(r)
        print(f"{mode:<8}{str(typos):<7}{gate:<6}{f(r, 'recall_at_k'):>16}{r['mrr']:>8.3f}{f(r, 'answer_correct'):>16}"
              f"{f(r, 'citation_correct'):>16}{f(r, 'hallucination_rate'):>16}{r['wrongly_abstained'] * 100:>14.1f}%")
    base = runs[2]
    print("\nBy question kind (fused, clean questions):")
    for kd, v in base["by_kind"].items():
        print(f"  {kd:<15} n={v['n']:<4} recall@4 {v['recall_at_k'] * 100:5.1f}   answered correctly {v['answer_correct'] * 100:5.1f}")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({"n_docs": w.n_docs, "n_patients": w.n_patients, "runs": runs}, indent=1, default=float))


if __name__ == "__main__":
    main()
