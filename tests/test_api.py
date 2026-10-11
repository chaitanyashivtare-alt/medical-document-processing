"""Stage 6 tests: auth, role permissions, audit log, upload, security headers."""

import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from mdp.api import create_app  # noqa: E402
from mdp.api.security import (LoginThrottle, hash_password, make_token, read_token,  # noqa: E402
                              verify_password)
from mdp.api.service import Settings  # noqa: E402
from mdp.api.users import add_user  # noqa: E402

H = {"X-Requested-With": "mdp-web"}
KEY = "api-test-key"


# ---------------- security primitives ----------------

def test_password_hash_roundtrip_and_salting():
    a, b = hash_password("correct horse", rounds=1000), hash_password("correct horse", rounds=1000)
    assert a != b and verify_password("correct horse", a) and not verify_password("wrong", a)
    assert not verify_password("x", "garbage")


def test_token_signature_expiry_and_tamper():
    t = make_token("u", "admin", "s", 60, now=1000)
    assert read_token(t, "s", now=1010) == {"username": "u", "role": "admin"}
    assert read_token(t, "s", now=2000) is None            # expired
    assert read_token(t, "other", now=1010) is None        # wrong key
    payload, sig = t.split(".")
    assert read_token(payload[:-2] + "xx." + sig, "s", now=1010) is None
    assert read_token(None, "s") is None


def test_login_throttle_locks_and_resets():
    th = LoginThrottle(max_failures=3, lock_seconds=60)
    for _ in range(3):
        th.failure("u", now=100)
    assert th.is_locked("u", now=110) and not th.is_locked("u", now=200)
    th.success("u")
    assert not th.is_locked("u", now=110)


# ---------------- app ----------------

@pytest.fixture(scope="module")
def env(synthetic, tmp_path_factory):
    from mdp.ingestion import ingest_directory
    from mdp.pii import Deidentifier
    from mdp.pipeline import build_records_batch
    out, records = synthetic
    data = tmp_path_factory.mktemp("data")
    src = tmp_path_factory.mktemp("src")
    for r in records[:30]:
        (src / r["filename"]).write_text((out / "documents" / r["filename"]).read_text(encoding="utf-8"),
                                         encoding="utf-8")
    build_records_batch(ingest_directory(src), Deidentifier(date_policy="shift", ner_hints=False, key=KEY),
                        data / "patients", key=KEY)
    st = Settings(data_dir=data, secret=KEY, min_cell=2)
    for role in ("admin", "clinician", "analyst"):
        add_user(st.users_file, role, role, f"{role}-password")
    return st, records, out


def client_for(env, role=None):
    st, _, _ = env
    c = TestClient(create_app(st))
    if role:
        r = c.post("/api/login", json={"username": role, "password": f"{role}-password"}, headers=H)
        assert r.status_code == 200, r.text
    return c


def test_requires_secret_key(tmp_path, monkeypatch):
    monkeypatch.delenv("MDP_PSEUDONYM_KEY", raising=False)
    with pytest.raises(RuntimeError):
        create_app(Settings(data_dir=tmp_path, secret=""))


def test_unauthenticated_and_csrf(env):
    c = client_for(env)
    assert c.get("/api/analytics").status_code == 401
    assert c.get("/api/patients").status_code == 401
    r = c.post("/api/login", json={"username": "admin", "password": "admin-password"})  # no CSRF header
    assert r.status_code == 403


def test_bad_login_is_generic_and_audited(env):
    c = client_for(env)
    r = c.post("/api/login", json={"username": "admin", "password": "nope"}, headers=H)
    assert r.status_code == 401 and "wrong" in r.json()["detail"]
    r2 = c.post("/api/login", json={"username": "ghost", "password": "nope"}, headers=H)
    assert r.json() == r2.json()                              # no user enumeration
    assert any(e["outcome"] == "failed" for e in c.app.state.audit.tail())


def test_security_headers(env):
    r = client_for(env).get("/")
    assert r.status_code == 200
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_role_matrix(env):
    expect = {  # path -> {role: status}
        "/api/analytics": {"admin": 200, "clinician": 200, "analyst": 200},
        "/api/patients": {"admin": 200, "clinician": 200, "analyst": 403},
        "/api/processing": {"admin": 200, "clinician": 403, "analyst": 403},
        "/api/audit": {"admin": 200, "clinician": 403, "analyst": 403},
        "/api/export/analytics.xlsx": {"admin": 200, "clinician": 200, "analyst": 200},
        "/api/export/patients_master.csv": {"admin": 200, "clinician": 200, "analyst": 403},
    }
    for role in ("admin", "clinician", "analyst"):
        c = client_for(env, role)
        for path, rules in expect.items():
            assert c.get(path).status_code == rules[role], (role, path)


def test_analyst_never_receives_patient_level_data(env):
    c = client_for(env, "analyst")
    blob = json.dumps(c.get("/api/analytics").json())
    assert "PT-" not in blob and "DOC-" not in blob
    assert c.get("/api/patients/PT-000000000000").status_code == 403


def test_patient_detail_audited_and_validated(env):
    c = client_for(env, "clinician")
    pid = c.get("/api/patients?limit=1").json()["items"][0]["patient_id"]
    r = c.get(f"/api/patients/{pid}")
    assert r.status_code == 200 and r.json()["summary"]["patient_id"] == pid
    assert c.get("/api/patients/../../etc/passwd").status_code in (404, 405)
    assert c.get("/api/patients/PT-ZZZ").status_code == 404
    entries = client_for(env, "admin").get("/api/audit").json()["entries"]
    assert any(e["action"] == "view_patient" and e["target"] == pid and e["user"] == "clinician" for e in entries)


def test_patient_search(env):
    c = client_for(env, "clinician")
    total = c.get("/api/patients").json()["total"]
    assert total > 0
    first = c.get("/api/patients?limit=1").json()["items"][0]
    dx = first["diagnoses"][0] if first["diagnoses"] else None
    if dx:
        hits = c.get("/api/patients", params={"q": dx}).json()
        assert 0 < hits["total"] <= total
    assert c.get("/api/patients", params={"q": "zzzz-no-such"}).json()["total"] == 0


def test_audit_log_has_no_search_text(env):
    c = client_for(env, "clinician")
    c.get("/api/patients", params={"q": "secret-name-xyz"})
    log = json.dumps(client_for(env, "admin").get("/api/audit").json())
    assert "secret-name-xyz" not in log


def test_export_files_open(env):
    c = client_for(env, "analyst")
    r = c.get("/api/export/analytics.xlsx")
    assert r.content[:2] == b"PK"
    assert c.get("/api/export/unknown.exe").status_code == 404


def test_upload_pipeline_and_error_isolation(env):
    st, records, out = env
    c = client_for(env, "admin")
    before = c.get("/api/processing").json()["documents_processed"]
    new = (out / "documents" / records[150]["filename"]).read_bytes()
    r = c.post("/api/documents", headers=H, files=[
        ("files", ("a.txt", new, "text/plain")),
        ("files", ("bad.exe", b"MZ", "application/octet-stream")),
        ("files", ("empty.txt", b"", "text/plain"))])
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["processed"]) == 1 and {f["code"] for f in body["failed"]} == {"UNSUPPORTED_TYPE", "EMPTY_FILE"}
    assert "a.txt" not in json.dumps(body)                      # no file names echoed
    assert c.get("/api/processing").json()["documents_processed"] == before + 1
    assert client_for(env, "clinician").post("/api/documents", headers=H,
                                             files=[("files", ("a.txt", new, "text/plain"))]).status_code == 403


def test_logout_ends_session(env):
    c = client_for(env, "analyst")
    assert c.post("/api/logout", headers=H).status_code == 200
    assert c.get("/api/analytics").status_code == 401


def test_lockout_after_repeated_failures(env):
    c = client_for(env)
    for _ in range(5):
        c.post("/api/login", json={"username": "lockme", "password": "x"}, headers=H)
    assert c.post("/api/login", json={"username": "lockme", "password": "x"}, headers=H).status_code == 429
