"""Synthetic medical discharge-summary generator with ground-truth labels.

Everything produced here is FICTIONAL. Besides the .txt documents it writes
`ground_truth.jsonl`, one JSON object per document containing:
  * `pii_spans`   - every identifier planted in the text (type, text, offsets, role)
  * `extraction`  - the clinical facts planted in the text (for extraction tests)
  * `patient_key` - internal synthetic patient key (repeat patients share it)

These labels let later stages MEASURE PII recall/precision and extraction
accuracy instead of guessing. Run:

    python scripts/generate_synthetic_pii.py --n 200 --seed 42
"""

from __future__ import annotations

import argparse
import json
import random
from datetime import date, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = REPO_ROOT / "data" / "synthetic"

# --------------------------------------------------------------------------
# Vocabulary
# --------------------------------------------------------------------------

MALE_FIRST = ["Aarav", "Aditya", "Amit", "Arjun", "Karan", "Rahul", "Rohan",
              "Vikram", "Nikhil", "Sahil"]
FEMALE_FIRST = ["Ananya", "Diya", "Isha", "Meera", "Neha", "Riya", "Sneha",
                "Priya", "Pooja", "Tanvi"]
LAST_NAMES = ["Sharma", "Patel", "Joshi", "Mehta", "Shah", "Deshmukh",
              "Kulkarni", "Patil", "Verma", "Gupta", "Singh", "Khan", "Iyer",
              "Nair", "Rao"]
DOCTORS = ["Dr. Rajesh Mehta", "Dr. Priya Shah", "Dr. Anil Kulkarni",
           "Dr. Neha Patel", "Dr. Vikram Rao", "Dr. Sneha Joshi",
           "Dr. Amit Deshmukh"]
HOSPITALS = ["Sunrise General Hospital", "CityCare Medical Centre",
             "Green Valley Hospital", "Metro Health Institute",
             "Lifeline Multispeciality Hospital", "Central Care Hospital"]
CITIES = ["Mumbai", "Pune", "Nashik", "Nagpur", "Thane", "Navi Mumbai",
          "Aurangabad"]
STREETS = ["Lake View Road", "MG Road", "Station Road", "Park Avenue",
           "Hill Road"]
RELATIONS = ["Wife", "Husband", "Mother", "Father", "Brother", "Sister",
             "Son", "Daughter"]

# diagnosis -> (clinical note, relevant lab names)
DIAGNOSES = {
    "Hypertension": ("Elevated blood pressure was observed during examination.",
                     ["Serum Creatinine", "Total Cholesterol"]),
    "Type 2 Diabetes Mellitus": ("Blood glucose levels were above the normal range.",
                                 ["HbA1c", "Fasting Blood Glucose"]),
    "Acute Bronchitis": ("The patient presented with cough and respiratory discomfort.",
                         ["WBC Count"]),
    "Pneumonia": ("Chest examination and imaging indicated pulmonary infection.",
                  ["WBC Count", "C-Reactive Protein"]),
    "Coronary Artery Disease": ("Clinical findings indicated reduced coronary blood flow.",
                                ["Total Cholesterol", "LDL Cholesterol"]),
    "Iron Deficiency Anemia": ("Laboratory findings indicated reduced hemoglobin levels.",
                               ["Hemoglobin", "Serum Ferritin"]),
    "Gastritis": ("The patient reported persistent abdominal discomfort.",
                  ["Hemoglobin"]),
    "Urinary Tract Infection": ("The patient reported urinary discomfort and increased frequency.",
                                ["WBC Count", "Serum Creatinine"]),
    "Migraine": ("The patient reported recurrent severe headaches.", []),
    "Asthma": ("The patient experienced episodes of breathing difficulty.", []),
}

# (name, strength, frequency)
MEDICATIONS = [
    ("Amlodipine", "5 mg", "once daily"),
    ("Metformin", "500 mg", "twice daily"),
    ("Azithromycin", "500 mg", "once daily"),
    ("Paracetamol", "650 mg", "as required"),
    ("Atorvastatin", "20 mg", "once daily"),
    ("Ferrous sulfate", "100 mg", "once daily"),
    ("Omeprazole", "20 mg", "once daily"),
    ("Salbutamol inhaler", None, "as required"),
    ("Losartan", "50 mg", "once daily"),
]
PROCEDURES = ["Routine blood examination", "Chest X-ray",
              "Electrocardiogram (ECG)", "Ultrasound examination",
              "Blood pressure monitoring", "CT scan", "Urine examination"]
# Keeps synthetic records clinically plausible (demo analytics look sensible).
DIAGNOSIS_MEDS = {
    "Hypertension": ["Amlodipine", "Losartan"],
    "Type 2 Diabetes Mellitus": ["Metformin", "Atorvastatin"],
    "Acute Bronchitis": ["Azithromycin", "Paracetamol", "Salbutamol inhaler"],
    "Pneumonia": ["Azithromycin", "Paracetamol"],
    "Coronary Artery Disease": ["Atorvastatin", "Amlodipine"],
    "Iron Deficiency Anemia": ["Ferrous sulfate"],
    "Gastritis": ["Omeprazole"],
    "Urinary Tract Infection": ["Azithromycin", "Paracetamol"],
    "Migraine": ["Paracetamol"],
    "Asthma": ["Salbutamol inhaler"],
}
DIAGNOSIS_SYMPTOMS = {
    "Hypertension": ["headache", "dizziness", "chest discomfort"],
    "Type 2 Diabetes Mellitus": ["fatigue", "weakness", "dizziness"],
    "Acute Bronchitis": ["persistent cough", "shortness of breath", "fever"],
    "Pneumonia": ["fever", "persistent cough", "shortness of breath",
                  "chest discomfort"],
    "Coronary Artery Disease": ["chest discomfort", "shortness of breath",
                                "fatigue"],
    "Iron Deficiency Anemia": ["fatigue", "weakness", "dizziness"],
    "Gastritis": ["abdominal pain", "nausea"],
    "Urinary Tract Infection": ["fever", "abdominal pain", "nausea"],
    "Migraine": ["headache", "nausea", "dizziness"],
    "Asthma": ["shortness of breath", "persistent cough"],
}

# lab name -> (unit, ref_low, ref_high, decimals, abnormal_low, abnormal_high)
# abnormal range is used when the diagnosis makes the lab "relevant".
LABS = {
    "Hemoglobin": ("g/dL", 12.0, 15.5, 1, (7.0, 10.9), None),
    "HbA1c": ("%", 4.0, 5.6, 1, None, (6.8, 10.5)),
    "Fasting Blood Glucose": ("mg/dL", 70, 99, 0, None, (126, 280)),
    "Serum Creatinine": ("mg/dL", 0.6, 1.2, 2, None, (1.3, 2.4)),
    "Total Cholesterol": ("mg/dL", 125, 200, 0, None, (210, 290)),
    "LDL Cholesterol": ("mg/dL", 50, 100, 0, None, (115, 190)),
    "WBC Count": ("10^3/uL", 4.0, 11.0, 1, None, (11.5, 18.0)),
    "C-Reactive Protein": ("mg/L", 0.0, 5.0, 1, None, (12.0, 90.0)),
    "Serum Ferritin": ("ng/mL", 20, 250, 0, (4, 15), None),
}
GENERIC_LABS = ["Hemoglobin", "WBC Count", "Serum Creatinine",
                "Fasting Blood Glucose"]

# Optional-field presence probabilities (creates realistic missing data).
P_PHONE, P_EMAIL, P_ADDRESS = 0.90, 0.70, 0.90
P_AGE, P_DOB, P_GENDER = 0.92, 0.85, 0.95
P_EMERGENCY, P_LABS = 0.40, 0.70
REPEAT_PATIENT_FRACTION = 0.08  # share of patients that get a 2nd document


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

class DocBuilder:
    """Builds text while recording the exact character span of every PII item."""

    def __init__(self) -> None:
        self._parts: list[str] = []
        self._len = 0
        self.spans: list[dict] = []

    def add(self, s: str) -> None:
        self._parts.append(s)
        self._len += len(s)

    def pii(self, value: str, entity: str, role: str = "patient") -> None:
        start = self._len
        self.add(value)
        self.spans.append({"type": entity, "text": value, "start": start,
                           "end": self._len, "role": role})

    def text(self) -> str:
        return "".join(self._parts)


def calc_age(dob: date, on: date) -> int:
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


def fmt_date(d: date, style: str) -> str:
    if style == "iso":
        return d.isoformat()
    if style == "long":
        return f"{d.day:02d} {d.strftime('%B %Y')}"
    return f"{d.day:02d}/{d.month:02d}/{d.year}"


def fmt_phone(rng: random.Random) -> str:
    digits = str(rng.choice([6, 7, 8, 9])) + "".join(
        str(rng.randint(0, 9)) for _ in range(9))
    style = rng.choice(["plain", "plain", "intl", "dash"])
    if style == "intl":
        return f"+91 {digits[:5]} {digits[5:]}"
    if style == "dash":
        return f"+91-{digits}"
    return digits


def make_patient(rng: random.Random, key: str, existing_mrns: set) -> dict:
    gender = rng.choice(["Male", "Female"])
    first = rng.choice(MALE_FIRST if gender == "Male" else FEMALE_FIRST)
    last = rng.choice(LAST_NAMES)
    while True:
        mrn = f"MRN-{rng.randint(100000, 999999)}"
        if mrn not in existing_mrns:
            existing_mrns.add(mrn)
            break
    age = int(rng.triangular(18, 95, 48))
    return {
        "key": key, "first": first, "last": last, "gender": gender,
        "age_target": age, "mrn": mrn,
        "phone": fmt_phone(rng),
        "city": rng.choice(CITIES),
        "street_no": rng.randint(10, 999), "street": rng.choice(STREETS),
        "dob_offset_days": rng.randint(0, 364),
    }


def make_labs(rng: random.Random, diagnosis: str, gender: str) -> list[dict]:
    relevant = DIAGNOSES[diagnosis][1]
    names = list(relevant)
    pool = [n for n in GENERIC_LABS if n not in names]
    names += rng.sample(pool, k=min(len(pool), rng.randint(1, 2)))
    labs = []
    for name in names[:4]:
        unit, lo, hi, dec, ab_low, ab_high = LABS[name]
        if name == "Hemoglobin" and gender == "Male":
            lo, hi = 13.5, 17.5
        abnormal = name in relevant
        if abnormal and ab_low:
            value = rng.uniform(*ab_low)
        elif abnormal and ab_high:
            value = rng.uniform(*ab_high)
        else:
            value = rng.uniform(lo, hi)
        value = round(value, dec)
        labs.append({"name": name, "value": value if dec else int(value),
                     "unit": unit, "ref_low": lo, "ref_high": hi,
                     "decimals": dec})
    return labs


# --------------------------------------------------------------------------
# Document generation
# --------------------------------------------------------------------------

def generate_document(rng: random.Random, index: int, patient: dict) -> tuple[str, dict]:
    admit = date(2026, 1, 1) + timedelta(days=rng.randint(0, 272))
    discharge = admit + timedelta(days=rng.randint(1, 7))
    dob = admit - timedelta(days=int(patient["age_target"] * 365.25)
                            + patient["dob_offset_days"])
    age = calc_age(dob, admit)

    first, last, gender = patient["first"], patient["last"], patient["gender"]
    full_name = f"{first} {last}"
    title = "Mr." if gender == "Male" else "Ms."
    date_style = rng.choices(["slash", "long", "iso"], weights=[70, 20, 10])[0]

    diagnosis = rng.choice(list(DIAGNOSES))
    clinical_note = DIAGNOSES[diagnosis][0]
    sym_pool = DIAGNOSIS_SYMPTOMS[diagnosis]
    symptoms = rng.sample(sym_pool, k=min(len(sym_pool), rng.randint(1, 2)))
    med_pool = [m for m in MEDICATIONS if m[0] in DIAGNOSIS_MEDS[diagnosis]]
    meds = rng.sample(med_pool, k=min(len(med_pool), rng.randint(1, 2)))
    procedures = rng.sample(PROCEDURES, k=rng.randint(1, 2))
    doctor = rng.choice(DOCTORS)
    hospital = rng.choice(HOSPITALS)
    patient_id = f"PT-2026-{index:05d}"

    has_phone = rng.random() < P_PHONE
    has_email = rng.random() < P_EMAIL
    has_address = rng.random() < P_ADDRESS
    has_age = rng.random() < P_AGE
    has_dob = rng.random() < P_DOB
    has_gender = rng.random() < P_GENDER
    has_emergency = rng.random() < P_EMERGENCY
    labs = make_labs(rng, diagnosis, gender) if rng.random() < P_LABS else []

    b = DocBuilder()
    b.add("MEDICAL DISCHARGE SUMMARY\n\nPatient Name: ")
    b.pii(full_name, "PERSON")
    b.add("\nPatient ID: ")
    b.pii(patient_id, "PATIENT_ID")
    b.add("\nMedical Record Number: ")
    b.pii(patient["mrn"], "MEDICAL_RECORD_NUMBER")
    if has_dob:
        b.add("\nDate of Birth: ")
        b.pii(fmt_date(dob, date_style), "DATE_OF_BIRTH")
    if has_age:
        b.add(f"\nAge: {age}")
    if has_gender:
        b.add(f"\nGender: {gender}")

    contact_lines = []
    if has_phone:
        contact_lines.append(("Phone: ", patient["phone"], "PHONE_NUMBER"))
    if has_email:
        email = f"{first.lower()}.{last.lower()}{index}@example.com"
        contact_lines.append(("Email: ", email, "EMAIL_ADDRESS"))
    if contact_lines or has_address:
        b.add("\n\nContact Information:")
    for label, value, ent in contact_lines:
        b.add(f"\n{label}")
        b.pii(value, ent)
    if has_address:
        b.add("\nAddress: ")
        b.pii(f"{patient['street_no']}, {patient['street']}", "STREET_ADDRESS")
        b.add(", ")
        b.pii(patient["city"], "LOCATION")
    if has_emergency:
        rel_name = f"{rng.choice(MALE_FIRST + FEMALE_FIRST)} {last}"
        b.add("\nEmergency Contact: ")
        b.pii(rel_name, "PERSON", role="relative")
        b.add(f" ({rng.choice(RELATIONS)}), Phone: ")
        b.pii(fmt_phone(rng), "PHONE_NUMBER", role="relative")

    b.add("\n\nHospital: ")
    b.pii(hospital, "ORGANIZATION", role="facility")
    b.add("\nAttending Physician: ")
    b.pii(doctor, "PERSON", role="clinician")
    b.add("\n\nAdmission Date: ")
    b.pii(fmt_date(admit, date_style), "DATE_ENCOUNTER")
    b.add("\nDischarge Date: ")
    b.pii(fmt_date(discharge, date_style), "DATE_ENCOUNTER")

    b.add("\n\nPresenting Complaint:\n")
    if rng.random() < 0.5:
        b.add(f"{title} ")
        b.pii(last, "PERSON")
        b.add(f" presented with {' and '.join(symptoms)}.")
    else:
        b.add(f"The patient presented with {' and '.join(symptoms)}.")

    b.add(f"\n\nClinical Findings:\n{clinical_note}")
    b.add(f"\n\nDiagnosis:\n{diagnosis}")

    if labs:
        b.add("\n\nLaboratory Results:")
        if rng.random() < 0.5:
            b.add("\nCollected on: ")
            b.pii(fmt_date(admit, date_style), "DATE_ENCOUNTER")
        for lab in labs:
            value = f"{lab['value']:.{lab['decimals']}f}"
            ref = (f" (Ref: {lab['ref_low']}-{lab['ref_high']})"
                   if rng.random() < 0.7 else "")
            b.add(f"\n{lab['name']}: {value} {lab['unit']}{ref}")

    b.add("\n\nInvestigations:\n")
    b.add(f"The patient underwent {' and '.join(procedures)}. "
          "Relevant clinical observations were recorded and reviewed by the "
          "attending physician.")
    b.add("\n\nTreatment:\nThe patient was prescribed ")
    b.add(" and ".join(
        f"{n}{' ' + s if s else ''} {f}" for n, s, f in meds) + ".")
    b.add("\n\nHospital Course:\n")
    if rng.random() < 0.5:
        b.pii(first, "PERSON")
        b.add(" was monitored during the hospital stay. ")
    else:
        b.add("The patient was monitored during the hospital stay. ")
    b.add("The condition remained stable following treatment and appropriate "
          "medical advice was provided.")
    b.add("\n\nDischarge Instructions:\nThe patient was advised to continue the "
          "prescribed medication, attend follow-up appointments, and return to "
          "the hospital if symptoms worsen.")
    b.add("\n\nAttending Physician:\n")
    b.pii(doctor, "PERSON", role="clinician")
    b.add("\n")

    truth = {
        "document_id": f"synthetic_medical_{index:04d}",
        "filename": f"synthetic_medical_{index:04d}.txt",
        "patient_key": patient["key"],
        "synthetic": True,
        "pii_spans": b.spans,
        "extraction": {
            "diagnoses": [diagnosis],
            "symptoms": symptoms,
            "medications": [{"name": n, "strength": s, "frequency": f}
                            for n, s, f in meds],
            "procedures": procedures,
            "labs": [{"name": l["name"], "value": l["value"], "unit": l["unit"]}
                     for l in labs],
            "admission_date": admit.isoformat(),
            "discharge_date": discharge.isoformat(),
            "age_stated": age if has_age else None,
            "gender_stated": gender if has_gender else None,
            "dob_stated": has_dob,
        },
    }
    return b.text(), truth


def generate_dataset(n: int, seed: int, out_dir: Path) -> list[dict]:
    rng = random.Random(seed)
    docs_dir = out_dir / "documents"
    docs_dir.mkdir(parents=True, exist_ok=True)
    for old in docs_dir.glob("synthetic_medical_*.txt"):
        old.unlink()

    n_repeat = int(n * REPEAT_PATIENT_FRACTION)
    n_patients = n - n_repeat
    mrns: set = set()
    patients = [make_patient(rng, f"P{i:04d}", mrns)
                for i in range(1, n_patients + 1)]
    assignment = list(range(n_patients)) + rng.sample(range(n_patients), n_repeat)
    rng.shuffle(assignment)

    records = []
    for idx, p_idx in enumerate(assignment, start=1):
        text, truth = generate_document(rng, idx, patients[p_idx])
        # newline="\n": on Windows write_text would emit CRLF and shift the
        # character offsets recorded in the ground truth.
        with (docs_dir / truth["filename"]).open(
                "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        records.append(truth)

    with (out_dir / "ground_truth.jsonl").open(
            "w", encoding="utf-8", newline="\n") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    (out_dir / "metadata.json").write_text(json.dumps({
        "generator": "scripts/generate_synthetic_pii.py",
        "seed": seed, "documents": len(records),
        "unique_patients": len({r["patient_key"] for r in records}),
        "note": "All data is fictional. Name collisions between different "
                "patients are expected and intentional.",
    }, indent=2), encoding="utf-8")
    return records


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=200, help="number of documents")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    records = generate_dataset(args.n, args.seed, args.out)
    print(f"Generated {len(records)} documents "
          f"({len({r['patient_key'] for r in records})} unique patients)")
    print(f"Documents:    {args.out / 'documents'}")
    print(f"Ground truth: {args.out / 'ground_truth.jsonl'}")


if __name__ == "__main__":
    main()
