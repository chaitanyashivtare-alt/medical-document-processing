"""Names kept for authorised roles only.

Patient names are shown to administrators only. Doctor names are shown to administrators
and clinicians. Analysts never see names. Names are taken from the ORIGINAL text, using the
label written before each name ("Patient Name:", "Attending Physician:" and similar).
They are stored apart from the pseudonymous patient records (see rebuild_patients).
"""

from __future__ import annotations

import re

_PATIENT_LABEL = re.compile(r"Patient(?:'s)?\s+Name\s*:?\s*$", re.I)
_DOCTOR_LABEL = re.compile(
    r"(?:Attending\s+Physician|Consultant|Referred\s+by|Referring\s+Doctor|Doctor|Surgeon)"
    r"\s*:?\s*(?:Dr\.?\s*)?$", re.I)
_TITLE = re.compile(r"^(?:Dr|Mr|Ms|Mrs|Prof)\.?\s+", re.I)


def _clean(span: str) -> str:
    return re.sub(r"\s+", " ", _TITLE.sub("", span.strip())).strip(" .,:;")


def extract_people(text: str, findings) -> dict:
    """Return {"patient_names": [...], "doctors": [...]} from PERSON findings.

    `findings` are detector results with .entity, .start and .end (offsets into `text`).
    Only names that follow a known label are kept; other names are ignored.
    """
    patients: list[str] = []
    doctors: list[str] = []
    for f in findings:
        if f.entity != "PERSON":
            continue
        name = _clean(text[f.start:f.end])
        if not name:
            continue
        before = text[max(0, f.start - 60):f.start]
        if _PATIENT_LABEL.search(before):
            if name not in patients:
                patients.append(name)
        elif _DOCTOR_LABEL.search(before):
            if name not in doctors:
                doctors.append(name)
    return {"patient_names": patients, "doctors": doctors}
