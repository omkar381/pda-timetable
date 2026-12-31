"""PDF exports in the college's own format (ReportLab)."""
from __future__ import annotations

import io
import time
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .checker import Flat
from .excel_io import cell_items
from .layout import allotment_boxes, college_matrix, columns, ordered_sections, section_label
from .models import TermData

EMBLEM = Path(__file__).resolve().parent.parent / "static" / "brand" / "pda-emblem.png"

INK = colors.HexColor("#111827")
LINE = colors.HexColor("#4b5563")
SHADE_LAB = colors.HexColor("#d9d9d9")
SHADE_SHARED = colors.HexColor("#ececec")
SHADE_HEAD = colors.HexColor("#e5e7eb")
SHADE_LUNCH = colors.HexColor("#f3f4f6")
SHADE_CLOSED = colors.HexColor("#f1f1f1")
BAD = colors.HexColor("#fde2e2")


def _ps(name, size, bold=False, align=TA_CENTER, leading=None):
    return ParagraphStyle(name, fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size, leading=leading or size * 1.18, alignment=align, textColor=INK)


S_CELL = _ps("cell", 5.9, leading=6.6)
S_CELL_B = _ps("cellb", 6.2, bold=True, leading=7)
S_HEAD = _ps("head", 6.6, bold=True)
S_SMALL = _ps("small", 5.4)
S_LEFT = _ps("left", 6.4, align=TA_LEFT, leading=7.6)
S_BOX = _ps("box", 5.7, align=TA_LEFT, leading=6.6)
S_BOX_T = _ps("boxt", 6.8, bold=True)
S_SIG = _ps("sig", 8.5, bold=True)


def P(text, style=S_CELL):
    return Paragraph(escape(text or "").replace("\n", "<br/>"), style)


def _letterhead(data: TermData, title: str, width: float):
    st = data.settings
    lines = []
    if st.society:
        lines.append(Paragraph(escape(st.society.upper()), _ps("soc", 8.5, bold=True)))
    lines.append(Paragraph(escape((st.institution or "").upper()), _ps("inst", 12.5, bold=True, leading=15)))
    if st.affiliation:
        lines.append(Paragraph(escape(st.affiliation), _ps("aff", 7.5)))
    if st.department:
        lines.append(Paragraph(escape(st.department.upper()), _ps("dep", 9, bold=True, leading=11)))
    lines.append(Spacer(1, 1.5))
    lines.append(Paragraph(escape(title.upper()), _ps("tt", 9.5, bold=True, leading=12)))
    logo = Image(str(EMBLEM), width=19 * mm, height=19 * mm * 360 / 345) if EMBLEM.exists() else ""
    t = Table([[logo, lines, ""]], colWidths=[24 * mm, width - 48 * mm, 24 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (0, 0), "LEFT"),
                           ("LINEBELOW", (0, 0), (-1, 0), 1.2, INK), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return t


CREDIT = "Developed by Kaotilya Business Technologies"


def _footer(data: TermData, stamp: str, credit: str = ""):
    """The line at the foot of a page. ``credit``: who made the software, very small under it (timetables only, not examination papers)."""
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 6.5)
        canvas.setFillColor(colors.HexColor("#6b7280"))
        w, _ = doc.pagesize
        y = (8.4 if credit else 6) * mm
        canvas.drawString(doc.leftMargin, y, f"{data.settings.institution}  ·  {data.settings.department}")
        canvas.drawRightString(w - doc.rightMargin, y, f"{stamp}  ·  Page {doc.page}")
        if credit:
            canvas.setFont("Helvetica", 4.5)
            canvas.drawCentredString(w / 2, 4.4 * mm, credit)
        canvas.restoreState()

    return draw


def _signatures(data: TermData, width: float, semester: str = ""):
    sigs = data.settings.signatures_for(semester) or []
    if not sigs:
        return Spacer(1, 1)
    cells = [[Paragraph("<br/><br/>" + escape("SIGNATURE OF " + s.upper()), S_SIG) for s in sigs]]
    t = Table(cells, colWidths=[width / len(sigs)] * len(sigs))
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    return t


def _doc(buf, pagesize, title):
    return SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=8 * mm, rightMargin=8 * mm, topMargin=8 * mm, bottomMargin=11 * mm, title=title, author="Department Timetable")


# ------------------------------------------------------------------ master


def master_pdf(data: TermData, flats: list[Flat], title: str, bad: set | None = None) -> bytes:
    buf = io.BytesIO()
    doc = _doc(buf, A4, title)
    W = A4[0] - 16 * mm
    stamp = time.strftime("Generated %d-%m-%Y %H:%M")
    m = college_matrix(data, flats, bad or set())
    cols = m["columns"]
    lunch_w = 7 * mm
    day_w, sec_w = 8 * mm, 10 * mm
    nper = sum(1 for c in cols if c["kind"] == "period")
    per_w = (W - day_w - sec_w - lunch_w * sum(1 for c in cols if c["kind"] == "lunch")) / max(1, nper)
    widths = [day_w, sec_w] + [lunch_w if c["kind"] == "lunch" else per_w for c in cols]

    head = [P("Day", S_HEAD), P("Sem /\nPeriod", S_HEAD)] + [
        P(f"{c['label'] if c['kind'] == 'period' else ''}\n{c['time']}", S_HEAD) for c in cols
    ]
    story = []
    days = m["days"]
    per_page = 3 if len(days) > 3 else len(days)
    for start in range(0, len(days), per_page):
        story.append(_letterhead(data, title, W))
        story.append(Spacer(1, 3))
        rows = [head]
        style = [
            ("GRID", (0, 0), (-1, -1), 0.4, LINE),
            ("BOX", (0, 0), (-1, -1), 1.0, INK),
            ("BACKGROUND", (0, 0), (-1, 0), SHADE_HEAD),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 1.2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 1.2),
            ("TOPPADDING", (0, 0), (-1, -1), 0.8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0.8),
        ]
        for i, c in enumerate(cols):
            if c["brk"] == "short":
                style.append(("LINEAFTER", (2 + i, 0), (2 + i, -1), 1.1, INK))
        for d in days[start:start + per_page]:
            r0 = len(rows)
            for ri, row in enumerate(d["rows"]):
                line = [P(d["name"].upper(), S_CELL_B) if ri == 0 else "", P(row["label"], S_CELL_B)] + [""] * len(cols)
                for c in row["cells"]:
                    x = 2 + c["col"]
                    y = len(rows)
                    if c["kind"] == "lunch":
                        style.append(("BACKGROUND", (x, y), (x, y + c["rowspan"] - 1), SHADE_LUNCH))
                        if c["rowspan"] > 1:
                            style.append(("SPAN", (x, y), (x, y + c["rowspan"] - 1)))
                        continue
                    line[x] = P(c["text"], S_CELL) if c["text"] else ""
                    if c["colspan"] > 1 or c["rowspan"] > 1:
                        style.append(("SPAN", (x, y), (x + c["colspan"] - 1, y + c["rowspan"] - 1)))
                    shade = {"lab": SHADE_LAB, "shared": SHADE_SHARED, "closed": SHADE_CLOSED}.get(c["kind"])
                    if c.get("bad"):
                        shade = BAD
                    if shade is not None:
                        style.append(("BACKGROUND", (x, y), (x + c["colspan"] - 1, y + c["rowspan"] - 1), shade))
                if row["group_start"]:
                    style.append(("LINEABOVE", (1, len(rows)), (-1, len(rows)), 1.1, INK))
                rows.append(line)
            style.append(("SPAN", (0, r0), (0, len(rows) - 1)))
            style.append(("LINEABOVE", (0, r0), (-1, r0), 1.6, INK))
        t = Table(rows, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle(style))
        story.append(t)
        story.append(PageBreak())

    # allotment page
    story.append(_letterhead(data, title + " — SUBJECT ALLOTMENT", W))
    story.append(Spacer(1, 2))
    story.extend(_allotment(data, W))
    story.append(Spacer(1, 2))
    story.append(_signatures(data, W))
    doc.build(story, onFirstPage=_footer(data, stamp, CREDIT), onLaterPages=_footer(data, stamp, CREDIT))
    return buf.getvalue()


def _box(title, lines, width):
    rows = [[Paragraph(escape(title), S_BOX_T)]]
    for ln in lines:
        txt = f"{ln['subject']}" + (f" ({ln['code']})" if ln.get("code") else "") + f" — {ln['teachers']}"
        rows.append([Paragraph(escape(txt), S_BOX)])
    t = Table(rows, colWidths=[width])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, INK), ("INNERGRID", (0, 0), (-1, -1), 0.3, LINE),
                           ("BACKGROUND", (0, 0), (-1, 0), SHADE_HEAD), ("TOPPADDING", (0, 0), (-1, -1), 1),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    return t


def _allotment(data: TermData, W: float) -> list:
    b = allotment_boxes(data)
    items = [(x["title"], x["lines"]) for x in b["sections"]]
    for x in b["shared"]:
        items.append((f"{x['title']} ({x['sections']})", x["lines"]))
    if b["labs"]:
        items.append(("NOTE: LABS", [{"subject": f"{l['name']} – {l['notes'].upper()}" if l["notes"] else l["name"], "code": "", "teachers": ""} for l in b["labs"]]))
    ncol = 4
    bw = W / ncol
    grid_rows, row = [], []
    for title, lines in items:
        if title == "NOTE: LABS":
            lines = [{"subject": ln["subject"], "code": "", "teachers": ""} for ln in lines]
            t = Table([[Paragraph("NOTE", S_BOX_T)]] + [[Paragraph(escape(ln["subject"]), S_BOX)] for ln in lines], colWidths=[bw - 2 * mm])
            t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, INK), ("INNERGRID", (0, 0), (-1, -1), 0.3, LINE), ("BACKGROUND", (0, 0), (-1, 0), SHADE_HEAD)]))
        else:
            t = _box(title, lines, bw - 2 * mm)
        row.append(t)
        if len(row) == ncol:
            grid_rows.append(row)
            row = []
    if row:
        grid_rows.append(row + [""] * (ncol - len(row)))
    out = Table(grid_rows, colWidths=[bw] * ncol)
    out.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("LEFTPADDING", (0, 0), (-1, -1), 1), ("RIGHTPADDING", (0, 0), (-1, -1), 1)]))
    return [out]


# --------------------------------------------------------- per entity


def entity_pdf(data: TermData, flats: list[Flat], title: str, kind: str) -> bytes:
    """One landscape page per section / teacher / room."""
    buf = io.BytesIO()
    doc = _doc(buf, landscape(A4), title)
    W = landscape(A4)[0] - 16 * mm
    stamp = time.strftime("Generated %d-%m-%Y %H:%M")
    st = data.settings
    cols = columns(data)
    if kind == "section":
        ents = [(s.id, f"TIME TABLE — {section_label(s.name)} ({s.branch or ''} {s.semester and 'SEM ' + s.semester or ''})".replace("( ", "(").replace(" )", ")").replace("()", "")) for s in ordered_sections(data)]
    elif kind == "teacher":
        ents = [(t.id, f"FACULTY TIME TABLE — {t.name.upper()}" + (f" ({t.designation})" if t.designation else "")) for t in data.teachers]
    else:
        ents = [(r.id, f"ROOM TIME TABLE — {r.name}" + (f" ({r.notes})" if r.notes else "")) for r in data.rooms]
    day_w = 16 * mm
    lunch_w = 12 * mm
    nper = sum(1 for c in cols if c["kind"] == "period")
    per_w = (W - day_w - lunch_w * (len(cols) - nper)) / max(1, nper)
    widths = [day_w] + [lunch_w if c["kind"] == "lunch" else per_w for c in cols]
    col_of = {c["p"]: i for i, c in enumerate(cols) if c["kind"] == "period"}
    S_E = _ps("ecell", 7.6, leading=9)
    story = []
    for eid, label in ents:
        items = cell_items(data, flats, kind, eid)
        if kind != "section" and not any(items.values()):
            continue
        story.append(_letterhead(data, f"{title} — {label}", W))
        story.append(Spacer(1, 4))
        rows = [[P("DAY", S_HEAD)] + [P(f"{c['label'] if c['kind'] == 'period' else ''}\n{c['time']}", S_HEAD) for c in cols]]
        style = [("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BOX", (0, 0), (-1, -1), 1.1, INK), ("BACKGROUND", (0, 0), (-1, 0), SHADE_HEAD),
                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ROWBACKGROUNDS", (0, 1), (0, -1), [colors.white])]
        for i, c in enumerate(cols):
            if c["kind"] == "lunch":
                style.append(("BACKGROUND", (1 + i, 1), (1 + i, len(st.days)), SHADE_LUNCH))
                style.append(("SPAN", (1 + i, 1), (1 + i, len(st.days))))
        for d, dn in enumerate(st.days):
            y = len(rows)
            line = [P(dn.upper(), S_CELL_B)] + [""] * len(cols)
            its = items.get(d, [])
            cover: dict[int, list[int]] = {}
            for k, it in enumerate(its):
                for q in range(it["period"], it["period"] + it["duration"]):
                    cover.setdefault(q, []).append(k)
            for k, it in enumerate(its):
                qs = [q for q in range(it["period"], it["period"] + it["duration"]) if q in col_of]
                if not qs:
                    continue
                clash = any(len(cover[q]) > 1 for q in qs)
                if clash:
                    for q in qs:
                        line[1 + col_of[q]] = P(" | ".join(its[j]["text"] for j in cover[q]), S_E)
                        style.append(("BACKGROUND", (1 + col_of[q], y), (1 + col_of[q], y), BAD))
                    continue
                x0, x1 = 1 + col_of[qs[0]], 1 + col_of[qs[-1]]
                line[x0] = P(it["text"], S_E)
                if x1 > x0:
                    style.append(("SPAN", (x0, y), (x1, y)))
                if it.get("lab"):
                    style.append(("BACKGROUND", (x0, y), (x1, y), SHADE_LAB))
            for q in range(len(st.periods)):
                if (d, q) in {(a, b) for a, b in st.closed}:
                    style.append(("BACKGROUND", (1 + col_of[q], y), (1 + col_of[q], y), SHADE_CLOSED))
            rows.append(line)
        t = Table(rows, colWidths=widths, rowHeights=[10 * mm] + [13.5 * mm] * len(st.days))
        t.setStyle(TableStyle(style))
        story.append(t)
        if kind == "section":
            story.append(Spacer(1, 4))
            box = next((b for b in allotment_boxes(data)["sections"] if b["section"] == eid), None)
            if box and box["lines"]:
                tl = [[P("Code", S_HEAD), P("Subject", S_HEAD), P("Faculty", S_HEAD)]] + [
                    [P(l["code"], S_LEFT), P(l["subject"], S_LEFT), P(l["teachers"], S_LEFT)] for l in box["lines"]
                ]
                tt = Table(tl, colWidths=[28 * mm, W * 0.45, W - 28 * mm - W * 0.45])
                tt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, LINE), ("BACKGROUND", (0, 0), (-1, 0), SHADE_HEAD)]))
                story.append(tt)
        story.append(Spacer(1, 4))
        sem = next((s.semester for s in data.sections if s.id == eid), "") if kind == "section" else ""
        story.append(_signatures(data, W, sem))
        story.append(PageBreak())
    if not story:
        story.append(Paragraph("Nothing to print.", S_LEFT))
    doc.build(story, onFirstPage=_footer(data, stamp, CREDIT), onLaterPages=_footer(data, stamp, CREDIT))
    return buf.getvalue()
