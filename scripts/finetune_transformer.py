#!/usr/bin/env python
"""Fine-tune / train a transformer de-identifier and evaluate it on the hard benchmark.

Offline smoke test (from-scratch tiny BERT, CPU, minutes):
    python scripts/finetune_transformer.py --tiny

Real run on a GPU (e.g. Colab) with a pretrained encoder -- NOT executed in the development sandbox:
    pip install torch transformers tokenizers
    python scripts/finetune_transformer.py --pretrained bert-base-cased --epochs 4 --lr 5e-5
    python scripts/finetune_transformer.py --pretrained emilyalsentzer/Bio_ClinicalBERT --epochs 4 --lr 5e-5
Pretrained checkpoints are downloaded from the Hugging Face Hub, so they need internet access.
Data is the fictional synthetic benchmark only.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from mdp.evaluation import generate_corpus, write_corpus
from mdp.evaluation.metrics import evaluate_system
from mdp.evaluation.synth import load_split
from mdp.ml.transformer import TransformerDeidentifier


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/synthetic_hard")
    ap.add_argument("--out", default="data/output/eval")
    ap.add_argument("--save", default="models/transformer")
    ap.add_argument("--pretrained", default=None)
    ap.add_argument("--tiny", action="store_true", help="train a small BERT from scratch (offline smoke test)")
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--lr", type=float, default=5e-4)
    ap.add_argument("--batch", type=int, default=16)
    a = ap.parse_args()
    if not a.tiny and not a.pretrained:
        ap.error("pass --pretrained <hf id> or --tiny")
    if not (Path(a.data) / "train.jsonl").exists():
        write_corpus(generate_corpus(), a.data)
    train = load_split(a.data, "train")
    t0 = time.time()
    m = TransformerDeidentifier(pretrained=None if a.tiny else a.pretrained, epochs=a.epochs, lr=a.lr, batch=a.batch).fit(train)
    print(f"trained in {time.time() - t0:.0f}s on {m.device}")
    m.save(a.save)
    name = "transformer_tiny" if a.tiny else "transformer_" + a.pretrained.replace("/", "_")
    for split in ("test_id", "test_shift"):
        docs = load_split(a.data, split)
        res = evaluate_system(docs, m.predict, name, n_boot=500)
        res.pop("_scored")
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / f"{split}.{name}.json").write_text(json.dumps(res, indent=1, default=float))
        o = res["metrics"]["overall"]
        print(f"{split:<11} recall {o['recall'] * 100:5.1f}  precision {o['precision'] * 100:5.1f}  "
              f"leak-free docs {o['docs_leak_free'] * 100:5.1f}  over-redaction {o['over_redaction'] * 100:4.1f}%")


if __name__ == "__main__":
    main()
