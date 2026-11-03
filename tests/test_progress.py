"""Analyst longitudinal progress: correct against planted values, and free of identifiers."""

import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from mdp.analytics.progress import analyst_id, assess, build_progress  # noqa: E402
from mdp.api import create_app  # noqa: E402
from mdp.api.service import Settings  # noqa: E402
from mdp.api.users import add_user  # noqa: E402

H = {"X-Requested-With": "mdp-web"}
KEY = "progress-test-key"
GEN = Path(__file__).resolve().parents[1] / "scripts" / "generate_longitudinal.py"


def _generator():
    spec = importlib.util.spec_from_file_location("genlong", GEN)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["genlong"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_assessment_uses_the_printed_range_only():
    rng = {"low": 4.0, "high": 5.6}
    pts = lambda *v: [{"value": x} for x in v]  # noqa: E731
    assert assess(pts(9.2, 6.0), rng) == "improving"
    assert assess(pts(9.2, 5.5), rng) == "improving"          # moved into the range
    assert assess(pts(5.0, 9.0), rng) == "worsening"          # moved out of it
    assert assess(pts(9.0, 9.1), rng) == "stable"
    assert assess(pts(4.5, 5.0), rng) == "stable"             # inside both times
    assert assess(pts(9.2, 6.0), None) == "unclear"           # no printed range: no direction claimed
    assert assess(pts(9.2), rng) == "unclear"


def _rec(pid, cond, g="male", dates=("2025-01-01", "2025-01-31", "2025-03-02"), vals=(9.0, 8.0, 7.0)):
    docs = [f"DOC-{i}" for i in range(len(dates))]
    return {"patient_id": pid, "demographics": {"gender": {"value": g}, "age_by_document": [{"age_years": 50}]},
            "encounters": [{"document_id": d, "admission_date": dt} for d, dt in zip(docs, dates)],
            "diagnoses": [{"name": cond, "document_ids": docs, "certainty": "stated"}],
            "symptoms": [], "medications": [],
            "lab_results": [{"document_id": d, "test": "HbA1c", "value": v, "unit": "%",
                             "reference_range": {"low": 4.0, "high": 5.6}} for d, v in zip(docs, vals)]}


def test_days_pseudonyms_and_suppression():
    recs = [_rec(f"PT-{i:012X}", "Diabetes") for i in range(5)] + [_rec("PT-00000000AAAA", "Rare Disease")]
    out = build_progress(recs, secret="s", min_cell=5)
    rows = {r["analyst_id"]: r for r in out["patients"]}
    assert analyst_id("PT-000000000000", "s") in rows and analyst_id("PT-000000000000", "other") not in rows
    rare = rows[analyst_id("PT-00000000AAAA", "s")]
    assert rare["condition"] == "Other conditions"           # fewer than 5 share it
    d = out["details"][analyst_id("PT-000000000000", "s")]
    assert [v["day"] for v in d["visits"]] == [0, 30, 60]
    assert [v["days_before_latest"] for v in d["visits"]] == [60, 30, 0]
    assert d["markers"][0]["assessment"] == "improving" and d["overall"] == "improving"
    blob = json.dumps(out)
    assert "PT-0000" not in blob and "DOC-" not in blob and "2025-" not in blob
    assert out["cohort_trends"][0]["points"][0] == {"visit": 1, "mean": 9.0, "patients": 6}
    # a single patient is never averaged
    assert build_progress([recs[0]], secret="s", min_cell=5)["cohort_trends"] == []


def test_visits_without_dates_are_skipped_not_guessed():
    r = _rec("PT-0000000000AB", "X", dates=(None, None, None))
    out = build_progress([r], secret="s")
    assert out["patients"] == [] and out["patients_skipped"] == 1


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    gen = _generator()
    src = tmp_path_factory.mktemp("long")
    truths = gen.generate(patients=8, visits=4, seed=5, out=src)
    data = tmp_path_factory.mktemp("lgdata")
    st = Settings(data_dir=data, secret=KEY, min_cell=2)
    for role in ("admin", "clinician", "analyst"):
        add_user(st.users_file, role, role, f"{role}-password")
    app = create_app(st)
    files = [(p.name, p.read_bytes()) for p in sorted(src.glob("*.txt"))]
    for i in range(0, len(files), 20):
        res = app.state.workspace.process_uploads(files[i:i + 20])
        assert not res["failed"], res
    return st, app, truths


def client(env, role):
    c = TestClient(env[1])
    assert c.post("/api/login", json={"username": role, "password": f"{role}-password"}, headers=H).status_code == 200
    return c


def test_dashboard_values_equal_the_planted_values(env):
    c = client(env, "analyst")
    listing = c.get("/api/progress").json()
    assert len(listing["patients"]) == 8
    shown, planted = set(), set()
    for row in listing["patients"]:
        d = c.get(f"/api/progress/{row['analyst_id']}").json()
        shown.add((tuple(v["day"] for v in d["visits"]),
                   tuple(tuple(sorted((x["test"], x["value"]) for x in v["labs"])) for v in d["visits"])))
    for t in env[2]:
        dates = [date.fromisoformat(v["date"]) for v in t["visits"]]
        planted.add((tuple((x - dates[0]).days for x in dates),
                     tuple(tuple(sorted(v["labs"].items())) for v in t["visits"])))
    assert shown == planted            # what the analyst sees is exactly what was written in the notes


def test_analyst_progress_has_no_identifiers(env):
    st, _, truths = env
    c = client(env, "analyst")
    blob = json.dumps(c.get("/api/progress").json())
    for row in c.get("/api/progress").json()["patients"]:
        blob += json.dumps(c.get(f"/api/progress/{row['analyst_id']}").json())
    names = {t["patient_name_synthetic"] for t in truths}
    first_last = {p for n in names for p in n.split()}
    assert not any(n in blob for n in first_last)
    for bad in ("PT-", "PTU-", "DOC-", "2025-", "2026-", "MRN", "Station Road"):
        assert bad not in blob, bad
    assert c.get("/api/progress/AN-000000000000").status_code == 404
    assert c.get("/api/progress/not-an-id").status_code == 404
    assert c.get("/api/patients").status_code == 403           # still no patient-level records for analysts
    assert any(e["action"] == "view_progress" for e in c.app.state.audit.tail(50))


def test_roles_and_anonymous(env):
    assert TestClient(env[1]).get("/api/progress").status_code == 401
    for role in ("admin", "clinician", "analyst"):
        assert client(env, role).get("/api/progress").status_code == 200
