"""Plain-language timetable search."""
import os
import tempfile

os.environ.setdefault("TT_DATA_DIR", tempfile.mkdtemp(prefix="tt_search_"))
os.environ.setdefault("TT_ADMIN_PASSWORD", "admin-pass-123")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.checker import raw_to_flats  # noqa: E402
from app.demo import demo_data, demo_raw_rows  # noqa: E402
from app.main import app  # noqa: E402
from app.search import Engine  # noqa: E402

H = {"X-TT": "1"}
WED, AT_1140 = 2, 11 * 60 + 40  # Wednesday, period III


@pytest.fixture(scope="module")
def eng():
    d = demo_data()
    flats, _ = raw_to_flats(d, demo_raw_rows(d))
    return Engine(d, flats)


def ask(eng, q, day=WED, minute=AT_1140):
    return eng.answer(q, day, minute)


def text(r):
    return " ".join([a["title"] + " " + " ".join(a["lines"]) for a in r["answers"]])


def test_section_now(eng):
    r = ask(eng, "what is running in IIIB now")
    assert "Section IIIB" in r["understood"] and "DSC" in text(r) and "LH26" in text(r)
    assert ask(eng, "3 b now")["understood"] == r["understood"]


def test_where_is_teacher(eng):
    r = ask(eng, "where is Rekha")
    assert "free" in text(r) and "Next:" in text(r)
    r = ask(eng, "where is Rameshwari now")
    assert "OOPS" in text(r) and "LH22" in text(r)


def test_who_is_free_names_teachers_not_rooms(eng):
    for q in ("who is free on Monday 2nd period", "free teachers Monday P2", "which faculty is free Monday 2nd period"):
        r = ask(eng, q)
        assert r["answers"][0]["title"].startswith("Free teachers"), r
        named = text(r)
        busy = {t for f in eng.at(0, 1, lambda f: True) for t in f.teachers}
        assert busy and not [t for t in busy if eng.tname(t) in named]
        assert any(t.name in named for t in eng.d.teachers if t.id not in busy)
    # a question about rooms still gets rooms, and without a time the search asks for one
    assert ask(eng, "free halls Monday P2")["answers"][0]["title"].startswith("Free halls")
    assert "who is free now" in text(ask(eng, "who is free on Monday"))


def test_free_questions(eng):
    assert "Tue:" in text(ask(eng, "Sayyada free on Tuesday"))
    r = ask(eng, "free labs Friday P5")
    assert r["answers"][0]["title"].startswith("Free labs") and "L1" in text(r)
    assert "In use" in text(ask(eng, "is LH22 free on Thursday period 3"))


def test_who_and_when(eng):
    r = ask(eng, "who teaches DSDO in 3B")
    assert "Shradha" in text(r)
    r = ask(eng, "when is OS for 3A")
    assert r["answers"][0]["title"] == "OS for IIIA" and len(r["answers"][0]["lines"]) == 3


def test_time_edge_cases(eng):
    assert "no classes" in text(ask(eng, "where is Rekha now", day=6)).lower()  # Sunday
    assert "over for today" in text(ask(eng, "IIIA now", minute=22 * 60))
    r = ask(eng, "IIIA now", minute=13 * 60 + 30)  # lunch
    assert "Between periods" in text(r)
    assert "closed" in text(ask(eng, "IIIA now", day=5, minute=15 * 60))  # Saturday half day


def test_unknown_question_gives_examples(eng):
    assert "No answer found" in text(ask(eng, "hello there"))


def test_search_api_open_to_all_roles():
    c = TestClient(app)
    c.post("/api/login", json={"username": os.environ.get("TT_ADMIN_USER", "hod_cse"), "password": os.environ["TT_ADMIN_PASSWORD"]}, headers=H)
    tid = c.post("/api/terms/demo", headers=H).json()["id"]
    r = c.get("/api/search", params={"q": "where is Rameshwari now", "term": tid, "day": WED, "minute": AT_1140})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["timetable"] and "OOPS" in text(j)


def test_first_year_sections_and_ia_wording(eng):
    assert ask(eng, "1A now", day=0, minute=9 * 60 + 30)["understood"][0] == "Section IA"
    assert ask(eng, "I A Monday", day=0)["understood"][0] == "Section IA"
    r = ask(eng, "IA test VA")
    assert "Section VA" in r["understood"] and "IA" not in " ".join(r["understood"]).replace("VA", "")
    assert "FBLH01" in text(ask(eng, "FB LH01 free Tuesday", day=1))
    assert "Jayashree" in text(ask(eng, "who teaches POC in 1C"))
