"""The kept copy of the app (static/sw.js) must also match on a server that other websites may use (TT_CORS_ORIGINS)."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"
SW = (STATIC / "sw.js").read_text(encoding="utf-8")


def test_the_kept_copy_is_found_whatever_the_vary_header_says():
    # with TT_CORS_ORIGINS every file carries "Vary: Origin"; without ignoreVary app.js is never found and the app stays at "Loading…"
    calls = re.findall(r"caches\.match\(req[^)]*\)", SW)
    assert calls and all("ignoreVary: true" in c for c in calls), calls


def test_every_script_of_the_app_is_kept():
    shell = set(re.findall(r'"(/static/[\w./-]+)"', SW[SW.index("const SHELL"):SW.index("];")]))
    need, todo = set(), ["app.js"]
    while todo:
        f = todo.pop()
        if f in need:
            continue
        need.add(f)
        todo += re.findall(r'(?:from|import)\s*\(?\s*"\./([\w-]+\.js)"', (STATIC / f).read_text(encoding="utf-8"))
    assert len(need) > 5 and {f"/static/{f}" for f in need} <= shell, {f"/static/{f}" for f in need} - shell
