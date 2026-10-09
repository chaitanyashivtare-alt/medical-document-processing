from mdp.cleaning import clean_text


def test_line_endings_normalized():
    assert clean_text("a\r\nb\rc\n").text == "a\nb\nc\n"


def test_smart_punctuation_and_spaces():
    r = clean_text("Ref 12.0–15.5 “ok” ‘x’\n")
    assert r.text == 'Ref 12.0-15.5 "ok" \'x\'\n'


def test_invisible_and_control_chars_removed():
    r = clean_text("Hemo​globin\x00: 9.8\x07 g/dL\n")
    assert r.text == "Hemoglobin: 9.8 g/dL\n"
    assert r.stats["control_chars_removed"] == 2


def test_hyphenated_line_break_joined_but_ids_untouched():
    r = clean_text("hemo-\nglobin level\nMRN-\n123456\n")
    assert "hemoglobin level" in r.text
    assert "MRN-\n123456" in r.text  # uppercase/digits: left alone
    assert r.stats["hyphenated_breaks_fixed"] == 1


def test_page_artifacts_removed_but_values_kept():
    r = clean_text("Age: 58\nPage 1 of 2\n2 / 3\nPage 4\nHbA1c: 7.2 %\n")
    assert r.text == "Age: 58\nHbA1c: 7.2 %\n"
    assert r.stats["page_artifacts_removed"] == 3


def test_whitespace_collapsed_and_blank_lines_limited():
    r = clean_text("\n\n  A   b  \t c \n\n\n\n\nD\n\n\n")
    assert r.text == "A b c\n\nD\n"


def test_idempotent():
    messy = "﻿  Name: X \r\n\r\n\r\n\r\nPage 1 of 1\r\nA-\nb\n"
    once = clean_text(messy).text
    assert clean_text(once).text == once


def test_empty_stays_empty():
    assert clean_text("  \n\n ").text == ""


def test_synthetic_documents_are_unchanged(synthetic):
    """Identity on clean text => ground-truth character offsets stay valid."""
    out, records = synthetic
    for rec in records:
        text = (out / "documents" / rec["filename"]).read_text(encoding="utf-8")
        assert clean_text(text).text == text, rec["filename"]
