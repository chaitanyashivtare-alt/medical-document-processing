#!/usr/bin/env python
"""Train the CRF de-identifier, run the family-held-out CV, the ablations and the system comparison.

    python scripts/train_deid.py --cv --ablate --compare
All data is the fictional synthetic benchmark (mdp.evaluation.synth). Writes data/output/eval/ml_*.json
and models/crf.pkl.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from mdp.evaluation import generate_corpus, write_corpus
from mdp.evaluation.metrics import evaluate_system
from mdp.evaluation.synth import load_split
from mdp.ml.crf import FEATURE_GROUPS, CRFDeidentifier


def brief(res):
    o = res["metrics"]["overall"]
    return {k: round(float(o[k]), 4) for k in ("recall", "precision", "f1", "docs_leak_free", "char_leak_rate", "over_redaction")}


def ci(res, key="recall"):
    c = res["metrics"]["overall"].get(key + "_ci")
    return [round(c[0], 3), round(c[1], 3)] if c else None


def family_cv(train, c1, c2, thresholds):
    """Leave-one-document-family-out: every fold is scored on formats the model never saw."""
    fams = sorted({d["family"] for d in train})
    rows, held = [], defaultdict(list)
    for f in fams:
        tr = [d for d in train if d["family"] != f]
        te = [d for d in train if d["family"] == f]
        m = CRFDeidentifier(c1, c2).fit(tr)
        for tau in thresholds:
            res = evaluate_system(te, lambda t, tau=tau: m.predict(t, threshold=tau), "crf", n_boot=0)
            held[tau].append((len(te), res))
            rows.append({"held_out_family": f, "threshold": tau, "n_docs": len(te), **brief(res)})
    summary = {}
    for tau, items in held.items():
        n = sum(k for k, _ in items)
        summary[str(tau)] = {k: round(sum(k2 * float(r["metrics"]["overall"][k]) for k2, r in items) / n, 4)
                             for k in ("recall", "precision", "f1", "docs_leak_free", "over_redaction")}
    return rows, summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/synthetic_hard")
    ap.add_argument("--out", default="data/output/eval")
    ap.add_argument("--model", default="models/crf.pkl")
    ap.add_argument("--c1", type=float, default=0.05)
    ap.add_argument("--c2", type=float, default=0.05)
    ap.add_argument("--cv", action="store_true")
    ap.add_argument("--ablate", action="store_true")
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--threshold", type=float, default=None, help="recall-first threshold for the final model")
    a = ap.parse_args()
    if not (Path(a.data) / "train.jsonl").exists():
        write_corpus(generate_corpus(), a.data)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    train, dev = load_split(a.data, "train"), load_split(a.data, "dev")
    report = {}

    if a.cv:
        taus = [None, 0.4, 0.3, 0.2, 0.1]
        rows, summary = family_cv(train, a.c1, a.c2, taus)
        report["family_cv"] = {"rows": rows, "pooled": summary}
        print("\nLeave-one-family-out CV (pooled over held-out families):")
        for tau, s in summary.items():
            print(f"  threshold={tau:>5}: {s}")

    if a.ablate:
        print("\nFeature-group ablation (train on train, score on dev AND on leave-family-out pooled is costly, so dev + shift):")
        shift = load_split(a.data, "test_shift")
        abl = {}
        for drop in (None,) + FEATURE_GROUPS:
            groups = [g for g in FEATURE_GROUPS if g != drop]
            m = CRFDeidentifier(a.c1, a.c2, groups=groups).fit(train)
            r_dev = evaluate_system(dev, m.predict, "crf", n_boot=0)
            r_sh = evaluate_system(shift, m.predict, "crf", n_boot=0)
            abl[drop or "all features"] = {"dev": brief(r_dev), "test_shift": brief(r_sh)}
            print(f"  without {str(drop):<8} dev recall {abl[drop or 'all features']['dev']['recall']:.3f}  "
                  f"shift recall {abl[drop or 'all features']['test_shift']['recall']:.3f}  shift prec {abl[drop or 'all features']['test_shift']['precision']:.3f}")
        report["feature_ablation"] = abl

    if a.compare:
        from mdp.evaluation.runner import SYSTEMS
        from mdp.ml.hybrid import hybrid_predictor
        model = CRFDeidentifier(a.c1, a.c2).fit(train)
        model.save(a.model)
        crf_pred = lambda t: model.predict(t, threshold=a.threshold)
        rules = SYSTEMS["medsecure_rules"]()
        presidio = SYSTEMS["presidio"]()
        systems = {"presidio": presidio, "medsecure_rules": rules, "crf": crf_pred}
        for mode in ("union", "routed"):
            systems[f"hybrid_{mode}"] = hybrid_predictor(rules, crf_pred, mode)
        report["compare"] = {}
        for split in ("test_id", "test_shift"):
            docs = load_split(a.data, split)
            report["compare"][split] = {}
            print(f"\n{split} ({len(docs)} docs)")
            for name, fn in systems.items():
                res = evaluate_system(docs, fn, name, n_boot=500)
                scored = res.pop("_scored")
                (out / f"{split}.{name}.json").write_text(json.dumps(res, indent=1, default=float))
                o = res["metrics"]["overall"]
                report["compare"][split][name] = {**brief(res), "recall_ci": ci(res), "by_class": {
                    c: {"recall": round(float(res["metrics"][c]["recall"]), 3), "n": res["metrics"][c]["n_gold"]}
                    for c in ("PERSON", "ORG", "ADDRESS", "DATE", "CONTACT", "ID")}}
                print(f"  {name:<18} recall {o['recall']*100:5.1f} {ci(res)}  prec {o['precision']*100:5.1f}  leak-free docs {o['docs_leak_free']*100:5.1f}  "
                      f"char leak {o['char_leak_rate']*100:5.2f}%  over-redact {o['over_redaction']*100:4.1f}%")
    (out / "ml_report.json").write_text(json.dumps(report, indent=1, default=float))


if __name__ == "__main__":
    main()
