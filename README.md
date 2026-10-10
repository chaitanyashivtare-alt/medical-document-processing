# Medical Document Processing (MNP)

A privacy-first pipeline that ingests medical documents, detects and removes
personal identifiers, extracts structured clinical facts, and produces
de-identified patient records, analytics and reports.

> **Not a diagnostic or treatment tool.** It extracts what a document states;
> missing information stays `null`. **Anonymization is not perfect.** Read
> [docs/LIMITATIONS.md](docs/LIMITATIONS.md) before using any output.

## Status

| Stage | Description | State |
|---|---|---|
| 0 | Repo hygiene, synthetic data with ground-truth labels | done |
| 1 | Intake (TXT / digital PDF), text extraction, cleaning, validation | done |
| 2 | PII detection (Presidio + custom recognizers), anonymization, evaluation | **done** |
| 3 | Clinical information extraction | next |
| 4 | Pseudonymous patient records (JSON) | planned |
| 5 | Analytics, CSV / Excel reports | planned |
| 6 | FastAPI service + web interface with role-based views | planned |
| 7 | Optional Spark engine, PDF report, final docs | planned |

## Setup (Windows 10/11, PowerShell, Python 3.13)

Run in the VS Code terminal from the repository root.

```powershell
git pull

py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
# If activation is blocked:  Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

python -m pip install --upgrade pip
pip install -r requirements-dev.txt
pip install -e .

# Stage 2 needs a spaCy language model (about 400 MB, one time)
python -m spacy download en_core_web_lg

python -m pytest -q
```

Expected: `71 passed`. Without the spaCy model the Stage 2 tests are skipped
instead of failing. If `pip install` fails on spaCy or Presidio under Python 3.13,
recreate the environment with Python 3.12: `py -3.12 -m venv .venv`.

For the date-shift option, copy `.env.example` to `.env` and put a random secret
in `MDP_PSEUDONYM_KEY` (`.env` is git-ignored):

```powershell
copy .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

## Run

```powershell
# 1. Fictional documents + ground-truth labels, and some PDFs / broken files
python scripts\generate_synthetic_pii.py
python scripts\make_sample_pdfs.py --n 10 --edge-cases

# 2. Stage 1: validate, extract and clean (no PII processing)
python -m mdp.cli ingest --input data\synthetic\documents
python -m mdp.cli ingest --input data\synthetic\edge_cases

# 3. Stage 2: write redacted copies (named by content hash, not source name)
python -m mdp.cli anonymize --input data\synthetic\documents --out data\output\anonymized
python -m mdp.cli anonymize --input data\synthetic\pdf --out data\output\anonymized_pdf

#    keep intervals between dates by shifting them (needs MDP_PSEUDONYM_KEY)
python -m mdp.cli anonymize --input data\synthetic\documents --out data\output\anonymized_shift --date-policy shift

# 4. Measure detection quality against the planted identifiers (synthetic data only)
python scripts\evaluate_pii.py
```

Look at a result: open any file in `data\output\anonymized\` in VS Code, and
`data\output\deid_report.json` (counts and statuses only: no text, no values).

## Results so far (synthetic data, optimistic: see limitations)

| 200 synthetic documents, 2,854 planted identifiers | Stock Presidio | This project |
|---|---|---|
| Identifiers detected | 87.6% | 100% |
| Identifiers still readable in output | 12.5% | 0% |
| Documents with zero leaks | 14 / 200 | 200 / 200 |
| Precision | 95.1% | 100% |
| Lab values kept intact | 94.3% | 100% |

Stock Presidio misses patient IDs, hospital names, cities and street addresses, and
removes clinical terms such as "CT" and "Chest X-ray". Hand-written cases in other
formats (`tests/data/`): 38 of 39 identifiers removed on the first untuned run.

## How de-identification works

1. Presidio analyzer with custom recognizers: structured `Label: value` lines, patient
   IDs, MRNs, Indian phone numbers, addresses, facilities, a place gazetteer, titled names,
   Aadhaar/PAN and reference numbers; spaCy NER adds free-text names and places.
2. A clinical allow-list (`src/mdp/lexicons/`) stops drugs, tests and procedures from being
   removed as names. Detections spanning line breaks are split.
3. Names found in structured fields are also removed wherever they re-appear.
4. Overlaps are merged to their union; people get stable `[PERSON_n]` tokens.
   Ages of 90 or over become `[AGE_90+]`. Dates are redacted, or shifted per document.
5. A residual check re-scans the output (identifier patterns, leftover name tokens,
   NER hints) and marks each document `clean` or `review`. It reports counts only.

## Layout

```
src/mdp/intake/      loader, PDF reader, error codes
src/mdp/cleaning/    deterministic text cleaner
src/mdp/pii/         recognizers, detector, anonymizer, residual check
src/mdp/lexicons/    clinical term lists (allow-list now, extraction in Stage 3)
src/mdp/ingestion.py intake + cleaning, per-file error isolation
src/mdp/pipeline.py  batch anonymization
src/mdp/cli.py       command line (ingest, anonymize)
scripts/             generators, evaluation, dataset inspector
tests/               pytest suite (+ tests/data hand-written cases)
docs/                limitations
legacy/              original prototype (do not use on real data)
data/                git-ignored: synthetic data, originals, outputs
```

## Data protection rules

- Originals and generated outputs live under `data\` and are never committed.
- Use only synthetic or properly de-identified data. Never upload real patient data
  to a public repository or an external service.
- Reports contain counts only. Output files are named by content hash. The optional
  `--write-id-map` file links hashes to original file names and must be kept protected.
