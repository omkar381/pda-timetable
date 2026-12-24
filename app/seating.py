"""Seating of an examination (CIE or SEE): every student gets a sequence number at a table, and a sticker with that number and the USN.

A plan holds the user's choices (which USNs, which halls with how many rows and columns, how to mix the classes); the seats are always
worked out again from it, so the list, the charts and the stickers can never disagree.

Seats are filled column by column, from the front row to the back, hall by hall. In a mixed plan two students of the same class never sit
side by side as long as another class has students left or there are seats to spare.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import re
import time
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS seatings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  plan TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_seatings_term ON seatings(term_id);
"""
MAX_STUDENTS = 5000
LAYOUTS = {"24": (3, 8), "14": (2, 7), "40": (4, 10)}  # stickers on an A4 sheet: columns, rows


def init() -> None:
    with store.conn() as c:
        c.executescript(SCHEMA)


class _B(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class Group(_B):
    name: str = Field(min_length=1, max_length=40)  # class, e.g. 3A
    subject: str = Field("", max_length=60)
    usns: str = Field("", max_length=120000)  # as typed: separate numbers and ranges


class Hall(_B):
    name: str = Field(min_length=1, max_length=40)
    rows: int = Field(6, ge=1, le=40)
    cols: int = Field(5, ge=1, le=30)


class SeatPlan(_B):
    title: str = Field(min_length=1, max_length=80)
    kind: Literal["CIE", "SEE"] = "CIE"
    date: str = ""
    session: str = Field("", max_length=60)
    groups: list[Group] = Field(default_factory=list, max_length=60)
    halls: list[Hall] = Field(default_factory=list, max_length=100)
    mixed: bool = True
    numbering: Literal["all", "hall"] = "all"  # 1..N through all halls, or from 1 in every hall

    @field_validator("date")
    @classmethod
    def _date(cls, v: str) -> str:
        if v:
            try:
                dt.date.fromisoformat(v)
            except ValueError:
                raise ValueError(f"'{v}' is not a date")
        return v


class SeatingError(ValueError):
    pass


_USN = re.compile(r"^[0-9A-Z][0-9A-Z/]{2,19}$")


def parse_usns(text: str) -> list[str]:
    """'3PD23CS001-065, 3PD24CS400' -> every USN. A range may give the whole second number or only its last digits."""
    t = re.sub(r"\s*(?:-|–|—|\bto\b)\s*", "-", (text or "").upper(), flags=re.I)
    out: list[str] = []
    seen = set()
    for tok in re.split(r"[\s,;]+", t):
        if not tok:
            continue
        a, dash, b = tok.partition("-")
        if not dash:
            items = [a]
        else:
            m = re.match(r"^(.*?)(\d+)$", a)
            n = re.match(r"^(.*?)(\d+)$", b)
            if not m or not n:
                raise SeatingError(f"“{tok}” is not a range of USNs. Write it like 3PD23CS001-065.")
            digits, last = m.group(2), n.group(2)
            if n.group(1):
                if n.group(1) != m.group(1) or len(last) != len(digits):
                    raise SeatingError(f"“{tok}”: both ends of a range must be of the same batch and branch.")
            elif len(last) > len(digits):
                raise SeatingError(f"“{tok}” is not a range of USNs. Write it like 3PD23CS001-065.")
            lo, hi = int(digits), int(digits[: len(digits) - len(last)] + last)
            if hi < lo:
                raise SeatingError(f"“{tok}”: the second number is smaller than the first.")
            if hi - lo >= 1000:
                raise SeatingError(f"“{tok}” has more than 1000 numbers. Check it.")
            items = [f"{m.group(1)}{i:0{len(digits)}d}" for i in range(lo, hi + 1)]
        for u in items:
            if not _USN.match(u):
                raise SeatingError(f"“{u}” does not look like a USN.")
            if u in seen:
                raise SeatingError(f"USN {u} is entered twice.")
            seen.add(u)
            out.append(u)
    return out


def seat(plan: SeatPlan) -> dict:
    """Give every student a seat. Returns the halls with their seats, a summary per hall and class, and remarks."""
    if not plan.groups:
        raise SeatingError("Add at least one class.")
    if not plan.halls:
        raise SeatingError("Add at least one hall.")
    names = [g.name.lower() + "|" + g.subject.lower() for g in plan.groups]
    if len(set(names)) != len(names):
        raise SeatingError("The same class and subject is in the list twice.")
    if len({x.name.lower() for x in plan.halls}) != len(plan.halls):
        raise SeatingError("The same hall is in the list twice.")
    owner: dict[str, str] = {}
    queues: list[list[str]] = []
    for g in plan.groups:
        try:
            us = parse_usns(g.usns)
        except SeatingError as e:
            raise SeatingError(f"{g.name}: {e}")
        if not us:
            raise SeatingError(f"{g.name} has no USNs. Enter them here or on the Sections page.")
        for u in us:
            if u in owner:
                raise SeatingError(f"USN {u} is in {owner[u]} and in {g.name}.")
            owner[u] = g.name
        queues.append(us)
    total, cap = len(owner), sum(x.rows * x.cols for x in plan.halls)
    if total > MAX_STUDENTS:
        raise SeatingError(f"{total} students are too many for one plan (at most {MAX_STUDENTS}).")
    if total > cap:
        raise SeatingError(f"{total} students but only {cap} seats. Add a hall, or more rows or columns: {total - cap} seats are missing.")
    pos = [0] * len(queues)
    left = lambda i: len(queues[i]) - pos[i]  # noqa: E731
    spare = cap - total  # seats that may stay empty
    halls, number, beside = [], 0, 0
    for hall in plan.halls:
        if plan.numbering == "hall":
            number = 0
        grid: list[list[Optional[dict]]] = [[None] * hall.cols for _ in range(hall.rows)]
        for c in range(hall.cols):
            cur: Optional[int] = None  # the class this column is being filled with
            for r in range(hall.rows):
                open_ = [i for i in range(len(queues)) if left(i)]
                if not open_:
                    break
                pick = open_[0]
                if plan.mixed:
                    beside_ = grid[r][c - 1]["g"] if c and grid[r][c - 1] else None
                    ok = [i for i in open_ if i != beside_]
                    if not ok and spare > 0 and len(queues) > 1:
                        spare -= 1  # only the neighbour's class is left and there is room to spare: this seat stays empty
                        continue
                    pick = cur if cur in ok else max(ok or open_, key=lambda i: (left(i), -i))
                    cur = pick
                number += 1
                grid[r][c] = {"no": number, "usn": queues[pick][pos[pick]], "g": pick, "row": r + 1, "col": c + 1}
                pos[pick] += 1
        if plan.mixed:
            beside += sum(1 for row in grid for a, b in zip(row, row[1:]) if a and b and a["g"] == b["g"])
        students = sorted((s for row in grid for s in row if s), key=lambda s: s["no"])
        halls.append({"name": hall.name, "rows": hall.rows, "cols": hall.cols, "grid": grid, "count": len(students), "students": students, "summary": _summary(plan, students)})
    notes = []
    if plan.mixed and len(plan.groups) == 1:
        notes.append("Only one class is entered, so classes cannot be mixed.")
    elif beside:
        notes.append(f"In {beside} place(s) two students of the same class sit side by side, because no other class has students left. More halls or another class would avoid it.")
    unused = [x["name"] for x in halls if not x["count"]]
    if unused:
        notes.append("Not needed: " + ", ".join(unused) + ".")
    return {"halls": halls, "total": total, "capacity": cap, "notes": notes, "beside": beside}


def _summary(plan: SeatPlan, students: list[dict]) -> list[dict]:
    """USN ranges of each class in a hall, as on the notice board."""
    out = []
    for i, g in enumerate(plan.groups):
        mine = [s for s in students if s["g"] == i]
        if mine:
            out.append({"class": g.name, "subject": g.subject, "ranges": ranges([s["usn"] for s in mine]), "count": len(mine),
                        "numbers": ranges_int([s["no"] for s in mine])})
    return out


def ranges(usns: list[str]) -> str:
    """3PD23CS001, 002, 003, 007 -> '3PD23CS001-003, 3PD23CS007'"""
    out: list[list] = []
    for u in usns:
        m = re.match(r"^(.*?)(\d+)$", u)
        k = (m.group(1), int(m.group(2)), len(m.group(2))) if m else (u, None, 0)
        if out and k[1] is not None and out[-1][2] is not None and out[-1][1][0] == k[0] and out[-1][1][2] == k[2] and out[-1][2] + 1 == k[1]:
            out[-1][2], out[-1][3] = k[1], u
        else:
            out.append([u, k, k[1], u])
    return ", ".join(a if a == b else f"{a}-{b[len(k[0]):]}" for a, k, _, b in out)


def ranges_int(ns: list[int]) -> str:
    out: list[list[int]] = []
    for n in sorted(ns):
        if out and out[-1][1] + 1 == n:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


# ------------------------------------------------------------------ storage


def rows(term_id: int) -> list[dict]:
    with store.conn() as c:
        got = c.execute("SELECT id, title, plan, revision, updated_at FROM seatings WHERE term_id=? ORDER BY updated_at DESC", (term_id,)).fetchall()
    return [{**dict(r), "plan": json.loads(r["plan"])} for r in got]


def get(sid: int) -> Optional[dict]:
    with store.conn() as c:
        r = c.execute("SELECT * FROM seatings WHERE id=?", (sid,)).fetchone()
    return {**dict(r), "plan": json.loads(r["plan"])} if r else None


def create(term_id: int, plan: SeatPlan) -> int:
    now = time.time()
    with store.conn() as c:
        return c.execute("INSERT INTO seatings(term_id, title, plan, created_at, updated_at) VALUES (?,?,?,?,?)", (term_id, plan.title, plan.model_dump_json(), now, now)).lastrowid


def save(sid: int, revision: int, plan: SeatPlan) -> None:
    with store.conn() as c:
        cur = c.execute("UPDATE seatings SET title=?, plan=?, revision=revision+1, updated_at=? WHERE id=? AND revision=?", (plan.title, plan.model_dump_json(), time.time(), sid, revision))
        if cur.rowcount != 1:
            raise store.Conflict("This seating plan was changed by someone else. Reload and try again.")


def delete(sid: int) -> None:
    with store.conn() as c:
        c.execute("DELETE FROM seatings WHERE id=?", (sid,))


# ------------------------------------------------------------------ printing


def _heading(plan: SeatPlan) -> str:
    when = "-".join(reversed(plan.date.split("-"))) if plan.date else ""
    return ", ".join(x for x in (plan.title, when, plan.session) if x)


def stickers_pdf(data, plan: SeatPlan, layout: str = "24", hall: str = "") -> bytes:
    """Stickers for the tables: hall, sequence number and USN. A4 without margins between stickers, with thin lines to cut along on plain paper."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas

    nx, ny = LAYOUTS[layout]
    got = seat(plan)
    items = [(x["name"], s) for x in got["halls"] if not hall or x["name"] == hall for s in x["students"]]
    if not items:
        raise SeatingError("There is no student in this hall.")
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Stickers - {plan.title}")
    W, H = A4
    w, h = W / nx, H / ny
    ink, grey = colors.HexColor("#111827"), colors.HexColor("#4b5563")

    def fit(text, font, size, width):
        while size > 5 and stringWidth(text, font, size) > width:
            size -= 0.5
        return size

    small = max(6.0, h * 0.085)
    college = (data.settings.institution or "").split(",")[0]
    head = " - ".join(x for x in (plan.kind, _heading(plan)) if x)
    for n, (room, s) in enumerate(items):
        k = n % (nx * ny)
        if n and k == 0:
            c.showPage()
        x, y = (k % nx) * w, H - (k // nx + 1) * h
        cx, inner = x + w / 2, w - 22
        c.setStrokeColor(colors.HexColor("#c4c9d2"))
        c.setLineWidth(0.4)
        c.rect(x, y, w, h)
        c.setFillColor(grey)
        c.setFont("Helvetica", fit(college, "Helvetica", small, inner))
        c.drawCentredString(cx, y + h - small * 1.9, college)
        c.setFont("Helvetica", fit(head, "Helvetica", small, inner))
        c.drawCentredString(cx, y + h - small * 3.1, head)
        c.setFillColor(ink)
        num = str(s["no"])
        big = fit(num, "Helvetica-Bold", h * 0.33, inner)
        c.setFont("Helvetica-Bold", big)
        c.drawCentredString(cx, y + h * 0.36, num)
        us = fit(s["usn"], "Helvetica-Bold", h * 0.17, inner)
        c.setFont("Helvetica-Bold", us)
        c.drawCentredString(cx, y + h * 0.175, s["usn"])
        foot = f"Hall {room}   Row {s['row']}, column {s['col']}   {plan.groups[s['g']].name}"
        c.setFillColor(grey)
        c.setFont("Helvetica", fit(foot, "Helvetica", small, inner))
        c.drawCentredString(cx, y + h * 0.065, foot)
    c.save()
    return buf.getvalue()


def charts_pdf(data, plan: SeatPlan) -> bytes:
    """Notice-board list (which USNs in which hall) and one chart of the tables per hall."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Spacer, Table, TableStyle

    from .pdf import INK, LINE, SHADE_HEAD, P, _doc, _footer, _letterhead, _ps

    got = seat(plan)
    buf = io.BytesIO()
    doc = _doc(buf, A4, plan.title)
    W = A4[0] - 16 * mm
    b, c, left = _ps("seatb", 9, bold=True, leading=11), _ps("seatc", 9, leading=11), _ps("seatl", 9, align=TA_LEFT, leading=11.5)
    rows_ = [[P(x, b) for x in ("Hall", "Class", "Subject", "USN", "Sequence no.", "Students")]]
    breaks = []
    for x in got["halls"]:
        if x["count"]:
            breaks.append(len(rows_))
        for i, s in enumerate(x["summary"]):
            rows_.append([P(x["name"] if i == 0 else "", b), P(s["class"], c), P(s["subject"], c), P(s["ranges"], left), P(s["numbers"], c), P(str(s["count"]), c)])
    rows_.append([P("Total", b), "", "", "", "", P(str(got["total"]), b)])
    t = Table(rows_, colWidths=[W * z for z in (0.12, 0.1, 0.14, 0.36, 0.17, 0.11)], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BOX", (0, 0), (-1, -1), 1.1, INK), ("BACKGROUND", (0, 0), (-1, 0), SHADE_HEAD), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)] + [("LINEABOVE", (0, i), (-1, i), 1.1, INK) for i in breaks]))
    head = f"{_heading(plan)} - seating arrangement"
    story = [_letterhead(data, head, W), Spacer(1, 8), t, Spacer(1, 36), P("Signature of HOD", _ps("seatsig", 9.5, bold=True, align=TA_LEFT))]
    shades = [colors.white, colors.HexColor("#e2e5ea"), colors.HexColor("#f2ecdf"), colors.HexColor("#dfeae4")]
    for x in got["halls"]:
        if not x["count"]:
            continue
        cw = min(W / x["cols"], 34 * mm)
        big = max(5.0, min(12.0, cw / 6.2))
        no, us = _ps("sno", big, bold=True, leading=big * 1.15), _ps("sus", max(4.2, min(8.5, cw / 7.4)), leading=max(5, min(10, cw / 6.4)))
        grid, style = [], [("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BOX", (0, 0), (-1, -1), 1.0, INK), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 1), ("RIGHTPADDING", (0, 0), (-1, -1), 1),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
        for r, row in enumerate(x["grid"]):
            line = []
            for k, s in enumerate(row):
                line.append([P(str(s["no"]), no), P(s["usn"], us)] if s else "")
                if s:
                    style.append(("BACKGROUND", (k, r), (k, r), shades[s["g"] % len(shades)]))
            grid.append(line)
        g = Table(grid, colWidths=[cw] * x["cols"], repeatRows=0)
        g.setStyle(TableStyle(style))
        front = Table([[P("Blackboard side", b)]], colWidths=[cw * x["cols"]])
        front.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1.0, INK), ("BACKGROUND", (0, 0), (-1, -1), SHADE_HEAD)]))
        story += [PageBreak(), _letterhead(data, f"{_heading(plan)} - hall {x['name']}", W), Spacer(1, 8), front, Spacer(1, 6), g, Spacer(1, 8),
                  P("\n".join(f"{s['class']}{' ' + s['subject'] if s['subject'] else ''}: {s['ranges']} ({s['count']})" for s in x["summary"]) + f"\nStudents in this hall: {x['count']}", left)]
    stamp = time.strftime("Generated %d-%m-%Y %H:%M")
    doc.build(story, onFirstPage=_footer(data, stamp), onLaterPages=_footer(data, stamp))
    return buf.getvalue()


def workbook(plan: SeatPlan) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    got = seat(plan)
    wb = Workbook()
    ws = wb.active
    ws.title = "Seats"
    head = ["Sequence no.", "USN", "Class", "Subject", "Hall", "Row", "Column"]
    ws.append(head)
    for x in got["halls"]:
        for s in x["students"]:
            g = plan.groups[s["g"]]
            ws.append([s["no"], s["usn"], g.name, g.subject, x["name"], s["row"], s["col"]])
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if isinstance(c.value, str):
                c.data_type = "s"  # a class or subject that starts with = stays text
    for i, w in enumerate([13, 18, 12, 16, 14, 7, 8], 1):
        c = ws.cell(1, i)
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E5E7EB")
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
