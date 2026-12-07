#!/usr/bin/env python
"""Evaluate de-identification systems on the harder synthetic benchmark.

    python scripts/evaluate_systems.py --systems presidio medsecure_rules --splits test_id test_shift
Writes data/output/eval/<split>.<system>.json and prints a comparison table. All data is fictional.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from mdp.evaluation import generate_corpus, write_corpus
from mdp.evaluation.metrics import evaluate_system
from mdp.evaluation.runner import SYSTEMS


def fmt(m, key):
    v = m[key]
    ci = m.get(key + "_ci")
    return f"{v * 100:5.1f}" + (f" [{ci[0] * 100:4.1f},{ci[1] * 100:4.1f}]" if ci else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/synthetic_hard")
    ap.add_argument("--out", default="data/output/eval")
    ap.add_argument("--systems", nargs="+", default=["presidio", "medsecure_rules"])
    ap.add_argument("--splits", nargs="+", default=["test_id", "test_shift"])
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--boot", type=int, default=500)
    ap.add_argument("--limit", type=int, default=0, help="evaluate only the first N docs per split")
    a = ap.parse_args()

    from mdp.evaluation.synth import load_split
    if not (Path(a.data) / "test_shift.jsonl").exists():
        write_corpus(generate_corpus(seed=a.seed), a.data)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    for split in a.splits:
        docs = load_split(a.data, split)
        if a.limit:
            docs = docs[:a.limit]
        print(f"\n=== {split}: {len(docs)} docs ===")
        print(f"{'system':<18}{'recall':>16}{'precision':>16}{'F1':>16}{'leak-free docs':>18}{'char leak':>10}{'over-redact':>13}")
        for name in a.systems:
            t0 = time.time()
            res = evaluate_system(docs, SYSTEMS[name](), name, n_boot=a.boot)
            res.pop("_scored")
            (out / f"{split}.{name}.json").write_text(json.dumps(res, indent=1, default=float))
            o = res["metrics"]["overall"]
            print(f"{name:<18}{fmt(o, 'recall'):>16}{fmt(o, 'precision'):>16}{fmt(o, 'f1'):>16}"
                  f"{fmt(o, 'docs_leak_free'):>18}{o['char_leak_rate'] * 100:>9.2f}%{fmt(o, 'over_redaction'):>13}  ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
