from pathlib import Path
import random
import json

# Output folder
OUTPUT_DIR = Path("data/raw/synthetic_pii")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

random.seed(42)

first_names = [
    "Aarav", "Aditya", "Amit", "Ananya", "Arjun",
    "Diya", "Isha", "Karan", "Meera", "Neha",
    "Rahul", "Riya", "Rohan", "Sneha", "Vikram",
    "Priya", "Nikhil", "Pooja", "Sahil", "Tanvi"
]

last_names = [
    "Sharma", "Patel", "Joshi", "Mehta", "Shah",
    "Deshmukh", "Kulkarni", "Patil", "Verma", "Gupta",
    "Singh", "Khan", "Iyer", "Nair", "Rao"
]

doctors = [
    "Dr. Rajesh Mehta",
    "Dr. Priya Shah",
    "Dr. Anil Kulkarni",
    "Dr. Neha Patel",
    "Dr. Vikram Rao",
    "Dr. Sneha Joshi",
    "Dr. Amit Deshmukh"
]

hospitals = [
    "Sunrise General Hospital",
    "CityCare Medical Centre",
    "Green Valley Hospital",
    "Metro Health Institute",
    "Lifeline Multispeciality Hospital",
    "Central Care Hospital"
]

diagnoses = [
    ("Hypertension", "Elevated blood pressure was observed during examination."),
    ("Type 2 Diabetes Mellitus", "Blood glucose levels were above the normal range."),
    ("Acute Bronchitis", "The patient presented with cough and respiratory discomfort."),
    ("Pneumonia", "Chest examination and imaging indicated pulmonary infection."),
    ("Coronary Artery Disease", "Clinical findings indicated reduced coronary blood flow."),
    ("Iron Deficiency Anemia", "Laboratory findings indicated reduced hemoglobin levels."),
    ("Gastritis", "The patient reported persistent abdominal discomfort."),
    ("Urinary Tract Infection", "The patient reported urinary discomfort and increased frequency."),
    ("Migraine", "The patient reported recurrent severe headaches."),
    ("Asthma", "The patient experienced episodes of breathing difficulty.")
]

medications = [
    "Amlodipine 5 mg once daily",
    "Metformin 500 mg twice daily",
    "Azithromycin 500 mg once daily",
    "Paracetamol 650 mg as required",
    "Atorvastatin 20 mg once daily",
    "Ferrous sulfate 100 mg once daily",
    "Omeprazole 20 mg once daily",
    "Salbutamol inhaler as required",
    "Losartan 50 mg once daily"
]

procedures = [
    "Routine blood examination",
    "Chest X-ray",
    "Electrocardiogram (ECG)",
    "Ultrasound examination",
    "Blood pressure monitoring",
    "CT scan",
    "Urine examination"
]

symptoms = [
    "fatigue and weakness",
    "persistent cough",
    "chest discomfort",
    "headache",
    "abdominal pain",
    "shortness of breath",
    "dizziness",
    "fever",
    "nausea",
    "general weakness"
]

cities = [
    "Mumbai", "Pune", "Nashik", "Nagpur",
    "Thane", "Navi Mumbai", "Aurangabad"
]


def random_date():
    day = random.randint(1, 28)
    month = random.randint(1, 12)
    year = random.randint(1950, 2002)
    return f"{day:02d}/{month:02d}/{year}"


def generate_phone():
    return "9" + "".join(str(random.randint(0, 9)) for _ in range(9))


def generate_patient_id(index):
    return f"PT-2026-{index:05d}"


def generate_record_id(index):
    return f"MRN-{random.randint(100000, 999999)}-{index:03d}"


def generate_document(index):

    first = random.choice(first_names)
    last = random.choice(last_names)

    name = f"{first} {last}"
    dob = random_date()

    age = random.randint(18, 85)

    phone = generate_phone()
    email = f"{first.lower()}.{last.lower()}{index}@example.com"

    city = random.choice(cities)

    address = (
        f"{random.randint(10, 999)}, "
        f"{random.choice(['Lake View Road', 'MG Road', 'Station Road', 'Park Avenue', 'Hill Road'])}, "
        f"{city}"
    )

    patient_id = generate_patient_id(index)
    record_id = generate_record_id(index)

    doctor = random.choice(doctors)
    hospital = random.choice(hospitals)

    diagnosis, clinical_note = random.choice(diagnoses)
    medication = random.choice(medications)
    procedure = random.choice(procedures)
    symptom = random.choice(symptoms)

    admission_day = random.randint(1, 25)
    admission_month = random.randint(1, 12)

    discharge_day = min(admission_day + random.randint(1, 7), 28)

    admission_date = f"{admission_day:02d}/{admission_month:02d}/2026"
    discharge_date = f"{discharge_day:02d}/{admission_month:02d}/2026"

    document = f"""MEDICAL DISCHARGE SUMMARY

Patient Name: {name}
Patient ID: {patient_id}
Medical Record Number: {record_id}
Date of Birth: {dob}
Age: {age}
Gender: {random.choice(["Male", "Female"])}

Contact Information:
Phone: {phone}
Email: {email}
Address: {address}

Hospital: {hospital}
Attending Physician: {doctor}

Admission Date: {admission_date}
Discharge Date: {discharge_date}

Presenting Complaint:
The patient presented with {symptom}.

Clinical Findings:
{clinical_note}

Diagnosis:
{diagnosis}

Investigations:
The patient underwent {procedure}. Relevant clinical observations were recorded and reviewed by the attending physician.

Treatment:
The patient was prescribed {medication}.

Hospital Course:
The patient was monitored during the hospital stay. The patient's condition remained stable following treatment and appropriate medical advice was provided.

Discharge Instructions:
The patient was advised to continue the prescribed medication, attend follow-up appointments, and return to the hospital if symptoms worsen.

Attending Physician:
{doctor}
"""

    return document


def main():

    metadata = []

    for i in range(1, 201):

        document = generate_document(i)

        filename = f"synthetic_medical_{i:04d}.txt"

        file_path = OUTPUT_DIR / filename

        file_path.write_text(
            document,
            encoding="utf-8"
        )

        metadata.append({
            "document_id": f"synthetic_medical_{i:04d}",
            "filename": filename,
            "synthetic": True
        })

    metadata_path = OUTPUT_DIR / "metadata.json"

    metadata_path.write_text(
        json.dumps(metadata, indent=2),
        encoding="utf-8"
    )

    print("=" * 60)
    print("SYNTHETIC MEDICAL PII DATASET")
    print("=" * 60)
    print(f"Documents generated: {len(metadata)}")
    print(f"Location: {OUTPUT_DIR}")

    print("\nExample document:")
    print("-" * 60)

    example = OUTPUT_DIR / "synthetic_medical_0001.txt"

    print(example.read_text(encoding="utf-8"))

    print("=" * 60)
    print("Generation completed successfully.")


if __name__ == "__main__":
    main()