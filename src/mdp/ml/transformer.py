"""Transformer token-classification de-identifier (PyTorch + Hugging Face tokenizers/transformers).

Two ways to build it:
  * `TransformerDeidentifier(pretrained="<hf id>")`: fine-tune a pretrained encoder (needs internet to
    download weights; run on a GPU / Colab for a real result).
  * `TransformerDeidentifier(pretrained=None)`: a small BERT trained FROM SCRATCH on the local corpus with a
    locally learned WordPiece vocabulary. It exists so the whole pipeline runs and is tested offline; with
    ~800 short synthetic documents it is a smoke test, not evidence of what a pretrained model achieves.

Words come from `mdp.ml.tokens.tokenize`; the first sub-token of each word carries its label.
"""

from __future__ import annotations

import random
from pathlib import Path

from mdp.evaluation.metrics import Pred

from .tokens import LABEL2ID, LABELS, bio_labels, decode_spans, tokenize

WINDOW, STRIDE = 96, 80      # words per window; overlap lets context carry across window edges


def _windows(n: int):
    start = 0
    while True:
        yield start, min(start + WINDOW, n)
        if start + WINDOW >= n:
            return
        start += STRIDE


class TransformerDeidentifier:
    def __init__(self, pretrained: str | None = None, hidden: int = 128, layers: int = 2, heads: int = 4,
                 epochs: int = 6, lr: float = 5e-4, batch: int = 16, seed: int = 0, device: str | None = None):
        self.pretrained, self.hidden, self.layers, self.heads = pretrained, hidden, layers, heads
        self.epochs, self.lr, self.batch, self.seed = epochs, lr, batch, seed
        self.device = device
        self.tok = self.model = None

    # ---------------------------------------------------------------- building
    def _build_tokenizer(self, texts: list[str]):
        from tokenizers import BertWordPieceTokenizer
        from transformers import BertTokenizerFast
        import tempfile, os
        words = [t.text for x in texts for t in tokenize(x)]
        with tempfile.TemporaryDirectory() as d:
            corpus = os.path.join(d, "c.txt")
            Path(corpus).write_text("\n".join(words), encoding="utf-8")
            wp = BertWordPieceTokenizer(lowercase=False)
            wp.train([corpus], vocab_size=3000, min_frequency=2,
                     special_tokens=["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]"])
            wp.save_model(d)
            return BertTokenizerFast(os.path.join(d, "vocab.txt"), do_lower_case=False)

    def _init(self, train_texts):
        import torch
        from transformers import AutoModelForTokenClassification, AutoTokenizer, BertConfig, BertForTokenClassification
        torch.manual_seed(self.seed)
        if self.pretrained:
            self.tok = AutoTokenizer.from_pretrained(self.pretrained, add_prefix_space=True) \
                if "roberta" in self.pretrained.lower() else AutoTokenizer.from_pretrained(self.pretrained)
            self.model = AutoModelForTokenClassification.from_pretrained(
                self.pretrained, num_labels=len(LABELS), id2label=dict(enumerate(LABELS)), label2id=LABEL2ID)
        else:
            self.tok = self._build_tokenizer(train_texts)
            cfg = BertConfig(vocab_size=self.tok.vocab_size, hidden_size=self.hidden, num_hidden_layers=self.layers,
                             num_attention_heads=self.heads, intermediate_size=self.hidden * 4,
                             max_position_embeddings=512, num_labels=len(LABELS))
            self.model = BertForTokenClassification(cfg)
        self.device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model.to(self.device)

    def _encode(self, words: list[str], labels: list[str] | None):
        enc = self.tok(words, is_split_into_words=True, truncation=True, max_length=510, padding=False)
        wid = enc.word_ids()
        lab, prev = [], None
        for w in wid:
            if w is None or w == prev:
                lab.append(-100)
            else:
                lab.append(LABEL2ID[labels[w]] if labels else 0)
            prev = w
        return enc["input_ids"], lab, wid

    # ---------------------------------------------------------------- training
    def fit(self, docs: list[dict], log=print) -> "TransformerDeidentifier":
        import torch
        self._init([d["text"] for d in docs])
        examples = []
        for d in docs:
            toks = tokenize(d["text"])
            words, labs = [t.text for t in toks], bio_labels(toks, d["spans"])
            for s, e in _windows(len(words)):
                ids, lab, _ = self._encode(words[s:e], labs[s:e])
                examples.append((ids, lab))
        rng = random.Random(self.seed)
        opt = torch.optim.AdamW(self.model.parameters(), lr=self.lr, weight_decay=0.01)
        steps = self.epochs * ((len(examples) + self.batch - 1) // self.batch)
        sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=self.lr, total_steps=steps, pct_start=0.1)
        pad = self.tok.pad_token_id
        self.model.train()
        for ep in range(self.epochs):
            rng.shuffle(examples)
            total = 0.0
            for i in range(0, len(examples), self.batch):
                chunk = examples[i:i + self.batch]
                L = max(len(x[0]) for x in chunk)
                ids = torch.tensor([x[0] + [pad] * (L - len(x[0])) for x in chunk], device=self.device)
                lab = torch.tensor([x[1] + [-100] * (L - len(x[1])) for x in chunk], device=self.device)
                att = (ids != pad).long()
                loss = self.model(input_ids=ids, attention_mask=att, labels=lab).loss
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                opt.step(); sched.step(); opt.zero_grad()
                total += loss.item() * len(chunk)
            log(f"epoch {ep + 1}/{self.epochs} loss {total / len(examples):.4f}")
        self.model.eval()
        return self

    # ---------------------------------------------------------------- inference
    def predict(self, text: str) -> list[Pred]:
        import torch
        toks = tokenize(text)
        if not toks:
            return []
        words = [t.text for t in toks]
        votes: list[list[float] | None] = [None] * len(words)
        with torch.no_grad():
            for s, e in _windows(len(words)):
                ids, _, wid = self._encode(words[s:e], None)
                logits = self.model(input_ids=torch.tensor([ids], device=self.device)).logits[0].softmax(-1).cpu()
                seen = set()
                for pos, w in enumerate(wid):
                    if w is None or w in seen:
                        continue
                    seen.add(w)
                    p = logits[pos].tolist()
                    # windows overlap: keep the prediction made with the most surrounding context
                    centre = min(w, e - s - 1 - w)
                    if votes[s + w] is None or centre > votes[s + w][0]:
                        votes[s + w] = (centre, p)
        labels = [LABELS[max(range(len(LABELS)), key=lambda k: v[1][k])] if v else "O" for v in votes]
        return [Pred(a, b, c) for a, b, c in decode_spans(toks, labels)]

    def save(self, directory: str | Path) -> None:
        Path(directory).mkdir(parents=True, exist_ok=True)
        self.model.save_pretrained(directory)
        self.tok.save_pretrained(directory)

    @classmethod
    def load(cls, directory: str | Path, device: str | None = None) -> "TransformerDeidentifier":
        from transformers import AutoModelForTokenClassification, AutoTokenizer
        m = cls(device=device)
        m.tok = AutoTokenizer.from_pretrained(directory)
        m.model = AutoModelForTokenClassification.from_pretrained(directory)
        import torch
        m.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        m.model.to(m.device).eval()
        return m
