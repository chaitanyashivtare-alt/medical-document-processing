"""Inspect a local MultiSynDS copy (never committed to git).

Usage: python scripts/inspect_dataset.py [path/to/MultiSynDS]
"""
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Dataset location: CLI argument, else the default under data/raw/
DATASET_PATH = (
    Path(sys.argv[1]) if len(sys.argv) > 1
    else REPO_ROOT / "data" / "raw" / "MultiSynDS" / "MultiSynDS"
)

# Folders we want to inspect
folders = ["en", "es", "nl", "original"]

print("=" * 60)
print("MultiSynDS DATASET INSPECTION")
print("=" * 60)

for folder_name in folders:
    folder_path = DATASET_PATH / folder_name

    if not folder_path.exists():
        print(f"\n{folder_name}: Folder not found")
        continue

    files = list(folder_path.rglob("*"))

    file_list = [f for f in files if f.is_file()]

    print(f"\n{folder_name}/")
    print(f"Total files: {len(file_list)}")

    # Count extensions
    extensions = {}

    for file in file_list:
        ext = file.suffix.lower() or "[no extension]"
        extensions[ext] = extensions.get(ext, 0) + 1

    print("File types:")
    for ext, count in extensions.items():
        print(f"  {ext}: {count}")

# Specifically inspect original TXT documents
txt_path = DATASET_PATH / "original" / "txt"

print("\n" + "=" * 60)
print("ORIGINAL TXT DOCUMENTS")
print("=" * 60)

if txt_path.exists():

    txt_files = list(txt_path.glob("*.txt"))

    print(f"Total TXT documents: {len(txt_files)}")

    if txt_files:
        print("\nFirst 5 documents:")

        for file in txt_files[:5]:
            print(f"  {file.name} - {file.stat().st_size} bytes")

        # Read first document
        sample_file = txt_files[0]

        print("\n" + "=" * 60)
        print(f"SAMPLE DOCUMENT: {sample_file.name}")
        print("=" * 60)

        text = sample_file.read_text(encoding="utf-8", errors="replace")

        print(text[:3000])

        print("\n" + "=" * 60)
        print(f"Characters: {len(text)}")
        print(f"Lines: {len(text.splitlines())}")
        print("=" * 60)

else:
    print("original/txt folder not found.")