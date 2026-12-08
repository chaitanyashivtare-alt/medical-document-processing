# Advanced evaluation, learned de-identification and cited Q&A

Everything here uses **fictional, synthetic text**. No real patient data was used or is needed.
Numbers below were produced by the commands shown, on this repository at the commit that adds this file.

## 1. Why the earlier "100%" was not a result

The first benchmark (`scripts/generate_synthetic_pii.py`) uses one note template and a tiny vocabulary
written by the same person who wrote the rules. 100% there only shows the rules handle the formats we thought of.

`src/mdp/evaluation/` builds a second corpus that is deliberately harder:

| Split | Docs | What it tests |
|---|---|---|
| `train` | 800 | 4 note families (discharge, referral, lab report, radiology), ~70 first names, 50 surnames, 10 hospitals |
| `dev` | 150 | same distribution (used for choosing hyper-parameters) |
| `test_id` | 200 | same distribution, fresh documents |
| `test_shift` | 300 | **4 unseen note families** (prescription, nursing note, insurance claim form, clinic shorthand), **unseen names and hospitals**, Indian identifiers (Aadhaar with valid Verhoeff checksum, PAN, ABHA, policy and account numbers, doctor registration numbers), 65% of documents with OCR-style noise |

It also contains hard negatives that must *not* be redacted (eponymous diseases, brand drugs, lab names, ages).

Metrics (`mdp.evaluation.metrics`): a gold span counts as found when at least 90% of its characters are covered;
precision is judged per predicted span; over-redaction is the share of "keep" spans that got redacted;
"zero-leak documents" is the share of documents where every identifier was found. 95% confidence
intervals come from a bootstrap over documents (500 resamples).

```
python scripts/evaluate_systems.py --splits dev test_id test_shift
```

## 2. Results

Held-out **`test_shift`** (300 documents, 2,378 identifiers; unseen formats and names):

| System | Recall [95% CI] | Precision | Zero-leak docs | Characters leaked | Over-redaction |
|---|---|---|---|---|---|
| Stock Presidio + spaCy | 62.5% [59.8, 64.5] | 66.5% | 3.0% | 31.6% | 17.9% |
| MedSecure rules | 68.0% [65.3, 70.4] | 88.4% | 10.0% | 29.1% | 5.4% |
| CRF (trained here, recall-first threshold 0.1) | 74.7% [71.5, 78.2] | 88.3% | 37.0% | 18.3% | 5.9% |
| **Rules + CRF (union)** | **87.4% [85.4, 89.3]** | 81.3% | **44.0%** | **9.0%** | 11.2% |
| Rules + CRF (routed) | 84.6% [82.4, 86.9] | 81.6% | 40.3% | 9.8% | 10.8% |

Recall by class on `test_shift`:

| Class | Presidio | Rules | CRF | Union |
|---|---|---|---|---|
| Person | 70.6% | 69.2% | 64.5% | 84.5% |
| Organisation | 53.7% | 56.0% | 83.3% | 86.7% |
| Address | 26.5% | 35.1% | 72.4% | 78.9% |
| Date | 78.7% | 88.2% | 81.1% | 97.3% |
| Contact | 92.4% | 91.6% | 83.3% | 96.7% |
| ID | 30.9% | 57.3% | 82.8% | 84.0% |

In-distribution (`test_id`): rules 88.8% recall, CRF 99.7%, union 99.7%. **The in-distribution numbers are not
informative** (a sequence model can learn four templates); `test_shift` is the number to look at.

What these numbers say:

* **The rule stack generalises poorly** to new formats: 68% recall, and only 10% of shifted documents are leak-free.
  Doctor registration numbers (7% found by the union) and many address styles are not covered by any rule.
* **Combining rules and a learned model helps most** (+19 points recall over rules alone), because their errors
  differ (rules are good at checksummed IDs and dates; the CRF is better at names, hospitals and addresses).
  The cost is lower precision: more clinical words get redacted.
* **No system here is safe to use alone.** The best hybrid still leaks something in 56% of shifted documents.
  Its most common misses are unseen hospital names, single first names and addresses.
* Intervals are for *this* synthetic distribution; they say nothing about real hospital text.

### Group splits, threshold choice, ablation

* **Leave-one-family-out CV** (`scripts/train_deid.py --cv`): each of the four training note families is held out in
  turn, giving a validation signal that resembles distribution shift. Pooled held-out recall 81.2% (Viterbi) to 84.1%
  (threshold 0.1). The recall-first threshold of 0.1 was chosen from this CV, **not** from `test_shift`.
* **Feature ablation** (CRF only, recall on `test_shift`): all features 66.9%; without digit features 61.3%; without
  shape or affix features 64.7%; **without line-position features 75.7%**: those features memorise the training
  templates and hurt under shift. This is a finding about my first feature design, not something to hide.
* **Transformer**: a tiny BERT trained from scratch on this small corpus reaches 91.1% recall in-distribution but only
  **38.6% on `test_shift`** (62.1% precision). It is a smoke test of the pipeline (`scripts/finetune_transformer.py --tiny`),
  not evidence about pretrained models.

### Not run here (needs your machine)

* Fine-tuning a **pretrained** encoder (for example `bert-base-cased` or a clinical BERT): needs Hugging Face downloads
  and a GPU. Run `python scripts/finetune_transformer.py --pretrained <model id>`; it writes the same JSON report.
  I have **not** run it, so I make no claim about its accuracy.
* Evaluation on **real or third-party** clinical text. That remains the main missing piece.
* A local LLM answerer via Ollama (section 3).

## 3. Cited question answering over de-identified records

`src/mdp/rag/`: ask a question about one patient; get an answer copied from that patient's **de-identified** notes,
with the source shown, or an explicit "I can't find that".

* Only de-identified text is stored for search (`data/output/deid_text/`), and only for documents whose residual
  identifier check was clean. Retrieval is always restricted to the requested patient.
* Retrieval: BM25 plus character n-gram TF-IDF, fused by reciprocal-rank fusion. Offline, no downloads.
* Cite-or-abstain, applied to every answer: (1) the retrieved text must cover enough of the question's key terms,
  (2) every sentence must cite a retrieved source, (3) every number must appear in the cited source, (4) most words must
  be supported by it. Otherwise the system abstains.
* The default answerer is extractive (it copies lines, so it cannot invent content). A local-LLM answerer for Ollama is
  included; its output goes through the same checks. It is unit-tested with a fake server only.
* API `POST /api/ask` (admin, clinician). Questions containing names or identifiers are refused; the question text is
  never written to the audit log (only its length and whether the answer was abstained).

Evaluation (`python scripts/evaluate_rag.py`): 72 synthetic notes, 12 patients, 464 questions: 392 answerable
(lab value at a dated visit, "latest" lab, current medications, medications and diagnosis at a visit, lab names
paraphrased) and 72 unanswerable. Gold answers come from the planted ground truth. Question templates are mine, so this
measures this question style only.

| Retrieval | Typos in question | Recall@4 | Answered correctly | Cited the right visit | Answered an unanswerable question | Wrongly abstained |
|---|---|---|---|---|---|---|
| BM25 | no | 94.1% | 84.9% | 84.9% | 0.0% | 15.1% |
| TF-IDF (chars) | no | 100% | 84.9% | 84.9% | 0.0% | 15.1% |
| Fused | no | 100% | 84.9% | 84.9% | 0.0% | 15.1% |
| BM25 | yes | 56.4% | 48.5% | 48.0% | 0.0% | 49.7% |
| Fused | yes | 95.2% | 69.6% | 69.4% | 0.0% | 28.3% |
| Fused, **no abstention gate** | no | 100% | 91.3% | 91.3% | **15.3%** [8.3, 25.0] | 2.3% |

* The abstention gate takes unsupported answers on unanswerable questions from 15.3% to 0 of 72 (with 0 observed in 72,
  the 95% upper bound is about 4%), at the price of refusing more valid questions (2.3% to 15.1%).
* By kind, clean questions: diagnosis, lab at a date, "latest" lab, medications and current medications all 100%;
  **paraphrased lab names ("glycated haemoglobin" for HbA1c) only 13%**. The right chunk is retrieved but the gate
  refuses because the words differ. A synonym list or dense embeddings would address it; not done.
* Typos hurt: lexical BM25 collapses (56% recall), character n-grams hold up (95%), but the key-term check and the
  "latest" keyword still miss misspelled words, so many valid questions are refused.
* An earlier version of the retrieval scored generic words ("patient", "taking") and failed on undated questions such
  as "Which medications is the patient taking?"; the web UI test caught it. It now scores content words only.
* Dense embeddings (`sentence-transformers`) are supported by the index interface but were **not run**.

## 4. Reproduce

```
pip install -r requirements.txt          # includes scikit-learn (benchmark, cited Q&A)
pip install -r requirements-ml.txt       # adds sklearn-crfsuite (CRF experiments)
python scripts/evaluate_systems.py       # benchmark: Presidio, rules (writes data/output/eval/*.json)
python scripts/train_deid.py --cv --ablate --compare --threshold 0.1
python scripts/finetune_transformer.py --tiny
python scripts/evaluate_rag.py
python -m pytest
```
