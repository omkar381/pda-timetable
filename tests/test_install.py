"""The Install app button: the browser's offer is caught before the app has loaded, and the button is always there until the app is installed."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"
read = lambda f: (STATIC / f).read_text(encoding="utf-8")


def test_the_install_offer_is_caught_before_the_app_loads():
    page = read("index.html")
    assert '<script src="/static/install.js"></script>' in page and page.index("install.js") < page.index("app.js")
    assert "beforeinstallprompt" in read("install.js") and "window.TT_INSTALL" in read("app.js")
    assert '"/static/install.js"' in read("sw.js")


def test_the_button_is_hidden_only_inside_the_installed_app():
    assert re.search(r"b\.hidden = isStandalone\(\);", read("app.js"))


def test_pressing_install_does_not_send_the_login_form():
    assert re.search(r'h\("button", \{ type: "button", class: cls \+ " install-app"', read("app.js"))
