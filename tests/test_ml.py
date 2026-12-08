import pytest

pytest.importorskip("sklearn_crfsuite")

from mdp.evaluation import generate_corpus
from mdp.evaluation.metrics import Pred, evaluate_system
from mdp.ml.crf import CRFDeidentifier
from mdp.ml.hybrid import hybrid_predictor
from mdp.ml.tokens import bio_labels, decode_spans, tokenize


@pytest.fixture(scope="module")
def corpus():
    return generate_corpus(seed=11, sizes={"train": 120, "dev": 20, "test_id": 30, "test_shift": 10})


def test_tokenize_offsets_and_lines():
    text = "Name: Asha Rao\nPh 98765 43210"
    toks = tokenize(text)
    assert all(text[t.start:t.end] == t.text for t in toks)
    assert [t.line for t in toks][-1] == 1 and toks[0].pos == 0 and toks[-1].line_len == 3


def test_bio_roundtrip_matches_gold(corpus):
    for d in corpus["train"][:30]:
        toks = tokenize(d["text"])
        spans = decode_spans(toks, bio_labels(toks, d["spans"]))
        assert len(spans) >= len(d["spans"]) - 1       # adjacent same-class spans may merge, never vanish
        for g in d["spans"]:
            assert any(s <= g["start"] + 1 and e >= g["end"] - 1 for s, e, _ in spans)


def test_decode_class_change_closes_span():
    toks = tokenize("a b c")
    assert decode_spans(toks, ["B-PERSON", "I-ORG", "O"]) == [(0, 1, "PERSON"), (2, 3, "ORG")]


def test_crf_learns_and_roundtrips(corpus, tmp_path):
    m = CRFDeidentifier(max_iter=40).fit(corpus["train"])
    res = evaluate_system(corpus["test_id"], m.predict, "crf", n_boot=0)
    assert res["metrics"]["overall"]["recall"] > 0.9            # in-distribution only; says nothing about shift
    m.save(tmp_path / "m.pkl")
    m2 = CRFDeidentifier.load(tmp_path / "m.pkl")
    t = corpus["test_id"][0]["text"]
    assert m.predict(t) == m2.predict(t)


def test_threshold_only_adds_redactions(corpus):
    m = CRFDeidentifier(max_iter=30).fit(corpus["train"][:60])
    t = corpus["dev"][0]["text"]
    base = sum(p.end - p.start for p in m.predict(t))
    low = sum(p.end - p.start for p in m.predict(t, threshold=0.05))
    assert low >= base


def test_hybrid_union_never_loses_a_detection():
    rules = lambda t: [Pred(0, 5, "PERSON"), Pred(10, 14, "IN_PAN")]
    model = lambda t: [Pred(3, 8, "PERSON"), Pred(20, 25, "ORG")]
    u = hybrid_predictor(rules, model, "union")("x" * 30)
    covered = lambda i: any(p.start <= i < p.end for p in u)
    assert all(covered(i) for i in list(range(0, 8)) + list(range(10, 14)) + list(range(20, 25)))
    r = hybrid_predictor(rules, model, "routed")("x" * 30)
    assert all(any(p.start <= i < p.end for p in r) for i in list(range(10, 14)) + list(range(20, 25)))
    with pytest.raises(ValueError):
        hybrid_predictor(rules, model, "bogus")
