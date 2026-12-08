import pytest

pytest.importorskip("torch")
pytest.importorskip("transformers")

from mdp.evaluation import generate_corpus
from mdp.ml.transformer import TransformerDeidentifier, _windows


def test_windows_cover_all_words_with_overlap():
    for n in (1, 50, 96, 97, 300):
        covered = set()
        for s, e in _windows(n):
            covered.update(range(s, e))
        assert covered == set(range(n))


def test_tiny_model_trains_saves_and_predicts(tmp_path):
    c = generate_corpus(seed=2, sizes={"train": 40, "dev": 1, "test_id": 3, "test_shift": 1})
    m = TransformerDeidentifier(epochs=2, batch=8).fit(c["train"], log=lambda *_: None)
    text = c["test_id"][0]["text"]
    preds = m.predict(text)
    assert all(0 <= p.start < p.end <= len(text) for p in preds)
    m.save(tmp_path / "t")
    m2 = TransformerDeidentifier.load(tmp_path / "t")
    assert m.predict(text) == m2.predict(text)
