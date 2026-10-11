"""Measure clinical extraction against the synthetic ground truth.

Runs the real chain: clean -> de-identify (dates shifted) -> extract from the
ANONYMIZED text, then compares with the facts planted by the generator.

  * set fields (diagnoses, symptoms, procedures, medication names, labs):
    precision / recall / F1. Precision is the "no invented facts" measure.
  * scalar fields (age, gender, length of stay): accuracy, plus how many
    values were INVENTED where the document states none.

SYNTHETIC DATA ONLY. Scores here are an optimistic upper bound (the extractor
and the generator share an author); see docs/LIMITATIONS.md.

    python scripts/evaluate_extraction.py
"""

from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from datetime import date
from pathlib import Path

from mdp.cleaning import clean_text
from mdp.extraction import ClinicalExtractor
from mdp.pii import Deidentifier

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = REPO_ROOT / "data" / "synthetic"
DEFAULT_OUT = REPO_ROOT / "data" / "output" / "extraction_evaluation.json"


def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r,
            "f1": 2 * p * r / (p + r) if p + r else 0.0}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    ap.add_argument("--n", type=int, default=0)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    records = [json.loads(l) for l in (args.data / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()]
    if args.n:
        records = records[: args.n]
    os.environ.setdefault("MDP_PSEUDONYM_KEY", "evaluation-only-key")
    deid = Deidentifier(date_policy="shift", ner_hints=False)
    ex = ClinicalExtractor()

    sets = defaultdict(lambda: [0, 0, 0])
    meds_detail = defaultdict(lambda: [0, 0, 0])
    scalars = defaultdict(lambda: {"correct": 0, "total": 0, "invented": 0, "missed": 0})
    errors: list[str] = []

    for rec in records:
        raw = (args.data / "documents" / rec["filename"]).read_text(encoding="utf-8")
        text = clean_text(raw).text
        red = deid.run(text, shift_seed=rec["document_id"]).text
        out = ex.extract(red, document_id=rec["document_id"], dates_shifted=True)
        gt = rec["extraction"]

        def add(name, truth: set, pred: set):
            tp = len(truth & pred)
            sets[name][0] += tp
            sets[name][1] += len(pred - truth)
            sets[name][2] += len(truth - pred)
            if pred != truth and len(errors) < 12:
                errors.append(f"{rec['document_id']} {name}: missing={sorted(map(str, truth - pred))} extra={sorted(map(str, pred - truth))}")

        add("diagnoses", set(gt["diagnoses"]), {d["name"] for d in out["diagnoses"]})
        add("symptoms", set(gt["symptoms"]), {d["name"] for d in out["symptoms"]})
        add("procedures", set(gt["procedures"]), {d["name"] for d in out["procedures"]})
        add("medication names", {m["name"] for m in gt["medications"]}, {m["name"] for m in out["medications"]})
        add("medication dose", {(m["name"], m["strength"]) for m in gt["medications"]},
            {(m["name"], m["dose"]["text"] if m["dose"] else None) for m in out["medications"]})
        add("medication frequency", {(m["name"], m["frequency"]) for m in gt["medications"]},
            {(m["name"], m["frequency"]["text"] if m["frequency"] else None) for m in out["medications"]})
        add("lab name+value+unit", {(l["name"], float(l["value"]), l["unit"]) for l in gt["labs"]},
            {(l["test"], float(l["value"]) if l["value"] is not None else None, l["unit"]) for l in out["lab_results"]})

        def scalar(name, truth, pred):
            s = scalars[name]
            s["total"] += 1
            if truth == pred:
                s["correct"] += 1
            elif truth is None:
                s["invented"] += 1
            elif pred is None:
                s["missed"] += 1
        age = out["demographics"]["age"]
        gender = out["demographics"]["gender"]
        scalar("age", gt["age_stated"], age["value"] if age else None)
        scalar("gender", gt["gender_stated"].lower() if gt["gender_stated"] else None,
               gender["value"] if gender else None)
        los = (date.fromisoformat(gt["discharge_date"]) - date.fromisoformat(gt["admission_date"])).days
        scalar("length of stay (days)", los, out["encounter"]["length_of_stay_days"])
        scalar("labs present", bool(gt["labs"]), "lab_results" not in out["missing_fields"])

    print("=" * 70)
    print(f"EXTRACTION EVALUATION ({len(records)} synthetic documents, run on anonymized text)")
    print("=" * 70)
    print(f"{'Field':<24}{'planted':>8}{'found':>8}{'precision':>11}{'recall':>9}{'F1':>7}")
    summary = {}
    for name, (tp, fp, fn) in sets.items():
        m = prf(tp, fp, fn)
        summary[name] = m
        print(f"{name:<24}{tp + fn:>8}{tp + fp:>8}{m['precision']:>10.1%}{m['recall']:>9.1%}{m['f1']:>7.3f}")
    print(f"\n{'Scalar field':<24}{'accuracy':>9}{'invented':>10}{'missed':>8}")
    for name, s in scalars.items():
        print(f"{name:<24}{s['correct'] / s['total']:>9.1%}{s['invented']:>10}{s['missed']:>8}")
    if errors:
        print("\nFirst mismatches (synthetic data only):")
        for e in errors:
            print("  ", e)
    print("\nNote: optimistic (extractor and generator share an author). Not a diagnostic tool.")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"fields": summary, "scalars": scalars}, indent=2, default=dict), encoding="utf-8")
    print(f"Full results: {args.out}")


if __name__ == "__main__":
    main()
