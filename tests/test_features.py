"""Half days, college layout, PDF exports, catalogue import and comparison."""
import io
import os
import tempfile
import time

import pytest

os.environ.setdefault("TT_DATA_DIR", tempfile.mkdtemp(prefix="tt_feat_"))
os.environ.setdefault("TT_ADMIN_USER", "admin")
os.environ.setdefault("TT_ADMIN_PASSWORD", "admin-pass-123")
os.environ.setdefault("TT_SOLVER_WORKERS", "4")

from fastapi.testclient import TestClient  # noqa: E402

from app.catalog import catalog_json  # noqa: E402
from app.checker import check_data, check_flats, entries_to_flats, raw_to_flats  # noqa: E402
from app.demo import demo_data, demo_raw_rows  # noqa: E402
from app.layout import college_matrix  # noqa: E402
from app.main import app  # noqa: E402
from app.pdf import entity_pdf, master_pdf  # noqa: E402
from app.solver import solve  # noqa: E402

from conftest import small_data  # noqa: E402

H = {"X-TT": "1"}


def test_half_day_is_respected():
    d = small_data()
    # Friday afternoon off for everyone, and section B never has period I
    d.settings.closed = [[4, p] for p in range(4, 7)]
    d.sections[1].blocked = [[day, 0] for day in range(5)]
    assert [i for i in check_data(d) if i.severity == "error"] == []
    res = solve(d, time_limit=20)
    assert res.status in ("optimal", "feasible"), res.messages
    flats, _ = entries_to_flats(d, res.entries)
    for f in flats:
        for q in f.periods():
            assert not (f.day == 4 and q >= 4), "class placed in a closed half-day period"
            if "B" in f.sections:
                assert q != 0, "class placed in a blocked period"
    assert [i for i in check_flats(d, flats, entries=res.entries) if i.severity == "error"] == []


def test_checker_flags_class_in_closed_period():
    d = small_data()
    res = solve(d, time_limit=20)
    e = res.entries[0]
    d.settings.closed = [[e.day, e.period]]
    flats, _ = entries_to_flats(d, res.entries)
    assert any(i.code == "closed_slot" for i in check_flats(d, flats, entries=res.entries))


def test_impossible_half_days_reported_in_data_check():
    d = small_data()
    d.settings.closed = [[day, p] for day in range(5) for p in range(7) if day > 0]  # only Monday open
    codes = {i.code for i in check_data(d) if i.severity == "error"}
    assert codes & {"too_many", "section_overload"}


def test_college_matrix_matches_handmade_layout():
    d = demo_data()
    flats, _ = raw_to_flats(d, demo_raw_rows(d))
    m = college_matrix(d, flats)
    kinds = [c["kind"] for c in m["columns"]]
    assert kinds.count("lunch") == 1 and kinds.index("lunch") == 4  # after period IV
    mon = m["days"][0]
    labels = [r["label"] for r in mon["rows"]]
    assert labels[:6] == ["IA", "IB", "IC", "ID", "IE", "IIIA"] and labels[-1] == "VIID"  # I sem first
    texts = [c["text"] for r in mon["rows"] for c in r["cells"]]
    assert "OS(LH20)" in texts
    assert any(t.startswith("DSL C1-(L6)") and "CP C2-(L5)" in t for t in texts)
    # the professional elective is one merged cell over VIIA-VIIC
    pe = [c for r in mon["rows"] for c in r["cells"] if c["text"].startswith("PE(") and c["rowspan"] == 3]
    assert pe
    # every row covers every column exactly once (no holes, no overlaps)
    ncols = len(m["columns"])
    for day in m["days"]:
        R = len(day["rows"])
        grid = [[0] * ncols for _ in range(R)]
        for r, row in enumerate(day["rows"]):
            for c in row["cells"]:
                for a in range(c["rowspan"]):
                    for b in range(c["colspan"]):
                        grid[r + a][c["col"] + b] += 1
        assert all(v == 1 for line in grid for v in line), day["name"]


def test_pdfs_render():
    d = demo_data()
    flats, _ = raw_to_flats(d, demo_raw_rows(d))
    pdf = master_pdf(d, flats, "Final Time Table")
    assert pdf[:5] == b"%PDF-" and len(pdf) > 20000
    for kind in ("section", "teacher", "room"):
        assert entity_pdf(d, flats, "Final Time Table", kind)[:5] == b"%PDF-"


def test_lab_staff_cannot_take_theory():
    d = demo_data()
    assert not [i for i in check_data(d) if i.code == "lab_staff_theory"]  # the real allotment is clean
    anand = next(t for t in d.teachers if t.short == "Anand")
    assert anand.cadre == "Lab staff"
    d.allotments[0].teachers = [anand.id]
    errs = [i for i in check_data(d) if i.code == "lab_staff_theory"]
    assert errs and errs[0].severity == "error"


def test_excel_round_trip_keeps_every_field():
    from app.excel_io import export_data, import_data

    d = demo_data()
    d.sections[0].blocked = [[0, 0], [5, 6]]
    back = import_data(d, export_data(d))
    assert back.model_dump() == d.model_dump()


def test_catalog_is_consistent():
    cat = catalog_json()
    assert any(s["series"] == "25" for s in cat["schemes"])
    assert any(s["series"] == "22" and s["branch"] == "CSD" and s["sem"] == 7 for s in cat["schemes"])
    shorts = [f["short"].lower() for f in cat["faculty"]]
    assert len(shorts) == len(set(shorts)), "faculty short names must be unique"
    for s in cat["schemes"]:
        codes = [x["code"] for x in s["subjects"]]
        assert len(codes) == len(set(codes))


@pytest.fixture(scope="module")
def c():
    client = TestClient(app)
    r = client.post("/api/login", json={"username": "admin", "password": os.environ["TT_ADMIN_PASSWORD"]}, headers=H)
    assert r.status_code == 200, r.text
    return client


def wait(c, jid, timeout=300):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["state"] not in ("queued", "running"):
            return j
        time.sleep(0.5)
    raise AssertionError("job timeout")


def test_catalog_import_and_pdf_endpoints(c):
    tid = c.post("/api/terms", json={"name": "Catalog test"}, headers=H).json()["id"]
    rev = c.get(f"/api/terms/{tid}").json()["revision"]
    r = c.post(f"/api/terms/{tid}/import-catalog", json={"revision": rev, "schemes": ["25-CSE & CSD-3", "22-CSD-5"], "faculty": True}, headers=H)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["subjects_added"] >= 20 and out["teachers_added"] >= 50
    term = c.get(f"/api/terms/{tid}").json()
    # importing again adds nothing new
    r2 = c.post(f"/api/terms/{tid}/import-catalog", json={"revision": term["revision"], "schemes": ["25-CSE & CSD-3"], "faculty": True}, headers=H).json()
    assert r2["subjects_added"] == 0 and r2["teachers_added"] == 0

    demo = c.post("/api/terms/demo", headers=H).json()["id"]
    hand = c.get(f"/api/terms/{demo}/timetables").json()["timetables"][0]["id"]
    tt = c.get(f"/api/timetables/{hand}").json()
    assert tt["college"]["days"] and tt["scorecard"] and tt["allotment"]["sections"]
    for kind in ("master", "section", "teacher", "room"):
        p = c.get(f"/api/timetables/{hand}/export.pdf?kind={kind}")
        assert p.status_code == 200 and p.content[:5] == b"%PDF-", kind
    j = c.post(f"/api/terms/{demo}/generate", json={"name": "G", "time_limit": 40}, headers=H).json()
    job = wait(c, j["job"])
    gen = job["result"]["timetable_id"]
    cmp = c.get(f"/api/timetables/{gen}/compare/{hand}").json()
    assert cmp["a"]["counts"]["error"] == 0
    assert cmp["b"]["counts"]["error"] > 0
    assert len(cmp["a"]["scorecard"]) == len(cmp["b"]["scorecard"])
    x = c.get(f"/api/timetables/{gen}/export.xlsx")
    assert x.status_code == 200
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(x.content))
    assert "Master" in wb.sheetnames
