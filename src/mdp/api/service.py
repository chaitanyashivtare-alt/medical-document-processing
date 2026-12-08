"""Workspace: the API's view of the data folder (patients, document items, exports)."""

from __future__ import annotations

import json
import re
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ..analytics import build_progress, compute_analytics
from ..analytics.compute import patient_age_group
from ..analytics.export import export_all
from ..intake import IntakeError
from ..records import IdentityVault, OriginalStore

PATIENT_ID_RE = re.compile(r"^PTU?-[0-9A-F]{12}$")
MAX_UPLOAD_FILES = 20


@dataclass
class Settings:
    data_dir: Path = Path("data/output")
    min_cell: int = 5
    date_policy: str = "shift"
    session_hours: int = 8
    secret: str = ""            # session-signing and pseudonym key (MDP_PSEUDONYM_KEY)

    @property
    def patients_dir(self) -> Path: return self.data_dir / "patients"
    @property
    def items_dir(self) -> Path: return self.data_dir / "doc_items"
    @property
    def export_dir(self) -> Path: return self.data_dir / "analytics"
    @property
    def users_file(self) -> Path: return self.data_dir / "users.json"
    @property
    def audit_file(self) -> Path: return self.data_dir / "audit.log"
    @property
    def vault_file(self) -> Path: return self.data_dir / "identity_vault.json"
    @property
    def originals_dir(self) -> Path: return self.data_dir / "originals"
    @property
    def deid_text_dir(self) -> Path: return self.data_dir / "deid_text"


class Workspace:
    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self._cache: tuple | None = None
        self._records: list[dict] = []
        self._deid = None
        self._rag: tuple | None = None
        self._lock = threading.Lock()
        self.vault = IdentityVault(settings.vault_file)
        self.store = OriginalStore(settings.originals_dir, settings.secret)

    # ---------------- reading ----------------
    def records(self) -> list[dict]:
        files = sorted(self.s.patients_dir.glob("PT*.json")) if self.s.patients_dir.is_dir() else []
        sig = tuple((f.name, f.stat().st_mtime_ns) for f in files)
        if sig != self._cache:
            self._records = [json.loads(f.read_text(encoding="utf-8")) for f in files]
            self._cache = sig
        return self._records

    def patient(self, patient_id: str) -> dict | None:
        if not PATIENT_ID_RE.match(patient_id):
            return None
        return next((r for r in self.records() if r["patient_id"] == patient_id), None)

    @staticmethod
    def summary(r: dict) -> dict:
        ages = r["demographics"]["age_by_document"]
        age = ages[0]["age_years"] if ages else None
        g = r["demographics"]["gender"]
        stated = [d["name"] for d in r["diagnoses"] if d["certainty"] == "stated"]
        return {"patient_id": r["patient_id"], "gender": g["value"] if g else None, "age_years": age,
                "age_group": patient_age_group(r), "document_count": r["document_count"],
                "linked_by": r["linked_by"], "diagnoses": stated,
                "medication_count": len(r["medications"]),
                "lab_result_count": len(r["lab_results"]),
                "abnormal_labs": sum(1 for x in r["lab_results"] if x.get("within_stated_range") is False),
                "warning_count": len(r["warnings"])}

    def search(self, q: str = "", limit: int = 50, offset: int = 0) -> dict:
        q = q.strip().lower()
        rows = []
        for r in self.records():
            s = self.summary(r)
            hay = " ".join([r["patient_id"].lower(), *[d.lower() for d in s["diagnoses"]],
                            *[m["name"].lower() for m in r["medications"]]])
            if not q or q in hay:
                rows.append(s)
        rows.sort(key=lambda x: x["patient_id"])
        return {"total": len(rows), "offset": offset, "limit": limit, "items": rows[offset:offset + limit]}

    def identity(self, patient_id: str) -> dict:
        """Administrator-only: names of the patient and care team (see records/care_team.py)."""
        return self.vault.for_patient(patient_id)

    def identities(self) -> dict:
        return self.vault.overview()

    # ---- original documents (admin and clinician) ----
    def documents(self, patient_id: str) -> list[dict]:
        return self.store.for_patient(patient_id)

    def documents_overview(self) -> dict:
        return self.store.overview()

    def original(self, doc_id: str):
        return self.store.get(doc_id)

    def items(self) -> list[dict]:
        if not self.s.items_dir.is_dir():
            return []
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.s.items_dir.glob("DOC-*.json"))]

    def processing(self, *, include_ids: bool = False) -> dict:
        items = self.items()
        miss: Counter = Counter()
        for it in items:
            miss.update(it["extraction"]["missing_fields"])
        residual = Counter(it["privacy"]["residual_check"] for it in items)
        out = {
            "documents_processed": len(items),
            "documents_residual_clean": residual.get("clean", 0),
            "documents_flagged_for_review": residual.get("review", 0),
            "patient_records": len(self.records()),
            "documents_linked_by_mrn": sum(1 for i in items if i["linked_by"] == "mrn_exact"),
            "documents_not_linked": sum(1 for i in items if i["linked_by"] != "mrn_exact"),
            "documents_by_source_type": dict(Counter(i.get("source_type", "?") for i in items)),
            "documents_missing_field": dict(sorted(miss.items())),
            "documents_with_extraction_warnings": sum(1 for i in items if i["extraction"]["warnings"]),
            "documents_read_by_ocr": sum(1 for i in items if i.get("ocr")),
            "documents_ocr_needs_check": sum(1 for i in items if i.get("ocr") and i["ocr"].get("needs_check")),
        }
        if include_ids:
            from ..intake.ocr import available_engine
            out["flagged_document_ids"] = [i["document_id"] for i in items
                                           if i["privacy"]["residual_check"] == "review"]
            out["ocr_engine"] = available_engine()
            out["ocr_documents"] = [
                {"document_id": i["document_id"], "patient_id": i["patient_id"],
                 "pages": i["ocr"].get("pages"), "engine": i["ocr"].get("engine"),
                 "mean_confidence": i["ocr"].get("mean_confidence"),
                 "rotated_pages": i["ocr"].get("rotated_pages", []),
                 "needs_check": bool(i["ocr"].get("needs_check")),
                 "reasons": i["ocr"].get("reasons", []),
                 "flags": [{"test": f.get("test"), "reason": f["reason"]} for f in i["ocr"].get("field_flags", [])]}
                for i in items if i.get("ocr")]
        return out

    def analytics(self) -> dict:
        return compute_analytics(self.records(), min_cell=self.s.min_cell, processing=self.processing())

    def progress(self) -> dict:
        """De-identified longitudinal view for analysts (see analytics/progress.py)."""
        return build_progress(self.records(), secret=self.s.secret, min_cell=self.s.min_cell)

    def export(self, kind: str) -> tuple[Path, str]:
        paths = export_all(self.records(), self.analytics(), self.s.export_dir)
        key = {"analytics.xlsx": "analytics_xlsx", "analytics.json": "analytics_json",
               "patients_master.csv": "master_csv", "cohort_summary.pdf": "summary_pdf"}[kind]
        media = {"analytics_xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                 "analytics_json": "application/json", "master_csv": "text/csv",
                 "summary_pdf": "application/pdf"}[key]
        return Path(paths[key]), media

    # ---------------- writing ----------------
    def ask(self, patient_id: str, question: str) -> dict:
        """Cited answer from this patient's DE-IDENTIFIED notes, or an explicit abstention."""
        from ..rag import RagIndex, answer_question
        if self.patient(patient_id) is None:
            raise KeyError(patient_id)
        # people must not type names or identifiers into the question box; dates in the notes' own (shifted) form are fine
        leaks = [f.entity for f in self._deidentifier().run(question).findings
                 if f.entity not in ("DATE", "DATE_OF_BIRTH", "AGE_90_PLUS")]
        if leaks:
            return {"answer": "Please don't type names or identifiers. Ask about the pseudonymous record, e.g. "
                              "\"What was the HbA1c at the visit on 2026-03-02?\"",
                    "abstained": True, "reason": "question contained identifiers", "citations": [], "retrieved": []}
        items = sorted(self.s.items_dir.glob("DOC-*.json")) if self.s.items_dir.is_dir() else []
        texts = sorted(self.s.deid_text_dir.glob("DOC-*.txt")) if self.s.deid_text_dir.is_dir() else []
        sig = tuple((f.name, f.stat().st_mtime_ns) for f in items + texts)
        if self._rag is None or self._rag[0] != sig:
            self._rag = (sig, RagIndex.from_directory(self.s.items_dir, self.s.deid_text_dir) if items and texts else None)
        index = self._rag[1]
        if index is None or not index.chunks:
            return {"answer": "No de-identified text is indexed yet. Upload the documents again so their de-identified text is kept for search.",
                    "abstained": True, "reason": "no index", "citations": [], "retrieved": []}
        a = answer_question(index, question, patient_id)
        return {"answer": a.text, "abstained": a.abstained, "reason": a.reason, "citations": a.citations,
                "retrieved": a.retrieved, "coverage": round(a.coverage, 2)}

    def _deidentifier(self):
        if self._deid is None:
            from ..pii import Deidentifier
            self._deid = Deidentifier(date_policy=self.s.date_policy, ner_hints=True, key=self.s.secret)
        return self._deid

    def explain_radiology(self, name: str, data: bytes) -> dict:
        """Explain one written radiology report. Nothing is stored; the text is de-identified first
        so names and numbers in the header are not repeated in the answer."""
        from ..extraction.radiology import explain_report
        from ..ingestion import ingest_bytes

        doc = ingest_bytes(name, data, ocr=True)
        with self._lock:
            clean = self._deidentifier().run(doc.text)
        out = explain_report(clean.text)
        out["source"] = {"file_type": doc.source_type, "pages": doc.page_count if hasattr(doc, "page_count") else None,
                         "read_by_ocr": bool(doc.ocr),
                         "ocr_low_confidence_pages": (doc.ocr or {}).get("low_confidence_pages", []),
                         "identifier_check": clean.residual.status}
        if doc.ocr:
            out["source"]["note"] = ("This file was read from a scan. Words can be misread: compare the "
                                     "wording below with the paper report.")
        return out

    def process_uploads(self, files: list[tuple[str, bytes]]) -> dict:
        """Run uploaded documents through the whole pipeline and rebuild patient records."""
        from ..ingestion import ingest_bytes
        from ..pipeline import process_documents, rebuild_patients

        if self.s.patients_dir.is_dir() and any(self.s.patients_dir.glob("PT*.json")) \
                and not self.s.items_dir.is_dir():
            raise RuntimeError("Existing patient records have no stored document items. "
                               "Run `python -m mdp.cli records ...` once, then upload again.")
        accepted, failures = [], []
        seen: set[str] = set()
        for i, (name, data) in enumerate(files[:MAX_UPLOAD_FILES], 1):
            try:
                doc = ingest_bytes(name, data, ocr=True)
            except IntakeError as err:
                failures.append({"file_ref": f"FILE-{i:04d}", "code": err.code.value, "message": err.message})
                continue
            if doc.document_id in seen or self.store.has(doc.document_id):
                failures.append({"file_ref": f"FILE-{i:04d}", "code": "DUPLICATE_DOCUMENT",
                                 "message": "identical file already uploaded"})
                continue
            seen.add(doc.document_id)
            accepted.append(doc)
        for i in range(MAX_UPLOAD_FILES, len(files)):
            failures.append({"file_ref": f"FILE-{i + 1:04d}", "code": "TOO_MANY_FILES",
                             "message": f"at most {MAX_UPLOAD_FILES} files per upload"})
        processed = []
        if accepted:
            with self._lock:
                items = process_documents(accepted, self._deidentifier(), self.s.items_dir, key=self.s.secret,
                                  vault=self.vault, originals=self.store,
                                  deid_text_dir=self.s.deid_text_dir)
                rebuild_patients(self.s.items_dir, self.s.patients_dir)
            processed = [{"document_id": it["document_id"], "patient_id": it["patient_id"],
                          "linked_by": it["linked_by"], "residual_check": it["privacy"]["residual_check"],
                          "missing_fields": it["extraction"]["missing_fields"],
                          "ocr": it.get("ocr")} for it in items]
        return {"processed": processed, "failed": failures}
