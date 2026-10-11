"""Demo helper: show ONE synthetic document at every stage of the pipeline.

    python scripts\\show_example.py                  # first document
    python scripts\\show_example.py --index 7        # another document
    python scripts\\show_example.py --file path\\to\\note.txt

Prints: (1) the original text, (2) what was found and removed (types and counts only),
(3) the anonymized text, (4) the extracted clinical facts. Synthetic data only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mdp.cleaning.text_cleaner import clean_text          # noqa: E402
from mdp.extraction import ClinicalExtractor               # noqa: E402
from mdp.pii import Deidentifier                           # noqa: E402

BAR = "=" * 78


def banner(title: str) -> None:
    print(f"\n{BAR}\n{title}\n{BAR}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--file", help="a .txt file (default: one synthetic document)")
    ap.add_argument("--index", type=int, default=0, help="which synthetic document (0-based)")
    ap.add_argument("--folder", default="data/synthetic/documents")
    args = ap.parse_args()

    if args.file:
        path = Path(args.file)
    else:
        files = sorted(Path(args.folder).glob("*.txt"))
        if not files:
            print(f"No .txt files in {args.folder}. Run: python scripts\\generate_synthetic_pii.py")
            return 1
        path = files[min(args.index, len(files) - 1)]
    original = path.read_text(encoding="utf-8")

    banner("1. ORIGINAL DOCUMENT (synthetic, contains fictional personal details)")
    print(original)

    cleaned = clean_text(original).text
    deid = Deidentifier(date_policy="redact", ner_hints=True)
    result = deid.run(cleaned)

    banner("2. WHAT THE PII DETECTOR FOUND (counts only, never the values)")
    for entity, n in result.counts().items():
        print(f"   {entity:<24}{n}")
    print(f"   residual check: {result.residual.status}")

    banner("3. ANONYMIZED TEXT (this is all the later stages ever see)")
    print(result.text)

    banner("4. EXTRACTED CLINICAL FACTS (from the anonymized text)")
    rec = ClinicalExtractor().extract(result.text, document_id="DEMO")
    view = {
        "age": rec["demographics"]["age"] and rec["demographics"]["age"]["value"],
        "gender": rec["demographics"]["gender"] and rec["demographics"]["gender"]["value"],
        "diagnoses": [d["name"] for d in rec["diagnoses"]],
        "symptoms": [{"name": s["name"], "certainty": s["certainty"]} for s in rec["symptoms"]],
        "negated_mentions (NOT counted as findings)": [m["name"] for m in rec["negated_mentions"]],
        "procedures": [p["name"] for p in rec["procedures"]],
        "medications": [{k: m[k] for k in ("name", "dose", "frequency", "route", "duration")} for m in rec["medications"]],
        "lab_results": [{k: l[k] for k in ("test", "value", "unit", "reference_range", "within_stated_range")}
                        for l in rec["lab_results"]],
        "missing_fields (never guessed)": rec["missing_fields"],
    }
    print(json.dumps(view, indent=2, ensure_ascii=True))
    print("\nNot a diagnosis. Values are only what the document states; anything absent stays null.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
