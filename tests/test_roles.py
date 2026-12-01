"""Super admin / HOD rules, login tokens, Final approval lock, CORS."""
import os
import tempfile

os.environ.setdefault("TT_DATA_DIR", tempfile.mkdtemp(prefix="tt_roles_"))
os.environ.setdefault("TT_ADMIN_PASSWORD", "admin-pass-123")

from fastapi.testclient import TestClient  # noqa: E402

from app import auth  # noqa: E402
from app.main import app  # noqa: E402

H = {"X-TT": "1"}


def login(username, password):
    c = TestClient(app)
    r = c.post("/api/login", json={"username": username, "password": password}, headers=H)
    assert r.status_code == 200, r.text
    return c, r.json()["token"]


def test_default_super_admin_exists_and_token_works():
    su_user, su_pw = auth.DEFAULT_SUPERADMIN
    _, token = login(su_user, os.environ.get("TT_SUPERADMIN_PASSWORD") or su_pw)
    anon = TestClient(app)
    r = anon.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.json()["role"] == "superadmin"
    assert anon.get("/api/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_hod_cannot_touch_super_admin_but_super_admin_can_change_hod():
    su, _ = login(auth.DEFAULT_SUPERADMIN[0], auth.DEFAULT_SUPERADMIN[1])
    users = su.get("/api/users").json()
    hod = next(u for u in users if u["role"] == "admin")
    sup = next(u for u in users if u["role"] == "superadmin")
    # super admin resets the HOD password
    assert su.patch(f"/api/users/{hod['id']}", json={"password": "new-hod-pass-1"}, headers=H).status_code == 200
    hc, _ = login(hod["username"], "new-hod-pass-1")
    # HOD cannot change, delete or create super admins / admins
    assert hc.patch(f"/api/users/{sup['id']}", json={"password": "hacked-123"}, headers=H).status_code == 403
    assert hc.delete(f"/api/users/{sup['id']}", headers=H).status_code == 403
    assert hc.post("/api/users", json={"username": "x_admin", "password": "abcdefgh1", "role": "admin"}, headers=H).status_code == 403
    # HOD can create an editor
    assert hc.post("/api/users", json={"username": "coord1", "password": "abcdefgh1", "role": "editor"}, headers=H).status_code == 200
    # old token stops working after a password change
    _, old = login(hod["username"], "new-hod-pass-1")
    su.patch(f"/api/users/{hod['id']}", json={"password": os.environ["TT_ADMIN_PASSWORD"]}, headers=H)
    assert TestClient(app).get("/api/me", headers={"Authorization": f"Bearer {old}"}).status_code == 401


def test_final_needs_hod_and_locks_editing():
    su, _ = login(auth.DEFAULT_SUPERADMIN[0], auth.DEFAULT_SUPERADMIN[1])
    su.post("/api/users", json={"username": "editor_x", "password": "editor-pass-1", "role": "editor"}, headers=H)
    ed, _ = login("editor_x", "editor-pass-1")
    tid = ed.post("/api/terms", json={"name": "Approval test"}, headers=H).json()["id"]
    from app import store

    ttid = store.create_timetable(tid, "T", "generated", [], [], {})
    rev = ed.get(f"/api/timetables/{ttid}").json()["timetable"]["revision"]
    assert ed.patch(f"/api/timetables/{ttid}", json={"revision": rev, "status": "final"}, headers=H).status_code == 403
    r = su.patch(f"/api/timetables/{ttid}", json={"revision": rev, "status": "final"}, headers=H)
    assert r.status_code == 200
    tt = ed.get(f"/api/timetables/{ttid}").json()["timetable"]
    assert tt["status"] == "final" and tt["meta"]["approved_by"] == auth.DEFAULT_SUPERADMIN[0]
    assert ed.post(f"/api/timetables/{ttid}/lock-all", json={"revision": tt["revision"], "locked": True}, headers=H).status_code == 409


def test_csrf_header_still_required_with_token():
    _, token = login(auth.DEFAULT_SUPERADMIN[0], auth.DEFAULT_SUPERADMIN[1])
    r = TestClient(app).post("/api/terms", json={"name": "x"}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 400
