"""The developer's line stands very small at the bottom of every timetable page, and not on examination papers."""
import io

from conftest import small_data
from pypdf import PdfReader

from app import pdf

LINE = "Developed by Kaotilya Business Technologies"
pages = lambda b: [p.extract_text() for p in PdfReader(io.BytesIO(b)).pages]


def test_every_timetable_page_has_the_small_line():
    data = small_data()
    for b in (pdf.master_pdf(data, [], "Time Table"), pdf.entity_pdf(data, [], "Time Table", "teacher"), pdf.entity_pdf(data, [], "Time Table", "section")):
        texts = pages(b)
        assert texts and all(t.count(LINE) == 1 for t in texts)


def test_other_papers_do_not_carry_it():
    b = io.BytesIO()
    from reportlab.lib.pagesizes import A4
    d = pdf._doc(b, A4, "Test")
    d.build([pdf.P("Hall list")], onFirstPage=pdf._footer(small_data(), "x"))
    assert LINE not in pages(b.getvalue())[0]
