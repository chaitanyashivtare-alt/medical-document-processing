# data/

Everything in this folder except `sample/` and this file is git-ignored.

- `synthetic/`  generated fictional documents + `ground_truth.jsonl`
- `raw/`        local copies of external datasets (e.g. MultiSynDS) and any originals; protected, never committed
- `output/`     pipeline outputs (anonymized text, patient JSON, reports)

Never place real patient data in a repository or send it to an external service.
