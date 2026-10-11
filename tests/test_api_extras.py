"""Stage 6 additions: audit hash chain, session-key separation, PDF export, role limits."""

import hashlib
import hmac
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from mdp.api.audit import AuditLog  # noqa: E402
from mdp.api.security import make_token  # noqa: E402
from test_api import H, KEY, client_for, env  # noqa: E402,F401  (reuse the fixtures)


def test_audit_chain_verifies_and_detects_edits(tmp_path):
    log = AuditLog(tmp_path / "a.log")
    for i in range(4):
        log.write("u", "admin", "view_patient", f"PT-{i}")
    assert log.verify() == {"ok": True, "checked": 4, "legacy_entries": 0, "first_bad_line": None}
    lines = (tmp_path / "a.log").read_text(encoding="utf-8").splitlines()
    forged = json.loads(lines[1]); forged["target"] = "PT-OTHER"
    lines[1] = json.dumps(forged)
    (tmp_path / "a.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert log.verify()["ok"] is False and log.verify()["first_bad_line"] == 2


def test_audit_detects_deleted_entry_and_ignores_legacy_lines(tmp_path):
    p = tmp_path / "a.log"
    p.write_text(json.dumps({"time": "t", "user": "old", "role": "admin", "action": "login"}) + "\n",
                 encoding="utf-8")                                   # written before chaining existed
    log = AuditLog(p)
    for i in range(3):
        log.write("u", "admin", "export", f"f{i}")
    assert log.verify()["ok"] and log.verify()["legacy_entries"] == 1
    lines = p.read_text(encoding="utf-8").splitlines()
    del lines[2]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert log.verify()["ok"] is False


def test_tail_hides_hash_fields(tmp_path):
    log = AuditLog(tmp_path / "a.log")
    log.write("u", "admin", "login")
    assert set(log.tail()[0]) == {"time", "user", "role", "action", "target", "outcome"}


def test_cookie_signed_with_the_raw_pseudonym_key_is_rejected(env):
    c = client_for(env)
    forged = make_token("admin", "admin", KEY, 3600)       # signed with the pseudonym key itself
    c.cookies.set("mdp_session", forged)
    assert c.get("/api/analytics").status_code == 401


def test_audit_verify_endpoint_is_admin_only(env):
    assert client_for(env, "admin").get("/api/audit/verify").json()["ok"] is True
    assert client_for(env, "clinician").get("/api/audit/verify").status_code == 403
    assert client_for(env, "analyst").get("/api/audit/verify").status_code == 403


def test_pdf_summary_is_available_to_every_role_and_audited(env):
    for role in ("admin", "clinician", "analyst"):
        r = client_for(env, role).get("/api/export/cohort_summary.pdf")
        assert r.status_code == 200 and r.content.startswith(b"%PDF")
    c = client_for(env, "analyst")
    assert any(e["action"] == "export" and e["target"] == "cohort_summary.pdf"
               for e in c.app.state.audit.tail())


def test_analyst_cannot_reach_patient_level_data(env):
    c = client_for(env, "analyst")
    assert c.get("/api/patients").status_code == 403
    assert c.get("/api/export/patients_master.csv").status_code == 403
    body = c.get("/api/analytics").text
    assert "PT-" not in body                                  # aggregates carry no patient IDs
