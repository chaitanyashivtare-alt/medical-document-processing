"""Administrator-only care-team view: capture, separation from de-identified data, access control."""

import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from mdp.api import create_app  # noqa: E402
from mdp.api.service import Settings  # noqa: E402
from mdp.api.users import add_user  # noqa: E402
from mdp.records import extract_care_team  # noqa: E402

H = {"X-Requested-With": "mdp-web"}
KEY = "care-team-test-key"

DOC_A = """MEDICAL DISCHARGE SUMMARY

Patient Name: Sanjay Kulkarni
Medical Record Number: MRN-710201
Age: 65
Gender: Male
Hospital: Sunrise Heart Institute
Attending Physician: Dr. Anita Joshi
Nurse: Meena Pawar
Lab Technician: Rahul Gaikwad

Admission Date: 02/09/2026
Discharge Date: 08/09/2026

Presenting Complaint:
Mr. Kulkarni presented with chest pain.

Diagnosis:
Hypertension
"""
DOC_B = DOC_A.replace("Meena Pawar", "Sunita More").replace("08/09/2026", "09/09/2026")
DOC_NO_TEAM = """MEDICAL DISCHARGE SUMMARY

Patient Name: Imran Qureshi
Medical Record Number: MRN-710202
Age: 44
Gender: Male

Presenting Complaint:
The patient presented with headache.

Diagnosis:
Migraine
"""
NAMES = ["Sanjay", "Kulkarni", "Anita Joshi", "Meena", "Pawar", "Rahul", "Gaikwad", "Sunita", "Imran", "Qureshi"]


def test_extract_care_team_reads_labelled_lines_only():
    t = extract_care_team(DOC_A)
    assert t == {"patient_name": "Sanjay Kulkarni", "doctors": ["Dr. Anita Joshi"],
                 "nurses": ["Meena Pawar"], "lab_staff": ["Rahul Gaikwad"]}
    assert extract_care_team("no labelled lines here") == \
        {"patient_name": None, "doctors": [], "nurses": [], "lab_staff": []}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    data = tmp_path_factory.mktemp("care")
    st = Settings(data_dir=data, secret=KEY, min_cell=2, date_policy="redact")
    for role in ("admin", "clinician", "analyst"):
        add_user(st.users_file, role, role, f"{role}-password")
    app = create_app(st)
    res = app.state.workspace.process_uploads([("a.txt", DOC_A.encode()), ("b.txt", DOC_B.encode()),
                                               ("c.txt", DOC_NO_TEAM.encode())])
    assert not res["failed"], res
    return st, app


def client(env, role):
    c = TestClient(env[1])
    r = c.post("/api/login", json={"username": role, "password": f"{role}-password"}, headers=H)
    assert r.status_code == 200
    return c


def test_names_are_removed_from_the_text_including_nurse_and_lab_staff(env):
    st, _ = env
    for f in (st.items_dir).glob("DOC-*.json"):
        blob = f.read_text(encoding="utf-8")
        for n in NAMES:
            assert n not in blob, (n, f.name)


def test_names_exist_only_in_the_vault_file(env):
    st, _ = env
    assert st.vault_file.is_file()
    for folder in (st.patients_dir, st.items_dir):
        for f in folder.glob("*.json"):
            assert not any(n in f.read_text(encoding="utf-8") for n in NAMES), f
    c = client(env, "admin")
    for path in ("/api/analytics", "/api/processing"):
        assert not any(n in json.dumps(c.get(path).json()) for n in NAMES)
    csv = c.get("/api/export/patients_master.csv").text
    assert not any(n in csv for n in NAMES)


def test_admin_sees_care_team_and_the_view_is_audited(env):
    c = client(env, "admin")
    rows = c.get("/api/patients?limit=50").json()["items"]
    linked = [r for r in rows if r["document_count"] == 2][0]
    ident = c.get(f"/api/patients/{linked['patient_id']}/identity").json()
    assert ident["available"] and ident["patient_name"] == "Sanjay Kulkarni"
    assert ident["doctors"] == ["Dr. Anita Joshi"]
    assert ident["nurses"] == ["Meena Pawar", "Sunita More"]      # two documents, two nurses
    assert ident["lab_staff"] == ["Rahul Gaikwad"] and len(ident["documents"]) == 2
    overview = c.get("/api/identities").json()["patients"]
    assert overview[linked["patient_id"]]["patient_name"] == "Sanjay Kulkarni"
    actions = [e["action"] for e in c.app.state.audit.tail(20)]
    assert "view_identity" in actions and "view_identities" in actions
    assert c.app.state.audit.verify()["ok"]


def test_missing_roles_stay_empty(env):
    c = client(env, "admin")
    rows = c.get("/api/patients?limit=50").json()["items"]
    single = [r for r in rows if r["document_count"] == 1][0]
    ident = c.get(f"/api/patients/{single['patient_id']}/identity").json()
    assert ident["patient_name"] == "Imran Qureshi"
    assert ident["doctors"] == [] and ident["nurses"] == [] and ident["lab_staff"] == []


def test_only_admin_can_read_identities(env):
    pid = client(env, "admin").get("/api/patients?limit=1").json()["items"][0]["patient_id"]
    for role in ("clinician", "analyst"):
        c = client(env, role)
        assert c.get(f"/api/patients/{pid}/identity").status_code == 403
        assert c.get("/api/identities").status_code == 403
        assert "identities" not in c.get("/api/me").json()["capabilities"]
    assert client(env, "admin").get("/api/patients/PT-000000000000/identity").status_code == 404
    assert TestClient(env[1]).get(f"/api/patients/{pid}/identity").status_code == 401
