"""Command line interface.

    python -m mdp.cli ingest    --input data/synthetic/documents
    python -m mdp.cli anonymize --input data/synthetic/documents --out data/output/anonymized

Output is ASCII-only so it renders on any Windows console. Document text is
never printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .ingestion import IngestBatch, IngestFailure, ingest_directory, ingest_path
from .intake import IntakeError


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:  # python-dotenv is optional at runtime
        pass


def _load_batch(src: Path) -> IngestBatch | None:
    if src.is_dir():
        return ingest_directory(src)
    if src.is_file():
        batch = IngestBatch()
        try:
            batch.documents.append(ingest_path(src))
        except IntakeError as err:
            batch.failures.append(
                IngestFailure("FILE-0001", err.code, err.message, filename=src.name))
        return batch
    return None


def _print_ingest(batch: IngestBatch, title: str) -> None:
    s = batch.summary()
    types = ", ".join(f"{k}: {v}" for k, v in sorted(s["by_source_type"].items())) or "-"
    print("=" * 60)
    print(title)
    print("=" * 60)
    print(f"Documents ingested   : {s['documents_ingested']} ({types})")
    print(f"Failed / skipped     : {s['documents_failed_or_skipped']}")
    print(f"Docs with warnings   : {s['documents_with_warnings']}")
    print(f"Total pages          : {s['total_pages']}")
    print(f"Total characters     : {s['total_characters']}")
    if batch.failures:
        print("\nFailures:")
        for f in batch.failures:
            print(f"  {f.file_ref}  {f.filename}  [{f.code.value}] {f.message}")


def _write_json(path: str, data: dict) -> None:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _ingest(args: argparse.Namespace) -> int:
    batch = _load_batch(Path(args.input))
    if batch is None:
        print(f"ERROR: input path not found: {args.input}", file=sys.stderr)
        return 2
    _print_ingest(batch, "INGESTION SUMMARY (Stage 1: intake + cleaning)")
    if args.report:
        _write_json(args.report, batch.to_report())
        print(f"\nReport (no text, no filenames): {args.report}")
    return 0 if batch.documents else 1


def _anonymize(args: argparse.Namespace) -> int:
    _load_env()
    batch = _load_batch(Path(args.input))
    if batch is None:
        print(f"ERROR: input path not found: {args.input}", file=sys.stderr)
        return 2
    if not batch.documents:
        _print_ingest(batch, "INGESTION SUMMARY")
        print("\nNothing to anonymize.")
        return 1

    from .pii import Deidentifier          # heavy import (spaCy): only when needed
    from .pipeline import deidentify_batch

    try:
        deid = Deidentifier(date_policy=args.date_policy, ner_hints=not args.no_ner_hints)
    except RuntimeError as err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 3
    report = deidentify_batch(batch, deid, args.out, write_id_map=args.write_id_map)

    s = report["summary"]
    print("=" * 60)
    print("ANONYMIZATION SUMMARY (Stage 2)")
    print("=" * 60)
    print(f"Documents processed  : {s['documents_processed']}")
    print(f"Failed at intake     : {s['documents_failed_at_intake']}")
    print(f"Identifiers removed  : {s['entities_removed_total']}")
    for k, v in s["entities_removed_by_type"].items():
        print(f"    {k:<24}{v}")
    print(f"Residual check       : {s['residual_check']}")
    print(f"Date policy          : {s['date_policy']}")
    print(f"Redacted files in    : {s['output_dir']}")
    review = [d["document_id"] for d in report["documents"]
              if d["residual"]["status"] == "review"]
    if review:
        print(f"\n{len(review)} document(s) flagged 'review' - check them by hand before use:")
        print("  " + ", ".join(review[:10]) + (" ..." if len(review) > 10 else ""))
    print("\nReminder: automated anonymization is imperfect; always spot-check outputs.")
    if args.report:
        _write_json(args.report, report)
        print(f"Report (counts only, no text): {args.report}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mdp", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("ingest", help="validate, extract and clean documents")
    p.add_argument("--input", required=True, help="file or folder (.txt / digital .pdf)")
    p.add_argument("--report", default="data/output/ingestion_report.json",
                   help="where to write the safe JSON report ('' to skip)")
    p.set_defaults(func=_ingest)

    a = sub.add_parser("anonymize", help="ingest, detect PII and write redacted text files")
    a.add_argument("--input", required=True, help="file or folder (.txt / digital .pdf)")
    a.add_argument("--out", default="data/output/anonymized", help="folder for redacted .txt files")
    a.add_argument("--report", default="data/output/deid_report.json",
                   help="counts-only JSON report ('' to skip)")
    a.add_argument("--date-policy", choices=["redact", "shift"], default="redact",
                   help="redact dates, or shift them by a secret per-document offset")
    a.add_argument("--no-ner-hints", action="store_true",
                   help="skip the slower NER pass of the residual check")
    a.add_argument("--write-id-map", action="store_true",
                   help="also write document_id -> original file name (SENSITIVE)")
    a.set_defaults(func=_anonymize)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
