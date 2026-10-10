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
