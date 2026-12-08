"""Retrieval + answer evaluation for the cited-QA layer on SYNTHETIC longitudinal notes.

Ground truth is the planted `timeline_truth.json` the generator writes, so correct answers are known
without anyone reading the notes. Question templates are written by us, so scores measure this system on
this question style; they say nothing about free-form clinician questions.
"""

from __future__ import annotations

import json
import random
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .answer import ABSTAIN_TEXT, answer_question
from .chunking import chunk_document
from .retrieval import RagIndex

PARAPHRASE = {"HbA1c": "glycated haemoglobin", "Fasting Blood Glucose": "fasting sugar", "Hemoglobin": "haemoglobin level",
              "Serum Creatinine": "kidney function creatinine", "Total Cholesterol": "cholesterol",
              "TSH": "thyroid stimulating hormone", "Serum Ferritin": "iron stores ferritin"}

# (question, needle): the question counts as unanswerable for a patient only if `needle` appears nowhere in that
# patient's notes (e.g. some synthetic patients do have LDL results, so LDL is only asked of those who don't)
UNANSWERABLE = [
    ("What is the patient's blood group?", "blood group"), ("Does the patient have a penicillin allergy?", "penicillin"),
    ("What was the LDL cholesterol result?", "ldl"), ("What did the chest MRI show?", "mri"),
    ("Is the patient a smoker?", "smok"), ("What is the patient's HIV status?", "hiv"),
    ("What was the patient's weight in kilograms?", "weight"), ("Was the patient admitted to the ICU?", "icu"),
    ("What surgery has the patient had?", "surg"), ("What is the patient's vaccination history?", "vaccin"),
    ("What was the serum sodium level?", "sodium"), ("Does the patient have a family history of cancer?", "cancer"),
    ("What was the serum ferritin level?", "ferritin"), ("What is the patient's emergency contact?", "emergency"),
]


@dataclass
class World:
    index_chunks: list
    questions: list[dict]
    n_docs: int
    n_patients: int


def build_world(patients: int = 12, visits: int = 6, seed: int = 11, workdir: Path | None = None) -> World:
    from ..ingestion import ingest_bytes
    from ..pii import Deidentifier
    from ..pipeline import process_documents

    root = Path(workdir or tempfile.mkdtemp(prefix="rag_eval_"))
    raw = root / "raw"
    script = Path(__file__).resolve().parents[3] / "scripts" / "generate_longitudinal.py"
    subprocess.run([sys.executable, str(script), "--patients", str(patients), "--visits", str(visits),
                    "--seed", str(seed), "--out", str(raw)], check=True, capture_output=True)
    truth = {t["patient_key"]: t for t in json.loads((raw / "timeline_truth.json").read_text())}
    deid = Deidentifier(date_policy="shift", ner_hints=True, key="rag-eval-key")
    docs, meta = [], {}
    for f in sorted(raw.glob("patient*_visit_*.txt")):
        d = ingest_bytes(f.name, f.read_bytes())
        m = re.match(r"patient(\d+)_visit_(\d+)", f.name)
        meta[d.document_id] = (f"L{int(m.group(1)):03d}", int(m.group(2)))
        docs.append(d)
    items = process_documents(docs, deid, root / "items", key="rag-eval-key", deid_text_dir=root / "text")
    chunks, qs = [], []
    rng = random.Random(seed)
    for it in items:
        if it["privacy"]["residual_check"] != "clean":
            continue
        text = (root / "text" / f"{it['document_id']}.txt").read_text(encoding="utf-8")
        cs = chunk_document(it["document_id"], it["patient_id"], text)
        chunks += cs
        key, visit = meta[it["document_id"]]
        date = next((c.context_date for c in cs if c.context_date), None)
        tv = next(v for v in truth[key]["visits"] if v["visit"] == visit)
        if not date:
            continue
        for lab, val in tv["labs"].items():
            qs.append({"kind": "lab", "patient_id": it["patient_id"], "doc_id": it["document_id"], "answerable": True,
                       "question": f"What was the {lab} on {date}?", "gold": [str(val)]})
        last = visit == max(v["visit"] for v in truth[key]["visits"])
        if last:   # the most recent visit holds the answer to "latest" questions
            for lab, val in tv["labs"].items():
                qs.append({"kind": "latest_lab", "patient_id": it["patient_id"], "doc_id": it["document_id"], "answerable": True,
                           "question": f"What is the latest {lab} result?", "gold": [str(val)]})
        for lab, val in tv["labs"].items():
            if lab in PARAPHRASE and rng.random() < 0.5:
                qs.append({"kind": "paraphrase_lab", "patient_id": it["patient_id"], "doc_id": it["document_id"], "answerable": True,
                           "question": f"What was the {PARAPHRASE[lab]} on {date}?", "gold": [str(val)]})
        if last:
            qs.append({"kind": "current_meds", "patient_id": it["patient_id"], "doc_id": it["document_id"], "answerable": True,
                       "question": "What medications is the patient currently taking?", "gold": [m for m in tv["medications"]]})
        qs.append({"kind": "meds", "patient_id": it["patient_id"], "doc_id": it["document_id"], "answerable": True,
                   "question": f"Which medications was the patient on at the visit on {date}?",
                   "gold": [m for m in tv["medications"]]})
        qs.append({"kind": "dx", "patient_id": it["patient_id"], "doc_id": it["document_id"], "answerable": True,
                   "question": f"What was the diagnosis on {date}?", "gold": [truth[key]["condition"]]})
    pids = sorted({c.patient_id for c in chunks})
    for pid in pids:
        text = " ".join(c.text.lower() + " " + c.section.lower() for c in chunks if c.patient_id == pid)
        usable = [q for q, needle in UNANSWERABLE if needle not in text]
        for q in rng.sample(usable, min(6, len(usable))):
            qs.append({"kind": "unanswerable", "patient_id": pid, "doc_id": None, "answerable": False,
                       "question": q, "gold": []})
    return World(chunks, qs, len(items), len(pids))


def typo(question: str, rng: random.Random) -> str:
    out = []
    for w in question.split(" "):
        if len(w) > 5 and w.isalpha() and rng.random() < 0.5:
            i = rng.randrange(1, len(w) - 1)
            w = w[:i] + w[i + 1:]
        out.append(w)
    return " ".join(out)


def _chunk_has(chunk, gold: list[str]) -> bool:
    low = chunk.text.lower()
    return all(g.lower() in low for g in gold) if gold else False


def evaluate_rag(world: World, mode: str = "fused", k: int = 4, min_coverage: float = 0.6, typos: bool = False,
                 answerer=None, seed: int = 0, n_boot: int = 500) -> dict:
    index = RagIndex(world.index_chunks, mode=mode)
    rng = random.Random(seed)
    by_chunk = {c.id: c for c in world.index_chunks}
    rows = []
    for q in world.questions:
        question = typo(q["question"], rng) if typos else q["question"]
        ans = answer_question(index, question, q["patient_id"], k=k, min_coverage=min_coverage, answerer=answerer)
        row = {"kind": q["kind"], "answerable": q["answerable"], "abstained": ans.abstained}
        if q["answerable"]:
            ranked = [by_chunk[r["chunk_id"]] for r in ans.retrieved]
            ranks = [i for i, c in enumerate(ranked, 1) if c.doc_id == q["doc_id"] and _chunk_has(c, q["gold"])]
            row["hit_at_k"] = bool(ranks)
            row["rr"] = 1.0 / ranks[0] if ranks else 0.0
            row["correct"] = (not ans.abstained) and all(g.lower() in ans.text.lower() for g in q["gold"])
            row["cite_ok"] = (not ans.abstained) and any(
                c["doc_id"] == q["doc_id"] and _chunk_has(by_chunk[c["chunk_id"]], q["gold"]) for c in ans.citations)
            # wrong-visit answer: answered, but every citation is from a different document
            row["wrong_doc"] = (not ans.abstained) and bool(ans.citations) and all(c["doc_id"] != q["doc_id"] for c in ans.citations)
        else:
            row["hallucinated"] = not ans.abstained
        rows.append(row)
    return {"mode": mode, "typos": typos, "min_coverage": min_coverage, "k": k, **_aggregate(rows, n_boot, seed)}


def _stat(rows, f, pool):
    vals = [f(r) for r in pool]
    return float(np.mean(vals)) if vals else float("nan")


def _aggregate(rows, n_boot, seed):
    ans = [r for r in rows if r["answerable"]]
    un = [r for r in rows if not r["answerable"]]
    metrics = {
        "recall_at_k": lambda: _stat(rows, lambda r: r["hit_at_k"], ans),
        "mrr": lambda: _stat(rows, lambda r: r["rr"], ans),
        "answer_correct": lambda: _stat(rows, lambda r: r["correct"], ans),
        "citation_correct": lambda: _stat(rows, lambda r: r["cite_ok"], ans),
        "wrong_visit_answers": lambda: _stat(rows, lambda r: r["wrong_doc"], ans),
        "wrongly_abstained": lambda: _stat(rows, lambda r: r["abstained"], ans),
        "abstained_when_unanswerable": lambda: _stat(rows, lambda r: not r["hallucinated"], un),
        "hallucination_rate": lambda: _stat(rows, lambda r: r["hallucinated"], un),
    }
    out = {"n_answerable": len(ans), "n_unanswerable": len(un)}
    for name, fn in metrics.items():
        out[name] = fn()
    if n_boot:
        rng = np.random.default_rng(seed)
        boots = {m: [] for m in metrics}
        for _ in range(n_boot):
            a = [ans[i] for i in rng.integers(0, len(ans), len(ans))] if ans else []
            u = [un[i] for i in rng.integers(0, len(un), len(un))] if un else []
            for name, f, pool in (("recall_at_k", lambda r: r["hit_at_k"], a), ("mrr", lambda r: r["rr"], a),
                                  ("answer_correct", lambda r: r["correct"], a), ("citation_correct", lambda r: r["cite_ok"], a),
                                  ("wrong_visit_answers", lambda r: r["wrong_doc"], a), ("wrongly_abstained", lambda r: r["abstained"], a),
                                  ("abstained_when_unanswerable", lambda r: not r["hallucinated"], u),
                                  ("hallucination_rate", lambda r: r["hallucinated"], u)):
                boots[name].append(_stat(rows, f, pool))
        for name, v in boots.items():
            v = np.array(v, dtype=float); v = v[~np.isnan(v)]
            if len(v):
                out[name + "_ci"] = [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))]
    kinds = {}
    for kd in sorted({r["kind"] for r in ans}):
        pool = [r for r in ans if r["kind"] == kd]
        kinds[kd] = {"n": len(pool), "answer_correct": _stat(rows, lambda r: r["correct"], pool),
                     "recall_at_k": _stat(rows, lambda r: r["hit_at_k"], pool)}
    out["by_kind"] = kinds
    return out
