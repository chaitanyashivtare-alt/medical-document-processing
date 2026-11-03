"""Stated demographics and encounter dates. Nothing is inferred.

Age and gender are only reported when the document states them. Pronouns,
titles ("Mr.") and clinical context are never used to guess.
"""

from __future__ import annotations

import re
from datetime import date

from ..pii.anonymizer import parse_date_text
from .context import family_near

_AGE_PATTERNS = [
    (re.compile(r"\bAge(?:\s*/\s*Sex)?\s*[:\-]?\s*(\d{1,3})(?!\s*(?:months?|mths?|days?))", re.I), "years"),
    (re.compile(r"\b(\d{1,3})\s*[- ]?\s*(?:year|yr)s?[- ]?old\b", re.I), "years"),
    (re.compile(r"\baged\s+(\d{1,3})\b", re.I), "years"),
    (re.compile(r"\b(\d{1,3})\s*(?:y/o|yo|y\.o\.)(?![A-Za-z])", re.I), "years"),
    (re.compile(r"\b(\d{1,3})\s*/\s*[MF]\b"), "years"),
    (re.compile(r"\b(\d{1,2})\s*[- ]?\s*(?:months?|mths?)[- ]?old\b", re.I), "months"),
]
_AGE_BAND = re.compile(r"\bAge\s*[:\-]?\s*\[AGE_90\+\]", re.I)

_SEX_WORDS = {"male": "male", "m": "male", "man": "male", "boy": "male",
              "female": "female", "f": "female", "woman": "female", "girl": "female",
              "other": "other", "transgender": "other"}
_GENDER_PATTERNS = [
    re.compile(r"\b(?:Gender|Sex)\s*[:\-]\s*(Male|Female|Other|Transgender|M|F)\b", re.I),
    re.compile(r"\bAge\s*/\s*Sex\s*[:\-]?\s*\d{1,3}\s*/\s*([MF])\b", re.I),
    re.compile(r"\b\d{1,3}\s*/\s*([MF])\b"),
    re.compile(r"\b(?:a|an)\s+\d{1,3}[- ]?(?:year|yr)s?[- ]?old\s+(male|female|man|woman|boy|girl)\b", re.I),
    re.compile(r"\b\d{1,3}\s*(?:y/o|yo|y\.o\.)\s+(male|female|man|woman|boy|girl)\b", re.I),
    re.compile(r"\b(male|female)\s+patient\b", re.I),
]

_DATE_VALUE = r"(?P<v>\[DATE\]|[^\n]{4,30})"
_ADMISSION = re.compile(
    r"(?:Date\s+of\s+Admission|Admission\s+Date|Admitted\s+on|Date\s+Admitted|DOA)\s*[:\-]?\s*" + _DATE_VALUE, re.I)
_DISCHARGE = re.compile(
    r"(?:Date\s+of\s+Discharge|Discharge\s+Date|Discharged\s+on|Date\s+Discharged|DOD)\s*[:\-]?\s*" + _DATE_VALUE, re.I)
# Outpatient follow-up notes carry a visit date instead of an admission date.
_VISIT = re.compile(
    r"(?:Date\s+of\s+Visit|Visit\s+Date|Appointment\s+Date|Date\s+of\s+Appointment|"
    r"Consultation\s+Date|Date\s+of\s+Consultation)\s*[:\-]?\s*" + _DATE_VALUE, re.I)
_COLLECTED = re.compile(
    r"(?:Collected\s+on|Sample\s+collected(?:\s+on)?|Collection\s+Date|Date\s+of\s+Collection|"
    r"Specimen\s+collected(?:\s+on)?)\s*[:\-]?\s*" + _DATE_VALUE, re.I)


def extract_demographics(text: str) -> tuple[dict | None, dict | None, list[str]]:
    warnings: list[str] = []

    ages: dict[float, dict] = {}
    for rx, unit in _AGE_PATTERNS:
        for m in rx.finditer(text):
            if family_near(text, m.start()):
                continue
            v = int(m.group(1))
            years = v / 12 if unit == "months" else v
            if not 0 <= years <= 120:
                warnings.append("age_out_of_range_ignored")
                continue
            ages.setdefault(round(years, 3), {"value": v, "unit": unit,
                                              "age_years": round(years, 2)})
    age: dict | None = None
    if len(ages) == 1:
        age = {**next(iter(ages.values())), "evidence": "stated"}
    elif len(ages) > 1:
        warnings.append("conflicting_ages_reported_as_missing")
    elif _AGE_BAND.search(text):
        age = {"value": None, "unit": "years", "age_years": None, "band": "90+",
               "evidence": "stated_generalized"}

    genders: set[str] = set()
    for rx in _GENDER_PATTERNS:
        for m in rx.finditer(text):
            genders.add(_SEX_WORDS[m.group(1).lower()])
    gender: dict | None = None
    if len(genders) == 1:
        gender = {"value": next(iter(genders)), "evidence": "stated"}
    elif len(genders) > 1:
        warnings.append("conflicting_gender_reported_as_missing")
    return age, gender, warnings


def _find_date(rx: re.Pattern, text: str) -> tuple[date | None, bool]:
    """-> (parsed date or None, redacted?)"""
    m = rx.search(text)
    if not m:
        return None, False
    value = m["v"].strip()
    if value.startswith("[DATE]"):
        return None, True
    first_line = value.split("\n")[0]
    for cut in (len(first_line), 20, 16, 12, 10):
        d = parse_date_text(first_line[:cut])
        if d:
            return d, False
    return None, False


def extract_encounter(text: str, *, dates_shifted: bool) -> tuple[dict, list[str]]:
    warnings: list[str] = []
    adm, adm_red = _find_date(_ADMISSION, text)
    dis, dis_red = _find_date(_DISCHARGE, text)
    if adm is None and not adm_red:          # outpatient note: the visit date starts the encounter
        adm, adm_red = _find_date(_VISIT, text)
    los = None
    if adm and dis:
        los = (dis - adm).days
        if los < 0:
            warnings.append("discharge_before_admission")
            los = None
    return ({
        "admission_date": adm.isoformat() if adm else None,
        "discharge_date": dis.isoformat() if dis else None,
        "length_of_stay_days": los,
        "dates_shifted": bool(dates_shifted and (adm or dis)),
        "dates_redacted": bool(adm_red or dis_red),
    }, warnings)


def extract_collection_date(text: str) -> date | None:
    d, _ = _find_date(_COLLECTED, text)
    return d
