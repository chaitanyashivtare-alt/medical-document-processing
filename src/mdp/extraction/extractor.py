"""Rule-based clinical information extraction from de-identified text.

Principles
  * Facts only: every item is a statement found in the text, with its section
    and character span. Nothing is inferred, normalised into something the text
    does not say, or filled in. Missing information stays null / absent and is
    listed in `missing_fields`.
  * Negated ("no fever"), uncertain ("suspected pneumonia"), historical and
    family mentions are never counted as current findings.
  * Runs on ANONYMIZED text, so it can never read a raw identifier.
This is a data-processing tool, not a diagnostic or treatment system.
"""

from __future__ import annotations

from .context import AFFIRMED, NEGATED, assess
from .facts import (extract_collection_date, extract_demographics,
                    extract_encounter)
from .labs import extract_labs
from .matcher import LexiconMatcher
from .medications import extract_medications
from .sections import Section, ranges, section_at, split_sections

SCHEMA_VERSION = "1.0"
ALL = {"header", "complaints", "history", "family_history", "allergies", "findings",
       "diagnosis", "labs", "investigations", "procedures", "treatment", "course",
       "instructions"}
_NEVER = {"family_history", "allergies", "instructions"}   # never a source of the patient's findings


class ClinicalExtractor:
    def __init__(self) -> None:
        self.diagnoses = LexiconMatcher("diagnoses")
        self.symptoms = LexiconMatcher("symptoms")
        self.procedures = LexiconMatcher("procedures")
        self.medications = LexiconMatcher("medications")
        self.labs = LexiconMatcher("lab_tests")

    # ---- helpers -------------------------------------------------------
    @staticmethod
    def _windows(sections: list[Section], preferred: set[str],
                 fallback_exclude: set[str]) -> tuple[list[tuple[str, int, int]], bool]:
        """Preferred sections if the document has any, else everything not excluded."""
        pref = ranges(sections, preferred)
        if pref:
            return pref, False
        return ranges(sections, ALL - _NEVER - fallback_exclude), True

    def _terms(self, text: str, windows, matcher: LexiconMatcher, category: str):
        current: list[dict] = []
        history: list[dict] = []
        negated: list[dict] = []
        family = 0
        seen: set[tuple[str, str]] = set()
        for key, w_start, w_end in windows:
            for m in matcher.find(text, w_start, w_end):
                ctx = assess(text, m.start, m.end)
                if ctx.family:
                    family += 1
                    continue
                if ctx.status == NEGATED:
                    negated.append({"category": category, "name": m.canonical, "section": key})
                    continue
                item = {"name": m.canonical,
                        "certainty": "stated" if ctx.status == AFFIRMED else "uncertain",
                        "section": key, "span": [m.start, m.end]}
                bucket = history if (ctx.historical or key == "history") else current
                sig = (m.canonical, "h" if bucket is history else "c")
                if sig not in seen:
                    seen.add(sig)
                    bucket.append(item)
        return current, history, negated, family

    # ---- main entry ----------------------------------------------------
    def extract(self, text: str, *, document_id: str | None = None,
                dates_shifted: bool = False) -> dict:
        sections = split_sections(text)
        warnings: list[str] = []

        dx_win, dx_fallback = self._windows(sections, {"diagnosis", "history"},
                                            {"complaints", "findings", "labs", "investigations",
                                             "treatment", "course", "procedures"})
        if dx_fallback:
            warnings.append("no_diagnosis_section: diagnoses taken from other text")
        diagnoses, past_dx, neg_dx, fam1 = self._terms(text, dx_win, self.diagnoses, "diagnosis")
        if not dx_fallback:
            # chronic conditions named in the history section are not this admission's diagnoses
            past_dx = [d for d in past_dx]

        sym_win, _ = self._windows(sections, {"complaints", "findings"},
                                   {"diagnosis", "treatment", "labs", "history"})
        symptoms, _past_sym, neg_sym, fam2 = self._terms(text, sym_win, self.symptoms, "symptom")

        proc_win, _ = self._windows(sections, {"investigations", "procedures", "findings",
                                               "course", "labs"}, {"history", "diagnosis"})
        procedures, _past_proc, neg_proc, fam3 = self._terms(text, proc_win, self.procedures, "procedure")

        med_win, _ = self._windows(sections, {"treatment", "course"}, {"history", "diagnosis"})
        meds, neg_med, fam4 = extract_medications(text, med_win, self.medications)

        lab_win, _ = self._windows(sections, {"labs", "investigations", "findings"},
                                   {"history", "diagnosis"})
        lab_sections = ranges(sections, {"labs"})
        collected = None
        for _k, s, e in lab_sections:
            collected = extract_collection_date(text[s:e])
            if collected:
                break
        labs, neg_lab = extract_labs(text, lab_win, self.labs, collected)

        age, gender, demo_warn = extract_demographics(text)
        encounter, enc_warn = extract_encounter(text, dates_shifted=dates_shifted)
        warnings += demo_warn + enc_warn

        missing = []
        if age is None:
            missing.append("age")
        if gender is None:
            missing.append("gender")
        if not diagnoses:
            missing.append("diagnoses")
        if not symptoms:
            missing.append("symptoms")
        if not meds:
            missing.append("medications")
        if not procedures:
            missing.append("procedures")
        if not labs:
            missing.append("lab_results")
        if encounter["admission_date"] is None:
            missing.append("admission_date")
        if encounter["discharge_date"] is None:
            missing.append("discharge_date")

        return {
            "schema_version": SCHEMA_VERSION,
            "document_id": document_id,
            "demographics": {"age": age, "gender": gender},
            "encounter": encounter,
            "diagnoses": diagnoses,
            "past_history": past_dx,
            "symptoms": symptoms,
            "procedures": procedures,
            "medications": meds,
            "lab_results": labs,
            "negated_mentions": neg_dx + neg_sym + neg_proc + neg_med + neg_lab,
            "family_mentions_skipped": fam1 + fam2 + fam3 + fam4,
            "missing_fields": missing,
            "warnings": warnings,
            "sections_found": sorted({s.key for s in sections if s.key != "header"}),
            "extraction_method": "rules+lexicon",
            "notice": ("Statements extracted from the document as written. Not a diagnosis. "
                       "Missing values are null; nothing was inferred."),
        }


def extract_clinical(text: str, **kwargs) -> dict:
    return ClinicalExtractor().extract(text, **kwargs)
