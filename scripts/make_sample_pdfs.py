"""Turn synthetic .txt documents into DIGITAL PDFs (and optional edge cases).

Used for demos and tests of the PDF intake path. Everything is fictional.

    python scripts/make_sample_pdfs.py --n 10
    python scripts/make_sample_pdfs.py --n 10 --edge-cases
"""

from __future__ import annotations

import argparse
import io
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfgen import canvas

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SRC = REPO_ROOT / "data" / "synthetic" / "documents"
DEFAULT_OUT = REPO_ROOT / "data" / "synthetic" / "pdf"

LINES_PER_PAGE = 48


def render_pdf(text: str, *, footer: bool = True,
               lines_per_page: int = LINES_PER_PAGE,
               password: str | None = None) -> bytes:
    """Render text as a text-based (digital) PDF, optionally with page footers."""
    lines = text.splitlines()
    pages = [lines[i:i + lines_per_page]
             for i in range(0, max(len(lines), 1), lines_per_page)]
    buf = io.BytesIO()
    kwargs = {"encrypt": StandardEncryption(password, canPrint=1)} if password else {}
    c = canvas.Canvas(buf, pagesize=A4, **kwargs)
    _, height = A4
    for n, page_lines in enumerate(pages, start=1):
        c.setFont("Helvetica", 10)
        y = height - 50
        for line in page_lines:
            c.drawString(50, y, line)
            y -= 14
        if footer:
            c.setFont("Helvetica", 8)
            c.drawString(250, 30, f"Page {n} of {len(pages)}")
        c.showPage()
    c.save()
    return buf.getvalue()


def scanned_pdf_bytes() -> bytes:
    """A PDF whose only content is an image (no text layer): needs OCR."""
    from PIL import Image, ImageDraw
    from reportlab.lib.utils import ImageReader

    img = Image.new("L", (600, 800), 255)
    draw = ImageDraw.Draw(img)
    for y in range(60, 740, 40):
        draw.line([(50, y), (550, y)], fill=0, width=3)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.drawImage(ImageReader(img), 0, 0, width=A4[0], height=A4[1])
    c.showPage()
    c.save()
    return buf.getvalue()


def write_edge_cases(out_dir: Path, sample_text: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "scanned_image_only.pdf").write_bytes(scanned_pdf_bytes())
    (out_dir / "password_protected.pdf").write_bytes(
        render_pdf(sample_text, password="secret"))
    (out_dir / "corrupt.pdf").write_bytes(b"%PDF-1.4\nthis is not a real pdf body")
    (out_dir / "fake.pdf").write_bytes(b"just plain text renamed to .pdf")
    (out_dir / "empty.txt").write_bytes(b"")
    (out_dir / "whitespace_only.txt").write_bytes(b"   \n\n  \t \n")
    (out_dir / "binary.txt").write_bytes(b"abc\x00\x01\x02def" * 10)
    (out_dir / "notes.docx").write_bytes(b"PK\x03\x04 not supported")
    (out_dir / "latin1.txt").write_bytes(
        "Patient: caf\xe9 test\nDiagnosis: Asthma\n".encode("latin-1"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--src", type=Path, default=DEFAULT_SRC)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--n", type=int, default=10, help="how many documents to convert")
    ap.add_argument("--edge-cases", action="store_true",
                    help="also write broken/unsupported files into <out>/../edge_cases")
    args = ap.parse_args()

    sources = sorted(args.src.glob("*.txt"))[: args.n]
    if not sources:
        raise SystemExit(f"No .txt files in {args.src}. Run "
                         "scripts/generate_synthetic_pii.py first.")
    args.out.mkdir(parents=True, exist_ok=True)
    for src in sources:
        text = src.read_text(encoding="utf-8")
        (args.out / f"{src.stem}.pdf").write_bytes(render_pdf(text))
    print(f"Wrote {len(sources)} digital PDFs to {args.out}")

    if args.edge_cases:
        edge = args.out.parent / "edge_cases"
        write_edge_cases(edge, sources[0].read_text(encoding="utf-8"))
        print(f"Wrote edge-case files to {edge}")


if __name__ == "__main__":
    main()
