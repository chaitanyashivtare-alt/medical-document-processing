"""Build fake 'phone scans' for the OCR tests: text drawn onto page images and saved as image-only
PDFs (no text layer), with optional rotation, blur, noise and skew. Everything here is synthetic."""
from __future__ import annotations

import io
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
PAGE = (1240, 1754)          # A4 at 150 dpi


def render_page(lines: list[str], *, size: int = 30) -> Image.Image:
    img = Image.new("RGB", PAGE, "white")
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, size)
    y = 90
    import textwrap
    wrapped = [w for ln in lines for w in (textwrap.wrap(ln, 62) or [""])]
    for ln in wrapped:
        d.text((90, y), ln, fill="black", font=f)
        y += int(size * 1.7)
    return img


def degrade(img: Image.Image, *, blur: float = 0, noise: int = 0, skew: float = 0,
            seed: int = 1) -> Image.Image:
    if skew:
        img = img.rotate(skew, expand=False, fillcolor="white", resample=Image.BICUBIC)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    if noise:
        rnd = random.Random(seed)
        px = img.load()
        w, h = img.size
        for _ in range(w * h // 12):
            x, y = rnd.randrange(w), rnd.randrange(h)
            v = rnd.randrange(255 - noise, 256) if rnd.random() < 0.5 else rnd.randrange(0, noise)
            px[x, y] = (v, v, v)
    return img


def to_pdf(pages: list[Image.Image]) -> bytes:
    buf = io.BytesIO()
    pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:], resolution=150.0)
    return buf.getvalue()


LAB_P1 = [
    "CITY CLINICAL LABORATORY - BLOOD TEST REPORT",
    "",
    "Patient Name: Test Patient One",
    "Medical Record Number: MRN-771001",
    "Gender: Female",
    "Age: 52",
    "Attending Physician: Dr. Meera Kulkarni",
    "",
    "Laboratory Results:",
    "Collection Date: 05/03/2026",
    "Hemoglobin: 9.4 g/dL (Ref: 12.0-15.5)",
    "HbA1c: 7.9 % (Ref: 4.0-5.6)",
]
LAB_P2 = [
    "Laboratory Results (continued):",
    "Fasting Blood Glucose: 151 mg/dL (Ref: 70-99)",
    "Serum Creatinine: 1.9 mg/dL (Ref: 0.6-1.2)",
    "",
    "Diagnosis:",
    "Type 2 Diabetes Mellitus",
    "",
    "Medications:",
    "Metformin 500 mg twice daily",
]


def lab_scan(*, rotate: int = 0, **deg) -> bytes:
    pages = [degrade(render_page(LAB_P1), **deg), degrade(render_page(LAB_P2), **deg)]
    if rotate:
        pages = [p.rotate(rotate, expand=True) for p in pages]
    return to_pdf(pages)
