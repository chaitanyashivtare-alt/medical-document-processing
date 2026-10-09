import os
import sys

os.environ["PYSPARK_PYTHON"] = sys.executable
os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable

from pathlib import Path
import json

from pyspark.sql import SparkSession
from presidio_analyzer import AnalyzerEngine
from presidio_anonymizer import AnonymizerEngine


# --------------------------------------------------
# PROJECT PATHS
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]

INPUT_DIR = PROJECT_ROOT / "data" / "synthetic_pii"
OUTPUT_DIR = PROJECT_ROOT / "data" / "processed"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------
# CHECK INPUT DATA
# --------------------------------------------------

files = sorted(INPUT_DIR.glob("*.txt"))

print("=" * 60)
print("MEDICAL DOCUMENT PII DETECTION")
print("=" * 60)

print(f"Input folder: {INPUT_DIR}")
print(f"Documents found: {len(files)}")

if not files:
    raise FileNotFoundError(
        f"No TXT files found in:\n{INPUT_DIR}"
    )


# --------------------------------------------------
# START PYSPARK
# --------------------------------------------------

spark = (
    SparkSession.builder
    .appName("MedicalDocumentPIIDetection")
    .master("local[*]")
    .getOrCreate()
)


# --------------------------------------------------
# START PRESIDIO
# --------------------------------------------------

analyzer = AnalyzerEngine()
anonymizer = AnonymizerEngine()


# --------------------------------------------------
# LOAD DOCUMENTS
# --------------------------------------------------

documents = []

for file in files:

    text = file.read_text(
        encoding="utf-8",
        errors="replace"
    )

    documents.append(
        (file.name, text)
    )


# --------------------------------------------------
# CREATE SPARK DATAFRAME
# --------------------------------------------------

df = spark.createDataFrame(
    documents,
    ["filename", "text"]
)

print(f"Spark documents loaded: {df.count()}")


# --------------------------------------------------
# PRESIDIO ANALYSIS
# --------------------------------------------------

results = []

for row in df.collect():

    analysis = analyzer.analyze(
        text=row["text"],
        language="en"
    )

    anonymized = anonymizer.anonymize(
        text=row["text"],
        analyzer_results=analysis
    )

    detected_entities = []

    for result in analysis:

        detected_entities.append({
            "entity": result.entity_type,
            "start": result.start,
            "end": result.end,
            "score": round(result.score, 3)
        })

    results.append({
        "filename": row["filename"],
        "original_text": row["text"],
        "detected_pii": detected_entities,
        "anonymized_text": anonymized.text
    })


# --------------------------------------------------
# SAVE JSON RESULTS
# --------------------------------------------------

output_file = OUTPUT_DIR / "pii_detection_results.json"

with open(
    output_file,
    "w",
    encoding="utf-8"
) as f:

    json.dump(
        results,
        f,
        indent=2,
        ensure_ascii=False
    )


# --------------------------------------------------
# DISPLAY FIRST RESULT
# --------------------------------------------------

first = results[0]

print("\n" + "=" * 60)
print("SAMPLE RESULT")
print("=" * 60)

print("\nORIGINAL DOCUMENT:")
print(first["original_text"])

print("\nDETECTED PII:")
print(json.dumps(
    first["detected_pii"],
    indent=2
))

print("\nANONYMIZED DOCUMENT:")
print(first["anonymized_text"])

print("\n" + "=" * 60)
print("COMPLETED")
print("=" * 60)

print(f"Results saved to:")
print(output_file)


# --------------------------------------------------
# STOP SPARK
# --------------------------------------------------

spark.stop()