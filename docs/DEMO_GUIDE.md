# Mentor demo guide

Everything in this project uses **synthetic (fictional) patient data**. It is not a
diagnostic tool: it copies what a document states and leaves anything else empty.

## 1. The project in one minute

Hospitals hold thousands of free-text documents (discharge summaries, lab reports) full of
personal details. This system turns them into something that can be analysed without exposing
anyone:

1. read the document (TXT or digital PDF),
2. find and remove personal identifiers (names, phone numbers, IDs, addresses, dates...),
3. extract the clinical facts (diagnoses, symptoms, medicines, lab values),
4. build one pseudonymous record per patient,
5. compute analytics and exports,
6. serve everything in a web app where each role sees only what it should.

## 2. The pipeline, stage by stage

```
 .txt / .pdf
     |
     v
[Stage 1  INTAKE]  mdp/intake, mdp/cleaning, mdp/ingestion.py
     validate type/size/encryption, read text (pdfplumber for PDF), normalise it,
     give the document a content-hash ID (DOC-xxxxxxxxxxxx). Bad files get a clear
     error code (EMPTY_FILE, BINARY_CONTENT, NEEDS_OCR ...) and never stop the batch.
     |
     v
[Stage 2  ANONYMIZATION]  mdp/pii
     Presidio + spaCy find identifiers; our custom rules add what Presidio misses;
     a replacement step writes [PERSON_1], [PHONE], [MRN], [DATE] ... ; a residual
     check re-scans the output and marks it clean / review.
     |   (everything below sees ONLY the anonymized text)
     v
[Stage 3  CLINICAL EXTRACTION]  mdp/extraction
     sections -> term lists -> negation/uncertainty -> doses, frequencies, lab values.
     |
     v
[Stage 4  PATIENT RECORDS]  mdp/records
     patient ID = HMAC(secret key, medical record number). Same MRN -> same pseudonym.
     One JSON per patient, every fact tagged with the documents it came from.
     |
     v
[Stage 5  ANALYTICS]  mdp/analytics
     counts, age groups, lab statistics, completeness; any group under 5 is hidden;
     exports: Excel, JSON, PDF summary, patient CSV.
     |
     v
[Stage 6  WEB APP]  mdp/api  (FastAPI) + static web pages
     login, three roles, audit log, dashboard, patient view, upload.
```

## 3. How Presidio and spaCy help (and what we added)

* **Presidio** (Microsoft's open-source analyzer) is the framework: it runs many "recognizers"
  over the text and returns found identifiers with scores. We use its built-in email, URL and
  IP recognizers.
* **spaCy** (`en_core_web_lg`) is the language model Presidio uses to spot names and places in
  free text ("Diya was monitored overnight").
* **Stock Presidio is not enough for Indian hospital notes.** Measured on 2,854 planted
  identifiers in 200 documents: it missed patient IDs, hospital names, cities and street
  addresses, and it also deleted clinical words (it called "CT" and "Chest X-ray" a person or
  organisation).
* **What we added on top:**
  * custom recognizers for `Label: value` lines, patient IDs, MRNs, Indian phone numbers,
    addresses, hospital names, a place list, titled names (Dr., Mr.), Aadhaar/PAN, reference numbers;
  * an **allow-list** of clinical terms (drugs, tests, procedures) so they are never redacted;
  * **name propagation**: once "Diya Iyer" is found in a header, later "Diya" is removed too;
  * overlap merging, multi-line span splitting, plausibility checks;
  * **date policy**: `redact` (default) or `shift` (all dates moved by a secret per-patient
    offset, so the time between visits survives); ages 90+ become `[AGE_90+]`;
  * a **residual check** that re-scans the output.
* Result on the synthetic set: stock Presidio detects 87.6% (12.5% still readable, only 14 of
  200 documents leak-free); this project detects 100% with 0% readable and 200 of 200 clean.
  Be upfront that these are optimistic (see section 7).

## 4. The live demo (about 15 minutes)

### Before the meeting (do once, not live)

Open VS Code in `C:\mnp`, terminal shows `(.venv) PS C:\mnp>`.

```powershell
git pull
pip install -r requirements-dev.txt
pip install -e .
python -m pytest -q                       # expect: 144 passed
python scripts\generate_synthetic_pii.py  # only if data\synthetic is missing
python scripts\make_sample_pdfs.py --n 10 --edge-cases
python -m mdp.cli init-env                # skip if .env already exists
python -m mdp.cli records --input data\synthetic\documents --out data\output\patients
python -m mdp.cli init-users --force      # COPY the 3 passwords somewhere safe
```

### Live, in this order

| # | Run | What to point at | What to say |
|---|-----|------------------|-------------|
| 1 | `python scripts\show_example.py --index 3` | The three blocks: original, what was removed (counts), anonymized text, extracted facts | "Same document at each stage. Names, phone, ID, address, dates are gone; Migraine, Paracetamol 650 mg, nausea stay. The extractor only sees the anonymized text." |
| 2 | `python -m mdp.cli ingest --input data\synthetic\edge_cases` | The failure table (empty file, binary, wrong type, scanned PDF) | "Bad input never crashes the batch; each gets a clear reason." |
| 3 | `python -m mdp.cli anonymize --input data\synthetic\documents --out data\output\anonymized` then open `data\output\deid_report.json` | The report has counts only, no text | "The report cannot leak: it stores no values and no file names." |
| 4 | `python scripts\evaluate_pii.py` | The table: baseline vs this project | "We measured, not guessed. Baseline 87.6% vs 100%; 14 vs 200 documents with no leak." |
| 5 | `python -m mdp.cli extract --input data\synthetic\documents --out data\output\extracted` then `python scripts\evaluate_extraction.py` | One file in `data\output\extracted`; the evaluation table | "Extraction is rule-based on purpose: deterministic, auditable, works offline." |
| 6 | Open one patient with two documents (command below) | `linked_by`, two `document_ids`, shifted dates, per-document labs | "Documents link only on an exact record number, never on a name." |
| 7 | `python -m mdp.cli analytics` then open `data\output\analytics\analytics.xlsx` and `cohort_summary.pdf` | Diagnoses, age groups, `<5` cells | "Counts under 5 are hidden so a rare case cannot point at a person." |
| 8 | `python -m mdp.cli serve` -> http://127.0.0.1:8000 | Sign in as analyst, then clinician, then admin | See section 5. |
| 9 | `python -m pytest -q` | `144 passed` | "Every stage has automated tests, including privacy tests." |

Open a two-document patient quickly:

```powershell
$f = Get-ChildItem data\output\patients\*.json | Where-Object { (Get-Content $_ -Raw) -match '"document_count": 2' } | Select-Object -First 1
code $f.FullName
```

Side-by-side raw vs redacted (the most convincing slide):

```powershell
$raw = (Get-ChildItem data\synthetic\documents\*.txt)[3].FullName
code --diff $raw (Get-ChildItem data\output\anonymized\*.txt | Select-Object -First 1).FullName
```

(File order differs, so the right-hand file may be a different document; use the
`show_example.py` output when you need a guaranteed matching pair.)

## 5. The web app walk-through

1. **analyst**: dashboard only. Try opening Patient records: it is not even in the menu. "An
   analyst sees aggregates, never a patient."
2. **clinician**: Patient records list, search "diabetes", open a patient. Point out: ID is a
   pseudonym; "Not documented" rather than guessed values; labs outside a *printed* range;
   which document each fact came from; "not a diagnosis" banner.
3. **admin**: Upload and processing: upload a small `.txt`; it is processed and added. Then
   Audit log: every sign-in and patient view is recorded, with an integrity check. "Admins
   manage the system but cannot read patient records (least privilege)."

## 6. Raw data vs extracted data: what to show

| Show | Where | Point |
|---|---|---|
| Raw synthetic note | `data\synthetic\documents\synthetic_medical_0004.txt` | Realistic identifiers and clinical text |
| Answer key | `data\synthetic\ground_truth.jsonl` | Every planted identifier with its position, used to measure leaks |
| Anonymized note | `data\output\anonymized\DOC-*.txt` | Placeholders; clinical terms intact |
| Per-document JSON | `data\output\extracted\DOC-*.json` | Facts with certainty and section |
| Patient JSON | `data\output\patients\PT-*.json` | Pseudonymous, linked, provenance |
| Aggregates | `data\output\analytics\analytics.xlsx`, `cohort_summary.pdf` | Small counts hidden |

Never put raw notes and the web app on screen together for long, and never present
synthetic data as real.

## 7. Honest limits (say these before she asks)

* All data is **synthetic**. Scores are optimistic because the generator and the rules were
  written by the same people. A hand-written test set in other formats scored 38 of 39
  identifiers removed on its first untuned run, which is the more realistic signal.
* Extraction is rule + term list based: unlisted drugs/diseases are missed (recall is the weak
  side). Negation handling is simple (short windows).
* **Not built:** OCR for scanned PDFs (they are rejected with `NEEDS_OCR`), Spark (the
  per-document design parallelises, but nothing runs on Spark), RAG / question answering,
  validation on real hospital data.
* Anonymization is never perfect. The residual check reduces risk; it does not prove safety.
* Authentication is demo-grade (see `docs/LIMITATIONS.md`).

## 8. Questions she is likely to ask

* **Why not just use an LLM?** Sending clinical text to an external model is a privacy risk,
  results vary run to run, and rules are auditable. Rules first; a local model could be added
  later for the hard cases.
* **Why not use Presidio alone?** We measured it: 87.6% detected, hospital names and addresses
  largely missed, clinical terms wrongly deleted.
* **How do you know nothing leaks?** The generator records every planted identifier's text and
  position; evaluation checks whether any appears in the output (0 of 2,854), and a residual
  check re-scans every output. Real data would need human review.
* **Why shift dates instead of deleting them?** To keep the time between visits and length of
  stay while hiding actual dates; the offset comes from a secret key, per patient.
* **Why HMAC for patient IDs?** A plain hash of a record number can be brute-forced (they are
  short); HMAC needs the secret key. Same MRN -> same ID, so records link without storing the MRN.
* **Why not link patients by name and age?** Names are not unique; a wrong merge is worse than
  a missed link.
* **Why hide counts under 5?** Small-cell suppression, the standard safeguard against
  re-identifying a rare case from statistics.
* **What would you do next?** OCR, validation with real (approved) data, more term lists or a
  local model, Spark for large batches, and a question-answering layer over the de-identified
  records.

## 9. If something goes wrong in the demo

| Symptom | Fix |
|---|---|
| `No module named 'presidio_analyzer'` | Wrong environment. Activate `.venv`, then `pip install -r requirements-dev.txt` and `pip install -e .` |
| `Set MDP_PSEUDONYM_KEY` | `python -m mdp.cli init-env` |
| Locked out of the web app | Wait 5 minutes, or stop `serve` (Ctrl+C) and start it again |
| Forgot passwords | `python -m mdp.cli init-users --force` |
| Folder looks empty in VS Code | Click the Explorer refresh icon |
| A command is slow the first time | spaCy loads its model once (about 10 to 20 seconds) |

## 10. Be ready to explain the code

Know where these live, and be able to open them: `src/mdp/pii/recognizers.py` (custom rules),
`src/mdp/pii/allowlist.py`, `src/mdp/pii/anonymizer.py` (date shifting), `src/mdp/extraction/extractor.py`
and `context.py` (negation), `src/mdp/records/linkage.py` (HMAC IDs), `src/mdp/analytics/compute.py`
(suppression), `src/mdp/api/app.py` (roles). If your college requires it, say plainly that you
used an AI coding assistant; either way, read these files once tonight so every choice is yours
to defend.

## 11. Message for the team

See the end of the chat reply, or copy the block below.

```
Hi team, project update (Medical Document Processing).

The pipeline now works end to end on synthetic (fictional) patient data:
1. Intake: reads TXT and digital PDF, validates files, clear error codes.
2. Anonymization: Presidio + spaCy plus our own rules remove names, phones, IDs,
   addresses, dates. On 2,854 planted identifiers: stock Presidio found 87.6%, ours 100%
   with 0 left readable (synthetic data, so optimistic).
3. Clinical extraction: diagnoses, symptoms, medicines (dose/frequency), lab values,
   negation aware ("no chest pain" is not a finding). Missing values stay empty, never guessed.
4. Patient records: one pseudonymous JSON per patient, linked only by exact MRN.
5. Analytics: counts, age groups, lab stats, Excel/JSON/PDF export, groups under 5 hidden.
6. Web app (FastAPI): login with 3 roles (analyst, clinician, admin), audit log, dashboard.
137 automated tests pass.

Repo: github.com/chaitanyashivtare-alt/medical-document-processing
Run: see README (Windows). Details and demo steps: docs/DEMO_GUIDE.md
Not done yet: OCR for scanned PDFs, Spark, question-answering, real-data validation.
Mentor demo is Monday. Please pull, run the tests, and tell me if anything breaks.
```
