"""Original documents: encrypted at rest, served only to admin and clinician, every access audited."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from mdp.api import create_app  # noqa: E402
from mdp.api.service import Settings  # noqa: E402
from mdp.api.users import add_user  # noqa: E402
from mdp.records import OriginalStore, classify_document  # noqa: E402

H = {"X-Requested-With": "mdp-web"}
KEY = "originals-test-key"

LAB = """LABORATORY REPORT

Patient Name: Tara Mehta
Medical Record Number: MRN-620301
Age: 47
Gender: Female
Hospital: Metro Health Institute
Attending Physician: Dr. Rohit Deshmukh

Collection Date: 12/10/2026

Laboratory Results:
Hemoglobin: 9.8 g/dL (Ref: 12.0-15.5)
"""
NOTE = LAB.replace("LABORATORY REPORT", "OUTPATIENT FOLLOW-UP NOTE").replace("12/10/2026", "12/11/2026")


def test_classify_document():
    assert classify_document("LABORATORY REPORT\nx") == "Laboratory report"
    assert classify_document("MEDICAL DISCHARGE SUMMARY") == "Discharge summary"
    assert classify_document("OUTPATIENT FOLLOW-UP NOTE") == "Follow-up note"
    assert classify_document("Prescription\nTab X") == "Prescription"
    assert classify_document("Something else entirely") == "Medical report"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    data = tmp_path_factory.mktemp("orig")
    st = Settings(data_dir=data, secret=KEY, min_cell=2)
    for role in ("admin", "clinician", "analyst"):
        add_user(st.users_file, role, role, f"{role}-password")
    app = create_app(st)
    res = app.state.workspace.process_uploads([("tara_mehta_lab.txt", LAB.encode()), ("note.txt", NOTE.encode())])
    assert not res["failed"], res
    return st, app, res


def client(env, role):
    c = TestClient(env[1])
    assert c.post("/api/login", json={"username": role, "password": f"{role}-password"}, headers=H).status_code == 200
    return c


def test_files_on_disk_are_encrypted(env):
    st, _, _ = env
    blobs = list(st.originals_dir.glob("*.enc"))
    assert len(blobs) == 3                               # two documents + the index
    for b in blobs:
        raw = b.read_bytes()
        assert b"Tara" not in raw and b"Mehta" not in raw and b"LABORATORY" not in raw
    with pytest.raises(RuntimeError):
        OriginalStore(st.originals_dir, "a-different-secret").for_patient("PT-000000000000")


def test_admin_and_clinician_read_the_original_and_it_is_audited(env):
    pid = env[2]["processed"][0]["patient_id"]
    for role in ("admin", "clinician"):
        c = client(env, role)
        docs = c.get(f"/api/patients/{pid}/documents").json()["documents"]
        assert len(docs) == 2 and {d["category"] for d in docs} == {"Laboratory report", "Follow-up note"}
        lab = next(d for d in docs if d["category"] == "Laboratory report")
        assert lab["filename"] == "tara_mehta_lab.txt"
        r = c.get(f"/api/documents/{lab['document_id']}/original")
        assert r.status_code == 200 and r.content == LAB.encode()      # the real report, with the name
        assert "inline" in r.headers["content-disposition"]
        d = c.get(f"/api/documents/{lab['document_id']}/original?download=1")
        assert d.status_code == 200 and "attachment" in d.headers["content-disposition"]
        assert d.headers["x-frame-options"] == "DENY"                  # only the inline view may be framed
        assert r.headers["x-frame-options"] == "SAMEORIGIN"
        actions = [e["action"] for e in c.app.state.audit.tail(10)]
        assert "view_document" in actions and "download_document" in actions
    overview = client(env, "admin").get("/api/documents-overview").json()["patients"]
    assert overview[pid]["count"] == 2


def test_analyst_and_anonymous_cannot_read_originals(env):
    pid = env[2]["processed"][0]["patient_id"]
    doc = env[2]["processed"][0]["document_id"]
    c = client(env, "analyst")
    for path in (f"/api/patients/{pid}/documents", "/api/documents-overview", f"/api/documents/{doc}/original"):
        assert c.get(path).status_code == 403
    assert "documents" not in c.get("/api/me").json()["capabilities"]
    assert TestClient(env[1]).get(f"/api/documents/{doc}/original").status_code == 401


def test_bad_ids_and_duplicates(env):
    c = client(env, "admin")
    assert c.get("/api/documents/DOC-NOPE/original").status_code == 404
    assert c.get("/api/documents/DOC-000000000000/original").status_code == 404
    res = env[1].state.workspace.process_uploads([("again.txt", LAB.encode())])
    assert res["processed"] == [] and res["failed"][0]["code"] == "DUPLICATE_DOCUMENT"
