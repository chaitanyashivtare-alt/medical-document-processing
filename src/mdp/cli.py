"""Command line interface.

    python -m mdp.cli ingest --input data/synthetic/documents
    python -m mdp.cli ingest --input some_file.pdf --report data/output/report.json

Output is ASCII-only so it renders on any Windows console. Document text is
never printed or written.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .ingestion import IngestBatch, ingest_directory, ingest_path
from .intake import IntakeError


def _ingest(args: argparse.Namespace) -> int:
    src = Path(args.input)
    if src.is_dir():
        batch = ingest_directory(src)
    elif src.is_file():
        batch = IngestBatch()
        try:
            batch.documents.append(ingest_path(src))
        except IntakeError as err:
            from .ingestion import IngestFailure
            batch.failures.append(
                IngestFailure("FILE-0001", err.code, err.message, filename=src.name))
    else:
        print(f"ERROR: input path not found: {src}", file=sys.stderr)
        return 2

    s = batch.summary()
    types = ", ".join(f"{k}: {v}" for k, v in sorted(s["by_source_type"].items())) or "-"
    print("=" * 60)
    print("INGESTION SUMMARY (Stage 1: intake + cleaning)")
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
    if args.report:
        out = Path(args.report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(batch.to_report(), indent=2), encoding="utf-8")
        print(f"\nReport (no text, no filenames): {out}")
    return 0 if batch.documents else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mdp", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("ingest", help="validate, extract and clean documents")
    p.add_argument("--input", required=True, help="file or folder (.txt / digital .pdf)")
    p.add_argument("--report", default="data/output/ingestion_report.json",
                   help="where to write the safe JSON report ('' to skip)")
    p.set_defaults(func=_ingest)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
