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
        (out / f"{doc.document_id}.json").write_text(
            json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
        missing.update(rec["missing_fields"])
        for k in ("diagnoses", "symptoms", "procedures", "medications", "lab_results"):
            counts[k] += len(rec[k])
        n += 1
    return {"documents_extracted": n, "failed_at_intake": len(batch.failures),
            "residual_flagged_review": review, "items_extracted": dict(counts),
            "missing_fields": dict(sorted(missing.items())), "output_dir": str(out)}


def build_records_batch(batch: IngestBatch, deid: Deidentifier, out_dir: str | Path, *,
                        key: str | None = None) -> dict:
    """Stage 4: ingest -> de-identify -> extract -> one pseudonymous JSON per patient.

    The patient ID comes from the original text's MRN (in memory only). When the MRN is
    known it also seeds the date shift, so dates stay consistent across a patient's documents.
    """
    from .extraction import ClinicalExtractor
    from .records import build_patient_records, derive_linkage

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    extractor = ClinicalExtractor()
    items: list[dict] = []
    for doc in batch.documents:
        link_box: dict = {}

        def seed(text, findings, _doc=doc, _box=link_box):
            _box["link"] = derive_linkage(text, findings, _doc.document_id, key=key)
            return _box["link"].patient_id

        res = deid.run(doc.text, shift_seed=seed)
        link = link_box["link"]
        rec = extractor.extract(res.text, document_id=doc.document_id,
                                dates_shifted=deid.date_policy == "shift")
        rec["privacy"] = {"deidentified": True, "date_policy": deid.date_policy,
                          "residual_check": res.residual.status}
        items.append({"document_id": doc.document_id, "patient_id": link.patient_id,
                      "linked_by": link.linked_by, "link_warning": link.warning,
                      "extraction": rec, "privacy": rec["privacy"]})
    records = build_patient_records(items)
    for rec in records:
        (out / f"{rec['patient_id']}.json").write_text(
            json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    linked = [r for r in records if r["linked_by"] == "mrn_exact"]
    return {"documents": len(items), "failed_at_intake": len(batch.failures),
            "patient_records": len(records),
            "records_linked_by_mrn": len(linked),
            "records_with_multiple_documents": sum(1 for r in records if r["document_count"] > 1),
            "documents_not_linked": sum(1 for r in records if r["linked_by"] == "none" for _ in r["document_ids"]),
            "records_with_warnings": sum(1 for r in records if r["warnings"]),
            "output_dir": str(out)}
