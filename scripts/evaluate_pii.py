"""Measure PII detection quality against the synthetic ground truth.

Compares stock Presidio (baseline) with this project's pipeline (custom) on:
  * detection  - share of planted identifiers covered (>= 50% of characters)
  * leakage    - identifier text still present verbatim in the redacted output
  * precision  - share of detections that overlap a planted identifier
  * utility    - share of clinical terms / lab values that survive redaction

SYNTHETIC DATA ONLY: this script prints sample false-positive strings, which is
safe for fictional documents but must never be run on real patient data.

    python scripts/evaluate_pii.py
    python scripts/evaluate_pii.py --n 60 --date-policy shift
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from mdp.cleaning import clean_text
from mdp.pii import Deidentifier, build_analyzer
from mdp.pii.anonymizer import anonymize
from mdp.pii.detector import _to_findings, resolve_overlaps

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = REPO_ROOT / "data" / "synthetic"
DEFAULT_OUT = REPO_ROOT / "data" / "output" / "pii_evaluation.json"

# GT type -> detector entity types that count as the correct label
LABEL_OK = {
    "PERSON": {"PERSON"},
    "PATIENT_ID": {"PATIENT_ID"},
    "MEDICAL_RECORD_NUMBER": {"MEDICAL_RECORD_NUMBER"},
    "DATE_OF_BIRTH": {"DATE_OF_BIRTH"},
    "PHONE_NUMBER": {"PHONE_NUMBER"},
    "EMAIL_ADDRESS": {"EMAIL_ADDRESS"},
    "STREET_ADDRESS": {"STREET_ADDRESS", "ADDRESS"},
    "LOCATION": {"LOCATION", "ADDRESS"},
    "ORGANIZATION": {"FACILITY"},
    "DATE_ENCOUNTER": {"DATE"},
}
IGNORED_FP_ENTITIES = {"AGE_90_PLUS"}  # real PHI, but not labelled in the ground truth


def overlap(a0: int, a1: int, b0: int, b1: int) -> int:
    return max(0, min(a1, b1) - max(a0, b0))


def covered_fraction(span: dict, findings) -> float:
    n = span["end"] - span["start"]
    hit = sum(overlap(span["start"], span["end"], f.start, f.end) for f in findings)
    return min(hit / n, 1.0) if n else 1.0


def still_present(value: str, redacted: str) -> bool:
    return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])", redacted))


def utility(truth: dict, redacted: str) -> dict[str, tuple[int, int]]:
    """(kept, total) for clinical terms and lab values."""
    e = truth["extraction"]
    out: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    groups = {
        "diagnoses": e["diagnoses"], "symptoms": e["symptoms"],
        "procedures": e["procedures"], "medications": [m["name"] for m in e["medications"]],
        "lab_names": [l["name"] for l in e["labs"]],
    }
    for group, terms in groups.items():
        for term in terms:
            out[group][1] += 1
            out[group][0] += term.lower() in redacted.lower()
    for lab in e["labs"]:
        out["lab_values"][1] += 1
        m = re.search(rf"^{re.escape(lab['name'])}:\s*([\d.]+)", redacted, re.M)
        out["lab_values"][0] += bool(m and abs(float(m.group(1)) - float(lab["value"])) < 1e-9)
    return {k: (v[0], v[1]) for k, v in out.items()}


def evaluate(records, docs, system: str, run_fn):
    per_type = defaultdict(lambda: {"total": 0, "detected": 0, "label_ok": 0, "leaked": 0})
    tp = fp = 0
    fp_examples: Counter = Counter()
    docs_clean = 0
    util_total: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    residual_status = Counter()
    start = time.perf_counter()
    for rec in records:
        text = docs[rec["document_id"]]
        findings, redacted, residual = run_fn(text)
        leaked_any = False
        for span in rec["pii_spans"]:
            row = per_type[span["type"]]
            row["total"] += 1
            if covered_fraction(span, findings) >= 0.5:
                row["detected"] += 1
            if any(f.entity in LABEL_OK[span["type"]]
                   and overlap(span["start"], span["end"], f.start, f.end)
                   >= 0.5 * (span["end"] - span["start"]) for f in findings):
                row["label_ok"] += 1
            if len(span["text"]) >= 3 and still_present(span["text"], redacted):
                row["leaked"] += 1
                leaked_any = True
        docs_clean += not leaked_any
        for f in findings:
            if f.entity in IGNORED_FP_ENTITIES:
                continue
            if any(overlap(f.start, f.end, s["start"], s["end"]) for s in rec["pii_spans"]):
                tp += 1
            else:
                fp += 1
                fp_examples[(f.entity, text[f.start:f.end])] += 1
        for k, (kept, tot) in utility(rec, redacted).items():
            util_total[k][0] += kept
            util_total[k][1] += tot
        if residual is not None:
            residual_status[residual["status"]] += 1
    elapsed = time.perf_counter() - start
    return {
        "system": system,
        "documents": len(records),
        "per_type": per_type,
        "precision": tp / (tp + fp) if tp + fp else 1.0,
        "true_positive_detections": tp, "false_positive_detections": fp,
        "fp_examples": fp_examples.most_common(8),
        "documents_with_zero_leaks": docs_clean,
        "utility": {k: {"kept": v[0], "total": v[1]} for k, v in util_total.items()},
        "residual_status": dict(residual_status),
        "seconds": round(elapsed, 1),
    }


def pct(a: int, b: int) -> str:
    return f"{100 * a / b:5.1f}%" if b else "  n/a "


def print_report(base, cust, policy):
    print("=" * 78)
    print(f"PII EVALUATION  ({cust['documents']} synthetic documents, date policy: {policy})")
    print("=" * 78)
    print(f"{'Identifier type':<24}{'planted':>8} | {'baseline':^19} | {'custom pipeline':^30}")
    print(f"{'':<24}{'':>8} | {'detected':>9}{'leaked':>10} | {'detected':>9}{'leaked':>10}{'right label':>11}")
    print("-" * 89)
    tb = tc = lb = lc = tot = tl = 0
    for t in sorted(cust["per_type"]):
        b, c = base["per_type"][t], cust["per_type"][t]
        n = c["total"]
        tot += n
        tb += b["detected"]; tc += c["detected"]; lb += b["leaked"]; lc += c["leaked"]; tl += c["label_ok"]
        print(f"{t:<24}{n:>8} | {pct(b['detected'], n):>9}{pct(b['leaked'], n):>10} |"
              f" {pct(c['detected'], n):>8}{pct(c['leaked'], n):>10}{pct(c['label_ok'], n):>11}")
    print("-" * 89)
    print(f"{'ALL':<24}{tot:>8} | {pct(tb, tot):>9}{pct(lb, tot):>10} |"
          f" {pct(tc, tot):>8}{pct(lc, tot):>10}{pct(tl, tot):>11}")
    print()
    for r in (base, cust):
        print(f"[{r['system']}] precision {100 * r['precision']:.1f}% "
              f"({r['false_positive_detections']} false detections), "
              f"documents with zero leaked identifiers: "
              f"{r['documents_with_zero_leaks']}/{r['documents']}, {r['seconds']}s")
    print("\nClinical content kept after redaction (custom pipeline):")
    for k, v in cust["utility"].items():
        print(f"  {k:<12} {v['kept']}/{v['total']} ({pct(v['kept'], v['total']).strip()})")
    print("\nClinical content kept after redaction (baseline):")
    for k, v in base["utility"].items():
        print(f"  {k:<12} {v['kept']}/{v['total']} ({pct(v['kept'], v['total']).strip()})")
    if cust["fp_examples"]:
        print("\nTop false detections, custom (synthetic data only):",
              [(e, t, c) for (e, t), c in cust["fp_examples"]])
    if base["fp_examples"]:
        print("Top false detections, baseline:",
              [(e, t, c) for (e, t), c in base["fp_examples"]])
    print("\nResidual check on custom output:", cust["residual_status"])
    print("\nNote: synthetic documents are cleaner than real ones. High scores here do")
    print("not guarantee the same performance on real clinical text.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    ap.add_argument("--n", type=int, default=0, help="limit documents (0 = all)")
    ap.add_argument("--date-policy", choices=["redact", "shift"], default="redact")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    gt_path = args.data / "ground_truth.jsonl"
    if not gt_path.exists():
        raise SystemExit(f"{gt_path} not found. Run scripts/generate_synthetic_pii.py first.")
    records = [json.loads(l) for l in gt_path.read_text(encoding="utf-8").splitlines()]
    if args.n:
        records = records[: args.n]
    docs = {}
    for r in records:
        raw = (args.data / "documents" / r["filename"]).read_text(encoding="utf-8")
        cleaned = clean_text(raw).text
        assert cleaned == raw, "ground-truth offsets require cleaning to be a no-op"
        docs[r["document_id"]] = cleaned

    if args.date_policy == "shift" and not os.environ.get("MDP_PSEUDONYM_KEY"):
        os.environ["MDP_PSEUDONYM_KEY"] = "evaluation-only-key"

    print("Loading models (first run is slow)...")
    base_analyzer = build_analyzer(custom=False)
    deid = Deidentifier(date_policy=args.date_policy)

    def run_baseline(text):
        results = base_analyzer.analyze(text=text, language="en")
        findings = resolve_overlaps(_to_findings(results))
        return findings, anonymize(text, findings), None

    def run_custom(text):
        r = deid.run(text, shift_seed="eval")
        return r.findings, r.text, r.residual.to_dict()

    base = evaluate(records, docs, "baseline: stock Presidio", run_baseline)
    cust = evaluate(records, docs, "custom: this project", run_custom)
    print_report(base, cust, args.date_policy)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    def jsonable(r):
        r = dict(r)
        r["per_type"] = {k: dict(v) for k, v in r["per_type"].items()}
        r["fp_examples"] = [{"entity": e, "text": t, "count": c} for (e, t), c in r["fp_examples"]]
        return r
    args.out.write_text(json.dumps(
        {"date_policy": args.date_policy, "baseline": jsonable(base), "custom": jsonable(cust)},
        indent=2), encoding="utf-8")
    print(f"\nFull results: {args.out}")


if __name__ == "__main__":
    main()
