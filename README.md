# Medical Document Processing (MNP)

A privacy-first pipeline that ingests medical documents, detects and removes
personal identifiers, extracts structured clinical facts, and produces
de-identified patient records, analytics and reports.

> **Not a diagnostic or treatment tool.** It extracts what a document states;
> missing information stays `null`. **Anonymization is not perfect.** See
> `docs/LIMITATIONS.md` (added in a later stage) before using any output.

## Status

| Stage | Description | State |
|---|---|---|
| 0 | Repo hygiene, synthetic data with ground-truth labels | done |
| 1 | Intake (TXT / digital PDF), text extraction, cleaning, validation | **done** |
| 2 | PII detection (Presidio + custom recognizers), anonymization, evaluation | planned |
| 3 | Clinical information extraction | planned |
| 4 | Pseudonymous patient records (JSON) | planned |
| 5 | Analytics, CSV / Excel reports | planned |
| 6 | FastAPI service + web interface with role-based views | planned |
| 7 | Optional Spark engine, PDF report, final docs | planned |

## Setup (Windows 10/11, PowerShell, Python 3.13)

Run these in the VS Code terminal, from the repository root.

```powershell
# 1. Get the latest code (check for local changes first)
git status
git pull

# 2. Create and activate a virtual environment
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
# If activation is blocked by execution policy, run this once and retry:
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# 3. Install dependencies and the project itself
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
pip install -e .

# 4. Confirm everything works
python -m pytest -q
```

In VS Code choose the interpreter `.venv` (Ctrl+Shift+P, "Python: Select Interpreter").

## Run (Stage 1)

```powershell
# Generate 200 fictional documents + ground-truth labels
python scripts\generate_synthetic_pii.py

# Make 10 digital PDFs and a set of broken/unsupported files to test error handling
python scripts\make_sample_pdfs.py --n 10 --edge-cases

# Ingest TXT documents, PDFs, and the edge cases
python -m mdp.cli ingest --input data\synthetic\documents
python -m mdp.cli ingest --input data\synthetic\pdf
python -m mdp.cli ingest --input data\synthetic\edge_cases

# Look at the safe JSON report (contains no document text and no file names)
Get-Content data\output\ingestion_report.json -TotalCount 40
```

Supported input: `.txt` (UTF-8, UTF-8 BOM, UTF-16, Windows-1252 fallback) and
text-based PDFs. Scanned PDFs are detected and reported as `NEEDS_OCR`
(OCR is a future extension). Other rejections: encrypted or corrupt PDFs, empty
or binary files, unsupported types, oversized files (10 MB), and duplicates.

## Layout

```
src/mdp/intake/      loader, PDF reader, error codes
src/mdp/cleaning/    deterministic text cleaner
src/mdp/ingestion.py intake + cleaning, per-file error isolation
src/mdp/cli.py       command line entry point
scripts/             synthetic data and sample-PDF generators, dataset inspector
tests/               pytest suite
data/                git-ignored: synthetic data, originals, outputs
```

## Data protection rules

- Originals and generated outputs live under `data\` and are never committed.
- Use only synthetic or properly de-identified data. Never upload real patient
  data to a public repository or an external service.
- Stage 1 never writes document text to disk, and its reports contain no file
  names (real file names often contain patient names).

## Legacy file

`pii_detector.py` is the original prototype. It is superseded in Stage 2 (it
used a different input path and wrote raw text to its output). Do not use it
on real data.
