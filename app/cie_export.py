"""CIE test timetable PDF and Excel, in the department's sheet format."""
from __future__ import annotations

import io
import time
from collections import defaultdict
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

from .cie import roman_sem, sem_words
from .models import TermData
from .pdf import INK, LINE, SHADE_HEAD, _doc, _footer, _letterhead, _ps

GREY = colors.HexColor("#bdbdbd")
S_C = _ps("ciec", 8, leading=9.6)
S_CB = _ps("ciecb", 8, bold=True, leading=9.6)
S_H = _ps("cieh", 8.4, bold=True, leading=10)
S_T = _ps("ciet", 10, bold=True, leading=12.5)
S_SIG = _ps("ciesig", 9, bold=True, align=TA_LEFT, leading=11)


def _p(t, st=S_C):
    return Paragraph(escape(t or "").replace("\n", "<br/>"), st)


def _by_sem(view: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in view["rows"]:
        out[r["sem"]].append(r)
    return out


def _with_people(rows: list[dict]) -> bool:
    return any(r["staff_name"] or r["invig_names"] for r in rows)


def test_pdf(data: TermData, name: str, term_label: str, view: dict) -> bytes:
    buf = io.BytesIO()
    doc = _doc(buf, A4, name)
    W = A4[0] - 16 * mm
    stamp = time.strftime("Generated %d-%m-%Y %H:%M")
    story = []
    for sem, rows in sorted(_by_sem(view).items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 99):
        story.append(_letterhead(data, sem_words(sem), W))
        story.append(Spacer(1, 2))
        story.append(_p(f"{name} Time-Table {term_label}".strip(), S_T))
        story.append(Spacer(1, 4))
        head = ["Class", "Date", "Time", "Subject", "Subject code", "Concerned Staff", "Faculty", "Classrooms"]
        widths = [16, 17, 33, 18, 22, 33, 33, 22]
        k = W / (sum(widths) * mm)
        widths = [w * mm * k for w in widths]
        table = [[_p(x, S_H) for x in head]]
        style = [("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BOX", (0, 0), (-1, -1), 1.1, INK),
                 ("BACKGROUND", (0, 0), (-1, 0), SHADE_HEAD), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                 ("TOPPADDING", (0, 0), (-1, -1), 1.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2)]
        last = None
        for r in rows:
            slot = tuple(r["slot"]) if r["slot"] else None
            if last is not None and slot != last:
                table.append([""] * len(head))
                style.append(("BACKGROUND", (0, len(table) - 1), (-1, len(table) - 1), GREY))
                style.append(("ROWHEIGHT", (0, len(table) - 1), (-1, len(table) - 1), 6))
            last = slot
            table.append([
                _p(r["class"], S_CB), _p(r.get("date_text", "—")), _p(r.get("time_text", "not placed")), _p(r["subject"], S_CB), _p(r["code"]),
                _p(r["staff_name"] or ""), _p("\n".join(r["invig_names"])), _p(" & ".join(r["room_names"])),
            ])
        if last is not None:
            table.append([""] * len(head))
            style.append(("BACKGROUND", (0, len(table) - 1), (-1, len(table) - 1), GREY))
        heights = [None] * len(table)
        for i, row in enumerate(table):
            if row[0] == "":
                heights[i] = 7
        t = Table(table, colWidths=widths, rowHeights=heights, repeatRows=1)
        t.setStyle(TableStyle(style))
        story.append(t)
        story.append(Spacer(1, 10))
        # seating arrangement: one line per hall
        seat = [[_p("Room", S_H), _p("Class", S_H), _p("USN range", S_H), _p("Students", S_H)]]
        seen = set()
        for r in rows:
            if r["section"] in seen:
                continue
            seen.add(r["section"])
            for s in r["seating"]:
                seat.append([_p(s["room"], S_CB), _p(r["class"]), _p(s["usns"] or ""), _p(str(s["count"] or ""))])
        st2 = Table(seat, colWidths=[W * 0.14, W * 0.16, W * 0.46, W * 0.12])
        st2.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BOX", (0, 0), (-1, -1), 1.0, INK),
                                 ("BACKGROUND", (0, 0), (-1, 0), SHADE_HEAD), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 0.8), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.8)]))
        sig = _p("Signature of HOD\nProfessor & Head, " + (data.settings.department or "Department"), S_SIG)
        story.append(KeepTogether([_p("SEATING ARRANGEMENTS", S_T), Spacer(1, 3), st2, Spacer(1, 14), sig]))
        story.append(PageBreak())

    # invigilation duty chart
    duties = view["duties"]
    if duties:
        story.append(_letterhead(data, f"{name} — invigilation duty chart", W))
        story.append(Spacer(1, 4))
        rows = [[_p("Sl.", S_H), _p("Faculty", S_H), _p("Duties", S_H), _p("Date · time · class · subject · hall · role", S_H)]]
        for i, d in enumerate(duties, 1):
            items = "\n".join(f"{x['date_text']} · {x['time_text']} · {x['class']} {x['subject']} · {' & '.join(x['rooms'])} · {x['role']}" for x in d["items"])
            rows.append([_p(str(i)), _p(d["name"], S_CB), _p(str(d["count"])), _p(items)])
        t = Table(rows, colWidths=[W * 0.05, W * 0.24, W * 0.08, W * 0.63], repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BACKGROUND", (0, 0), (-1, 0), SHADE_HEAD), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 0.8), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.8)]))
        story.append(t)
        story.append(Spacer(1, 24))
        story.append(_p("Signature of HOD", S_SIG))
    if not story:
        story.append(_p("Nothing to print."))
    doc.build(story, onFirstPage=_footer(data, stamp), onLaterPages=_footer(data, stamp))
    return buf.getvalue()


def test_xlsx(data: TermData, name: str, term_label: str, view: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="555555")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    bold = Font(bold=True)
    grey = PatternFill("solid", fgColor="BDBDBD")
    head_fill = PatternFill("solid", fgColor="E5E7EB")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    st = data.settings
    for sem, rows in sorted(_by_sem(view).items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 99):
        ws = wb.create_sheet(f"{roman_sem(sem)} Sem"[:31])
        title = [st.society, st.institution, st.department, sem_words(sem), f"{name} Time-Table {term_label}".strip()]
        for i, line in enumerate([x for x in title if x], 1):
            ws.cell(row=i, column=1, value=line).font = Font(bold=True, size=12 if i == 2 else 11)
            ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=8)
            ws.cell(row=i, column=1).alignment = center
        r0 = ws.max_row + 2
        head = ["Class", "Date", "Time", "Subject", "Subject code", "Concerned Staff", "Faculty", "Classrooms"]
        for c, v in enumerate(head, 1):
            cell = ws.cell(row=r0, column=c, value=v)
            cell.font, cell.fill, cell.border, cell.alignment = bold, head_fill, border, center
        y = r0 + 1
        last = None
        for r in rows:
            slot = tuple(r["slot"]) if r["slot"] else None
            if last is not None and slot != last:
                for c in range(1, 9):
                    ws.cell(row=y, column=c).fill = grey
                y += 1
            last = slot
            vals = [r["class"], r.get("date_text", ""), r.get("time_text", ""), r["subject"], r["code"], r["staff_name"], ", ".join(r["invig_names"]), " & ".join(r["room_names"])]
            for c, v in enumerate(vals, 1):
                cell = ws.cell(row=y, column=c, value=v)
                cell.border, cell.alignment = border, center
            y += 1
        y += 2
        ws.cell(row=y, column=1, value="SEATING ARRANGEMENTS").font = bold
        y += 1
        for c, v in enumerate(["Room", "Class", "USN range", "Students"], 1):
            cell = ws.cell(row=y, column=c, value=v)
            cell.font, cell.fill, cell.border = bold, head_fill, border
        y += 1
        seen = set()
        for r in rows:
            if r["section"] in seen:
                continue
            seen.add(r["section"])
            for s in r["seating"]:
                for c, v in enumerate([s["room"], r["class"], s["usns"], s["count"] or ""], 1):
                    ws.cell(row=y, column=c, value=v).border = border
                y += 1
        for c, w in enumerate([10, 11, 24, 12, 14, 28, 28, 16], 1):
            ws.column_dimensions[get_column_letter(c)].width = w
    if view.get("squad"):
        _list_sheet(wb, "Squad", ["Date", "Day", "Session", "Time", "Squad members"], [[b["date_text"], b["weekday"], "Forenoon" if b["half"] == "FN" else "Afternoon", b["time_text"], ", ".join(b["names"])] for b in view["squad"]], [11, 12, 12, 26, 60])
    if any(x["attender"] for x in view.get("attend", [])):
        _list_sheet(wb, "Attenders", ["Date", "Time", "Hall", "Class", "Attender", "Phone"], [[x["date_text"], x["time_text"], x["room_name"], ", ".join(x["classes"]), x["attender_name"], x["phone"]] for x in view["attend"]], [11, 12, 12, 18, 28, 16])
    ws = wb.create_sheet("Duties")
    for c, v in enumerate(["Faculty", "Duties", "Date", "Time", "Class", "Subject", "Halls", "Role", "Attender"], 1):
        cell = ws.cell(row=1, column=c, value=v)
        cell.font, cell.fill = bold, head_fill
    y = 2
    for d in view["duties"]:
        for x in d["items"]:
            for c, v in enumerate([d["name"], d["count"], x["date_text"], x["time_text"], x["class"], x["subject"], " & ".join(x["rooms"]), x["role"], ", ".join(a["name"] + (f" ({a['phone']})" if a["phone"] else "") for a in x.get("attenders", []))], 1):
                ws.cell(row=y, column=c, value=v)
            y += 1
    for c, w in enumerate([30, 8, 11, 24, 10, 12, 16, 16, 30], 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _list_sheet(wb, title: str, head: list[str], rows: list[list], widths: list[int]) -> None:
    ws = wb.create_sheet(title)
    for i, (v, w) in enumerate(zip(head, widths), 1):
        c = ws.cell(row=1, column=i, value=v)
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E5E7EB")
        ws.column_dimensions[get_column_letter(i)].width = w
    for y, row in enumerate(rows, 2):
        for i, v in enumerate(row, 1):
            c = ws.cell(row=y, column=i, value=v)
            if isinstance(v, str):
                c.data_type = "s"  # a name or number that starts with + or = stays text


def _list_pdf(data: TermData, title: str, head: list[str], rows: list[list[str]], widths: list[int], note: str = "", breaks: tuple = ()) -> bytes:
    buf = io.BytesIO()
    doc = _doc(buf, A4, title)
    W = A4[0] - 16 * mm
    stamp = time.strftime("Generated %d-%m-%Y %H:%M")
    k = W / sum(widths)
    t = Table([[_p(x, S_H) for x in head]] + [[_p(v, S_CB if i == 0 else S_C) for i, v in enumerate(r)] for r in rows], colWidths=[w * k for w in widths], repeatRows=1)
    st = [("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BOX", (0, 0), (-1, -1), 1.1, INK), ("BACKGROUND", (0, 0), (-1, 0), SHADE_HEAD), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    st += [("LINEABOVE", (0, i + 1), (-1, i + 1), 1.1, INK) for i in breaks]
    t.setStyle(TableStyle(st))
    story = [_letterhead(data, title, W), Spacer(1, 8), t, Spacer(1, 8)]
    if note:
        story.append(_p(note, _ps("dutynote", 8, align=TA_LEFT, leading=10.5)))
    story += [Spacer(1, 34), _p("Signature of HOD", S_SIG)]
    doc.build(story, onFirstPage=_footer(data, stamp), onLaterPages=_footer(data, stamp))
    return buf.getvalue()


def squad_pdf(data: TermData, name: str, view: dict) -> bytes:
    rows, breaks = [], []
    for b in view["squad"]:
        breaks.append(len(rows))
        for i, n in enumerate(b["names"] or [""]):
            rows.append([f"{b['date_text']}\n{b['weekday']}" if i == 0 else "", f"{'Forenoon' if b['half'] == 'FN' else 'Afternoon'}\n{b['time_text']}" if i == 0 else "", n or "to be named", "", ""])
    return _list_pdf(data, f"{name} - squad", ["Date", "Session", "Squad member", "Signature", "Remarks"], rows, [20, 34, 46, 28, 34],
                     "", tuple(breaks[1:]))


def attender_pdf(data: TermData, name: str, view: dict) -> bytes:
    rows, breaks, last = [], [], None
    for x in view["attend"]:
        k = (x["date"], x["start"])
        if k != last:
            breaks.append(len(rows))
        rows.append([x["date_text"] if k != last else "", x["time_text"] if k != last else "", x["room_name"], ", ".join(x["classes"]), x["attender_name"] or "to be named", x["phone"], ""])
        last = k
    return _list_pdf(data, f"{name} - distribution of question papers", ["Date", "Papers at", "Hall", "Class", "Attender in charge", "Phone", "Signature"], rows, [18, 20, 18, 24, 42, 26, 26], "", tuple(breaks[1:]))
