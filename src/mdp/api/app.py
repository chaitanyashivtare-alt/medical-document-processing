"""FastAPI application: authentication, role-based endpoints, audit log, static web UI.

Roles
  admin      everything: upload, processing status, audit log, patients, analytics, exports,
             and the care-team view (patient name, doctor, nurse, lab staff)
  clinician  pseudonymous patient records, analytics, exports
  analyst    aggregate analytics only (small counts hidden); no patient-level data
Every access to patient-level data and every export is written to the audit log.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..analytics import ANALYST_ID_RE
from ..intake.errors import IntakeError
from .audit import AuditLog
from .security import LoginThrottle, hash_password, make_token, read_token, verify_password
from .service import Settings, Workspace
from .users import load_users

COOKIE = "mdp_session"
_DUMMY_HASH = hash_password("not-a-real-password")   # equalises timing for unknown users
CSRF_HEADER = ("x-requested-with", "mdp-web")
STATIC = Path(__file__).parent / "static"
MAX_FILE_BYTES = 10 * 1024 * 1024

PATIENT_ROLES = ("admin", "clinician")
ALL_ROLES = ("admin", "clinician", "analyst")
CAPABILITIES = {
    "admin": ["analytics", "progress", "patients", "export_aggregates", "export_patient_level", "upload", "processing", "audit",
              "identities", "documents", "radiology", "ask"],
    "clinician": ["analytics", "progress", "patients", "export_aggregates", "export_patient_level", "documents", "radiology", "ask"],
    "analyst": ["analytics", "progress", "export_aggregates"],
}


class AskBody(BaseModel):
    patient_id: str
    question: str


class LoginBody(BaseModel):
    username: str
    password: str


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        settings = Settings(data_dir=Path(os.environ.get("MDP_DATA_DIR", "data/output")),
                            secret=os.environ.get("MDP_PSEUDONYM_KEY", ""))
    if not settings.secret or settings.secret == "change-me":
        raise RuntimeError("Set MDP_PSEUDONYM_KEY (run `python -m mdp.cli init-env`).")

    app = FastAPI(title="Medical Document Processing", docs_url=None, redoc_url=None, openapi_url=None)
    # sessions are signed with a key derived from (not equal to) the pseudonym key
    session_key = hmac.new(settings.secret.encode(), b"mdp-session-v1", hashlib.sha256).hexdigest()
    ws = Workspace(settings)
    audit = AuditLog(settings.audit_file)
    throttle = LoginThrottle()
    app.state.workspace, app.state.audit, app.state.settings = ws, audit, settings

    # ---------------- middleware ----------------
    @app.middleware("http")
    async def protect(request: Request, call_next):
        if request.method in ("POST", "PUT", "DELETE", "PATCH") and request.url.path.startswith("/api/"):
            if request.headers.get(CSRF_HEADER[0]) != CSRF_HEADER[1]:
                return JSONResponse({"detail": "Missing X-Requested-With header."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        # the one exception: an original PDF shown in the page's own preview frame
        preview = request.url.path.endswith("/original") and "download" not in request.query_params
        response.headers["X-Frame-Options"] = "SAMEORIGIN" if preview else "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            f"frame-ancestors {chr(39)}{'self' if preview else 'none'}{chr(39)}; base-uri 'none'; form-action 'self'")
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    # ---------------- auth ----------------
    def current_user(request: Request) -> dict:
        data = read_token(request.cookies.get(COOKIE), session_key)
        user = load_users(settings.users_file).get(data["username"]) if data else None
        if not data or not user or user["role"] != data["role"]:
            raise HTTPException(401, "Sign in required.")
        return data

    def require(*roles: str):
        def dep(request: Request, user: dict = Depends(current_user)) -> dict:
            if user["role"] not in roles:
                audit.write(user["username"], user["role"], "denied", request.url.path, "forbidden")
                raise HTTPException(403, "Your role cannot open this.")
            return user
        return dep

    @app.post("/api/login")
    def login(body: LoginBody, response: Response):
        name = body.username.strip().lower()
        if throttle.is_locked(name):
            audit.write(name[:32], "-", "login", None, "locked")
            raise HTTPException(429, "Too many failed attempts. Try again in a few minutes.")
        user = load_users(settings.users_file).get(name)
        ok = verify_password(body.password, user["password_hash"] if user else _DUMMY_HASH)
        if not user or not ok:
            throttle.failure(name)
            audit.write(name[:32], "-", "login", None, "failed")
            raise HTTPException(401, "Username or password is wrong.")
        throttle.success(name)
        token = make_token(name, user["role"], session_key, settings.session_hours * 3600)
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict",
                            max_age=settings.session_hours * 3600, path="/")
        audit.write(name, user["role"], "login")
        return {"username": name, "role": user["role"], "capabilities": CAPABILITIES[user["role"]]}

    @app.post("/api/logout")
    def logout(response: Response, user: dict = Depends(current_user)):
        audit.write(user["username"], user["role"], "logout")
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    @app.get("/api/me")
    def me(user: dict = Depends(current_user)):
        return {**user, "capabilities": CAPABILITIES[user["role"]],
                "min_cell_size": settings.min_cell}

    # ---------------- aggregates (all roles) ----------------
    @app.get("/api/analytics")
    def analytics(user: dict = Depends(require(*ALL_ROLES))):
        return ws.analytics()

    # ---------------- longitudinal progress (all roles; de-identified, AN- pseudonyms) ----------------
    @app.get("/api/progress")
    def progress(user: dict = Depends(require(*ALL_ROLES))):
        p = ws.progress()
        return {k: v for k, v in p.items() if k != "details"}

    @app.get("/api/progress/{analyst_id}")
    def progress_patient(analyst_id: str, user: dict = Depends(require(*ALL_ROLES))):
        detail = ws.progress()["details"].get(analyst_id) if ANALYST_ID_RE.match(analyst_id) else None
        if detail is None:
            raise HTTPException(404, "No such patient progress record.")
        audit.write(user["username"], user["role"], "view_progress", analyst_id)
        return detail

    @app.get("/api/export/{name}")
    def export(name: str, user: dict = Depends(current_user)):
        allowed = {"analytics.xlsx": ALL_ROLES, "analytics.json": ALL_ROLES, "cohort_summary.pdf": ALL_ROLES,
                   "patients_master.csv": PATIENT_ROLES}
        if name not in allowed:
            raise HTTPException(404, "Unknown export.")
        if user["role"] not in allowed[name]:
            audit.write(user["username"], user["role"], "denied", f"export:{name}", "forbidden")
            raise HTTPException(403, "Your role cannot download this file.")
        path, media = ws.export(name)
        audit.write(user["username"], user["role"], "export", name)
        return FileResponse(path, media_type=media, filename=name)

    # ---------------- patient-level (admin, clinician) ----------------
    @app.get("/api/patients")
    def patients(q: str = Query("", max_length=80), limit: int = Query(50, ge=1, le=200),
                 offset: int = Query(0, ge=0), user: dict = Depends(require(*PATIENT_ROLES))):
        audit.write(user["username"], user["role"], "search_patients", None, detail=f"query_length={len(q)}")
        return ws.search(q, limit, offset)

    @app.get("/api/patients/{patient_id}")
    def patient(patient_id: str, user: dict = Depends(require(*PATIENT_ROLES))):
        rec = ws.patient(patient_id)
        if rec is None:
            raise HTTPException(404, "No such patient record.")
        audit.write(user["username"], user["role"], "view_patient", patient_id)
        return {**rec, "summary": ws.summary(rec)}

    # ---------------- original documents (admin, clinician) ----------------
    @app.get("/api/patients/{patient_id}/documents")
    def patient_documents(patient_id: str, user: dict = Depends(require(*PATIENT_ROLES))):
        if ws.patient(patient_id) is None:
            raise HTTPException(404, "No such patient record.")
        return {"documents": ws.documents(patient_id)}

    @app.get("/api/documents-overview")
    def documents_overview(user: dict = Depends(require(*PATIENT_ROLES))):
        return {"patients": ws.documents_overview()}

    @app.get("/api/documents/{doc_id}/original")
    def document_original(doc_id: str, download: int = Query(0), user: dict = Depends(require(*PATIENT_ROLES))):
        found = ws.original(doc_id)
        if found is None:
            raise HTTPException(404, "No such document.")
        data, meta = found
        audit.write(user["username"], user["role"], "download_document" if download else "view_document", doc_id)
        media = "application/pdf" if meta["source_type"] == "pdf" else "text/plain; charset=utf-8"
        disp = "attachment" if download else "inline"
        return Response(data, media_type=media,
                        headers={"Content-Disposition": f'{disp}; filename="{meta["filename"]}"'})

    # ---------------- admin ----------------
    @app.get("/api/patients/{patient_id}/identity")
    def patient_identity(patient_id: str, user: dict = Depends(require("admin"))):
        if ws.patient(patient_id) is None:
            raise HTTPException(404, "No such patient record.")
        audit.write(user["username"], user["role"], "view_identity", patient_id)
        return ws.identity(patient_id)

    @app.get("/api/identities")
    def identities(user: dict = Depends(require("admin"))):
        audit.write(user["username"], user["role"], "view_identities")
        return {"patients": ws.identities()}

    @app.get("/api/processing")
    def processing(user: dict = Depends(require("admin"))):
        return ws.processing(include_ids=True)

    @app.get("/api/audit")
    def audit_log(limit: int = Query(200, ge=1, le=1000), user: dict = Depends(require("admin"))):
        audit.write(user["username"], user["role"], "view_audit")
        return {"entries": audit.tail(limit)}

    @app.get("/api/audit/verify")
    def audit_verify(user: dict = Depends(require("admin"))):
        return audit.verify()

    @app.post("/api/documents")
    def upload(files: list[UploadFile] = File(...), user: dict = Depends(require("admin"))):
        data = []
        for f in files:
            raw = f.file.read(MAX_FILE_BYTES + 1)
            data.append((f.filename or "upload", raw))
        try:
            result = ws.process_uploads(data)
        except RuntimeError as err:
            raise HTTPException(409, str(err))
        audit.write(user["username"], user["role"], "upload", None,
                    detail=f"processed={len(result['processed'])} failed={len(result['failed'])}")
        return result

    @app.post("/api/ask")
    def ask(body: AskBody, user: dict = Depends(require(*PATIENT_ROLES))):
        q = body.question.strip()
        if not 3 <= len(q) <= 300:
            raise HTTPException(422, "Questions must be 3 to 300 characters.")
        try:
            out = ws.ask(body.patient_id, q)
        except KeyError:
            raise HTTPException(404, "No such patient record.")
        # the question itself is never written to the log (it may contain whatever the user typed)
        audit.write(user["username"], user["role"], "ask_records", body.patient_id,
                    detail=f"query_length={len(q)} abstained={out['abstained']} citations={len(out['citations'])}")
        return out

    @app.post("/api/radiology/explain")
    def radiology_explain(file: UploadFile = File(...), user: dict = Depends(require(*PATIENT_ROLES))):
        raw = file.file.read(MAX_FILE_BYTES + 1)
        try:
            result = ws.explain_radiology(file.filename or "upload", raw)
        except IntakeError as err:
            audit.write(user["username"], user["role"], "explain_radiology", None, outcome="denied", detail=err.code.value)
            msg = err.message
            if err.code.value == "NEEDS_OCR":
                msg = ("No readable text was found. If this is a picture of an X-ray or MRI rather than the "
                       "written report, the image itself cannot be interpreted here. Upload the radiologist's "
                       "written report (PDF or text).")
            raise HTTPException(422, f"{err.code.value}: {msg}")
        audit.write(user["username"], user["role"], "explain_radiology", None,
                    detail=f"modality={','.join(result.get('modality', [])) or 'none'} read_by_ocr={result['source']['read_by_ocr']}")
        return result

    # ---------------- web UI ----------------
    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
