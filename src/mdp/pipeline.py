"""Batch de-identification (Stage 2): ingested documents -> redacted text files.

Reusable by the CLI now and by the API later. Outputs:
  <out_dir>/<document_id>.txt   redacted text (file name is a content hash, not the source name)
  returned report               counts and residual status only: no text, no values

The optional id map links document IDs to ORIGINAL FILE NAMES, which often contain
patient names. It is off by default; if you write one, keep it with the originals.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from .ingestion import IngestBatch
from .pii import Deidentifier


def deidentify_batch(batch: IngestBatch, deid: Deidentifier, out_dir: str | Path, *,
                     write_id_map: bool = False) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    per_doc: list[dict] = []
    by_type: Counter = Counter()
    residual: Counter = Counter()
    id_map: dict[str, str] = {}

    for doc in batch.documents:
        result = deid.run(doc.text, shift_seed=doc.document_id)
        with (out / f"{doc.document_id}.txt").open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(result.text)
        summary = result.summary()
        per_doc.append({"document_id": doc.document_id, "source_type": doc.source_type,
                        **summary})
        by_type.update(summary["by_type"])
        residual[summary["residual"]["status"]] += 1
        id_map[doc.document_id] = doc.source_filename

    report = {
        "summary": {
            "documents_processed": len(per_doc),
            "documents_failed_at_intake": len(batch.failures),
            "entities_removed_total": sum(by_type.values()),
            "entities_removed_by_type": dict(sorted(by_type.items())),
            "residual_check": dict(residual),
            "date_policy": deid.date_policy,
            "output_dir": str(out),
        },
        "documents": per_doc,
        "intake_failures": [f.to_report() for f in batch.failures],
        "disclaimer": ("Automated anonymization is imperfect. 'review' means the residual "
                       "check found something suspicious; 'clean' means it found nothing, "
                       "not that the document is guaranteed free of identifiers."),
    }
    if write_id_map:
        path = out / "SENSITIVE_id_map.json"
        path.write_text(json.dumps(id_map, indent=2), encoding="utf-8")
        report["summary"]["id_map"] = str(path)
    return report


def extract_batch(batch: IngestBatch, deid: Deidentifier, out_dir: str | Path, *,
                  anonymized_dir: str | Path | None = None) -> dict:
    """Stage 3: ingest -> de-identify -> extract. Extraction runs on the
    ANONYMIZED text only, so the JSON never sees raw identifiers.

    Writes <out_dir>/<document_id>.json (and, optionally, the redacted text).
    Returns counts only."""
    from .extraction import ClinicalExtractor

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if anonymized_dir:
        Path(anonymized_dir).mkdir(parents=True, exist_ok=True)
    extractor = ClinicalExtractor()
    missing: Counter = Counter()
    counts: Counter = Counter()
    review = 0
    n = 0
    for doc in batch.documents:
        res = deid.run(doc.text, shift_seed=doc.document_id)
        if res.residual.status == "review":
            review += 1
        if anonymized_dir:
            (Path(anonymized_dir) / f"{doc.document_id}.txt").write_text(
                res.text, encoding="utf-8", newline="\n")
        rec = extractor.extract(res.text, document_id=doc.document_id,
                                dates_shifted=deid.date_policy == "shift")
        rec["privacy"] = {"deidentified": True, "date_policy": deid.date_policy,
                          "residual_check": res.residual.status}
        ocr = review_ocr(res.text, rec["lab_results"], doc.ocr) if doc.ocr else None
        (out / f"{doc.document_id}.json").write_text(
            json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
        missing.update(rec["missing_fields"])
        for k in ("diagnoses", "symptoms", "procedures", "medications", "lab_results"):
            counts[k] += len(rec[k])
        n += 1
    return {"documents_extracted": n, "failed_at_intake": len(batch.failures),
            "residual_flagged_review": review, "items_extracted": dict(counts),
            "missing_fields": dict(sorted(missing.items())), "output_dir": str(out)}


def process_documents(documents, deid: Deidentifier, items_dir: str | Path, *,
                      key: str | None = None, vault=None, originals=None,
                      deid_text_dir: str | Path | None = None) -> list[dict]:
    """De-identify + extract each document and store one item file per document.

    An item holds the pseudonymous patient ID, how it was derived, and the extraction
    (no raw text, no identifiers). Items are what patient records are rebuilt from, so
    documents can be added later without reprocessing the old ones.

    If `originals` (an OriginalStore) is given, the original file is kept there, encrypted, for
    administrators and clinicians. If `vault` (an IdentityVault) is given, the care-team names written in the ORIGINAL
    text are saved there, in a separate admin-only file. They never enter the items.

    If `deid_text_dir` is given, the DE-IDENTIFIED text of each document is also written there (one file per
    document) for the cited question-answering index. Raw text is never written.
    """
    from .extraction import ClinicalExtractor
    from .extraction.ocr_review import review_ocr
    from .records import derive_linkage, extract_care_team

    items_path = Path(items_dir)
    items_path.mkdir(parents=True, exist_ok=True)
    extractor = ClinicalExtractor()
    items: list[dict] = []
    identities: dict[str, dict] = {}
    links: dict[str, str] = {}
    for doc in documents:
        box: dict = {}

        def seed(text, findings, _doc=doc, _box=box):
            _box["link"] = derive_linkage(text, findings, _doc.document_id, key=key)
            return _box["link"].patient_id

        res = deid.run(doc.text, shift_seed=seed)
        # the seed callback only runs for date_policy="shift"; otherwise derive the link here
        link = box.get("link") or derive_linkage(doc.text, res.findings, doc.document_id, key=key)
        rec = extractor.extract(res.text, document_id=doc.document_id,
                                dates_shifted=deid.date_policy == "shift")
        rec["privacy"] = {"deidentified": True, "date_policy": deid.date_policy,
                          "residual_check": res.residual.status}
        ocr = review_ocr(res.text, rec["lab_results"], doc.ocr) if doc.ocr else None
        item = {"document_id": doc.document_id, "patient_id": link.patient_id,
                "linked_by": link.linked_by, "link_warning": link.warning,
                "source_type": doc.source_type, "extraction": rec, "privacy": rec["privacy"],
                "ocr": ocr}
        links[doc.document_id] = link.patient_id
        if deid_text_dir is not None:
            Path(deid_text_dir).mkdir(parents=True, exist_ok=True)
            (Path(deid_text_dir) / f"{doc.document_id}.txt").write_text(res.text, encoding="utf-8", newline="\n")
        (items_path / f"{doc.document_id}.json").write_text(
            json.dumps(item, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
        items.append(item)
        if vault is not None:
            identities[doc.document_id] = {"patient_id": link.patient_id, **extract_care_team(doc.text)}
    if vault is not None:
        vault.put_many(identities)
    if originals is not None:
        originals.put_many([d for d in documents if d.document_id in links], links)
    return items


def load_items(items_dir: str | Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(Path(items_dir).glob("DOC-*.json"))]


def rebuild_patients(items_dir: str | Path, patients_dir: str | Path) -> list[dict]:
    """Regroup ALL stored items into patient records (replaces the previous files)."""
    from .records import build_patient_records

    out = Path(patients_dir)
    out.mkdir(parents=True, exist_ok=True)
    records = build_patient_records(load_items(items_dir))
    for old in out.glob("PT*.json"):
        old.unlink()
    for rec in records:
        (out / f"{rec['patient_id']}.json").write_text(
            json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    return records


def build_records_batch(batch: IngestBatch, deid: Deidentifier, out_dir: str | Path, *,
                        key: str | None = None, items_dir: str | Path | None = None,
                        append: bool = False) -> dict:
    """Stage 4: ingest -> de-identify -> extract -> one pseudonymous JSON per patient.

    The patient ID comes from the original text's MRN (in memory only). When the MRN is
    known it also seeds the date shift, so dates stay consistent across a patient's documents.
    Per-document items are stored next to the patient folder (`doc_items`) so the API can
    add documents later.
    """
    out = Path(out_dir)
    items_dir = Path(items_dir) if items_dir else out.parent / "doc_items"
    if not append and items_dir.is_dir():     # a fresh run replaces earlier results
        for old in items_dir.glob("DOC-*.json"):
            old.unlink()
    from .records import IdentityVault
    from .records import OriginalStore
    vault = IdentityVault(out.parent / "identity_vault.json")
    import os
    secret = key or os.environ.get("MDP_PSEUDONYM_KEY", "")
    originals = OriginalStore(out.parent / "originals", secret) if secret and secret != "change-me" else None
    if not append:
        vault.clear()
        if originals:
            originals.clear()
    process_documents(batch.documents, deid, items_dir, key=key, vault=vault, originals=originals)
    records = rebuild_patients(items_dir, out)
    linked = [r for r in records if r["linked_by"] == "mrn_exact"]
    return {"documents": sum(r["document_count"] for r in records),
            "failed_at_intake": len(batch.failures),
            "patient_records": len(records),
            "records_linked_by_mrn": len(linked),
            "records_with_multiple_documents": sum(1 for r in records if r["document_count"] > 1),
            "documents_not_linked": sum(r["document_count"] for r in records if r["linked_by"] == "none"),
            "records_with_warnings": sum(1 for r in records if r["warnings"]),
            "output_dir": str(out)}
