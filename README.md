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
| 2 | PII detection (Presidio + custom recognizers), anonymization, evaluation | done |
| 3 | Clinical information extraction (rules + lexicons, negation-aware) | done |
| 4 | Pseudonymous patient records (JSON) | **done** |
| 5 | Analytics, CSV / JSON / Excel exports | **done** |
| 6 | FastAPI service + web interface: roles, audit log, dashboard, PDF summary | **done** |
| 7 | Optional Spark engine, final polish | planned |

## Setup (Windows 10/11, PowerShell, Python 3.13)

Run in the VS Code terminal from the repository root.

```powershell
git pull

py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
# If activation is blocked:  Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

python -m pip install --upgrade pip
pip install -r requirements-dev.txt
pip install -e .    # re-run after every pull

# Stage 2 needs a spaCy language model (about 400 MB, one time)
python -m spacy download en_core_web_lg

python -m pytest -q
```

Expected: `215 passed` (OCR tests are skipped if no OCR engine is installed). Without the spaCy model the Stage 2 tests are skipped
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

# 5. Stage 3: anonymize, then extract clinical facts to one JSON per document
python -m mdp.cli extract --input data\synthetic\documents --out data\output\extracted
python -m mdp.cli extract --input data\synthetic\documents --out data\output\extracted_shift --date-policy shift
python scripts\evaluate_extraction.py
```

`--date-policy shift` needs a secret; create `.env` automatically with
`python -m mdp.cli init-env`. With the default `redact` policy admission/discharge dates are
removed before extraction, so they are reported as missing (never guessed).

```powershell
# (nothing more to run here)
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

## Advanced evaluation, learned model and cited Q&A

The 100% above is on easy self-made data. A harder benchmark with unseen note formats, unseen names, OCR noise and
Indian identifiers gives, on 300 held-out documents: stock Presidio 62.5% recall, the rules 68.0%, a CRF model
74.7%, and rules + CRF 87.4% (zero-leak documents 3% / 10% / 37% / 44%). Still not safe to use alone. A cited,
abstaining question-answering layer over the de-identified notes is also included (`POST /api/ask`, admin and
clinician). Full tables, caveats and what I did **not** run (pretrained BERT, Ollama, real data):
[docs/ADVANCED_EVALUATION.md](docs/ADVANCED_EVALUATION.md).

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

## Demo

`python scripts\show_example.py --index 3` prints one document as original, removed identifiers
(counts), anonymized text and extracted facts. The full presentation script, talking points,
likely questions and honest limits are in [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md).

## Web application (Stage 6)

```powershell
python -m mdp.cli init-env                                   # once: secret key in .env
python -m mdp.cli records --input data\synthetic\documents --out data\output\patients
python -m mdp.cli init-users                                 # once: prints 3 demo passwords ONCE
python -m mdp.cli serve                                      # then open http://127.0.0.1:8000
```

If you built patient records before this stage, run the `records` line again so the
90+ age band and the stored document items are present.

| Role | Can do | Cannot do |
|---|---|---|
| `analyst` | Cohort dashboard, **patient progress** (relative days, no names or dates), Excel / JSON / PDF aggregates (small groups hidden) | See any patient record, original document, name or the patient CSV |
| `clinician` | Everything the analyst can, plus patient list, full patient record, **original documents (preview and download)**, report explainer, patient CSV | Upload, audit log, care-team names |
| `admin` | Everything: upload and process documents (scanned PDFs read with OCR), processing status, patient records with **original reports and care-team names**, report explainer, audit log with integrity check | Nothing is hidden from this role |

Passwords are salted PBKDF2 hashes; sessions are signed, expiring, HttpOnly cookies derived
from a key that is separate from the pseudonym key; five wrong passwords lock an account for
five minutes. Every sign-in, patient view, search, export, upload and denied request is written
to a hash-chained audit log (`data\output\audit.log`) that never contains document text. The
uploaded original is kept ENCRYPTED for administrators and clinicians (it contains identifiers, see docs/LIMITATIONS.md). Add your own user with
`python -m mdp.cli init-users --add NAME ROLE`.

### Scanned reports, progress data and the report explainer

```powershell
pip install rapidocr-onnxruntime                              # optional: OCR for scanned PDFs
python scripts\generate_longitudinal.py --patients 20 --visits 10 --seed 11 --out data\synthetic\longitudinal
python -m mdp.cli records --input data\synthetic\longitudinal --out data\output\patients --ocr
```

Twenty patients give five per condition, enough to pass the small-group rule. Upload a scanned or
phone-photographed PDF on the admin Upload page; values OCR is unsure about are marked
"Needs checking". The "Report explainer" tab explains a written X-ray / MRI / CT / ultrasound
report in plain words; it never interprets the image itself.

## Patient records (Stage 4)

```powershell
python -m mdp.cli init-env        # once: creates .env with a random secret key
python -m mdp.cli records --input data\synthetic\documents --out data\output\patients
```

One JSON per patient (`PT-XXXXXXXXXXXX`). The ID is an HMAC of the medical record number,
so it is stable but cannot be reversed without your secret key. Documents are linked
**only** on an exact MRN match; names, ages and diagnoses are never used. Documents with
no MRN, or conflicting MRNs, stay separate (`PTU-...`, `linked_by: none`). Findings keep
the documents they came from, lab results stay a per-document timeline, and conflicts
(e.g. different genders) are reported as warnings, never resolved. With date shifting
(default here) a patient's documents share one offset, so intervals between visits survive.

## Analytics and exports (Stage 5)

```powershell
python -m mdp.cli analytics --patients data\output\patients --out data\output\analytics
```

Writes to `data\output\analytics\`:

| File | Contents |
|---|---|
| `analytics.xlsx` | one sheet per table: summary, diagnoses, medications, age groups, gender, lab summary, missing fields, processing |
| `analytics.json` | the same aggregates |
| `cohort_summary.pdf` | one-page-style PDF of the same aggregates |
| `patients_master.csv` | one row per patient (pseudonymous, patient-level: protect it like the patient JSON) |

Counts are patients, not documents; only `stated` diagnoses are counted. Any value below 5
patients is shown as `<5` (`--min-cell` changes the threshold). Lab statistics are hidden
for fewer than 5 patients or mixed units, and "outside range" uses only ranges printed in the
document. Missing ages/genders are counted as `unknown`, never filled in. A summary PDF is
planned for Stage 7.

## How extraction works (Stage 3)

Runs on the **anonymized** text only. Rules and the term lists in `src/mdp/lexicons/`:
sections are found by heading; every mention gets a context (negated, uncertain,
historical, family). Only affirmed or uncertain (labelled `uncertain`) mentions in the
right sections become findings; negated ones go to `negated_mentions`; allergies,
family history and advice never produce diagnoses or medications. Labs keep value,
unit, comparator and stated reference range (`within_stated_range` only if a range was
printed). Age/gender only if written. Absent values are `null` and listed in
`missing_fields`. Results on synthetic data are optimistic (same author as the
generator); see limitations.

## Layout

```
src/mdp/intake/      loader, PDF reader, error codes
src/mdp/cleaning/    deterministic text cleaner
src/mdp/pii/         recognizers, detector, anonymizer, residual check
src/mdp/api/         FastAPI app, auth, roles, audit log, static web UI (src/mdp/api/static)
src/mdp/analytics/   aggregation, small-count suppression, CSV/JSON/Excel export
src/mdp/records/     pseudonymous patient IDs, per-patient record builder
src/mdp/extraction/  sections, negation context, medications, labs, extractor
src/mdp/lexicons/    clinical term lists (allow-list and extraction)
src/mdp/evaluation/  harder synthetic benchmark, span metrics, bootstrap CIs, error analysis
src/mdp/ml/          CRF and transformer de-identifiers, rules+ML hybrid
src/mdp/rag/         chunking, retrieval, cite-or-abstain answering, evaluation
src/mdp/ingestion.py intake + cleaning, per-file error isolation
src/mdp/pipeline.py  batch anonymization
src/mdp/cli.py       command line (ingest, anonymize, extract, records, analytics, init-env)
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
