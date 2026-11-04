"""Radiology report explainer: words explained from a fixed glossary, nothing diagnosed or invented."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402
from scan_helpers import render_page, to_pdf  # noqa: E402

from mdp.api import create_app  # noqa: E402
from mdp.api.service import Settings  # noqa: E402
from mdp.api.users import add_user  # noqa: E402
from mdp.extraction.radiology import GLOSSARY, explain_report  # noqa: E402
from mdp.intake import ocr as ocr_mod  # noqa: E402

H = {"X-Requested-With": "mdp-web"}

XRAY = """RADIOLOGY REPORT - CHEST X-RAY PA VIEW

Patient Name: Meena Kulkarni
Medical Record Number: MRN-550123
Phone: 9876501234
Referring Doctor: Dr. Anil Joshi

Clinical history: Cough and fever for 5 days.
Findings:
There is consolidation in the right lower zone. No pleural effusion. No pneumothorax is seen.
Heart size is normal. A small calcified nodule is noted in the left upper zone.
Impression:
Right lower zone consolidation, likely infective. Clinical correlation and follow-up radiograph in 2 weeks is advised.
"""
MRI = """MRI LUMBAR SPINE
Findings: Loss of normal lumbar lordosis. L4-L5 disc bulge causing narrowing of the spinal canal.
There is no nerve root compression. No fracture. Marrow signal is normal.
Impression: Degenerative changes with L4-L5 disc bulge. Urgent clinical correlation is advised.
"""


def by_term(r):
    return {f["term"].lower(): f for f in r["findings_explained"]}


def test_modality_region_and_sections():
    r = explain_report(XRAY)
    assert r["is_radiology_report"] and r["modality"] == ["X-ray"] and r["body_region"] == ["chest"]
    assert set(r["sections"]) >= {"history", "findings", "impression"}


def test_present_and_absent_findings_are_told_apart():
    f = by_term(explain_report(XRAY))
    assert f["consolidation"]["status"] == "reported"
    assert f["pleural effusion"]["status"] == "reported absent"
    assert f["pneumothorax"]["status"] == "reported absent"
    assert "solid" in f["consolidation"]["meaning"]


def test_mri_terms_negation_and_urgent_wording():
    r = explain_report(MRI)
    assert r["modality"] == ["MRI"] and r["body_region"] == ["spine"]
    f = by_term(r)
    assert f["disc bulge"]["status"] == "reported"
    assert f["nerve root compression"]["status"] == "reported absent"
    assert f["fracture"]["status"] == "reported absent"
    assert r["urgent_words"] == ["urgent"]                 # echoed from the report, not decided by us


def test_nothing_is_added_that_the_report_does_not_say():
    r = explain_report("CT CHEST\nFindings: Lungs are clear. No focal lesion.\nImpression: Normal study.")
    assert all(x["status"] == "reported absent" for x in r["findings_explained"])
    assert "cancer" not in str(r).lower() and "tumour" not in str(r).lower()
    assert any("Normal study" in s or "clear" in s for s in r["normal_statements"]) or r["findings_explained"]


def test_advice_is_repeated_from_the_report_only():
    r = explain_report(XRAY)
    assert r["report_advice"] == ["Clinical correlation and follow-up radiograph in 2 weeks is advised."]


def test_unknown_words_stay_unexplained():
    r = explain_report("MRI BRAIN\nFindings: Zorbitrefluxion noted.\nImpression: Quixotic pattern.")
    assert r["is_radiology_report"] and r["findings_explained"] == [] and r["no_known_terms"] is True


def test_non_report_text_is_refused():
    r = explain_report("Dear team, the quarterly budget meeting is moved to Friday.")
    assert r["is_radiology_report"] is False and "picture" in r["message"]


def test_glossary_is_well_formed():
    ids = [g[0] for g in GLOSSARY]
    assert len(ids) == len(set(ids)) and len(ids) >= 40
    assert all(len(g[2]) >= 10 for g in GLOSSARY)


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    st = Settings(data_dir=tmp_path_factory.mktemp("rad"), secret="radiology-test-key", min_cell=2)
    for role in ("admin", "clinician", "analyst"):
        add_user(st.users_file, role, role, f"{role}-password")
    return st, create_app(st)


def client(env, role=None):
    c = TestClient(env[1])
    if role:
        assert c.post("/api/login", json={"username": role, "password": f"{role}-password"}, headers=H).status_code == 200
    return c


def post(c, name, data):
    return c.post("/api/radiology/explain", files={"file": (name, data)}, headers=H)


def test_api_admin_and_clinician_get_explanation_without_identifiers(env):
    for role in ("admin", "clinician"):
        r = post(client(env, role), "report.txt", XRAY.encode())
        assert r.status_code == 200, r.text
        body = r.text
        for leak in ("Meena", "Kulkarni", "9876501234", "MRN-550123", "Anil Joshi"):
            assert leak not in body, leak
        j = r.json()
        assert j["modality"] == ["X-ray"] and j["limits"] and j["source"]["read_by_ocr"] is False


def test_api_analyst_and_anonymous_are_blocked(env):
    assert post(client(env, "analyst"), "r.txt", XRAY.encode()).status_code == 403
    assert post(client(env), "r.txt", XRAY.encode()).status_code == 401


def test_api_stores_nothing_and_audits_without_text(env):
    st, _ = env
    post(client(env, "clinician"), "report.txt", XRAY.encode())
    assert not list(st.originals_dir.glob("*")) if st.originals_dir.exists() else True
    log = st.data_dir.joinpath("audit.log").read_text(encoding="utf-8")
    assert "explain_radiology" in log and "consolidation" not in log and "Meena" not in log


def test_image_only_pdf_with_no_text_is_not_interpreted(env):
    if ocr_mod.available_engine() is None:
        pytest.skip("no OCR engine")
    blank = to_pdf([render_page([])])
    r = post(client(env, "admin"), "xray_picture.pdf", blank)
    assert r.status_code == 422 and "cannot be interpreted" in r.text


@pytest.mark.skipif(ocr_mod.available_engine() is None, reason="no OCR engine installed")
def test_scanned_paper_report_is_read_and_flagged_as_scan(env):
    lines = ["RADIOLOGY REPORT - CHEST X-RAY PA VIEW", "", "Findings:",
             "There is consolidation in the right lower zone. No pleural effusion.",
             "", "Impression:", "Right lower zone consolidation."]
    r = post(client(env, "admin"), "scan.pdf", to_pdf([render_page(lines)]))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["source"]["read_by_ocr"] is True and "compare" in j["source"]["note"].lower()
    assert by_term(j)["consolidation"]["status"] == "reported"


def test_text_with_spaces_dropped_by_ocr_is_still_understood():
    r = explain_report("RADIOLOGY REPORT - MRILUMBAR SPINE\nFindings:\nL4-L5 discbulge causing narrowing of the spinalcanal.Clinicalcorrelationis advised.")
    assert r["modality"] == ["MRI"] and r["body_region"] == ["spine"]
    assert {"discbulge", "narrowing of the spinalcanal"} <= set(by_term(r))
    assert r["report_advice"] and "advised" in r["report_advice"][0]


def test_a_normal_structure_is_not_listed_as_a_finding():
    r = explain_report("MRI RIGHT KNEE\nFindings: The anterior cruciate ligament is intact. There is a tear of the medial meniscus.\nImpression: Meniscal tear.")
    f = by_term(r)
    assert f["cruciate"]["status"] == "reported normal"
    assert f["tear"]["status"] == "reported" and f["meniscus"]["status"] == "reported"


def test_loss_of_normal_is_still_a_finding():
    f = by_term(explain_report("MRI LUMBAR SPINE\nFindings: Loss of normal lumbar lordosis.\nImpression: Muscle spasm pattern."))
    assert f["loss of normal lumbar lordosis"]["status"] == "reported"
