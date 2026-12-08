"""Cited question answering: chunking, retrieval, cite-or-abstain, faithfulness guard, API and access control."""

import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from mdp.api import create_app  # noqa: E402
from mdp.api.service import Settings  # noqa: E402
from mdp.api.users import add_user  # noqa: E402
from mdp.rag import RagIndex, answer_question, chunk_document, verify_answer  # noqa: E402
from mdp.rag.answer import ABSTAIN_TEXT, ollama_answerer  # noqa: E402
from mdp.rag.chunking import find_context_date, normalize_date  # noqa: E402
from mdp.rag.retrieval import key_terms, term_present  # noqa: E402

H = {"X-Requested-With": "mdp-web"}


def note(date, hba1c, meds="Metformin 500 mg twice daily"):
    return f"""OUTPATIENT FOLLOW-UP NOTE

Gender: Female
Age: 41
Visit Date: {date}

Diagnosis:
Type 2 Diabetes Mellitus

Laboratory Results:
Collection Date: {date}
HbA1c: {hba1c} % (Ref: 4.0-5.6)
Fasting Blood Glucose: 131 mg/dL (Ref: 70-99)

Medications:
{meds}
"""


@pytest.fixture(scope="module")
def index():
    chunks = (chunk_document("DOC-A", "PT-1", note("04/02/2026", "7.4")) +
              chunk_document("DOC-B", "PT-1", note("08/03/2026", "8.3", "Metformin 500 mg twice daily\nGlimepiride 1 mg once daily")) +
              chunk_document("DOC-C", "PT-2", note("04/02/2026", "5.1")))
    return RagIndex(chunks)


def test_chunking_by_section_with_context_date():
    cs = chunk_document("D", "P", note("04/02/2026", "7.4"))
    assert {c.section for c in cs} >= {"Header", "Diagnosis", "Laboratory Results", "Medications"}
    assert all(c.context_date == "2026-02-04" for c in cs)
    assert normalize_date("2026-02-04") == "2026-02-04" and normalize_date("04/02/26") == "2026-02-04"
    assert find_context_date("no dates here") is None


def test_key_terms_drop_generic_words_and_dates():
    assert key_terms("What was the HbA1c on 04/02/2026?") == ["hba1c"]
    assert "latest" not in key_terms("What is the latest HbA1c?")
    assert term_present("medications", {"medic"}) and not term_present("allergy", {"alert", "glucose"})


def test_cited_answer_for_the_right_visit(index):
    a = answer_question(index, "What was the HbA1c on 08/03/2026?", "PT-1")
    assert not a.abstained and "8.3" in a.text and "7.4" not in a.text
    assert a.citations and all(c["doc_id"] == "DOC-B" for c in a.citations)


def test_patient_scope_is_enforced(index):
    a = answer_question(index, "What was the HbA1c on 04/02/2026?", "PT-2")
    assert "5.1" in a.text and all(c["doc_id"] == "DOC-C" for c in a.citations)


def test_latest_question_uses_most_recent_visit(index):
    a = answer_question(index, "What is the latest HbA1c result?", "PT-1")
    assert "8.3" in a.text and "7.4" not in a.text


def test_abstains_when_records_do_not_say(index):
    for q in ("Does the patient have a penicillin allergy?", "What is the patient's blood group?",
              "What did the chest MRI show?"):
        a = answer_question(index, q, "PT-1")
        assert a.abstained and a.text == ABSTAIN_TEXT and not a.citations, q


def test_unknown_patient_gets_no_evidence(index):
    a = answer_question(index, "What was the HbA1c on 04/02/2026?", "PT-999")
    assert a.abstained


def test_faithfulness_guard_rejects_unsupported_text():
    src = {"S1": "HbA1c: 7.4 % (Ref: 4.0-5.6)"}
    assert verify_answer("HbA1c: 7.4 % [S1].", src)[0]
    assert not verify_answer("HbA1c: 7.4 %.", src)[0]                       # no citation
    assert not verify_answer("HbA1c: 9.9 % [S1].", src)[0]                  # number not in source
    assert not verify_answer("HbA1c: 7.4 % [S2].", src)[0]                  # unknown source
    assert not verify_answer("The patient should stop insulin immediately and attend hospital [S1].", src)[0]


def test_llm_answer_is_checked_and_can_be_overruled(index):
    fake = lambda reply: ollama_answerer(post=lambda url, payload: {"response": reply})
    good = answer_question(index, "What was the HbA1c on 04/02/2026?", "PT-1", answerer=fake("HbA1c: 7.4 % [S1]."))
    assert not good.abstained
    made_up = answer_question(index, "What was the HbA1c on 04/02/2026?", "PT-1",
                              answerer=fake("The HbA1c was 6.0 % which is normal [S1]."))
    assert made_up.abstained and "faithfulness" in made_up.reason
    refused = answer_question(index, "What was the HbA1c on 04/02/2026?", "PT-1", answerer=fake("INSUFFICIENT"))
    assert refused.abstained


def test_ollama_prompt_is_local_and_deterministic():
    seen = {}
    def post(url, payload):
        seen.update(url=url, payload=payload)
        return {"response": "x"}
    c = chunk_document("D", "P", note("04/02/2026", "7.4"))
    ollama_answerer(post=post)("q?", [(c[0], 1.0)])
    assert seen["url"].startswith("http://localhost") and seen["payload"]["options"]["temperature"] == 0
    assert "ONLY the numbered sources" in seen["payload"]["prompt"]


# ----------------------------------------------------------------------------- API
RAW = """OUTPATIENT FOLLOW-UP NOTE

Patient Name: Tara Mehta
Medical Record Number: MRN-620301
Age: 47
Gender: Female
Hospital: Metro Health Institute
Attending Physician: Dr. Rohit Deshmukh

Visit Date: 12/10/2026

Diagnosis:
Hypertension

Laboratory Results:
Collection Date: 12/10/2026
Hemoglobin: 9.8 g/dL (Ref: 12.0-15.5)

Medications:
Amlodipine 5 mg once daily
"""


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    st = Settings(data_dir=tmp_path_factory.mktemp("rag"), secret="rag-test-key", min_cell=2)
    for role in ("admin", "clinician", "analyst"):
        add_user(st.users_file, role, role, f"{role}-password")
    app = create_app(st)
    res = app.state.workspace.process_uploads([("tara.txt", RAW.encode())])
    assert not res["failed"], res
    return st, app, res["processed"][0]["patient_id"]


def login(env, role):
    c = TestClient(env[1])
    assert c.post("/api/login", json={"username": role, "password": f"{role}-password"}, headers=H).status_code == 200
    return c


def test_only_deidentified_text_is_stored_for_search(env):
    st = env[0]
    files = list(st.deid_text_dir.glob("DOC-*.txt"))
    assert files
    text = files[0].read_text()
    for secret in ("Tara", "Mehta", "620301", "Deshmukh"):
        assert secret not in text
    assert "Amlodipine" in text


def test_clinician_gets_cited_answer_and_it_is_audited_without_the_question(env):
    c = login(env, "clinician")
    r = c.post("/api/ask", json={"patient_id": env[2], "question": "Which medications is the patient taking?"}, headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert not body["abstained"] and "Amlodipine" in body["answer"] and body["citations"]
    log = (env[0].audit_file).read_text()
    assert "ask_records" in log and "Which medications" not in log


def test_unanswerable_question_abstains_via_api(env):
    r = login(env, "clinician").post("/api/ask", json={"patient_id": env[2], "question": "Does the patient smoke?"}, headers=H)
    assert r.json()["abstained"] is True


def test_identifiers_in_the_question_are_refused(env):
    r = login(env, "admin").post("/api/ask", json={"patient_id": env[2], "question": "What medicines does Tara Mehta take, phone 9876543210?"}, headers=H)
    assert r.status_code == 200 and r.json()["abstained"] and "identifiers" in r.json()["reason"]


def test_analyst_cannot_ask_and_anonymous_is_rejected(env):
    assert login(env, "analyst").post("/api/ask", json={"patient_id": env[2], "question": "hello there"}, headers=H).status_code == 403
    assert TestClient(env[1]).post("/api/ask", json={"patient_id": env[2], "question": "hello there"}, headers=H).status_code == 401


def test_unknown_patient_and_bad_question(env):
    c = login(env, "clinician")
    assert c.post("/api/ask", json={"patient_id": "PT-DOESNOTEXIST", "question": "anything here"}, headers=H).status_code == 404
    assert c.post("/api/ask", json={"patient_id": env[2], "question": "x" * 301}, headers=H).status_code == 422


def test_undated_question_finds_the_section_not_the_header(index):
    a = answer_question(index, "Which medications is the patient taking?", "PT-1")
    assert not a.abstained and "Metformin" in a.text
    assert all(c["section"] == "Medications" for c in a.citations)
    # two visits matched, so each line says which visit it comes from
    assert "On 2026-02-04" in a.text and "On 2026-03-08" in a.text


def test_current_question_means_latest_visit(index):
    a = answer_question(index, "What medications is the patient currently taking?", "PT-1")
    assert "Glimepiride" in a.text and "On " not in a.text
