"""One-to-three page summary PDF of the aggregate analytics (suppressed values only)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK, MUTED, PRIMARY, RULE = "#15252c", "#566972", "#0d5a73", "#d6dfe3"


def _cell(v) -> str:
    return "-" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))


def _table(header: list[str], rows: list[list], widths: list[float] | None = None) -> Table:
    t = Table([header] + rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5), ("FONT", (0, 1), (-1, -1), "Helvetica", 8.5),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor(MUTED)),
        ("TEXTCOLOR", (0, 1), (-1, -1), colors.HexColor(INK)),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor(PRIMARY)),
        ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor(RULE)),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return t


def write_summary_pdf(a: dict, path: str | Path) -> None:
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], fontName="Helvetica-Bold", fontSize=18,
                        textColor=colors.HexColor(INK), spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=11.5,
                        textColor=colors.HexColor(PRIMARY), spaceBefore=12, spaceAfter=4)
    body = ParagraphStyle("b", parent=ss["BodyText"], fontName="Helvetica", fontSize=9,
                          leading=12, textColor=colors.HexColor(INK))
    small = ParagraphStyle("s", parent=body, fontSize=8, textColor=colors.HexColor(MUTED), leading=10.5)
    t = a["totals"]
    k = a["min_cell_size"]
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=16 * mm,
                            title="Cohort summary", author="Medical Document Processing")
    story = [
        Paragraph("Cohort summary", h1),
        Paragraph(f"De-identified clinical documents. Generated "
                  f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. Values below {k} are shown as &lt;{k}.", small),
        Spacer(1, 8),
        _table(["Measure", "Value"], [
            ["Patients", _cell(t["patients"])], ["Documents processed", _cell(t["documents"])],
            ["Patients with several documents", _cell(t["patients_with_multiple_documents"])],
            ["Patients with extraction warnings", _cell(t["patients_with_warnings"])]], [90 * mm, 30 * mm]),
    ]

    def ranked(title: str, rows: list[dict], limit: int = 10):
        if rows:
            story.append(Paragraph(title, h2))
            story.append(_table(["Name", "Patients", "Share"],
                                [[r["name"], _cell(r["patients"]),
                                  "-" if r["percent"] is None else f"{r['percent']}%"] for r in rows[:limit]],
                                [90 * mm, 25 * mm, 25 * mm]))

    ranked("Most common diagnoses (stated)", a["diagnoses"])
    ranked("Most prescribed medications", a["medications"])
    ranked("Most common symptoms (stated)", a["symptoms"], 8)
    ranked("Procedures and tests", a["procedures"], 8)
    story.append(Paragraph("Age groups and gender", h2))
    story.append(_table(["Age group", "Patients"], [[r["group"], _cell(r["patients"])] for r in a["age_groups"]],
                        [50 * mm, 30 * mm]))
    story.append(Spacer(1, 6))
    story.append(_table(["Gender (as stated)", "Patients"], [[r["group"].capitalize(), _cell(r["patients"])]
                                                            for r in a["gender"]], [50 * mm, 30 * mm]))
    shown = [x for x in a["lab_summary"] if x["min"] is not None]
    if shown:
        story.append(Paragraph("Laboratory results", h2))
        story.append(_table(["Test", "Pat.", "Min", "Median", "Max", "Unit", "Outside printed range"],
                            [[x["test"], _cell(x["patients"]), _cell(x["min"]), _cell(x["median"]), _cell(x["max"]),
                              ", ".join(x["units"]) or "-",
                              f"{x['outside_stated_range']} of {x['with_stated_range']}" if x["with_stated_range"] else "-"]
                             for x in shown],
                            [48 * mm, 14 * mm, 16 * mm, 18 * mm, 16 * mm, 20 * mm, 36 * mm]))
    los = a["length_of_stay"]
    story.append(Paragraph("Length of stay", h2))
    story.append(Paragraph(
        f"Median {_cell(los['median'])} days (min {_cell(los['min'])}, max {_cell(los['max'])}) over "
        f"{los['encounters_with_value']} encounters." if los["median"] is not None
        else f"Not reported: {los['note']}.", body))
    story.append(Paragraph("Data completeness", h2))
    story.append(_table(["Field missing in every document", "Patients"],
                        [[m["field"].replace("_", " ").capitalize(), _cell(m["patients_missing"])]
                         for m in a["missing_fields"]] or [["None", "-"]], [90 * mm, 30 * mm]))
    story.append(Spacer(1, 10))
    story.append(Paragraph(" ".join(a["notes"]), small))
    doc.build(story)
