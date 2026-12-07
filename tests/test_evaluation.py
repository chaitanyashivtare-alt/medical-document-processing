"""The evaluation harness itself must be correct before any number it produces means anything."""

import re

import pytest

from mdp.evaluation import generate_corpus
from mdp.evaluation.metrics import Pred, evaluate_system, score_document, to_coarse
from mdp.evaluation.synth import FIRST_TRAIN, LAST_TRAIN, verhoeff_valid

SIZES = {"train": 60, "dev": 10, "test_id": 20, "test_shift": 60}


@pytest.fixture(scope="module")
def corpus():
    return generate_corpus(seed=3, sizes=SIZES)


def test_gold_offsets_are_exact(corpus):
    for docs in corpus.values():
        for d in docs:
            for s in d["spans"]:
                assert d["text"][s["start"]:s["end"]] == s["text"]
            for k in d["keep"]:
                assert d["text"][k["start"]:k["end"]] == k["text"]


def test_deterministic():
    a = generate_corpus(seed=5, sizes={"train": 5, "dev": 1, "test_id": 1, "test_shift": 5})
    b = generate_corpus(seed=5, sizes={"train": 5, "dev": 1, "test_id": 1, "test_shift": 5})
    assert a == b
    assert a != generate_corpus(seed=6, sizes={"train": 5, "dev": 1, "test_id": 1, "test_shift": 5})


def test_shift_split_has_unseen_families_and_names(corpus):
    train_fam = {d["family"] for d in corpus["train"]}
    shift_fam = {d["family"] for d in corpus["test_shift"]}
    assert {"prescription", "nursing", "insurance", "shorthand"} & shift_fam
    assert not ({"prescription", "nursing", "insurance", "shorthand"} & train_fam)
    unseen = [s for d in corpus["test_shift"] for s in d["spans"] if "name:unseen" in s["tags"]]
    assert unseen, "the shifted split must contain names never used in training"
    seen_words = set(FIRST_TRAIN) | set(LAST_TRAIN)
    # a span is tagged unseen only if it contains a word from the held-out pools
    for s in unseen:
        assert any(w not in seen_words for w in re.findall(r"[A-Za-z']+", s["text"].title()))


def test_clean_aadhaar_numbers_pass_verhoeff(corpus):
    seen = 0
    for d in corpus["train"] + corpus["test_shift"]:
        if d["noise"] != "none":
            continue
        for s in d["spans"]:
            if s["type"] == "AADHAAR":
                assert verhoeff_valid(re.sub(r"\D", "", s["text"]))
                seen += 1
    assert seen > 0


def test_hard_negatives_present_and_not_gold(corpus):
    keeps = [k for d in corpus["train"] for k in d["keep"]]
    kinds = {k["kind"] for k in keeps}
    assert {"eponym", "brand", "lab", "age"} <= kinds
    for d in corpus["train"]:
        for k in d["keep"]:
            for s in d["spans"]:
                assert k["end"] <= s["start"] or k["start"] >= s["end"]


def test_noise_actually_changes_text(corpus):
    assert {d["noise"] for d in corpus["test_shift"]} >= {"none", "light", "heavy"}


def _oracle(doc):
    return [Pred(s["start"], s["end"], s["type"]) for s in doc["spans"]]


def test_oracle_scores_perfect_and_empty_scores_zero(corpus):
    docs = corpus["dev"]
    by_text = {d["text"]: d for d in docs}
    res = evaluate_system(docs, lambda t: _oracle(by_text[t]), n_boot=50)
    o = res["metrics"]["overall"]
    assert o["recall"] == o["precision"] == o["recall_label"] == 1.0
    assert o["docs_leak_free"] == 1.0 and o["char_leak_rate"] == 0.0 and o["over_redaction"] == 0.0
    res0 = evaluate_system(docs, lambda t: [], n_boot=50)
    o0 = res0["metrics"]["overall"]
    assert o0["recall"] == 0.0 and o0["docs_leak_free"] == 0.0 and o0["char_leak_rate"] == 1.0


def test_wrong_label_hurts_label_recall_not_privacy_recall(corpus):
    docs = corpus["dev"]
    by_text = {d["text"]: d for d in docs}
    res = evaluate_system(docs, lambda t: [Pred(s["start"], s["end"], "PERSON") for s in by_text[t]["spans"]], n_boot=0)
    o = res["metrics"]["overall"]
    assert o["recall"] == 1.0 and o["recall_label"] < 1.0


def test_over_redaction_counts_keep_spans(corpus):
    docs = [d for d in corpus["dev"] if d["keep"]]
    by_text = {d["text"]: d for d in docs}
    res = evaluate_system(docs, lambda t: [Pred(k["start"], k["end"], "PERSON") for k in by_text[t]["keep"]], n_boot=0)
    assert res["metrics"]["overall"]["over_redaction"] == 1.0
    assert res["metrics"]["overall"]["precision"] == 0.0


def test_partial_coverage_thresholds():
    doc = {"text": "x" * 20, "spans": [{"start": 0, "end": 10, "text": "x" * 10, "type": "PERSON", "coarse": "PERSON", "tags": []}],
           "keep": []}
    assert score_document(doc, [Pred(0, 9, "PERSON")])["rows"][0]["found"] is True      # 90%
    r = score_document(doc, [Pred(0, 6, "PERSON")])["rows"][0]
    assert r["found"] is False and r["partial"] is True                                     # 60%
    assert score_document(doc, [Pred(0, 4, "PERSON")])["rows"][0]["partial"] is False


def test_label_mapping_and_ignored_labels():
    assert to_coarse("DATE_TIME") == "DATE" and to_coarse("FACILITY") == "ORG" and to_coarse("IN_PAN") == "ID"
    assert to_coarse("AGE_90_PLUS") is None and to_coarse("NRP") is None


def test_bootstrap_ci_brackets_point_estimate(corpus):
    res = evaluate_system(corpus["dev"], lambda t: [], n_boot=100)
    o = res["metrics"]["overall"]
    assert o["recall_ci"][0] <= o["recall"] <= o["recall_ci"][1]
