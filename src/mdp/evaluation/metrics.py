"""Span-level metrics for de-identification with bootstrap confidence intervals and error analysis.

Definitions (all computed on documents, so intervals resample documents, not spans):

  * A gold span is *found* when >= 90% of its characters are covered by predicted spans (the union),
    *partially found* at >= 50%. "Label-correct" additionally requires a covering prediction of the
    right coarse class; label-agnostic recall is what matters for privacy (the text is removed either way).
  * Precision: a predicted span counts as correct when >= 50% of its characters lie inside gold spans
    (label-correct precision: inside gold spans of the same coarse class).
  * Over-redaction: share of "keep" spans (eponyms, brand drugs, lab names, ages) that were covered >= 50%.
  * Leak-free documents: every gold span is found (label-agnostic).
  * Character leak: gold characters left uncovered / all gold characters.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Callable, Iterable, NamedTuple

import numpy as np

COARSE = ("PERSON", "ORG", "ADDRESS", "DATE", "CONTACT", "ID")


class Pred(NamedTuple):
    start: int
    end: int
    label: str


Gold = dict  # {"start","end","text","type","coarse","tags",...}

_TO_COARSE = {
    "PERSON": "PERSON", "PER": "PERSON", "NAME": "PERSON",
    "PHONE_NUMBER": "CONTACT", "EMAIL_ADDRESS": "CONTACT", "URL": "CONTACT", "CONTACT": "CONTACT",
    "DATE": "DATE", "DATE_TIME": "DATE", "DATE_OF_BIRTH": "DATE", "DATE_ENCOUNTER": "DATE", "TIME": "DATE",
    "PATIENT_ID": "ID", "MEDICAL_RECORD_NUMBER": "ID", "GOVERNMENT_ID": "ID", "REFERENCE_ID": "ID", "ID": "ID",
    "AADHAAR": "ID", "PAN": "ID", "ABHA": "ID", "INSURANCE_ID": "ID", "ACCOUNT": "ID", "DOCTOR_REG": "ID",
    "IN_AADHAAR": "ID", "IN_PAN": "ID", "IN_PASSPORT": "ID", "IN_VOTER": "ID", "IN_VEHICLE_REGISTRATION": "ID",
    "US_SSN": "ID", "US_DRIVER_LICENSE": "ID", "US_PASSPORT": "ID", "US_ITIN": "ID", "UK_NHS": "ID",
    "CREDIT_CARD": "ID", "IBAN_CODE": "ID", "MEDICAL_LICENSE": "ID", "CRYPTO": "ID", "US_BANK_NUMBER": "ID",
    "POSTAL_CODE": "ADDRESS", "STREET_ADDRESS": "ADDRESS", "ADDRESS": "ADDRESS", "LOCATION": "ADDRESS",
    "GPE": "ADDRESS", "LOC": "ADDRESS",
    "FACILITY": "ORG", "ORGANIZATION": "ORG", "ORG": "ORG", "FAC": "ORG", "HOSPITAL": "ORG",
}
# real PHI categories that the ground truth does not label; a hit there is neither right nor wrong
IGNORED_LABELS = {"AGE_90_PLUS", "NRP", "IP_ADDRESS", "AGE"}


def to_coarse(label: str) -> str | None:
    if label in IGNORED_LABELS:
        return None
    return _TO_COARSE.get(label, "ID")


def _mask(n: int, spans: Iterable[tuple[int, int]]) -> np.ndarray:
    m = np.zeros(n, dtype=bool)
    for s, e in spans:
        m[max(0, s):min(n, e)] = True
    return m


def _coverage(mask: np.ndarray, s: int, e: int) -> float:
    return float(mask[s:e].mean()) if e > s else 1.0


def score_document(doc: dict, preds: list[Pred]) -> dict:
    """Per-document raw counts; aggregated (and bootstrapped) by `aggregate`."""
    text, n = doc["text"], len(doc["text"])
    preds = [Pred(*p) for p in preds if to_coarse(p[2]) is not None]
    pcoarse = [to_coarse(p.label) for p in preds]
    any_mask = _mask(n, [(p.start, p.end) for p in preds])
    cmask = {c: _mask(n, [(p.start, p.end) for p, pc in zip(preds, pcoarse) if pc == c]) for c in COARSE}
    gold_all = _mask(n, [(g["start"], g["end"]) for g in doc["spans"]])
    gold_c = {c: _mask(n, [(g["start"], g["end"]) for g in doc["spans"] if g["coarse"] == c]) for c in COARSE}

    rows = []
    leak_chars = gold_chars = 0
    for g in doc["spans"]:
        cov_any = _coverage(any_mask, g["start"], g["end"])
        cov_lab = _coverage(cmask[g["coarse"]], g["start"], g["end"])
        rows.append({"type": g["type"], "coarse": g["coarse"], "tags": g["tags"], "text": g["text"],
                     "found": cov_any >= 0.9, "partial": cov_any >= 0.5, "found_label": cov_lab >= 0.9,
                     "cov": cov_any})
        gold_chars += g["end"] - g["start"]
        leak_chars += int((~any_mask[g["start"]:g["end"]]).sum())
    prec = []
    for p, pc in zip(preds, pcoarse):
        ln = max(p.end - p.start, 1)
        in_any = float(gold_all[p.start:p.end].sum()) / ln
        in_lab = float(gold_c[pc][p.start:p.end].sum()) / ln
        prec.append({"coarse": pc, "ok": in_any >= 0.5, "ok_label": in_lab >= 0.5,
                     "text": text[p.start:p.end], "label": p.label})
    keeps = []
    for k in doc.get("keep", []):
        keeps.append({"kind": k["kind"], "text": k["text"], "over": _coverage(any_mask, k["start"], k["end"]) >= 0.5})
    return {"rows": rows, "prec": prec, "keeps": keeps, "leak_chars": leak_chars, "gold_chars": gold_chars,
            "leak_free": all(r["found"] for r in rows),
            "leak_free_noorg": all(r["found"] for r in rows if r["coarse"] != "ORG"),
            "family": doc.get("family"), "noise": doc.get("noise")}


def _ratio(num, den):
    return float(num) / den if den else float("nan")


def _f1(p, r):
    return 2 * p * r / (p + r) if p == p and r == r and (p + r) else float("nan")


def _arrays(scored: list[dict]):
    """Per-document count matrices so a bootstrap resample is a single indexed sum."""
    nd = len(scored)
    K = len(COARSE)
    gold = np.zeros((nd, K)); found = np.zeros((nd, K)); found_lab = np.zeros((nd, K)); partial = np.zeros((nd, K))
    npred = np.zeros((nd, K)); pred_ok = np.zeros((nd, K)); pred_ok_lab = np.zeros((nd, K))
    for i, d in enumerate(scored):
        for r in d["rows"]:
            k = COARSE.index(r["coarse"])
            gold[i, k] += 1; found[i, k] += r["found"]; found_lab[i, k] += r["found_label"]; partial[i, k] += r["partial"]
        for p in d["prec"]:
            k = COARSE.index(p["coarse"])
            npred[i, k] += 1; pred_ok[i, k] += p["ok"]; pred_ok_lab[i, k] += p["ok_label"]
    extra = np.array([[d["leak_chars"], d["gold_chars"], d["leak_free"], d["leak_free_noorg"],
                       len(d["keeps"]), sum(k["over"] for k in d["keeps"])] for d in scored], dtype=float)
    return dict(gold=gold, found=found, found_lab=found_lab, partial=partial, npred=npred,
                pred_ok=pred_ok, pred_ok_lab=pred_ok_lab, extra=extra)


def _summ(a: dict, idx) -> dict:
    g = {k: v[idx].sum(0) for k, v in a.items() if k != "extra"}
    ex_rows = a["extra"][idx]
    ex, ndocs = ex_rows.sum(0), ex_rows.shape[0]
    out = {}
    for name, sl in [("overall", slice(None))] + [(c, slice(i, i + 1)) for i, c in enumerate(COARSE)]:
        G = g["gold"][sl].sum(); P = g["npred"][sl].sum()
        rec = _ratio(g["found"][sl].sum(), G); rec_lab = _ratio(g["found_lab"][sl].sum(), G)
        pr = _ratio(g["pred_ok"][sl].sum(), P); pr_lab = _ratio(g["pred_ok_lab"][sl].sum(), P)
        out[name] = {"n_gold": int(G), "n_pred": int(P), "recall": rec, "partial_recall": _ratio(g["partial"][sl].sum(), G),
                     "recall_label": rec_lab, "precision": pr, "precision_label": pr_lab,
                     "f1": _f1(pr, rec), "f1_label": _f1(pr_lab, rec_lab)}
    out["overall"].update({
        "char_leak_rate": _ratio(ex[0], ex[1]), "docs_leak_free": _ratio(ex[2], ndocs),
        "docs_leak_free_noorg": _ratio(ex[3], ndocs),
        "over_redaction": _ratio(ex[5], ex[4]), "n_keep": int(ex[4])})
    return out


def aggregate(scored: list[dict], n_boot: int = 500, seed: int = 0) -> dict:
    a = _arrays(scored)
    nd = len(scored)
    point = _summ(a, slice(None))
    if n_boot and nd > 1:
        rng = np.random.default_rng(seed)
        boots = [_summ(a, rng.integers(0, nd, nd)) for _ in range(n_boot)]
        for grp in list(point):
            for m in list(point[grp]):
                if isinstance(point[grp][m], float) and not m.endswith("_ci"):
                    vals = np.array([b[grp][m] for b in boots], dtype=float)
                    vals = vals[~np.isnan(vals)]
                    if len(vals) > 10:
                        point[grp][m + "_ci"] = [float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))]
    return point


def _recall_by(rows: list[dict], key) -> dict:
    agg = defaultdict(lambda: [0, 0, 0])
    for r in rows:
        for k in key(r):
            agg[k][0] += 1; agg[k][1] += r["found"]; agg[k][2] += r["found_label"]
    return {k: {"n": n, "recall": f / n, "recall_label": fl / n} for k, (n, f, fl) in sorted(agg.items()) if n >= 3}


def summarise_errors(scored: list[dict], docs: list[dict], top: int = 15) -> dict:
    rows = [r for d in scored for r in d["rows"]]
    by_type = _recall_by(rows, lambda r: [r["type"]])
    by_tag = _recall_by(rows, lambda r: r["tags"])
    by_family = defaultdict(lambda: [0, 0])
    by_noise = defaultdict(lambda: [0, 0])
    for d in scored:
        for tbl, key in ((by_family, d["family"]), (by_noise, d["noise"])):
            tbl[key][0] += 1; tbl[key][1] += d["leak_free"]
    missed = Counter((r["type"], r["text"]) for r in rows if not r["found"])
    fps = Counter((p["label"], p["text"]) for d in scored for p in d["prec"] if not p["ok"])
    over = Counter((k["kind"], k["text"]) for d in scored for k in d["keeps"] if k["over"])
    keep_kind = defaultdict(lambda: [0, 0])
    for d in scored:
        for k in d["keeps"]:
            keep_kind[k["kind"]][0] += 1; keep_kind[k["kind"]][1] += k["over"]
    return {
        "by_type": by_type, "by_tag": by_tag,
        "docs_leak_free_by_family": {k: {"n": n, "leak_free": f / n} for k, (n, f) in sorted(by_family.items())},
        "docs_leak_free_by_noise": {k: {"n": n, "leak_free": f / n} for k, (n, f) in sorted(by_noise.items())},
        "over_redaction_by_kind": {k: {"n": n, "over": o / n} for k, (n, o) in sorted(keep_kind.items())},
        "top_missed": [{"type": t, "text": s, "count": c} for (t, s), c in missed.most_common(top)],
        "top_false_positives": [{"label": t, "text": s, "count": c} for (t, s), c in fps.most_common(top)],
        "top_over_redacted": [{"kind": t, "text": s, "count": c} for (t, s), c in over.most_common(top)],
    }


def evaluate_system(docs: list[dict], predict: Callable[[str], list], name: str = "system",
                    n_boot: int = 500, seed: int = 0) -> dict:
    scored = [score_document(d, predict(d["text"])) for d in docs]
    return {"system": name, "n_docs": len(docs), "metrics": aggregate(scored, n_boot, seed),
            "errors": summarise_errors(scored, docs), "_scored": scored}
