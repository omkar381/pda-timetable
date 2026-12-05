"""Leave sanction order and leave report PDFs (A4, college letterhead)."""
from __future__ import annotations

import datetime as dt
import io
import time
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .leave import STAGE_LABEL, LeaveSettings

EMBLEM = Path(__file__).resolve().parent.parent / "static" / "brand" / "pda-emblem.png"
INK = colors.HexColor("#111111")
GREY = colors.HexColor("#555555")
RULE = colors.HexColor("#0d2b55")
SHADE = colors.HexColor("#eef1f5")

FONT, BOLD, ITAL = "Times-Roman", "Times-Bold", "Times-Italic"


def _ps(name, size, font=FONT, align=TA_LEFT, leading=None, color=INK, space_after=0):
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=leading or size * 1.3, alignment=align, textColor=color, spaceAfter=space_after)


S_BODY = _ps("body", 10.5, align=TA_JUSTIFY, leading=14.5)
S_CELL = _ps("cell", 9.5, leading=12)
S_CELL_B = _ps("cellb", 9.5, BOLD, leading=12)
S_SMALL = _ps("small", 8, color=GREY, leading=10)
S_RIGHT = _ps("right", 10.5, align=TA_RIGHT)
S_LEFT = _ps("left", 10.5)


def P(text, style=S_CELL):
    return Paragraph(escape(str(text or "")).replace("\n", "<br/>"), style)


def fmt_date(iso: str) -> str:
    try:
        return dt.date.fromisoformat(iso[:10]).strftime("%d-%m-%Y")
    except ValueError:
        return iso


def fmt_ts(ts) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%d-%m-%Y %I:%M %p") if ts else ""


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def words(n: float) -> str:
    def w(i: int) -> str:
        if i < 20:
            return _ONES[i]
        if i < 100:
            return _TENS[i // 10] + ("-" + _ONES[i % 10] if i % 10 else "")
        return _ONES[i // 100] + " hundred" + (" and " + w(i % 100) if i % 100 else "")
    whole = int(n)
    half = abs(n - whole) >= 0.5
    if whole == 0 and half:
        return "half"
    return (w(whole) + (" and a half" if half else "")).capitalize() if whole else "Zero"


def letterhead(lh, width: float):
    lines = [
        Paragraph(escape(lh.society), _ps("soc", 10, ITAL, TA_CENTER)),
        Paragraph(escape(lh.institution.upper()), _ps("inst", 14 if len(lh.institution) < 36 else 12.5, BOLD, TA_CENTER, leading=17, color=RULE)),
        Paragraph(escape(lh.affiliation), _ps("aff", 8.5, FONT, TA_CENTER)),
        Paragraph(escape(" · ".join(x for x in (lh.address, lh.contact) if x)), _ps("adr", 8.5, FONT, TA_CENTER)),
    ]
    logo = Image(str(EMBLEM), width=20 * mm, height=20 * mm * 360 / 345) if EMBLEM.exists() else ""
    t = Table([[logo, lines, ""]], colWidths=[22 * mm, width - 44 * mm, 22 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    rule = Table([[""]], colWidths=[width], rowHeights=[2.5])
    rule.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 2, RULE), ("LINEBELOW", (0, 0), (-1, 0), 0.6, RULE)]))
    return [t, Spacer(1, 3), rule]


def _footer(text: str, watermark: str = ""):
    def draw(canvas, doc):
        canvas.saveState()
        if watermark:
            canvas.setFont("Helvetica-Bold", 70)
            canvas.setFillColor(colors.Color(0.75, 0.1, 0.1, alpha=0.13))
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(40)
            canvas.drawCentredString(0, 0, watermark)
            canvas.rotate(-40)
            canvas.translate(-A4[0] / 2, -A4[1] / 2)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(GREY)
        y = 10 * mm
        for line in text.split(chr(10)):
            canvas.drawString(doc.leftMargin, y, line)
            y -= 3 * mm
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()
    return draw


def sanction_order(app: dict, st: LeaveSettings, ref_no: str, version: int, issued: float, balance_after=None, note: str = "") -> bytes:
    """The official order. Approvals are printed from the recorded history; signature and seal areas are left blank."""
    lh = st.letterhead
    buf = io.BytesIO()
    W = A4[0] - 40 * mm - 12  # the frame keeps 6 pt padding on each side
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=12 * mm, bottomMargin=18 * mm,
                            title=f"Leave Sanction Order {ref_no}", author=lh.institution, subject="Leave Sanction Order")
    cancelled = app["status"] == "cancelled"
    story = letterhead(lh, W)
    story.append(Spacer(1, 6))
    meta = Table([[P(f"Ref. No.: {ref_no}", _ps("r", 10.5, BOLD)), P(f"Date: {dt.date.fromtimestamp(issued).strftime('%d-%m-%Y')}", _ps("d", 10.5, BOLD, TA_RIGHT))]],
                 colWidths=[W * 0.6, W * 0.4])
    meta.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [meta, Spacer(1, 6)]
    story.append(Paragraph("<u>LEAVE SANCTION ORDER</u>" if not cancelled else "<u>LEAVE SANCTION ORDER — CANCELLED</u>", _ps("t", 14, BOLD, TA_CENTER, leading=18)))
    story.append(Spacer(1, 6))

    period = f"{fmt_date(app['start'])}" + ("" if app["start"] == app["end"] else f" to {fmt_date(app['end'])}")
    if app["half"]:
        period += " (forenoon)" if app["half"] == "FN" else " (afternoon)"
    days = app["days"]
    day_txt = f"{days:g} ({words(days)}) day{'s' if days != 1 else ''}"
    subj = Table([[P("Sub:", _ps("s1", 10.5, BOLD)), P(f"Sanction of {app['type_name']} to {app['teacher_name']}, {app['designation'] or 'Faculty'} – reg.", S_LEFT)],
                  [P("Ref:", _ps("s2", 10.5, BOLD)), P(f"Leave application No. LA-{app['id']:05d} dated {fmt_date(dt.date.fromtimestamp(app['created_at']).isoformat())} of the faculty member.", S_LEFT)]],
                 colWidths=[14 * mm, W - 14 * mm])
    subj.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    story += [subj, Spacer(1, 4)]

    who = f"<b>{escape(app['teacher_name'])}</b>, {escape(app['designation'] or 'Faculty')}, {escape(app['department'] or 'Department')}"
    if app.get("emp_id"):
        who += f" (Employee ID: {escape(app['emp_id'])})"
    pay = ("The period of absence shall be treated as leave with pay." if app["paid"]
           else "The period of absence shall be treated as leave <b>without pay</b>, and salary for the period shall not be drawn.")
    body = (f"With reference to the above, sanction is hereby accorded to {who} for <b>{day_txt}</b> of <b>{escape(app['type_name'])}</b> "
            f"for the period <b>{escape(period)}</b>, under the leave rules of the institution. {pay}")
    if app["type_code"] == "OD":
        body = (f"With reference to the above, {who} is permitted to be <b>on duty</b> away from the institution for <b>{day_txt}</b> "
                f"for the period <b>{escape(period)}</b>. The absence shall not be debited to any leave account.")
    story += [Paragraph(body, S_BODY), Spacer(1, 4)]
    story.append(Paragraph("The faculty member shall ensure that the classes and duties falling during the period are attended to as arranged below, "
                           "and shall report for duty on the expiry of the leave.", S_BODY))
    story.append(Spacer(1, 7))

    rows = [
        [P("Name", S_CELL_B), P(app["teacher_name"])],
        [P("Designation", S_CELL_B), P(app["designation"] or "—")],
        [P("Department", S_CELL_B), P(app["department"] or "—")],
        [P("Employee ID", S_CELL_B), P(app.get("emp_id") or "—")],
        [P("Nature of leave", S_CELL_B), P(f"{app['type_name']} ({app['type_code']})" + ("" if app["paid"] else " — without pay"))],
        [P("Period", S_CELL_B), P(period)],
        [P("Days sanctioned", S_CELL_B), P(f"{days:g}")],
    ]
    if balance_after is not None:
        rows.append([P(f"{app['type_code']} balance after this leave", S_CELL_B), P(f"{balance_after:g} day(s) ({app['year_key']})")])
    rows.append([P("Reason stated", S_CELL_B), P(app["reason"] or "—")])
    subs = app.get("substitutes") or []
    if subs:
        arranged = [f"{fmt_date(s['date'])} P{s['period'] + 1} · {s['label']} {s['sections']} → {s['substitute_name'] or 'not arranged'}" for s in subs]
        rows.append([P("Class arrangement", S_CELL_B), P("\n".join(arranged[:14]) + (f"\n… and {len(arranged) - 14} more" if len(arranged) > 14 else ""))])
    t = Table(rows, colWidths=[52 * mm, W - 52 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, GREY), ("BACKGROUND", (0, 0), (0, -1), SHADE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    story += [t, Spacer(1, 6)]

    appr = [h for h in app.get("history", []) if h["action"] in ("approved_stage", "approved")]
    if appr:
        story.append(P("Approval record (as entered in the Leave Management System)", _ps("ar", 9.5, BOLD)))
        story.append(Spacer(1, 2))
        ar = [[P("Stage", S_CELL_B), P("Approved by (user)", S_CELL_B), P("Date & time", S_CELL_B), P("Remarks", S_CELL_B)]]
        for h in appr:
            ar.append([P(STAGE_LABEL.get(h["stage"], h["stage"])), P(h["actor"]), P(fmt_ts(h["ts"])), P(h["comment"] or "—")])
        at = Table(ar, colWidths=[28 * mm, 42 * mm, 38 * mm, W - 108 * mm])
        at.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, GREY), ("BACKGROUND", (0, 0), (-1, 0), SHADE), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story += [at, Spacer(1, 6)]
    if cancelled:
        c = next((h for h in reversed(app.get("history", [])) if h["action"] == "cancelled"), None)
        story.append(Paragraph(f"<b>This sanction stands CANCELLED</b>{' on ' + fmt_ts(c['ts']) if c else ''}. "
                               f"Reason: {escape(c['comment'] if c else '')}. The leave days have been restored to the leave account.",
                               _ps("cx", 10.5, FONT, TA_JUSTIFY, color=colors.HexColor("#8b1a1a"))))
        story.append(Spacer(1, 6))
    if note:
        story.append(P(f"Correction note: {note}", _ps("cn", 9.5, ITAL)))

    final_stage = app["chain"][-1] if app.get("chain") else "hod"
    authority = lh.principal_title if final_stage == "principal" else lh.hod_title
    seal = Table([[P("Office seal", _ps("se", 8, FONT, TA_CENTER, color=GREY))]], colWidths=[36 * mm], rowHeights=[26 * mm])
    seal.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, GREY, None, (2, 2)), ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    sign = [Spacer(1, 16 * mm), Table([[""]], colWidths=[62 * mm], style=[("LINEABOVE", (0, 0), (-1, 0), 0.6, INK)]),
            P("Signature of the Sanctioning Authority", _ps("sg", 9.5, BOLD, TA_CENTER)),
            P(authority, _ps("sg2", 10, FONT, TA_CENTER)), P(lh.institution, _ps("sg3", 8.5, FONT, TA_CENTER, color=GREY))]
    st_t = Table([[seal, "", sign]], colWidths=[44 * mm, W - 44 * mm - 66 * mm, 66 * mm])
    st_t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [Spacer(1, 2), st_t, Spacer(1, 6)]
    story.append(P("Copy to:", _ps("ct", 10, BOLD)))
    for i, x in enumerate(["The faculty member concerned", "The Accounts Section (salary)", f"The {lh.hod_title}, {app['department'] or 'Department'}",
                           "Office file / service register"], 1):
        story.append(P(f"{i}. {x}", _ps(f"c{i}", 9.5, leading=12)))
    foot = (f"{ref_no} · version {version} · issued {fmt_ts(issued)} from the Leave Management System." + chr(10) +
            "Valid only with the signature of the sanctioning authority and the office seal.")
    doc.build(story, onFirstPage=_footer(foot, "CANCELLED" if cancelled else ""), onLaterPages=_footer(foot, "CANCELLED" if cancelled else ""))
    return buf.getvalue()


def report_pdf(st: LeaveSettings, title: str, subtitle: str, columns: list[str], rows: list[list]) -> bytes:
    lh = st.letterhead
    buf = io.BytesIO()
    size = landscape(A4) if len(columns) > 6 else A4
    W = size[0] - 24 * mm - 12
    doc = SimpleDocTemplate(buf, pagesize=size, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=10 * mm, bottomMargin=16 * mm, title=title)
    story = letterhead(lh, W)
    story += [Spacer(1, 6), Paragraph(escape(title.upper()), _ps("rt", 12.5, BOLD, TA_CENTER, leading=16)),
              Paragraph(escape(subtitle), _ps("rs", 9, FONT, TA_CENTER, color=GREY)), Spacer(1, 6)]
    s = _ps("rc", 8.2, leading=10)
    sb = _ps("rcb", 8.2, BOLD, leading=10)
    data = [[P(c, sb) for c in columns]] + [[P("" if v is None else (f"{v:g}" if isinstance(v, float) else v), s) for v in r] for r in rows]
    if not rows:
        data.append([P("No records for the chosen filters.", s)] + [""] * (len(columns) - 1))
    t = Table(data, repeatRows=1, colWidths=[W / len(columns)] * len(columns))
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GREY), ("BACKGROUND", (0, 0), (-1, 0), SHADE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8f9fb")])]))
    story.append(t)
    foot = f"{lh.institution} · {title} · generated {fmt_ts(time.time())}"
    doc.build(story, onFirstPage=_footer(foot), onLaterPages=_footer(foot))
    return buf.getvalue()
