"""A second, deliberately harder synthetic corpus for measuring de-identification.

Everything is FICTIONAL. Compared with `scripts/generate_synthetic_pii.py` (one note template,
10 first names, 15 surnames) this corpus has:

  * large name pools, with a share of names, hospitals and note formats held back for the
    "test_shift" split, so a model that only memorised the training names cannot pass;
  * eight note families (discharge summary, referral letter, lab report, radiology report,
    prescription, nursing note, insurance form, ...); four are used for training and four appear
    only in the shifted test;
  * Indian identifier formats: Aadhaar (valid Verhoeff checksum), PAN, ABHA, UHID/MRN styles,
    doctor registration numbers, insurance policy numbers, phone and PIN formats;
  * OCR-style noise (look-alike characters, dropped and stray spaces) at three levels;
  * hard negatives that must NOT be redacted: eponymous diseases, drug brands, scores, lab values
    that look like IDs, ages.

Documents are assembled from segments, so every gold span's offsets are exact even after noise.

    splits: train / dev / test_id (same formats and names as train) / test_shift (unseen formats,
    unseen names, more noise)
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

SPLITS = ("train", "dev", "test_id", "test_shift")
DEFAULT_SIZES = {"train": 800, "dev": 150, "test_id": 200, "test_shift": 300}

# ----------------------------------------------------------------------------- name pools
FIRST_TRAIN = [
    "Aarav", "Aditya", "Amit", "Arjun", "Karan", "Rahul", "Rohan", "Vikram", "Nikhil", "Sahil",
    "Ananya", "Diya", "Isha", "Meera", "Neha", "Riya", "Sneha", "Priya", "Pooja", "Tanvi",
    "Suresh", "Ramesh", "Mahesh", "Ganesh", "Prakash", "Sunil", "Anil", "Vijay", "Sanjay", "Deepak",
    "Sunita", "Anita", "Kavita", "Lata", "Asha", "Usha", "Shobha", "Rekha", "Seema", "Jyoti",
    "Mohammed", "Imran", "Salman", "Farhan", "Ayesha", "Fatima", "Zainab", "Rukhsar",
    "Harpreet", "Gurpreet", "Manjit", "Simran", "Joseph", "Thomas", "Mary", "Anna", "Peter", "Grace",
    "Venkatesh", "Lakshmi", "Murali", "Kavya", "Sagar", "Pearl", "Prince", "Kiran", "Amrit", "Neel",
]
FIRST_UNSEEN = [
    "Yash", "Tejas", "Omkar", "Atharv", "Shreyas", "Harsh", "Dhruv", "Parth", "Chirag", "Hemant",
    "Aishwarya", "Bhakti", "Charulata", "Dipali", "Gauri", "Madhuri", "Nalini", "Swati", "Vaishali",
    "Abdul", "Nasreen", "Shabana", "Tariq", "Irfan", "Hope", "Rose", "Sunny", "Jewel", "Noor", "Dev",
    "Balwinder", "Kuldeep", "Jaspreet", "Daniel", "Rebecca", "Samuel", "Esther", "Ravi", "Srinivas",
    "Padmini", "Gopal", "Subhash", "Rajendra", "Dnyaneshwar", "Pradnya",
]
LAST_TRAIN = [
    "Sharma", "Patel", "Joshi", "Mehta", "Shah", "Deshmukh", "Kulkarni", "Patil", "Verma", "Gupta",
    "Singh", "Khan", "Iyer", "Nair", "Rao", "Naidu", "Reddy", "Menon", "Pillai", "Chavan",
    "Jadhav", "More", "Pawar", "Shinde", "Gaikwad", "Bhosale", "Kale", "Thakur", "Yadav", "Mishra",
    "Pandey", "Tiwari", "Agarwal", "Bansal", "Chopra", "Malhotra", "Kapoor", "Sheikh", "Ansari",
    "Qureshi", "Dsouza", "Fernandes", "Pereira", "Gill", "Sandhu", "Banerjee", "Chatterjee",
    "Das", "Bose", "Hegde",
]
LAST_UNSEEN = [
    "Sawant", "Bhagat", "Gawade", "Kamble", "Lokhande", "Salunkhe", "Wagh", "Tambe", "Mane",
    "Dixit", "Trivedi", "Saxena", "Srivastava", "Bhatt", "Desai", "Parekh", "Soni", "Jain",
    "Mukherjee", "Ghosh", "Sen", "Choudhury", "Shetty", "Kamath", "Bhat", "Rangarajan",
    "Krishnan", "Subramaniam", "Lobo", "Gomes", "Mirza", "Siddiqui", "Dhillon", "Grewal",
]
WORD_LIKE = {"Sagar", "Pearl", "Prince", "Kiran", "Amrit", "Neel", "Grace", "Hope", "Rose", "Sunny",
             "Jewel", "Noor", "Dev", "More", "Das", "Bose", "Gill", "Soni", "Sen", "Mane", "Bhat"}

HOSP_TRAIN = ["Sunrise General Hospital", "CityCare Medical Centre", "Green Valley Hospital",
              "Metro Health Institute", "Lifeline Multispeciality Hospital", "Central Care Hospital",
              "Sai Krupa Hospital", "Shree Clinic", "Apex Diagnostics", "Wellness Polyclinic"]
HOSP_UNSEEN = ["Jeevan Jyot Hospital", "Medanta Care Centre", "Rainbow Children's Hospital",
               "Orchid Nursing Home", "Aastha Diagnostic Lab", "Kohinoor Heart Institute",
               "Navjeevan Hospital", "PrimeLife Medical College"]
CITIES = ["Mumbai", "Pune", "Nashik", "Nagpur", "Thane", "Navi Mumbai", "Aurangabad", "Hyderabad",
          "Bengaluru", "Chennai", "Ahmedabad", "Kolkata", "Jaipur", "Lucknow", "Indore", "Kochi"]
AREAS = ["Dadar West", "Kothrud", "Andheri East", "Baner", "Viman Nagar", "Gandhinagar", "Juhu",
         "Bandra West", "Powai", "Hadapsar", "Sadashiv Peth", "Koramangala", "T Nagar", "Salt Lake",
         "Vastrapur", "Malviya Nagar", "Banjara Hills", "Jayanagar"]
BUILDINGS = ["Shanti Apartments", "Sai Residency", "Gokul Heights", "Ganesh Nagar Society",
             "Lotus Court", "Sunshine Towers", "Krishna Kunj", "Om Sai Complex", "Green Meadows",
             "Raj Mahal", "Anand Bhavan", "Silver Oak"]
ROADS = ["MG Road", "Station Road", "Lake View Road", "Park Avenue", "Hill Road", "Link Road",
         "FC Road", "Linking Road", "Tilak Road", "Nehru Marg"]

DIAGNOSES = ["Hypertension", "Type 2 Diabetes Mellitus", "Community-acquired pneumonia", "Bronchial asthma",
             "Chronic kidney disease stage 3", "Iron deficiency anaemia", "Hypothyroidism", "Migraine",
             "Dengue fever", "Typhoid fever", "Urinary tract infection", "Acute gastroenteritis",
             "Coronary artery disease", "Osteoarthritis of the knee", "Chronic obstructive pulmonary disease"]
MEDS = ["Metformin 500 mg", "Amlodipine 5 mg", "Atorvastatin 20 mg", "Pantoprazole 40 mg", "Paracetamol 650 mg",
        "Levothyroxine 50 mcg", "Azithromycin 500 mg", "Telmisartan 40 mg", "Aspirin 75 mg",
        "Ferrous sulfate 200 mg", "Salbutamol inhaler", "Cefixime 200 mg"]
LABS = [("Hemoglobin", "g/dL", "12.0-15.5", (7.0, 17.0, 1)), ("HbA1c", "%", "4.0-5.6", (5.0, 11.0, 1)),
        ("Fasting Blood Glucose", "mg/dL", "70-99", (70, 260, 0)), ("Serum Creatinine", "mg/dL", "0.6-1.2", (0.6, 3.5, 1)),
        ("Total Cholesterol", "mg/dL", "125-200", (130, 300, 0)), ("WBC Count", "/cumm", "4000-11000", (3000, 20000, 0)),
        ("Platelet Count", "/cumm", "150000-450000", (90000, 480000, 0)), ("Serum Ferritin", "ng/mL", "15-150", (4, 1400, 0)),
        ("TSH", "uIU/mL", "0.4-4.0", (0.2, 12.0, 1)), ("Vitamin D", "ng/mL", "30-100", (6, 80, 0))]

# Things that look like names, IDs or dates but are clinical content and must be kept
EPONYMS = ["Parkinson's disease", "Alzheimer's disease", "Hodgkin lymphoma", "Crohn's disease", "Addison's disease",
           "Graves' disease", "Cushing syndrome", "Down syndrome", "Wilson disease", "Bell's palsy",
           "Raynaud's phenomenon", "Hashimoto thyroiditis", "Kawasaki disease", "Marfan syndrome",
           "Guillain-Barre syndrome", "Meniere's disease", "Paget's disease", "Huntington's disease"]
EPONYM_USES = ["Foley catheter", "Glasgow Coma Scale 15", "Apgar score 9", "Holter monitoring", "Babinski sign negative",
               "Murphy's sign negative", "Mantoux test", "Pap smear", "Ryle's tube", "Hartmann's solution",
               "Ringer lactate", "Swan-Ganz catheter", "Mallampati class II", "Wells score 2", "Child-Pugh class A"]
BRANDS = ["Augmentin", "Warfarin", "Lipitor", "Crocin", "Dolo 650", "Pantop", "Glycomet", "Ecosprin", "Thyronorm",
          "Telma", "Combiflam", "Calpol", "Voveran", "Zerodol"]
TITLES = {"M": ["Mr.", "Mr", "Shri"], "F": ["Mrs.", "Ms.", "Smt.", "Miss"]}
SPECIALITIES = ["MD", "MBBS", "DM Cardiology", "MS Orthopaedics", "MD Medicine", "DNB", "MD Pathology"]


# ----------------------------------------------------------------------------- identifier makers
_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
      [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
      [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
      [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
      [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
      [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]
_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]


def verhoeff_check_digit(payload: str) -> str:
    c = 0
    for i, ch in enumerate(reversed(payload)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    return str(_INV[c])


def verhoeff_valid(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def make_aadhaar(rng: random.Random) -> str:
    payload = str(rng.randint(2, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(10))
    return payload + verhoeff_check_digit(payload)


def digits(rng, n):
    return "".join(str(rng.randint(0, 9)) for _ in range(n))


def letters(rng, n):
    return "".join(rng.choice("ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(n))


def fmt_aadhaar(rng, num):
    style = rng.choice(["spaced", "plain", "dashed"])
    s = {"spaced": f"{num[:4]} {num[4:8]} {num[8:]}", "plain": num, "dashed": f"{num[:4]}-{num[4:8]}-{num[8:]}"}[style]
    return s, f"fmt:aadhaar-{style}"


def fmt_phone(rng):
    a = rng.choice("6789") + digits(rng, 9)
    style = rng.choice(["plain", "plus91", "zero", "spaced", "landline", "dashed"])
    if style == "plain":
        return a, "fmt:phone-plain"
    if style == "plus91":
        return f"+91 {a[:5]} {a[5:]}", "fmt:phone-plus91"
    if style == "zero":
        return "0" + a, "fmt:phone-zero"
    if style == "spaced":
        return f"{a[:5]} {a[5:]}", "fmt:phone-spaced"
    if style == "dashed":
        return f"{a[:3]}-{a[3:6]}-{a[6:]}", "fmt:phone-dashed"
    return f"022-{digits(rng, 4)} {digits(rng, 4)}", "fmt:phone-landline"


def fmt_date(d: date, rng: random.Random):
    style = rng.choice(["dmy_slash", "dmy_dash", "d_mon_y", "mon_d_y", "dmy_dot", "dmy2", "iso"])
    s = {"dmy_slash": d.strftime("%d/%m/%Y"), "dmy_dash": d.strftime("%d-%m-%Y"), "d_mon_y": d.strftime("%d %b %Y"),
         "mon_d_y": d.strftime("%B %d, %Y"), "dmy_dot": d.strftime("%d.%m.%Y"), "dmy2": d.strftime("%d/%m/%y"),
         "iso": d.strftime("%Y-%m-%d")}[style]
    return s, f"fmt:date-{style}"


def make_mrn(rng, hosp_code):
    style = rng.choice(["mrn", "uhid", "ipno", "opd", "reg"])
    y = rng.randint(21, 26)
    s = {"mrn": f"MRN-{digits(rng, 6)}", "uhid": f"{hosp_code}/{2000 + y}/{digits(rng, 5)}", "ipno": f"{rng.randint(100, 9999)}/{y}",
         "opd": f"OPD-{digits(rng, 5)}", "reg": digits(rng, rng.randint(6, 8))}[style]
    return s, style


# ----------------------------------------------------------------------------- patient record
@dataclass
class Pools:
    first: list[str]
    last: list[str]
    hosp: list[str]
    unseen: bool = False


def pools_for(split: str) -> Pools:
    if split == "test_shift":
        # unseen names AND a minority of seen names, as real data would
        return Pools(FIRST_UNSEEN + FIRST_TRAIN[:12], LAST_UNSEEN + LAST_TRAIN[:8], HOSP_UNSEEN + HOSP_TRAIN[:2], True)
    return Pools(FIRST_TRAIN, LAST_TRAIN, HOSP_TRAIN)


def make_name(rng, pools):
    first, last = rng.choice(pools.first), rng.choice(pools.last)
    return first, last


def name_tags(first, last, pools, style="full"):
    """Tags describe the name words actually shown on the page for this style."""
    shown_first, shown_last = style not in ("initial", "last_title"), style != "first"
    words = ([first] if shown_first else []) + ([last] if shown_last else [])
    tags = []
    if any(w in WORD_LIKE for w in words):
        tags.append("name:word-like")
    if pools.unseen and ((shown_first and first in FIRST_UNSEEN) or (shown_last and last in LAST_UNSEEN)):
        tags.append("name:unseen")
    return tags


# ----------------------------------------------------------------------------- document builder
OCR_CONF = {"0": "O", "O": "0", "1": "l", "l": "1", "5": "S", "S": "5", "8": "B", "B": "8", "I": "l", "2": "Z"}
NOISE_P = {"none": (0, 0, 0), "light": (0.008, 0.03, 0.01), "heavy": (0.03, 0.10, 0.04)}


def add_noise(s: str, level: str, rng: random.Random) -> str:
    p_conf, p_drop, p_stray = NOISE_P[level]
    if not p_conf and not p_drop and not p_stray:
        return s
    out = []
    for ch in s:
        if ch == "\n":
            out.append(ch)
        elif ch == " " and rng.random() < p_drop:
            continue
        elif ch in OCR_CONF and rng.random() < p_conf:
            out.append(OCR_CONF[ch])
        else:
            out.append(ch)
            if ch.isalpha() and rng.random() < p_stray:
                out.append(" ")
    return "".join(out)


class B:
    """Collects (text, annotation) segments; offsets are computed on render, after noise."""

    def __init__(self, rng: random.Random, noise: str):
        self.rng, self.noise, self.parts = rng, noise, []

    def t(self, s):
        self.parts.append((s, None))
        return self

    def nl(self, n=1):
        return self.t("\n" * n)

    def g(self, s, typ, coarse, role="", tags=()):
        self.parts.append((s, ("gold", typ, coarse, role, list(tags))))
        return self

    def k(self, s, kind):
        self.parts.append((s, ("keep", kind)))
        return self

    def render(self):
        text, spans, keeps = "", [], []
        for s, ann in self.parts:
            if ann is not None and ann[0] == "gold":
                # identifiers are mangled by OCR as well; the gold text is whatever ended up on the page
                s = add_noise(s, self.noise, self.rng)
                spans.append({"start": len(text), "end": len(text) + len(s), "text": s, "type": ann[1],
                              "coarse": ann[2], "role": ann[3],
                              "tags": ann[4] + ([f"noise:{self.noise}"] if self.noise != "none" else [])})
            else:
                s = add_noise(s, self.noise, self.rng)
                if ann is not None:
                    keeps.append({"start": len(text), "end": len(text) + len(s), "text": s, "kind": ann[1]})
            text += s
        return text, spans, keeps


def person(b: B, first, last, role, pools, *, gender="M", style=None, tags_extra=()):
    rng = b.rng
    style = style or rng.choice(["full", "title", "title", "last_first", "upper", "initial", "last_title", "full"])
    tags = name_tags(first, last, pools, style) + [f"style:{style}"] + list(tags_extra)
    if role == "doctor":
        if style == "title" or style == "last_title":
            pre = rng.choice(["Dr. ", "Dr ", "DR. "])
        else:
            pre = ""
    else:
        pre = ""
    if style == "full":
        b.t(pre).g(f"{first} {last}", "PERSON", "PERSON", role, tags)
    elif style == "title":
        b.t((rng.choice(TITLES[gender]) + " ") if role != "doctor" else pre).g(f"{first} {last}", "PERSON", "PERSON", role, tags)
    elif style == "last_first":
        b.g(f"{last}, {first}", "PERSON", "PERSON", role, tags)
    elif style == "upper":
        b.t(pre).g(f"{first} {last}".upper(), "PERSON", "PERSON", role, tags)
    elif style == "first":
        b.t(pre).g(first, "PERSON", "PERSON", role, tags)
    elif style == "initial":
        b.t(pre).g(f"{first[0]}. {last}", "PERSON", "PERSON", role, tags)
    else:  # last_title
        b.t((pre if role == "doctor" else rng.choice(TITLES[gender]) + " ")).g(last, "PERSON", "PERSON", role, tags)


def make_patient(rng, pools, hosp):
    gender = rng.choice("MF")
    first, last = make_name(rng, pools)
    dob = date(rng.randint(1935, 2012), rng.randint(1, 12), rng.randint(1, 28))
    enc = date(rng.randint(2023, 2026), rng.randint(1, 12), rng.randint(1, 28))
    rel_first = rng.choice(pools.first)
    doc_first, doc_last = make_name(rng, pools)
    nurse_first, nurse_last = make_name(rng, pools)
    return {"gender": gender, "first": first, "last": last, "dob": dob, "enc": enc,
            "age": max(0, (enc - dob).days // 365), "hosp": hosp, "city": rng.choice(CITIES),
            "rel_first": rel_first, "rel_kind": rng.choice(["wife", "husband", "son", "daughter", "mother", "father", "brother"]),
            "doc": (doc_first, doc_last), "nurse": (nurse_first, nurse_last),
            "hosp_code": "".join(w[0] for w in hosp.split()[:3]).upper()}


def address(b: B, rng, city=None):
    city = city or rng.choice(CITIES)
    a, pin = rng.choice(AREAS), str(rng.randint(400000, 700000))
    style = rng.choice(["flat", "slash", "plot", "society"])
    text = {"flat": f"Flat {rng.randint(1, 900)}, {rng.choice(BUILDINGS)}, {a}, {city} - {pin}",
            "slash": f"{rng.randint(1, 99)}/{rng.randint(1, 30)}, {rng.choice(ROADS)}, {a}, {city} {pin}",
            "plot": f"Plot {rng.randint(1, 400)}, Sector {rng.randint(1, 30)}, {a}, {city}",
            "society": f"{rng.choice(BUILDINGS)}, {rng.choice(ROADS)}, {city} - {pin}"}[style]
    b.g(text, "ADDRESS", "ADDRESS", "", [f"fmt:address-{style}"])


def noise_content(b: B, rng):
    """A sentence of clinical content that must survive redaction."""
    kind = rng.choice(["eponym", "eponym", "use", "brand"])
    if kind == "eponym":
        b.t("Past history of ").k(rng.choice(EPONYMS), "eponym").t(". ")
    elif kind == "use":
        b.t("Examination: ").k(rng.choice(EPONYM_USES), "eponym-use").t(". ")
    else:
        b.t("Advised ").k(rng.choice(BRANDS), "brand").t(" as needed. ")


def lab_row(b, rng, style="colon"):
    name, unit, ref, (lo, hi, nd) = rng.choice(LABS)
    v = round(rng.uniform(lo, hi), nd) if nd else int(rng.uniform(lo, hi))
    if style == "colon":
        b.k(name, "lab").t(f": {v} {unit} (Ref: {ref})").nl()
    else:
        b.k(name, "lab").t(f"   {v}   {unit}   {ref}").nl()


# ----------------------------------------------------------------------------- note families
def f_discharge(b: B, rng, p, pools):
    b.g(p["hosp"], "ORGANIZATION", "ORG", "", ["doc:discharge"]).nl().t("DISCHARGE SUMMARY").nl(2)
    b.t("Patient Name: "); person(b, p["first"], p["last"], "patient", pools, gender=p["gender"]); b.nl()
    s, kind = make_mrn(rng, p["hosp_code"]); b.t("Medical Record No: ").g(s, "MEDICAL_RECORD_NUMBER", "ID", "", [f"fmt:mrn-{kind}"]).nl()
    s, tag = fmt_date(p["dob"], rng); b.t("Date of Birth: ").g(s, "DATE_OF_BIRTH", "DATE", "", [tag]).nl()
    b.t(f"Age/Sex: ").k(f"{p['age']} years", "age").t(f" / {p['gender']}").nl()
    b.t("Address: "); address(b, rng, p["city"]); b.nl()
    s, tag = fmt_phone(rng); b.t("Contact: ").g(s, "PHONE_NUMBER", "CONTACT", "", [tag]).nl()
    if rng.random() < 0.6:
        s, tag = fmt_aadhaar(rng, make_aadhaar(rng)); b.t(rng.choice(["Aadhaar No: ", "UID: ", "Aadhar: "])).g(s, "AADHAAR", "ID", "", [tag]).nl()
    s, tag = fmt_date(p["enc"], rng); b.t("Date of Admission: ").g(s, "DATE_ENCOUNTER", "DATE", "", [tag]).nl(2)
    b.t("Diagnosis: ").k(rng.choice(DIAGNOSES), "diagnosis").nl()
    noise_content(b, rng)
    b.t("Informant: ").t(f"{p['rel_kind']} "); person(b, p["rel_first"], p["last"], "relative", pools, style="full"); b.nl(2)
    b.t("Laboratory Results:").nl()
    for _ in range(rng.randint(2, 4)):
        lab_row(b, rng)
    b.nl().t("Medications:").nl()
    for m in rng.sample(MEDS, 3):
        b.t("- ").k(m, "medication").nl()
    b.nl().t("Treating Doctor: "); person(b, *p["doc"], "doctor", pools, style=rng.choice(["title", "full", "upper"]))
    b.t(f", {rng.choice(SPECIALITIES)}").nl()


def f_referral(b: B, rng, p, pools):
    b.g(p["hosp"], "ORGANIZATION", "ORG", "", ["doc:referral"]).nl(2)
    s, tag = fmt_date(p["enc"], rng); b.t("Date: ").g(s, "DATE_ENCOUNTER", "DATE", "", [tag]).nl(2)
    b.t("Dear "); person(b, *make_name(rng, pools), "doctor", pools, style="title"); b.t(",").nl(2)
    b.t("I am referring "); person(b, p["first"], p["last"], "patient", pools, gender=p["gender"], style="title")
    b.t(f", a ").k(f"{p['age']}-year-old", "age").t(" resident of "); b.g(p["city"], "LOCATION", "ADDRESS", "", ["fmt:city"]); b.t(", for evaluation of ")
    b.k(rng.choice(DIAGNOSES), "diagnosis").t(". ")
    noise_content(b, rng)
    b.t("The patient can be reached on "); s, tag = fmt_phone(rng); b.g(s, "PHONE_NUMBER", "CONTACT", "", [tag])
    b.t(" or via "); person(b, p["rel_first"], p["last"], "relative", pools, style="full"); b.t(f" ({p['rel_kind']}). ")
    if rng.random() < 0.5:
        email = f"{p['first'].lower()}.{p['last'].lower()}{rng.choice(['', '90', '1985', '_1'])}@{rng.choice(['gmail.com', 'rediffmail.com', 'yahoo.in', 'outlook.com'])}"
        b.t("Email: ").g(email, "EMAIL_ADDRESS", "CONTACT", "", ["fmt:email"]).t(". ")
    b.nl(2).t("Current medication: ").k(rng.choice(MEDS), "medication").t(", ").k(rng.choice(MEDS), "medication").nl(2)
    b.t("Regards,").nl(); person(b, *p["doc"], "doctor", pools, style="title"); b.nl()


def f_labreport(b: B, rng, p, pools):
    b.g(p["hosp"], "ORGANIZATION", "ORG", "", ["doc:labreport"]).t(" - PATHOLOGY REPORT").nl(2)
    b.t("Name : "); person(b, p["first"], p["last"], "patient", pools, gender=p["gender"], style=rng.choice(["upper", "full", "title"])); b.nl()
    b.t("Age/Sex : ").k(f"{p['age']}/{p['gender']}", "age").nl()
    s, kind = make_mrn(rng, p["hosp_code"]); b.t("Lab ID : ").g(s, "MEDICAL_RECORD_NUMBER", "ID", "", [f"fmt:mrn-{kind}"]).nl()
    b.t("Ref By : "); person(b, *p["doc"], "doctor", pools, style="title"); b.nl()
    s, tag = fmt_date(p["enc"], rng); b.t("Collected : ").g(s, "DATE_ENCOUNTER", "DATE", "", [tag]).nl(2)
    b.t("TEST            RESULT   UNIT   REFERENCE").nl()
    for _ in range(rng.randint(4, 7)):
        lab_row(b, rng, "table")
    b.nl().t("Technician: "); person(b, *p["nurse"], "staff", pools, style=rng.choice(["full", "initial"])); b.nl()


def f_radiology(b: B, rng, p, pools):
    b.g(p["hosp"], "ORGANIZATION", "ORG", "", ["doc:radiology"]).nl().t(rng.choice(["MRI BRAIN", "CT CHEST", "X-RAY CHEST PA VIEW", "USG ABDOMEN"])).nl(2)
    b.t("Patient: "); person(b, p["first"], p["last"], "patient", pools, gender=p["gender"]); b.t(", ").k(f"{p['age']}Y", "age").nl()
    s, kind = make_mrn(rng, p["hosp_code"]); b.t("ID: ").g(s, "MEDICAL_RECORD_NUMBER", "ID", "", [f"fmt:mrn-{kind}"]).nl()
    b.t("Referring physician: "); person(b, *p["doc"], "doctor", pools, style="title"); b.nl(2)
    b.t("Findings: ").t("No acute abnormality. ")
    noise_content(b, rng)
    b.nl().t("Impression: Unremarkable study. ")
    s, tag = fmt_date(p["enc"], rng); b.t("Reported on ").g(s, "DATE_ENCOUNTER", "DATE", "", [tag]).t(" by "); person(b, *make_name(rng, pools), "doctor", pools, style="title"); b.nl()


def f_prescription(b: B, rng, p, pools):
    b.g(p["hosp"], "ORGANIZATION", "ORG", "", ["doc:prescription"]).nl()
    person(b, *p["doc"], "doctor", pools, style="title"); b.t(f", {rng.choice(SPECIALITIES)}").nl()
    b.t("Reg. No. ").g(rng.choice(["MMC", "KMC", "TNMC", "DMC"]) + f"-{rng.randint(10000, 99999)}", "DOCTOR_REG", "ID", "", ["fmt:docreg"]).nl(2)
    b.t("Pt: "); person(b, p["first"], p["last"], "patient", pools, gender=p["gender"], style=rng.choice(["full", "upper", "initial"]))
    b.t(f" / ").k(f"{p['age']}y", "age").t(f" / {p['gender']}   Ph: "); s, tag = fmt_phone(rng); b.g(s, "PHONE_NUMBER", "CONTACT", "", [tag]).nl()
    s, tag = fmt_date(p["enc"], rng); b.t("Date: ").g(s, "DATE_ENCOUNTER", "DATE", "", [tag]).nl(2)
    b.t("Rx").nl()
    for m in rng.sample(MEDS, 3):
        b.t("Tab. ").k(m, "medication").t(rng.choice(["  1-0-1", "  0-0-1", "  1-1-1", "  SOS"])).nl()
    noise_content(b, rng)
    b.nl().t("Review after 2 wks. Adv: CBC, ").k(rng.choice(["HbA1c", "TSH", "Serum Creatinine"]), "lab").nl()


def f_nursing(b: B, rng, p, pools):
    b.t("NURSING NOTE").nl()
    s, tag = fmt_date(p["enc"], rng); b.t("Date ").g(s, "DATE_ENCOUNTER", "DATE", "", [tag]).t("  Ward: ").g(p["hosp"], "ORGANIZATION", "ORG", "", ["doc:nursing"]).nl(2)
    b.t("Pt "); person(b, p["first"], p["last"], "patient", pools, gender=p["gender"], style=rng.choice(["full", "last_title", "upper"]))
    b.t(f" {p['age']}").k("y", "age").t(f" c/o ").k(rng.choice(["fever", "cough", "breathlessness", "chest pain", "vomiting"]), "symptom").t(". ")
    b.t("BP 150/90, pulse 88, SpO2 96%. "); noise_content(b, rng)
    b.t(f"{p['rel_kind'].capitalize()} "); person(b, p["rel_first"], p["last"], "relative", pools, style="first"); b.t(" at bedside, ph "); s, tag = fmt_phone(rng); b.g(s, "PHONE_NUMBER", "CONTACT", "", [tag])
    b.t(". Informed "); person(b, *p["doc"], "doctor", pools, style="last_title"); b.t(". Handed over to "); person(b, *p["nurse"], "staff", pools, style="first"); b.t(" at 8pm.").nl()


def f_insurance(b: B, rng, p, pools):
    b.t("CASHLESS CLAIM FORM").nl(2)
    b.t("Policy No: ").g(f"{rng.choice(['POL', 'HLT', 'MED'])}-{digits(rng, 8)}", "INSURANCE_ID", "ID", "", ["fmt:policy"]).nl()
    b.t("Insured: "); person(b, p["first"], p["last"], "patient", pools, gender=p["gender"], style=rng.choice(["upper", "last_first", "full"])); b.nl()
    s, tag = fmt_aadhaar(rng, make_aadhaar(rng)); b.t("Aadhaar: ").g(s, "AADHAAR", "ID", "", [tag]).nl()
    b.t("PAN: ").g(letters(rng, 5) + digits(rng, 4) + letters(rng, 1), "PAN", "ID", "", ["fmt:pan"]).nl()
    if rng.random() < 0.5:
        d = digits(rng, 14); b.t("ABHA No: ").g(f"{d[:2]}-{d[2:6]}-{d[6:10]}-{d[10:]}", "ABHA", "ID", "", ["fmt:abha"]).nl()
    b.t("Bank A/c: ").g(digits(rng, rng.randint(10, 14)), "ACCOUNT", "ID", "", ["fmt:account"]).nl()
    b.t("Address: "); address(b, rng, p["city"]); b.nl()
    s, tag = fmt_date(p["dob"], rng); b.t("DOB: ").g(s, "DATE_OF_BIRTH", "DATE", "", [tag]).nl()
    b.t("Nominee: "); person(b, p["rel_first"], p["last"], "relative", pools, style="full"); b.t(f" ({p['rel_kind']})").nl()
    b.t("Hospital: ").g(p["hosp"], "ORGANIZATION", "ORG", "", ["doc:insurance"]).nl()
    b.t("Diagnosis: ").k(rng.choice(DIAGNOSES), "diagnosis").nl()


def f_shorthand(b: B, rng, p, pools):
    """Free-text clinic note with relationship forms (S/o, W/o) and mixed shorthand."""
    b.t("OPD NOTE  ").g(p["hosp"], "ORGANIZATION", "ORG", "", ["doc:shorthand"]).nl()
    person(b, p["first"], p["last"], "patient", pools, gender=p["gender"], style="upper")
    b.t(rng.choice([" S/o ", " W/o ", " D/o "])); person(b, p["rel_first"], p["last"], "relative", pools, style="upper")
    b.t(", ").k(f"{p['age']}yrs", "age").t(", r/o "); b.g(rng.choice(AREAS) + ", " + p["city"], "ADDRESS", "ADDRESS", "", ["fmt:area-city"]); b.nl()
    b.t("H/o ").k(rng.choice(DIAGNOSES), "diagnosis").t(". "); noise_content(b, rng)
    b.t("Cont. ").k(rng.choice(MEDS), "medication").t(". F/u after 1 month. Mob ")
    s, tag = fmt_phone(rng); b.g(s, "PHONE_NUMBER", "CONTACT", "", [tag]).t(". "); person(b, *p["doc"], "doctor", pools, style="initial"); b.nl()


TRAIN_FAMILIES = [f_discharge, f_referral, f_labreport, f_radiology]
SHIFT_FAMILIES = [f_prescription, f_nursing, f_insurance, f_shorthand]


def generate_document(rng, split: str, index: int) -> dict:
    pools = pools_for(split)
    if split == "test_shift":
        family = rng.choice(SHIFT_FAMILIES + TRAIN_FAMILIES[:2] * 1)    # mostly unseen formats
        noise = rng.choices(["none", "light", "heavy"], [0.35, 0.35, 0.30])[0]
    else:
        family = rng.choice(TRAIN_FAMILIES)
        noise = rng.choices(["none", "light", "heavy"], [0.80, 0.15, 0.05])[0]
    p = make_patient(rng, pools, rng.choice(pools.hosp))
    b = B(rng, noise)
    family(b, rng, p, pools)
    text, spans, keeps = b.render()
    return {"id": f"{split}-{index:05d}", "split": split, "family": family.__name__[2:], "noise": noise,
            "text": text, "spans": spans, "keep": keeps}


def generate_corpus(seed: int = 7, sizes: dict | None = None) -> dict[str, list[dict]]:
    sizes = {**DEFAULT_SIZES, **(sizes or {})}
    out = {}
    for si, split in enumerate(SPLITS):
        rng = random.Random(f"{seed}-{split}")
        out[split] = [generate_document(rng, split, i) for i in range(sizes[split])]
    return out


def write_corpus(corpus: dict, out_dir: str | Path) -> None:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for split, docs in corpus.items():
        (out_dir / f"{split}.jsonl").write_text(
            "\n".join(json.dumps(d, ensure_ascii=False) for d in docs) + "\n", encoding="utf-8")


def load_split(out_dir: str | Path, split: str) -> list[dict]:
    path = Path(out_dir) / f"{split}.jsonl"
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
