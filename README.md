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
| 1 | Intake (TXT / digital PDF), cleaning, validation | planned |
| 2 | PII detection (Presidio + custom recognizers), anonymization, evaluation | planned |
| 3 | Clinical information extraction | planned |
| 4 | Pseudonymous patient records (JSON) | planned |
| 5 | Analytics, CSV / Excel reports | planned |
| 6 | FastAPI service + web interface with role-based views | planned |
| 7 | Optional Spark engine, PDF report, final docs | planned |

## Setup

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m spacy download en_core_web_lg
cp .env.example .env               # Windows: copy .env.example .env
```

## Run (current stage)

```bash
# 1. Generate 200 fictional documents + ground-truth labels
python scripts/generate_synthetic_pii.py --n 200 --seed 42

# 2. Run the tests
python -m pytest

# 3. (Optional) inspect a local MultiSynDS copy
python scripts/inspect_dataset.py path/to/MultiSynDS
```

Output goes to `data/synthetic/` (`documents/*.txt`, `ground_truth.jsonl`,
`metadata.json`). Everything under `data/` is git-ignored.

## Data protection rules

- Originals and generated outputs live under `data/` and are never committed.
- Use only synthetic or properly de-identified data. Never upload real patient
  data to a public repository or an external service.

## Legacy file

`pii_detector.py` is the original prototype. It is superseded in Stage 2 (it
used a different input path and wrote raw text to its output). Do not use it
on real data.
