"""Command line interface.

    python -m mdp.cli ingest    --input data/synthetic/documents
    python -m mdp.cli anonymize --input data/synthetic/documents --out data/output/anonymized
    python -m mdp.cli extract   --input data/synthetic/documents --out data/output/extracted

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


def _load_batch(src: Path, ocr: bool = False) -> IngestBatch | None:
    if src.is_dir():
        return ingest_directory(src, ocr=ocr)
    if src.is_file():
        batch = IngestBatch()
        try:
            batch.documents.append(ingest_path(src, ocr=ocr))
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


def _extract(args: argparse.Namespace) -> int:
    _load_env()
    batch = _load_batch(Path(args.input))
    if batch is None:
        print(f"ERROR: input path not found: {args.input}", file=sys.stderr)
        return 2
    if not batch.documents:
        _print_ingest(batch, "INGESTION SUMMARY")
        print("\nNothing to extract.")
        return 1
    from .pii import Deidentifier
    from .pipeline import extract_batch

    try:
        deid = Deidentifier(date_policy=args.date_policy, ner_hints=not args.no_ner_hints)
    except RuntimeError as err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 3
    s = extract_batch(batch, deid, args.out, anonymized_dir=args.anonymized_out or None)
    print("=" * 60)
    print("EXTRACTION SUMMARY (Stage 3)")
    print("=" * 60)
    print(f"Documents extracted  : {s['documents_extracted']}")
    print(f"Failed at intake     : {s['failed_at_intake']}")
    print(f"Flagged for review   : {s['residual_flagged_review']}")
    for k, v in s["items_extracted"].items():
        print(f"    {k:<24}{v}")
    print("Missing fields       : " + (", ".join(f"{k}={v}" for k, v in s["missing_fields"].items()) or "-"))
    print(f"JSON files in        : {s['output_dir']}")
    print("\nExtracted statements are not diagnoses; missing values stay null.")
    if args.report:
        _write_json(args.report, s)
    return 0


def _records(args: argparse.Namespace) -> int:
    _load_env()
    batch = _load_batch(Path(args.input), ocr=args.ocr)
    if batch is None:
        print(f"ERROR: input path not found: {args.input}", file=sys.stderr)
        return 2
    if not batch.documents:
        _print_ingest(batch, "INGESTION SUMMARY")
        print("\nNothing to process.")
        return 1
    from .pii import Deidentifier
    from .pipeline import build_records_batch

    try:
        deid = Deidentifier(date_policy=args.date_policy, ner_hints=not args.no_ner_hints)
        s = build_records_batch(batch, deid, args.out, append=args.append)
    except RuntimeError as err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 3
    print("=" * 60)
    print("PATIENT RECORDS SUMMARY (Stage 4)")
    print("=" * 60)
    print(f"Documents processed        : {s['documents']}")
    print(f"Failed at intake           : {s['failed_at_intake']}")
    print(f"Patient records written    : {s['patient_records']}")
    print(f"  linked by exact MRN      : {s['records_linked_by_mrn']}")
    print(f"  with 2+ documents        : {s['records_with_multiple_documents']}")
    print(f"Documents left unlinked    : {s['documents_not_linked']} (no reliable MRN)")
    print(f"Records with warnings      : {s['records_with_warnings']}")
    print(f"JSON files in              : {s['output_dir']}")
    if args.report:
        _write_json(args.report, s)
    return 0


def _analytics(args: argparse.Namespace) -> int:
    from .analytics import compute_analytics, export_all, load_patient_records

    folder = Path(args.patients)
    if not folder.is_dir():
        print(f"ERROR: patient folder not found: {folder} (run the 'records' command first)",
              file=sys.stderr)
        return 2
    records = load_patient_records(folder)
    if not records:
        print(f"ERROR: no PT-*.json files in {folder}", file=sys.stderr)
        return 1
    processing = {}
    if args.records_report and Path(args.records_report).is_file():
        processing = json.loads(Path(args.records_report).read_text(encoding="utf-8"))
        processing.pop("output_dir", None)
    a = compute_analytics(records, min_cell=args.min_cell, processing=processing)
    paths = export_all(records, a, args.out)
    t = a["totals"]
    print("=" * 60)
    print("ANALYTICS SUMMARY (Stage 5)")
    print("=" * 60)
    print(f"Patients / documents : {t['patients']} / {t['documents']}")
    print("Top diagnoses        : " + ", ".join(f"{d['name']} ({d['patients']})" for d in a["diagnoses"][:5]))
    print("Top medications      : " + ", ".join(f"{d['name']} ({d['patients']})" for d in a["medications"][:5]))
    print("Age groups           : " + ", ".join(f"{g['group']}={g['patients']}" for g in a["age_groups"]))
    print(f"Small-count rule     : values below {a['min_cell_size']} shown as '<{a['min_cell_size']}'")
    for k, v in paths.items():
        print(f"  {k:<16}{v}")
    return 0


def _init_users(args: argparse.Namespace) -> int:
    from .api.users import add_user, init_demo_users, load_users
    path = Path(args.data_dir) / "users.json"
    if args.add:
        try:
            username, role = args.add
            import getpass
            add_user(path, username, role, getpass.getpass("Password (min 8 chars): "))
        except ValueError as err:
            print(f"ERROR: {err}", file=sys.stderr)
            return 1
        print(f"Saved user '{username}' ({role}) in {path}")
        return 0
    if path.exists() and load_users(path) and not args.force:
        print(f"{path} already has users; use --force to replace them, or --add NAME ROLE.", file=sys.stderr)
        return 1
    creds = init_demo_users(path)
    print("Demo users created. Passwords are shown ONCE; only hashes are stored.\n")
    for role, pw in creds.items():
        print(f"  username: {role:<10} password: {pw}")
    print(f"\nUser file: {path}")
    return 0


def _serve(args: argparse.Namespace) -> int:
    _load_env()
    import os
    os.environ["MDP_DATA_DIR"] = args.data_dir
    try:
        import uvicorn
        from .api import create_app
        app = create_app()
    except RuntimeError as err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 3
    except ImportError as err:
        print(f"ERROR: {err}. Run: pip install -r requirements-dev.txt", file=sys.stderr)
        return 3
    print(f"Open http://{args.host}:{args.port}  (Ctrl+C to stop)")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def _init_env(args: argparse.Namespace) -> int:
    import secrets
    path = Path(args.path)
    if path.exists() and not args.force:
        print(f"{path} already exists; use --force to replace it.", file=sys.stderr)
        return 1
    path.write_text(f"MDP_PSEUDONYM_KEY={secrets.token_hex(32)}\n", encoding="utf-8", newline="\n")
    print(f"Wrote {path} with a new random MDP_PSEUDONYM_KEY (keep it secret, never commit it).")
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

    e = sub.add_parser("extract", help="ingest, anonymize, then extract clinical facts to JSON")
    e.add_argument("--input", required=True, help="file or folder (.txt / digital .pdf)")
    e.add_argument("--out", default="data/output/extracted", help="folder for per-document JSON")
    e.add_argument("--anonymized-out", default="", help="optionally also write redacted text here")
    e.add_argument("--report", default="data/output/extraction_report.json",
                   help="counts-only JSON report ('' to skip)")
    e.add_argument("--date-policy", choices=["redact", "shift"], default="redact")
    e.add_argument("--no-ner-hints", action="store_true")
    e.set_defaults(func=_extract)

    r = sub.add_parser("records", help="build one pseudonymous JSON record per patient (needs .env key)")
    r.add_argument("--input", required=True, help="file or folder (.txt / digital .pdf)")
    r.add_argument("--out", default="data/output/patients", help="folder for per-patient JSON")
    r.add_argument("--report", default="data/output/records_report.json")
    r.add_argument("--date-policy", choices=["redact", "shift"], default="shift",
                   help="default 'shift' keeps intervals between a patient's documents")
    r.add_argument("--no-ner-hints", action="store_true")
    r.add_argument("--ocr", action="store_true",
                   help="read scanned (image-only) PDFs with OCR (pip install rapidocr-onnxruntime)")
    r.add_argument("--append", action="store_true",
                   help="keep documents from earlier runs and add these (default: start fresh)")
    r.set_defaults(func=_records)

    n = sub.add_parser("analytics", help="aggregate statistics + CSV/JSON/Excel from patient records")
    n.add_argument("--patients", default="data/output/patients", help="folder of PT-*.json (Stage 4)")
    n.add_argument("--out", default="data/output/analytics")
    n.add_argument("--min-cell", type=int, default=5, help="hide counts below this (default 5)")
    n.add_argument("--records-report", default="data/output/records_report.json",
                   help="optional counts-only report to include as processing stats")
    n.set_defaults(func=_analytics)

    u = sub.add_parser("init-users", help="create demo users (admin, clinician, analyst)")
    u.add_argument("--data-dir", default="data/output")
    u.add_argument("--force", action="store_true", help="replace existing users")
    u.add_argument("--add", nargs=2, metavar=("USERNAME", "ROLE"), help="add one user (prompts for password)")
    u.set_defaults(func=_init_users)

    v = sub.add_parser("serve", help="start the web app")
    v.add_argument("--data-dir", default="data/output")
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--port", type=int, default=8000)
    v.set_defaults(func=_serve)

    i = sub.add_parser("init-env", help="create .env with a random MDP_PSEUDONYM_KEY")
    i.add_argument("--path", default=".env")
    i.add_argument("--force", action="store_true")
    i.set_defaults(func=_init_env)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
