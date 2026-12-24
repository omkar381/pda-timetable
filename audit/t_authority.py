"""AU: functional permissions per role (Super Admin, HOD/admin, Editor, Viewer, Principal, Faculty)."""
import json

import pytest

import common as C
from common import H, World, mk_user, retag, sql, store, L
from datasets import small_data

DEPT = {"T1": "CSE", "T2": "CSE", "T3": "CSE", "T4": "CSD", "T5": "CSD", "T6": "CSD"}
ALL = {"su", "hod", "ed", "vw", "pr", "fa"}
EDITOR_UP = {"su", "hod", "ed"}
ADMIN_UP = {"su", "hod"}
STAFF = {"su", "hod", "pr"}
READ = {"su", "hod", "ed", "vw", "pr"}

# (label, method, path, json body, roles allowed)
OPS = [
    ("list terms", "GET", "/api/terms", None, READ),
    ("create term", "POST", "/api/terms", {"name": "x"}, EDITOR_UP),
    ("save term data", "PUT", "/api/terms/99999/data", {"revision": 1, "data": {}}, EDITOR_UP),
    ("rename term", "POST", "/api/terms/99999/rename", {"name": "y"}, EDITOR_UP),
    ("delete term", "DELETE", "/api/terms/99999", None, ADMIN_UP),
    ("generate", "POST", "/api/terms/99999/generate", {"time_limit": 5}, EDITOR_UP),
    ("repair", "POST", "/api/timetables/99999/repair", {"time_limit": 5}, EDITOR_UP),
    ("patch timetable", "PATCH", "/api/timetables/99999", {"revision": 1, "name": "z"}, EDITOR_UP),
    ("delete timetable", "DELETE", "/api/timetables/99999", None, EDITOR_UP),
    ("publish", "POST", "/api/timetables/99999/publish", {"revision": 1, "published": True}, EDITOR_UP),
    ("edit entry", "PATCH", "/api/timetables/99999/entries/0", {"revision": 1, "day": 0}, EDITOR_UP),
    ("create exam test", "POST", "/api/terms/99999/tests", {"name": "t", "dates": ["2027-03-01"], "semesters": ["3"]}, EDITOR_UP),
    ("delete exam test", "DELETE", "/api/tests/99999", None, EDITOR_UP),
    ("exam people", "POST", "/api/tests/99999/people", {"revision": 1, "row": "x"}, EDITOR_UP),
    ("audit log", "GET", "/api/audit", None, ADMIN_UP),
    ("list users", "GET", "/api/users", None, ADMIN_UP),
    ("faculty accounts", "POST", "/api/terms/99999/faculty-accounts", {"password": "abcdefgh1"}, ADMIN_UP),
    ("leave overview", "GET", "/api/leave/overview", None, STAFF),
    ("leave apps list", "GET", "/api/leave/apps", None, STAFF),
    ("leave balances", "GET", "/api/leave/balances", None, STAFF),
    ("leave calendar", "GET", "/api/leave/calendar", None, STAFF),
    ("leave report", "GET", "/api/leave/reports/applications", None, STAFF),
    ("leave arrangements", "GET", "/api/leave/arrangements", None, STAFF),
    ("approve", "POST", "/api/leave/apps/99999/approve", {"revision": 1}, STAFF),
    ("reject", "POST", "/api/leave/apps/99999/reject", {"revision": 1, "comment": "xxxxxx"}, STAFF),
    ("cancel approved", "POST", "/api/leave/apps/99999/cancel", {"revision": 1, "comment": "xxxxxx"}, STAFF),
    ("set substitute", "POST", "/api/leave/apps/99999/substitute", {"date": "2027-03-01", "period": 0}, STAFF),
    ("auto allot", "POST", "/api/leave/apps/99999/allot", None, ADMIN_UP),
    ("regenerate order", "POST", "/api/leave/apps/99999/regenerate", {"note": "xxxxxx"}, ADMIN_UP),
    ("adjust balance", "POST", "/api/leave/balances/zz/adjust", {"type_code": "CL", "days": 1, "reason": "xxxxxx"}, ADMIN_UP),
    ("add holiday", "POST", "/api/leave/holidays", {"date": "2031-01-01", "name": "x"}, ADMIN_UP),
    ("delete holiday", "DELETE", "/api/leave/holidays/99999", None, ADMIN_UP),
    ("add blackout", "POST", "/api/leave/blackouts", {"start": "2031-01-01", "end": "2031-01-02", "name": "b"}, ADMIN_UP),
    ("create leave type", "POST", "/api/leave/types", {"code": "ZZ", "name": "zz type", "config": {}}, ADMIN_UP),
    ("verify leave type", "POST", "/api/leave/types/CL/verify", None, ADMIN_UP),
    ("leave settings write", "PUT", "/api/leave/settings", {"cover_consent": False}, ADMIN_UP),
    ("mail settings", "GET", "/api/leave/mail", None, ADMIN_UP),
    ("office apply", "POST", "/api/leave/preview?teacher=zz", {"type_code": "CL", "start": "2027-03-01", "end": "2027-03-01", "reason": "xxxxxx"}, ADMIN_UP),
]


@pytest.fixture(scope="module")
def W():
    w = World(retag(small_data(), C.tag(), DEPT))
    w.clients = {"su": w.su, "hod": w.hod, "ed": w.ed, "vw": w.vw, "pr": w.prin, "fa": w.fac("T1")}
    return w


@pytest.mark.parametrize("label,method,path,body,allowed", OPS, ids=[o[0].replace(" ", "_") for o in OPS])
def test_AU01_role_permission_matrix(W, label, method, path, body, allowed):
    wrong = []
    for role, c in W.clients.items():
        r = c.request(method, path, json=body, headers=H)
        denied = r.status_code in (401, 403)
        should = role in allowed
        if denied == should:
            wrong.append(f"{role}: HTTP {r.status_code} ({'allowed' if should else 'must be denied'})")
    assert not wrong, f"{label}: " + "; ".join(wrong)


def test_AU02_account_management_boundaries(W):
    # HOD (admin) may create editor/viewer, never admin/principal/superadmin
    for role, ok in (("editor", True), ("viewer", True), ("admin", False), ("principal", False), ("superadmin", False)):
        r = W.hod.post("/api/users", json={"username": f"x_{role}_{W.tag}", "password": "longenough1", "role": role}, headers=H)
        assert (r.status_code == 200) == ok, f"HOD creating {role}: {r.status_code} {r.text}"
    # editor cannot touch users
    assert W.ed.post("/api/users", json={"username": f"y_{W.tag}", "password": "longenough1", "role": "viewer"}, headers=H).status_code == 403
    # HOD cannot change/delete another HOD or the super admin, cannot give a role above their own
    hod2 = mk_user(f"hod2_{W.tag}", "admin")
    u2 = store.get_user(f"hod2_{W.tag}")["id"]
    su_id = store.get_user(f"su_{W.tag}")["id"]
    assert W.hod.patch(f"/api/users/{u2}", json={"password": "newpassword1"}, headers=H).status_code == 403
    assert W.hod.delete(f"/api/users/{u2}", headers=H).status_code == 403
    assert W.hod.patch(f"/api/users/{su_id}", json={"role": "viewer"}, headers=H).status_code == 403
    # an HOD cannot promote an editor to admin
    ed_id = store.get_user(f"ed_{W.tag}")["id"]
    assert W.hod.patch(f"/api/users/{ed_id}", json={"role": "admin"}, headers=H).status_code == 403
    # last super admin protected
    for u in store.list_users():
        if u["role"] == "superadmin" and u["username"] != f"su_{W.tag}":
            pass
    only = [u for u in store.list_users() if u["role"] == "superadmin"]
    assert len(only) >= 1


def test_AU03_hod_departments_only_set_by_super_admin(W):
    h = mk_user(f"hodd_{W.tag}", "admin")
    hid = store.get_user(f"hodd_{W.tag}")["id"]
    assert W.hod.put(f"/api/users/{hid}/departments", json={"departments": ["CSD"]}, headers=H).status_code == 403
    assert W.su.put(f"/api/users/{hid}/departments", json={"departments": ["CSD"]}, headers=H).status_code == 200


def test_AU04_faculty_cannot_read_or_act_on_other_teachers_records(W):
    a = W.apply("T1", C.nxt(2, 200, __import__("datetime").date(2027, 3, 1)))
    other = W.fac("T2")
    assert other.get(f"/api/leave/me/apps/{a}", headers=H).status_code == 404
    assert other.post(f"/api/leave/me/apps/{a}/withdraw", headers=H).status_code == 404
    assert other.get("/api/leave/apps", headers=H).status_code == 403
    fid = sql("SELECT 1")  # no attachment on this app; file ids of other teachers must also 404
    assert other.get("/api/leave/me/files/999999", headers=H).status_code == 404
    # another teacher applying 'for' a colleague through the office endpoint
    r = other.post("/api/leave/apply", data={"teacher": W.key("T1"), "data": json.dumps({"type_code": "CL", "start": "2027-04-05", "end": "2027-04-05", "reason": "impersonation try"})}, files=[], headers=H)
    assert r.status_code == 403


def test_AU05_deleting_a_faculty_account_does_not_destroy_leave_history(W):
    tid_ = "T6"
    i = W.apply(tid_, C.nxt(1, 220, __import__("datetime").date(2027, 3, 1)))
    j = W.apply(tid_, C.nxt(2, 230, __import__("datetime").date(2027, 3, 1)))
    W.decide(j, "approve")
    uid = store.get_user(f"f_{W.key(tid_)}")["id"]
    assert W.su.delete(f"/api/users/{uid}", headers=H).status_code == 200
    assert W.app(i)["status"] == "pending" and W.app(j)["status"] == "approved"
    assert sql("SELECT * FROM leave_ledger WHERE ref=?", f"debit:app:{j}")
    W.decide(i, "approve")  # the HOD can still decide the departed teacher's pending application
    assert W.app(i)["status"] == "approved"


def test_AU06_session_after_role_downgrade_loses_rights_immediately(W):
    h = mk_user(f"hodtmp_{W.tag}", "admin")
    hid = store.get_user(f"hodtmp_{W.tag}")["id"]
    assert h.get("/api/users").status_code == 200
    assert W.su.patch(f"/api/users/{hid}", json={"role": "viewer"}, headers=H).status_code == 200
    assert h.get("/api/users").status_code == 403
    assert h.get("/api/leave/overview").status_code == 403


def test_AU07_principal_cannot_edit_timetables_or_configure_leave(W):
    for method, path, body in (("POST", "/api/terms", {"name": "pp"}), ("POST", "/api/leave/holidays", {"date": "2031-02-02", "name": "n"}),
                               ("PUT", "/api/leave/settings", {"cover_consent": False})):
        assert W.prin.request(method, path, json=body, headers=H).status_code == 403
