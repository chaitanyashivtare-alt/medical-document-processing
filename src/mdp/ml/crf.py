"""Conditional random field de-identifier (sklearn-crfsuite).

A CRF is the classical strong baseline for this task: it learns from tokens, their shape, the words
around them and the line they sit on ("Name:", "Aadhaar:" ...). It trains in seconds on a CPU, is
inspectable (top features), and needs no GPU or pretrained weights. The transformer fine-tune in
`scripts/finetune_transformer.py` is the higher-capacity option to run on a GPU.
"""

from __future__ import annotations

import pickle
import re
from pathlib import Path

from mdp.evaluation.metrics import Pred

from .tokens import Tok, bio_labels, decode_spans, tokenize

FEATURE_GROUPS = ("lex", "shape", "affix", "context", "line", "digits")

_TITLES = {"dr", "mr", "mrs", "ms", "miss", "shri", "smt", "prof", "sri", "smt."}


def _shape(w: str) -> str:
    s = re.sub(r"[A-Z]", "X", w)
    s = re.sub(r"[a-z]", "x", s)
    s = re.sub(r"\d", "d", s)
    return re.sub(r"(.)\1{2,}", r"\1\1", s)       # collapse long runs: dddddddd -> dd


def _word_feats(t: Tok, prefix: str, groups: set[str]) -> dict:
    w = t.text
    f = {}
    if "lex" in groups:
        f[prefix + "lower"] = w.lower()
        f[prefix + "title"] = w.istitle()
        f[prefix + "upper"] = w.isupper() and len(w) > 1
    if "shape" in groups:
        f[prefix + "shape"] = _shape(w)
        f[prefix + "alpha"] = w.isalpha()
    if "digits" in groups:
        n = sum(c.isdigit() for c in w)
        f[prefix + "ndig"] = min(n, 15) if n else 0
        f[prefix + "alnum_mix"] = bool(n) and bool(re.search(r"[A-Za-z]", w))
    return f


def token_features(toks: list[Tok], i: int, groups: set[str]) -> dict:
    t = toks[i]
    f = {"bias": 1.0}
    f.update(_word_feats(t, "w.", groups))
    w = t.text
    if "affix" in groups:
        f.update({"p2": w[:2].lower(), "p3": w[:3].lower(), "s2": w[-2:].lower(), "s3": w[-3:].lower()})
    if "line" in groups:
        same_line = [x for x in toks if x.line == t.line] if False else None  # (kept explicit below)
        f["line.pos"] = min(t.pos, 6)
        f["line.start"] = t.pos == 0
        f["line.end"] = t.pos == t.line_len - 1
        # the first one or two words of the line are the strongest field cue: "name :", "address :", "ref by"
        head = []
        j = i - t.pos
        for k in range(j, min(j + 2, len(toks))):
            if toks[k].line == t.line:
                head.append(toks[k].text.lower())
        f["line.head"] = " ".join(head)
        f["line.head1"] = head[0] if head else ""
        # nearest colon to the left on this line: text before it is the field label
        for k in range(i - 1, j - 1, -1):
            if toks[k].text == ":":
                f["after_colon"] = True
                f["label_word"] = toks[k - 1].text.lower() if k - 1 >= j else ""
                break
    if "context" in groups:
        for off in (-3, -2, -1, 1, 2, 3):
            k = i + off
            if 0 <= k < len(toks) and toks[k].line == t.line:
                n = toks[k]
                f[f"{off}:lower"] = n.text.lower()
                if abs(off) <= 2:
                    f[f"{off}:shape"] = _shape(n.text)
                    f[f"{off}:title"] = n.text.istitle()
                    f[f"{off}:upper"] = n.text.isupper() and len(n.text) > 1
                f[f"{off}:title_word"] = n.text.lower().rstrip(".") in _TITLES
            else:
                f[f"{off}:edge"] = True
    return f


def doc_features(toks: list[Tok], groups: set[str]) -> list[dict]:
    return [token_features(toks, i, groups) for i in range(len(toks))]


class CRFDeidentifier:
    def __init__(self, c1: float = 0.05, c2: float = 0.05, max_iter: int = 150, groups=FEATURE_GROUPS):
        self.c1, self.c2, self.max_iter = c1, c2, max_iter
        self.groups = set(groups)
        self.model = None

    def fit(self, docs: list[dict]) -> "CRFDeidentifier":
        import sklearn_crfsuite
        X, y = [], []
        for d in docs:
            toks = tokenize(d["text"])
            X.append(doc_features(toks, self.groups))
            y.append(bio_labels(toks, d["spans"]))
        self.model = sklearn_crfsuite.CRF(algorithm="lbfgs", c1=self.c1, c2=self.c2, max_iterations=self.max_iter,
                                          all_possible_transitions=True)
        self.model.fit(X, y)
        return self

    def predict(self, text: str, threshold: float | None = None) -> list[Pred]:
        """Viterbi labels; with `threshold` (recall-first mode) a token is redacted when P(not O) >= threshold."""
        toks = tokenize(text)
        if not toks:
            return []
        feats = doc_features(toks, self.groups)
        if threshold is None:
            labels = self.model.predict_single(feats)
        else:
            labels = []
            for m in self.model.predict_marginals_single(feats):
                best = max((l for l in m if l != "O"), key=lambda l: m[l], default="O")
                labels.append(best if 1.0 - m.get("O", 0.0) >= threshold else "O")
        return [Pred(s, e, c) for s, e, c in decode_spans(toks, labels)]

    def marginals(self, text: str) -> list[dict]:
        toks = tokenize(text)
        return self.model.predict_marginals_single(doc_features(toks, self.groups)) if toks else []

    def top_features(self, n: int = 15) -> dict:
        from collections import Counter
        pos = Counter(self.model.state_features_)
        return {"strongest": [(k, round(v, 2)) for k, v in pos.most_common(n)]}

    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            pickle.dump({"c1": self.c1, "c2": self.c2, "max_iter": self.max_iter, "groups": sorted(self.groups),
                         "model": self.model}, fh)

    @classmethod
    def load(cls, path: str | Path) -> "CRFDeidentifier":
        # pickle executes code on load: only open model files you trained yourself
        with open(path, "rb") as fh:
            blob = pickle.load(fh)
        m = cls(blob["c1"], blob["c2"], blob["max_iter"], blob["groups"])
        m.model = blob["model"]
        return m
