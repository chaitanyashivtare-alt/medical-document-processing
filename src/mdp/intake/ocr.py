"""OCR for scanned (image-only) PDFs. Optional: used only when asked for.

Engines, tried in this order:
  1. RapidOCR (`pip install rapidocr-onnxruntime`): PaddleOCR models, runs with pip only.
  2. Tesseract (`pip install pytesseract` + the Tesseract program installed on the computer).

Every page is rendered to an image, read, and the engine's own confidence is kept. Text on a page
that comes out poorly is retried at 90, 180 and 270 degrees and the best reading wins, so rotated
scans work. Nothing is guessed: the confidence is reported with the text so low-quality scans can be
marked "needs checking" and a person compares the values with the original.

Nothing here writes to disk.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field

from .errors import ErrorCode, IntakeError

LOW_PAGE_CONFIDENCE = 0.80       # a page below this is listed as low confidence
MIN_WORDS_PER_PAGE = 3           # fewer than this on every page = nothing readable
RENDER_DPI = 200
_ENGINE_CACHE: dict = {}


@dataclass
class OcrResult:
    text: str
    engine: str
    page_count: int
    mean_confidence: float
    page_confidences: list[float] = field(default_factory=list)
    rotated_pages: list[int] = field(default_factory=list)      # 1-based pages read after rotating
    low_confidence_pages: list[int] = field(default_factory=list)

    def summary(self) -> dict:
        return {"engine": self.engine, "pages": self.page_count,
                "mean_confidence": round(self.mean_confidence, 3),
                "low_confidence_pages": list(self.low_confidence_pages),
                "rotated_pages": list(self.rotated_pages)}


def available_engine() -> str | None:
    if "engine" in _ENGINE_CACHE:
        return _ENGINE_CACHE["engine"]
    name = None
    try:
        import rapidocr_onnxruntime  # noqa: F401
        name = "rapidocr"
    except Exception:  # noqa: BLE001
        try:
            import shutil

            import pytesseract  # noqa: F401
            if shutil.which("tesseract"):
                name = "tesseract"
        except Exception:  # noqa: BLE001
            name = None
    _ENGINE_CACHE["engine"] = name
    return name


def _group_lines(items: list[tuple[float, float, float, float, str, float]]) -> tuple[str, float]:
    """items: (x, y_center, height, width, text, confidence). Join boxes that share a text line."""
    if not items:
        return "", 0.0
    items = sorted(items, key=lambda i: (i[1], i[0]))
    lines: list[list] = []
    for it in items:
        if lines and abs(it[1] - lines[-1][-1][1]) <= max(6.0, 0.55 * lines[-1][-1][2]):
            lines[-1].append(it)
        else:
            lines.append([it])
    out = []
    for ln in lines:
        ln.sort(key=lambda i: i[0])
        out.append(" ".join(i[4] for i in ln))
    weights = [max(1, len(i[4])) for i in items]
    conf = sum(i[5] * w for i, w in zip(items, weights)) / sum(weights)
    return "\n".join(out), conf


def _prepare(img):
    from PIL import ImageOps
    img = ImageOps.autocontrast(img.convert("L"))
    if min(img.size) < 1000:                       # small scans read better when enlarged
        img = img.resize((img.width * 2, img.height * 2))
    return img.convert("RGB")


def _read_rapid(img) -> tuple[str, float]:
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR
    if "rapid" not in _ENGINE_CACHE:
        _ENGINE_CACHE["rapid"] = RapidOCR()
    result, _ = _ENGINE_CACHE["rapid"](np.array(img))
    items = []
    for box, text, score in (result or []):
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append((min(xs), (min(ys) + max(ys)) / 2, max(ys) - min(ys), max(xs) - min(xs),
                      text.strip(), float(score)))
    items = [i for i in items if i[4]]
    text, conf = _group_lines(items)
    tall = sum(1 for i in items if len(i[4]) >= 4 and i[2] > i[3] * 1.3)   # boxes taller than wide
    if items and tall / len(items) > 0.5:       # lines run sideways: this page is rotated
        conf *= 0.3
    return text, conf


def _read_tesseract(img) -> tuple[str, float]:
    import pytesseract
    d = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT, config="--psm 6")
    items = []
    for i, t in enumerate(d["text"]):
        t = (t or "").strip()
        try:
            c = float(d["conf"][i])
        except (TypeError, ValueError):
            continue
        if t and c >= 0:
            items.append((d["left"][i], d["top"][i] + d["height"][i] / 2, d["height"][i], d["width"][i], t, c / 100))
    return _group_lines(items)


_HEADING_WORDS = ("report", "summary", "patient", "hospital", "note", "prescription", "name", "clinic")


def _heading_bonus(text: str) -> float:
    """90 and 270 degrees can read equally well but in opposite order. A page that is the
    right way up starts with a title or the patient block, so favour the reading that does."""
    head = " ".join(text.splitlines()[:3]).lower()
    return 0.06 if any(w in head for w in _HEADING_WORDS) else 0.0


def _tidy(text: str) -> str:
    """OCR often drops spaces ("RekhaBhosale", "Name:Rekha"). Restore the obvious ones."""
    import re
    text = re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", " ", text)           # RekhaBhosale -> Rekha Bhosale
    text = re.sub(r"(?<=[a-z])(?=\d)", " ", text)                   # Type2 -> Type 2
    text = re.sub(r"(?<!\d):(?=[A-Za-z0-9(\[])", ": ", text)         # Name:Rekha -> Name: Rekha (not 10:30)
    return text


def _flipped(text: str) -> bool:
    """Upright text but the page order is reversed: the title is at the bottom."""
    import re
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return False
    if _heading_bonus("\n".join(lines[-3:])) > 0 and _heading_bonus("\n".join(lines[:3])) == 0:
        return True
    # a continuation page has no title, but a section label ("Laboratory Results (continued):")
    # is never the LAST line of an upright page and often the first
    bare = re.compile(r"^[A-Za-z][A-Za-z ()/-]{3,45}:$")
    return bool(bare.match(lines[-1])) and not bare.match(lines[0])


def _read_page(img, engine: str) -> tuple[str, float, int]:
    """Read one page upright; if that is poor or upside down, also try 90, 180 and 270 degrees.

    Returns (text, confidence, degrees rotated)."""
    reader = _read_rapid if engine == "rapidocr" else _read_tesseract
    text, conf = reader(img)
    flipped = _flipped(text)
    if conf >= 0.80 and len(text.split()) >= 8 and not flipped:
        return _tidy(text), conf, 0
    margin = 0.0 if flipped else 0.05
    best, best_score = (text, conf, 0), conf + _heading_bonus(text) - (0.15 if flipped else 0.0)
    for deg in (90, 180, 270):
        t, c = reader(img.rotate(-deg, expand=True))
        score = c + _heading_bonus(t)
        # a rotated reading must be clearly better, otherwise stay with the upright page
        if len(t.split()) >= 8 and score > best_score + margin:
            best, best_score = (t, c, deg), score
    return _tidy(best[0]), best[1], best[2]


def ocr_pdf(data: bytes, *, max_pages: int = 20) -> OcrResult:
    engine = available_engine()
    if engine is None:
        raise IntakeError(ErrorCode.NEEDS_OCR,
                          "scanned PDF, and no OCR engine is installed "
                          "(pip install rapidocr-onnxruntime)")
    try:
        import pdfplumber
        pages: list[str] = []
        confs: list[float] = []
        rotated: list[int] = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > max_pages:
                raise IntakeError(ErrorCode.TOO_MANY_PAGES,
                                  f"scanned PDF has {len(pdf.pages)} pages (OCR limit {max_pages})")
            for n, page in enumerate(pdf.pages, 1):
                img = _prepare(page.to_image(resolution=RENDER_DPI).original)
                text, conf, deg = _read_page(img, engine)
                pages.append(text or "")
                confs.append(conf)
                if deg:
                    rotated.append(n)
    except IntakeError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise IntakeError(ErrorCode.UNREADABLE, f"OCR failed ({type(exc).__name__})") from None
    if all(len(t.split()) < MIN_WORDS_PER_PAGE for t in pages):
        raise IntakeError(ErrorCode.NEEDS_OCR,
                          "OCR found no readable text (blank, very faint or an image such as a scan of a body part)")
    mean = sum(confs) / len(confs)
    return OcrResult("\n\n".join(pages), engine, len(pages), mean, [round(c, 3) for c in confs], rotated,
                     [i + 1 for i, c in enumerate(confs) if c < LOW_PAGE_CONFIDENCE])
