"""Custom Presidio recognizers for medical documents (Indian context).

Entity names produced here (and what they replace):
  PATIENT_ID, MEDICAL_RECORD_NUMBER, PHONE_NUMBER, EMAIL_ADDRESS (built-in),
  DATE_OF_BIRTH, DATE, AGE_90_PLUS, PERSON, FACILITY, STREET_ADDRESS, ADDRESS,
  LOCATION, GOVERNMENT_ID, POSTAL_CODE, URL / IP_ADDRESS (built-in).

Design notes
  * Structured "Label: value" lines are the most reliable signal in clinical
    documents, so they get their own recognizer with high confidence.
  * Free-text signals (titles, phone/ID shapes, facility words, city list)
    use patterns. spaCy NER adds PERSON / LOCATION coverage on top.
  * Our own entity for dates is "DATE" (not Presidio's DATE_TIME) because the
    spaCy DATE_TIME model flags "once daily" and "3 days" as dates.
"""

from __future__ import annotations

import re
from typing import Iterable

from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer, RecognizerResult

# --------------------------------------------------------------------------
# Shared regex building blocks
# --------------------------------------------------------------------------

_MONTHS = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
           r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
           r"Dec(?:ember)?)")
_TITLE = r"(?:Dr|Mr|Mrs|Ms|Miss|Prof|Shri|Smt|Master)\.?"
_NAME_WORD = r"[A-Z][a-zA-Z'\-]+"
_SP = r"[ \t]+"  # horizontal space only: names never span lines

DATE_PATTERNS = [
    r"\b\d{4}-\d{2}-\d{2}\b",                                   # 2026-05-13
    r"(?<![\d/.])\d{4}[/.]\d{1,2}[/.]\d{1,2}(?!\d|[/.]\d)",             # 2026/05/13
    r"(?<![\d.])\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4}(?![\d])",         # 13/05/2026
    r"(?<![\d/])\d{1,2}[/\-]\d{1,2}[/\-]\d{2}(?![\d/])",          # 13/05/26
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?[ \-]{_MONTHS}\.?,?[ \-]\d{{2,4}}\b",  # 13 May 2026
    rf"\b{_MONTHS}\.? \d{{1,2}}(?:st|nd|rd|th)?, \d{{4}}\b",    # May 13, 2026
]
DATE_REGEX = "|".join(f"(?:{p})" for p in DATE_PATTERNS)

PHONE_REGEXES = [
    # Indian mobile, optionally with +91 / 91 / 0 prefix: 98765 43210, +91-9876543210
    r"(?<![\d\-])(?:\+91[\s\-]?|91[\s\-]|0)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)",
    # Other international numbers: +44 20 7946 0958
    r"(?<![\d\w])\+\d{1,3}[\s\-]?\(?\d{2,5}\)?[\s\-]?\d{3,5}[\s\-]?\d{3,5}(?!\d)",
    # Indian landline with STD code: 022-12345678, 0712 2345678
    r"(?<![\d\-])0\d{2,4}[\s\-]\d{6,8}(?!\d)",
]

AGE_PATTERNS = [
    re.compile(r"(?i)\bage\s*[:\-]?\s*(\d{2,3})\b"),
    re.compile(r"(?i)\b(\d{2,3})[\s\-]*(?:year|yr)s?[\s\-]*old\b"),
    re.compile(r"(?i)\baged\s+(\d{2,3})\b"),
    re.compile(r"(?i)\b(\d{2,3})\s*(?:years|yrs|y/o|yo)\b"),
]

# Common Indian cities/regions for the gazetteer. Extend via CITY_EXTRA.
INDIAN_PLACES = [
    "Mumbai", "Navi Mumbai", "Thane", "Pune", "Nagpur", "Nashik", "Aurangabad",
    "Kolhapur", "Solapur", "Amravati", "Delhi", "New Delhi", "Gurgaon",
    "Gurugram", "Noida", "Bengaluru", "Bangalore", "Mysuru", "Mysore",
    "Chennai", "Coimbatore", "Madurai", "Hyderabad", "Secunderabad",
    "Visakhapatnam", "Vijayawada", "Kolkata", "Howrah", "Ahmedabad", "Surat",
    "Vadodara", "Rajkot", "Jaipur", "Jodhpur", "Udaipur", "Lucknow", "Kanpur",
    "Varanasi", "Agra", "Patna", "Ranchi", "Bhopal", "Indore", "Raipur",
    "Chandigarh", "Amritsar", "Ludhiana", "Dehradun", "Kochi", "Thiruvananthapuram",
    "Kozhikode", "Bhubaneswar", "Guwahati", "Goa", "Panaji", "Maharashtra",
    "Gujarat", "Karnataka", "Kerala", "Tamil Nadu", "Telangana", "Rajasthan",
    "Uttar Pradesh", "Madhya Pradesh", "West Bengal", "Punjab", "Haryana",
]

ADDRESS_SUFFIX = (r"(?:Road|Rd|Street|St|Avenue|Ave|Lane|Marg|Nagar|Colony|"
                  r"Society|Chowk|Path|Cross|Layout|Apartments?|Residency|Towers?)")
FACILITY_SUFFIX = (r"(?:Hospital|Hospitals|Clinic|Medical Cent(?:re|er)|Institute|"
                   r"Nursing Home|Healthcare|Health Cent(?:re|er)|Diagnostics|"
                   r"Laborator(?:y|ies)|Polyclinic)")

# --------------------------------------------------------------------------
# Pattern recognizers
# --------------------------------------------------------------------------


# Presidio compiles patterns IGNORECASE by default, which would let capitalised-word
# patterns match lowercase prose ("the patient"). Patterns that need case-insensitivity
# say so explicitly with (?i).
_FLAGS = re.DOTALL | re.MULTILINE


def _pattern_recognizers() -> list[PatternRecognizer]:
    recs: list[PatternRecognizer] = []

    recs.append(PatternRecognizer(
        supported_entity="PATIENT_ID",
        patterns=[
            Pattern("pt_year_seq", r"\b(?:PT|PID|UHID|IPD|OPD)[\-\s]?\d{4}[\-\s]\d{3,8}\b", 0.9),
            Pattern("id_prefix_num", r"\b(?:PID|UHID|IPD|OPD)[\-\s:#]*\d{5,10}\b", 0.85),
        ],
        global_regex_flags=_FLAGS, name="PatientIdRecognizer"))

    recs.append(PatternRecognizer(
        supported_entity="MEDICAL_RECORD_NUMBER",
        patterns=[Pattern("mrn", r"\bMRN[\-\s:#]*\d{4,10}\b", 0.95)],
        global_regex_flags=_FLAGS, name="MrnRecognizer"))

    recs.append(PatternRecognizer(
        supported_entity="PHONE_NUMBER",
        patterns=[Pattern(f"phone_{i}", rx, 0.8) for i, rx in enumerate(PHONE_REGEXES)],
        global_regex_flags=_FLAGS, name="IndianPhoneRecognizer"))

    recs.append(PatternRecognizer(
        supported_entity="DATE",
        patterns=[Pattern("date", DATE_REGEX, 0.85)],
        global_regex_flags=_FLAGS, name="DateRecognizer"))

    recs.append(PatternRecognizer(
        supported_entity="GOVERNMENT_ID",
        patterns=[
            Pattern("aadhaar", r"(?<![\d])[2-9]\d{3}[\s\-]\d{4}[\s\-]\d{4}(?!\d)", 0.85),
            Pattern("pan", r"\b[A-Z]{5}\d{4}[A-Z]\b", 0.85),
            Pattern("passport_in", r"\b[A-PR-WYa-pr-wy][1-9]\d{6}\b", 0.5),
        ],
        context=["aadhaar", "aadhar", "uid", "pan", "passport"],
        global_regex_flags=_FLAGS, name="GovernmentIdRecognizer"))

    recs.append(PatternRecognizer(
        supported_entity="POSTAL_CODE",
        patterns=[Pattern("pin_ctx", r"(?i)\b(?:pin(?:\s*code)?|zip(?:\s*code)?)[\s:\-]*[1-9]\d{2}\s?\d{3}\b", 0.85)],
        global_regex_flags=_FLAGS, name="PostalCodeRecognizer"))

    places = "|".join(re.escape(p) for p in sorted(INDIAN_PLACES, key=len, reverse=True))
    recs.append(PatternRecognizer(
        supported_entity="POSTAL_CODE",
        patterns=[Pattern("pin_after_place", rf"\b(?:{places})[ ,\-]+[1-9]\d{{2}} ?\d{{3}}\b", 0.8)],
        global_regex_flags=_FLAGS, name="PinAfterPlaceRecognizer"))

    recs.append(PatternRecognizer(
        supported_entity="STREET_ADDRESS",
        patterns=[Pattern(
            "street",
            rf"\b\d{{1,4}}[A-Za-z]?(?:/\d+)?,?{_SP}(?:{_NAME_WORD}{_SP}){{0,4}}{ADDRESS_SUFFIX}\b",
            0.8)],
        global_regex_flags=_FLAGS, name="StreetAddressRecognizer"))

    recs.append(PatternRecognizer(
        supported_entity="FACILITY",
        patterns=[Pattern(
            "facility",
            rf"\b(?:{_NAME_WORD}{_SP}){{1,4}}{FACILITY_SUFFIX}\b",
            0.8)],
        global_regex_flags=_FLAGS, name="FacilityRecognizer"))

    recs.append(PatternRecognizer(
        supported_entity="LOCATION",
        deny_list=INDIAN_PLACES,
        deny_list_score=0.75,
        global_regex_flags=_FLAGS, name="IndianPlaceGazetteer"))

    recs.append(PatternRecognizer(
        supported_entity="PERSON",
        patterns=[Pattern(
            "titled_name",
            rf"\b{_TITLE}{_SP}{_NAME_WORD}(?:{_SP}{_NAME_WORD}){{0,2}}\b",
            0.8)],
        global_regex_flags=_FLAGS, name="TitledNameRecognizer"))

    return recs


# --------------------------------------------------------------------------
# Label: value recognizer for structured header lines
# --------------------------------------------------------------------------

_NAME_VALUE = rf"(?:{_TITLE}{_SP})?{_NAME_WORD}(?:{_SP}{_NAME_WORD}){{0,3}}"
_REST = r"[^\n]+?"

# Care-team labels. Shared with records/care_team.py so the names that are REMOVED from the
# text are exactly the names that are captured for the administrator-only care-team view.
DOCTOR_LABELS = (r"(?:Attending\s+Physician|Consultant|Referred\s+by|Referring\s+Doctor|Doctor|Surgeon|"
                 r"Prescribed\s+by|Prescribing\s+Doctor|Treating\s+(?:Doctor|Physician)|"
                 r"Assigned\s+Doctor|Primary\s+Physician)")
NURSE_LABELS = r"(?:(?:Staff\s+|Ward\s+)?Nurse(?:\s+in\s+Charge)?|Nursing\s+Staff)"
LAB_STAFF_LABELS = r"(?:Lab(?:oratory)?\s+(?:Assistant|Technician|Technologist))"

# (label regex, entity, value regex). Values are matched at the start of the
# text after the label; the rest of the line is left for other recognizers.
LABEL_RULES: list[tuple[str, str, str]] = [
    (r"(?:Patient(?:'s)?\s+)?Name", "PERSON", _NAME_VALUE),
    (r"(?:Father|Mother|Spouse|Husband|Wife|Guardian|Parent)(?:'s)?\s+Name", "PERSON", _NAME_VALUE),
    (r"(?:Emergency\s+Contact|Next\s+of\s+Kin|Relative|Informant)", "PERSON", _NAME_VALUE),
    (DOCTOR_LABELS, "PERSON", _NAME_VALUE),
    (NURSE_LABELS, "PERSON", _NAME_VALUE),
    (LAB_STAFF_LABELS, "PERSON", _NAME_VALUE),
    (r"(?:Date\s+of\s+Birth|DOB|D\.O\.B\.?|Birth\s+Date)", "DATE_OF_BIRTH", rf"(?:{DATE_REGEX})"),
    (r"(?:Hospital|Clinic|Facility|Referring\s+Hospital|Institution)", "FACILITY", _REST),
    (r"(?:Address|Residence|Permanent\s+Address|Home\s+Address)", "ADDRESS", _REST),
    (r"(?:Patient\s+ID|Patient\s+No\.?|UHID|Registration\s+(?:No|Number)|IP\s+No\.?|OP\s+No\.?)", "PATIENT_ID", r"[A-Za-z0-9][A-Za-z0-9\-/]{3,}"),
    (r"(?:MRN|Medical\s+Record\s+Number|Medical\s+Record\s+No\.?|Case\s+(?:No|Number))", "MEDICAL_RECORD_NUMBER", r"[A-Za-z0-9][A-Za-z0-9\-/]{3,}"),
    (r"(?:Insurance|Policy|Claim)\s*(?:ID|No\.?|Number)", "GOVERNMENT_ID", r"[A-Za-z0-9][A-Za-z0-9\-/]{3,}"),
    (r"(?:Aadhaar|Aadhar)(?:\s+(?:No|Number))?", "GOVERNMENT_ID", r"[\d\s\-]{12,14}"),
    # Free-form reference / accession / bill numbers. Must contain a digit so
    # "Report: normal" is not redacted.
    (r"(?:Ref(?:erence)?|Accession|Specimen|Sample|Bill|Receipt|Invoice|Report)\s*(?:ID|No\.?|Number|#)?",
     "REFERENCE_ID", r"(?=[A-Za-z0-9\-/]*\d)[A-Za-z0-9][A-Za-z0-9\-/]{3,}"),
    (r"(?:Phone|Mobile|Contact(?:\s+No\.?|\s+Number)?|Tel(?:ephone)?|Cell)", "PHONE_NUMBER", r"[+\d][\d\s\-()]{7,16}\d"),
    (r"(?:E-?mail)", "EMAIL_ADDRESS", r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"),
]


class LabelValueRecognizer(EntityRecognizer):
    """Detects values that follow a recognised 'Label:' at the start of a line."""

    _NAME = "LabelValueRecognizer"

    def __init__(self) -> None:
        self._compiled = [
            (re.compile(rf"(?m)(?:^|(?<=\. )|(?<=; )|(?<=\| )|(?<=, ))[ \t]*(?i:{label})[ \t]*[:\-][ \t]*(?P<value>{value})"), entity)
            for label, entity, value in LABEL_RULES
        ]
        entities = sorted({e for _, e, _ in LABEL_RULES})
        super().__init__(supported_entities=entities, name=self._NAME,
                         supported_language="en")

    def load(self) -> None:  # nothing to load
        pass

    def analyze(self, text: str, entities: list[str], nlp_artifacts=None) -> list[RecognizerResult]:
        results: list[RecognizerResult] = []
        wanted = set(entities) if entities else None
        for rx, entity in self._compiled:
            if wanted is not None and entity not in wanted:
                continue
            for m in rx.finditer(text):
                start, end = m.start("value"), m.end("value")
                value = text[start:end].rstrip(" ,.;")
                if not value:
                    continue
                results.append(RecognizerResult(
                    entity_type=entity, start=start, end=start + len(value), score=0.95))
        return results


# --------------------------------------------------------------------------
# Age >= 90 (HIPAA Safe Harbor treats ages over 89 as identifying)
# --------------------------------------------------------------------------

class AgeOver89Recognizer(EntityRecognizer):
    def __init__(self) -> None:
        super().__init__(supported_entities=["AGE_90_PLUS"], name="AgeOver89Recognizer",
                         supported_language="en")

    def load(self) -> None:
        pass

    def analyze(self, text: str, entities: list[str], nlp_artifacts=None) -> list[RecognizerResult]:
        out: list[RecognizerResult] = []
        for rx in AGE_PATTERNS:
            for m in rx.finditer(text):
                if int(m.group(1)) >= 90:
                    out.append(RecognizerResult("AGE_90_PLUS", m.start(1), m.end(1), 0.9))
        return out


def build_custom_recognizers() -> Iterable[EntityRecognizer]:
    yield from _pattern_recognizers()
    yield LabelValueRecognizer()
    yield AgeOver89Recognizer()


# Entities we ask the analyzer for. Deliberately excludes spaCy's DATE_TIME and
# ORGANIZATION (too noisy on clinical text) and credit-card/IBAN-style types.
ENTITIES = [
    "PERSON", "PHONE_NUMBER", "EMAIL_ADDRESS", "DATE", "DATE_OF_BIRTH",
    "AGE_90_PLUS", "PATIENT_ID", "MEDICAL_RECORD_NUMBER", "GOVERNMENT_ID",
    "POSTAL_CODE", "STREET_ADDRESS", "ADDRESS", "FACILITY", "LOCATION",
    "REFERENCE_ID", "URL", "IP_ADDRESS",
]
