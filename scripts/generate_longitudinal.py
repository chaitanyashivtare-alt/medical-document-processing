"""Synthetic LONGITUDINAL patients: monthly follow-up visits with changing results.

Everything produced here is FICTIONAL. Each patient gets one outpatient follow-up note per month
(same record number, name, doctor, nurse and lab technician every time) with:
  * lab values that follow a believable trajectory (improving, stable, worsening or relapse),
  * medication changes at fixed visits,
  * symptoms that ease or return with the markers,
  * follow-up observations.

The notes use the same layout the pipeline already reads, so they go through the real
intake, de-identification, extraction and record steps. A `timeline_truth.json` file records
the planted values, so tests can check that the dashboard shows what was written.

    python scripts/generate_longitudinal.py                 # one patient, 10 monthly visits
    python scripts/generate_longitudinal.py --patients 12 --visits 8 --seed 11
"""

from __future__ import annotations

import argparse
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = REPO_ROOT / "data" / "longitudinal"

FIRST_M = ["Arjun", "Rohan", "Vikram", "Nikhil", "Sahil", "Karan", "Amit"]
FIRST_F = ["Meera", "Neha", "Priya", "Sneha", "Pooja", "Tanvi", "Isha"]
LAST = ["Deshmukh", "Kulkarni", "Patil", "Joshi", "Naik", "Shinde", "Gaikwad", "Pawar"]
DOCTORS = ["Dr. Anita Joshi", "Dr. Rohit Deshmukh", "Dr. Suresh Rao", "Dr. Vikram Patil"]
NURSES = ["Meena Pawar", "Sunita More", "Anjali Desai", "Kavita Shinde"]
LAB_TECHS = ["Rahul Gaikwad", "Kiran Shinde", "Pallavi Naik"]
HOSPITAL = "Metro Health Institute"
CITIES = ["Pune", "Nashik", "Mumbai", "Nagpur"]

# marker -> (unit, ref_low, ref_high, decimals)
MARKERS = {
    "HbA1c": ("%", 4.0, 5.6, 1),
    "Fasting Blood Glucose": ("mg/dL", 70, 99, 0),
    "Total Cholesterol": ("mg/dL", 125, 200, 0),
    "LDL Cholesterol": ("mg/dL", 50, 100, 0),
    "Serum Creatinine": ("mg/dL", 0.6, 1.2, 2),
    "Hemoglobin": ("g/dL", 12.0, 15.5, 1),
    "Serum Ferritin": ("ng/mL", 20, 250, 0),
    "C-Reactive Protein": ("mg/L", 0.0, 5.0, 1),
}

# condition -> markers (start, end-of-good-control), medication plan {visit: [(drug, dose, freq)]}, symptoms
CONDITIONS = {
    "Type 2 Diabetes Mellitus": {
        "markers": {"HbA1c": (9.2, 6.6), "Fasting Blood Glucose": (186, 108)},
        "extra": ["Hypertension"],
        "meds": {1: [("Metformin", "500 mg", "twice daily")],
                 3: [("Glimepiride", "1 mg", "once daily")],
                 5: [("Atorvastatin", "10 mg", "once daily")],
                 7: [("Metformin", "1000 mg", "twice daily")]},
        "symptoms": ["fatigue", "blurred vision", "increased urinary frequency", "dizziness"],
    },
    "Hyperlipidemia": {
        "markers": {"Total Cholesterol": (268, 188), "LDL Cholesterol": (172, 96)},
        "extra": [],
        "meds": {1: [("Atorvastatin", "10 mg", "once daily")], 4: [("Atorvastatin", "20 mg", "once daily")]},
        "symptoms": ["fatigue", "chest discomfort", "headache"],
    },
    "Iron Deficiency Anemia": {
        "markers": {"Hemoglobin": (8.4, 12.6), "Serum Ferritin": (7, 55)},
        "extra": [],
        "meds": {1: [("Ferrous sulfate", "200 mg", "twice daily")], 5: [("Folic acid", "5 mg", "once daily")]},
        "symptoms": ["fatigue", "weakness", "dizziness", "palpitations"],
    },
    "Chronic Kidney Disease": {
        "markers": {"Serum Creatinine": (1.9, 1.5), "Hemoglobin": (10.2, 11.4)},
        "extra": ["Hypertension"],
        "meds": {1: [("Amlodipine", "5 mg", "once daily")], 4: [("Losartan", "50 mg", "once daily")]},
        "symptoms": ["fatigue", "leg swelling", "nausea"],
    },
}
TRAJECTORIES = ["improving", "improving", "relapse", "stable", "worsening"]


def _progress(kind: str, t: float, visit: int, n: int, rng: random.Random) -> float:
    """0 = at the starting (abnormal) value, 1 = at the target value."""
    if kind == "improving":
        base = 1 - math.exp(-3.2 * t)
    elif kind == "stable":
        base = 0.12 + 0.05 * math.sin(visit)
    elif kind == "worsening":
        base = -0.45 * t
    else:  # relapse: improves, then slips back after about two thirds of the visits
        turn = 0.62
        base = (1 - math.exp(-4.0 * t)) if t <= turn else (1 - math.exp(-4.0 * turn)) * (1 - 1.6 * (t - turn))
    return base + rng.uniform(-0.04, 0.04)


def _fmt(v: float, dec: int) -> str:
    return f"{v:.{dec}f}" if dec else str(int(round(v)))


def make_patient(rng: random.Random, idx: int, condition: str, trajectory: str, n_visits: int, start: date) -> dict:
    gender = rng.choice(["Male", "Female"])
    first = rng.choice(FIRST_M if gender == "Male" else FIRST_F)
    return {"key": f"L{idx:03d}", "first": first, "last": rng.choice(LAST), "gender": gender,
            "age": rng.randint(38, 72), "mrn": f"MRN-{880000 + idx}", "pid": f"PT-2026-{88000 + idx}",
            "phone": f"9{rng.randint(100000000, 999999999)}",
            "city": rng.choice(CITIES), "street_no": rng.randint(5, 240),
            "doctor": rng.choice(DOCTORS), "nurse": rng.choice(NURSES), "lab": rng.choice(LAB_TECHS),
            "condition": condition, "trajectory": trajectory, "n": n_visits,
            "start": start + timedelta(days=rng.randint(0, 9))}


def visit_documents(p: dict, rng: random.Random) -> tuple[list[tuple[str, str]], dict]:
    cond = CONDITIONS[p["condition"]]
    n = p["n"]
    meds: dict[str, tuple[str, str]] = {}
    docs, truth = [], {"patient_key": p["key"], "condition": p["condition"], "trajectory": p["trajectory"], "visits": []}
    prev_vals: dict[str, float] = {}
    for v in range(1, n + 1):
        visit_date = p["start"] + timedelta(days=30 * (v - 1) + rng.randint(-2, 3))
        t = (v - 1) / max(1, n - 1)
        prog = _progress(p["trajectory"], t, v, n, rng)
        for drug_plan in cond["meds"].get(v, []):
            meds[drug_plan[0]] = (drug_plan[1], drug_plan[2])
        labs = []
        for name, (start_v, good_v) in cond["markers"].items():
            _, lo, hi, dec = MARKERS[name]
            val = start_v + (good_v - start_v) * prog
            val = max(val, 0.1 if dec else 1)
            labs.append((name, round(val, dec) if dec else int(round(val))))
        # symptom burden follows how far the first marker still is from its good value
        first_name = next(iter(cond["markers"]))
        s0, g0 = cond["markers"][first_name]
        remaining = max(0.0, min(1.0, (labs[0][1] - g0) / (s0 - g0))) if s0 != g0 else 0
        n_sym = 0 if remaining < 0.15 else (1 if remaining < 0.4 else (2 if remaining < 0.75 else 3))
        syms = cond["symptoms"][:n_sym]
        complaint = (f"Review visit {v}. {'Mr.' if p['gender'] == 'Male' else 'Ms.'} {p['last']} reported "
                     + (" and ".join([", ".join(syms[:-1]), syms[-1]]) if len(syms) > 1 else syms[0])
                     + "." if syms else
                     f"Review visit {v}. {'Mr.' if p['gender'] == 'Male' else 'Ms.'} {p['last']} had no new complaints.")
        direction = ""
        if prev_vals:
            moved = [(n_, val - prev_vals[n_]) for n_, val in labs if n_ in prev_vals]
            direction = "Results are lower than last month." if moved and moved[0][1] < 0 else "Results are higher than last month."
            if moved and abs(moved[0][1]) < 1e-9:
                direction = "Results are unchanged from last month."
        advice = "Diet and exercise advice reinforced." if remaining >= 0.15 else "Patient is doing well on the current plan."
        findings = "Follow-up observation: " + " ".join(x for x in (direction, advice) if x)
        lab_lines = "\n".join(
            f"{name}: {_fmt(val, MARKERS[name][3])} {MARKERS[name][0]} (Ref: {_fmt(MARKERS[name][1], MARKERS[name][3])}-{_fmt(MARKERS[name][2], MARKERS[name][3])})"
            for name, val in labs)
        med_lines = "\n".join(f"{d} {dose} {freq}" for d, (dose, freq) in meds.items())
        dxs = "\n".join([p["condition"], *cond["extra"]])
        dob = date(visit_date.year - p["age"], 3, 15)
        text = f"""OUTPATIENT FOLLOW-UP NOTE

Patient Name: {p['first']} {p['last']}
Patient ID: {p['pid']}
Medical Record Number: {p['mrn']}
Date of Birth: {dob.strftime('%d/%m/%Y')}
Age: {p['age']}
Gender: {p['gender']}

Contact Information:
Phone: {p['phone']}
Address: {p['street_no']}, Station Road, {p['city']}

Hospital: {HOSPITAL}
Attending Physician: {p['doctor']}
Nurse: {p['nurse']}
Lab Technician: {p['lab']}

Visit Date: {visit_date.strftime('%d/%m/%Y')}

Presenting Complaint:
{complaint}

Clinical Findings:
{findings}

Diagnosis:
{dxs}

Laboratory Results:
Collection Date: {visit_date.strftime('%d/%m/%Y')}
{lab_lines}

Medications:
{med_lines}

Follow Up:
Review again in one month.
"""
        docs.append((f"visit_{v:02d}.txt", text))
        truth["visits"].append({"visit": v, "date": visit_date.isoformat(),
                                "labs": {n_: val for n_, val in labs},
                                "medications": {d: f"{dose} {freq}" for d, (dose, freq) in meds.items()}})
        prev_vals = dict(labs)
    return docs, truth


def generate(patients: int, visits: int, seed: int, out: Path) -> list[dict]:
    rng = random.Random(seed)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*"):
        if old.is_file():
            old.unlink()
    conditions = list(CONDITIONS)
    truths = []
    for i in range(1, patients + 1):
        # patient 1 is the featured case: diabetes that improves, dips and recovers is boring, so give it a relapse
        cond = "Type 2 Diabetes Mellitus" if i == 1 else conditions[(i - 1) % len(conditions)]
        traj = "relapse" if i == 1 else TRAJECTORIES[(i - 1) % len(TRAJECTORIES)]
        p = make_patient(rng, i, cond, traj, visits, date(2026, 1, 5))
        docs, truth = visit_documents(p, rng)
        for name, text in docs:
            (out / (f"patient{i:02d}_{name}" if patients > 1 else name)).write_text(text, encoding="utf-8", newline="\n")
        truth["patient_name_synthetic"] = f"{p['first']} {p['last']}"
        truths.append(truth)
    (out / "timeline_truth.json").write_text(json.dumps(truths, indent=2), encoding="utf-8")
    return truths


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--patients", type=int, default=1)
    ap.add_argument("--visits", type=int, default=10)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    a = ap.parse_args()
    t = generate(a.patients, a.visits, a.seed, a.out)
    print(f"Wrote {sum(len(x['visits']) for x in t)} notes for {len(t)} synthetic patient(s) to {a.out}")


if __name__ == "__main__":
    main()
