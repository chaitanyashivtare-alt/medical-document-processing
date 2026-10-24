"""Patient and doctor names: who may see them, and how they are found."""

from dataclasses import dataclass

from mdp.records.builder import build_patient_records
from mdp.records.people import extract_people


@dataclass
class F:
    entity: str
    start: int
    end: int


def _findings(text: str, *spans: str):
    out = []
    for s in spans:
        i = text.index(s)
        out.append(F("PERSON", i, i + len(s)))
    return out


def test_patient_and_doctor_names_follow_their_labels():
    text = ("MEDICAL DISCHARGE SUMMARY\n"
            "Patient Name: Neha Nair\n"
            "Presenting Complaint:\nMs. Nair presented with fever.\n"
            "Attending Physician: Dr. Neha Patel\n")
    found = extract_people(text, _findings(text, "Neha Nair", "Nair", "Dr. Neha Patel"))
    assert found == {"patient_names": ["Neha Nair"], "doctors": ["Neha Patel"]}


def test_doctor_label_on_the_next_line_is_recognised():
    text = "Attending Physician:\nDr. Arun Chavan\n"
    found = extract_people(text, _findings(text, "Arun Chavan"))
    assert found["doctors"] == ["Arun Chavan"]


def test_unlabelled_names_are_not_kept():
    text = "Ms. Nair presented with fever. Referred to Dr. Mehta."
    found = extract_people(text, _findings(text, "Nair", "Mehta"))
    assert found == {"patient_names": [], "doctors": []}


def test_builder_lists_doctors_and_never_puts_patient_names_in_the_record():
    items = [
        {"document_id": "DOC-1", "patient_id": "PT-1", "linked_by": "mrn_exact", "link_warning": None,
         "people": {"patient_names": ["Neha Nair"], "doctors": ["Neha Patel"]},
         "extraction": _extraction(), "privacy": {"residual_check": "clean", "date_policy": "shift"}},
        {"document_id": "DOC-2", "patient_id": "PT-1", "linked_by": "mrn_exact", "link_warning": None,
         "people": {"patient_names": ["Neha Nair"], "doctors": ["Neha Patel", "Arun Chavan"]},
         "extraction": _extraction(), "privacy": {"residual_check": "clean", "date_policy": "shift"}},
    ]
    rec = build_patient_records(items)[0]
    assert rec["clinicians"] == [
        {"name": "Arun Chavan", "document_ids": ["DOC-2"]},
        {"name": "Neha Patel", "document_ids": ["DOC-1", "DOC-2"]},
    ]
    assert "Neha Nair" not in repr(rec)


def _extraction():
    empty = []
    return {
        "demographics": {"gender": None, "age": None},
        "encounter": {"admission_date": None, "discharge_date": None, "length_of_stay_days": None},
        "diagnoses": empty, "symptoms": empty, "procedures": empty, "past_history": empty,
        "medications": empty, "lab_results": empty, "missing_fields": [], "warnings": [],
    }
