"""The analysis of a timetable as an Excel workbook: hour-wise, class-wise, subjects and fair hours."""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEAD = PatternFill("solid", fgColor="E3E8F1")
LINE = Side(style="thin", color="B8BFCC")
BOX = Border(left=LINE, right=LINE, top=LINE, bottom=LINE)
STATE = {"none": "No classes", "only": "Always the same hour", "uneven": "Uneven", "ok": "Balanced"}


def _sheet(wb, title: str, heading: str, cols: list[tuple[str, int]], rows: list[list]):
    ws = wb.create_sheet(title)
    ws["A1"] = heading
    ws["A1"].font = Font(bold=True, size=13)
    for i, (c, w) in enumerate(cols, 1):
        x = ws.cell(3, i, c)
        x.font, x.fill, x.border = Font(bold=True), HEAD, BOX
        x.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = w
    for r, row in enumerate(rows, 4):
        for i, v in enumerate(row, 1):
            x = ws.cell(r, i, v)
            if isinstance(v, str) and v[:1] in "=+-@":  # text, never a formula
                x.data_type = "s"
            x.border = BOX
            x.alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = "B4"
    ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "3:3"
    return ws


def workbook(data, rep: dict, name: str) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    P, D = rep["periods"], rep["days"]
    pname = [f"{p['label']}" + (f" ({p['start']}-{p['end']})" if p["start"] else "") for p in P]
    title = f"{data.settings.term_label} - {name}".strip(" -")
    at: dict[tuple, list] = {}
    for c in rep["cells"]:
        for q in range(c["period"], c["period"] + c["duration"]):
            for s in c["sections"]:
                at.setdefault((c["day"], q, s), []).append(c)

    def text(cs):
        return "\n".join(f"{c['label']} - {', '.join(t['name'] for t in c['teachers']) or 'no teacher'}" + (f" [{', '.join(c['rooms'])}]" if c["rooms"] else "") for c in cs)

    _sheet(wb, "Hour-wise", f"What every class is doing in each hour - {title}", [("Day", 8), ("Period", 18)] + [(s["name"], 26) for s in rep["sections"]],
           [[D[d], pname[q]] + [text(at.get((d, q, s["id"]), [])) or "free" for s in rep["sections"]] for d in range(len(D)) for q in range(len(P))])
    _sheet(wb, "Class-wise", f"Classes of each section - {title}", [("Section", 12), ("Day", 8), ("Period", 18), ("Code", 12), ("Class", 26), ("Batch", 7), ("Faculty", 32), ("Room", 16)],
           [[s["name"], D[c["day"]], pname[c["period"]] + (f" to {P[min(len(P) - 1, c['period'] + c['duration'] - 1)]['label']}" if c["duration"] > 1 else ""), c["code"], c["label"],
             f"B{c['batch'] + 1}" if c["batch"] is not None else "", ", ".join(t["name"] for t in c["teachers"]), ", ".join(c["rooms"])]
            for s in rep["sections"] for c in rep["cells"] if s["id"] in c["sections"]])
    _sheet(wb, "Day-wise", f"Use of each hour - {title}", [("Day", 8), ("Period", 18), ("Classes engaged", 12), ("Teachers engaged", 12), ("Halls in use", 12), ("Labs in use", 12), ("Sections free", 40)],
           [[x["name"], pname[p["period"]], p["sections"], p["teachers"], p["halls"], p["labs"], "no-class period" if p["closed"] else ", ".join(p["free_sections"])] for x in rep["by_day"] for p in x["periods"]])
    _sheet(wb, "Subjects", f"Allotment of subjects - {title}", [("Code", 12), ("Subject", 36), ("L-T-P", 8), ("Section", 10), ("Type", 14), ("Faculty", 34), ("Hours needed", 9), ("Hours placed", 9), ("Days", 22)],
           [[s["code"], s["name"], s["ltp"], r["section"], r["kind"], ", ".join(r["teachers"]), r["need"], r["placed"], ", ".join(r["days"])] for s in rep["subjects"] for r in s["rows"]])
    _sheet(wb, "Fair hours", f"How often each hour of the day comes to each teacher in a week - {title}", [("Faculty", 30), ("Cadre", 20)] + [(p["label"], 6) for p in P] + [("Hours a week", 9), ("Different hours used", 10), ("Result", 20)],
           [[r["name"], r["cadre"], *r["counts"], r["load"], r["hours_used"], STATE[r["state"]]] for r in rep["fairness"]])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
