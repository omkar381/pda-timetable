"""Desktop launcher for the Timetable Management System.

Runs the whole application on this computer with no internet:
  * data is kept in %LOCALAPPDATA%\\PDA Timetable\\data (SQLite)
  * the server listens only on 127.0.0.1 (not reachable from other computers)
  * the app opens in its own window (Microsoft Edge WebView2); if that is not
    available it opens in the default browser and shows a small control window
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

APP_TITLE = "Timetable Management System — PDA College of Engineering, Kalaburagi"


def data_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    d = base / "PDA Timetable" / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


DATA = data_dir()
os.environ.setdefault("TT_DATA_DIR", str(DATA))
os.environ["TT_OFFLINE"] = "1"
INSTANCE = DATA / "instance.json"
LOG = DATA / "app.log"


def log(msg: str) -> None:
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def alive(port: int, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def free_port() -> int:
    for port in range(8765, 8800):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class DesktopApi:
    """Called from the page (window.pywebview.api) to save downloads with a Save-as dialog."""

    _window = None  # private: pywebview must not walk the window object when exposing this API

    def save_file(self, name: str, b64: str):
        import base64

        import webview

        downloads = Path.home() / "Downloads"
        safe = "".join(ch for ch in (name or "file") if ch not in '<>:"/\\|?*').strip() or "file"
        res = self._window.create_file_dialog(webview.FileDialog.SAVE, directory=str(downloads if downloads.exists() else Path.home()), save_filename=safe)
        if not res:
            return None
        path = res if isinstance(res, str) else res[0]
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(base64.b64decode(b64))
        log(f"saved {path}")
        return path

    def open_file(self, path: str):
        if path and Path(path).exists():
            os.startfile(path)  # noqa: S606 - opens the saved PDF / Excel in its default program

    def show_in_folder(self, path: str):
        import subprocess

        if path and Path(path).exists():
            subprocess.Popen(["explorer", "/select,", str(Path(path))])


SPLASH = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{height:100%;margin:0;font-family:"Segoe UI",Arial,sans-serif;background:#f4f6fb;color:#0f2a55}
.box{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;text-align:center}
.soc{font-size:12px;letter-spacing:.08em;color:#475569}
.inst{font-size:22px;font-weight:800}
.app{font-size:15px;color:#1b5eae;font-weight:600}
.spin{margin-top:18px;width:34px;height:34px;border:4px solid #cbd5e1;border-top-color:#1b5eae;border-radius:50%;animation:s 0.8s linear infinite}
.msg{font-size:13px;color:#64748b}
@keyframes s{to{transform:rotate(360deg)}}
</style></head><body><div class="box">
<div class="soc">HYDERABAD KARNATAKA EDUCATION SOCIETY'S</div>
<div class="inst">Poojya Doddappa Appa College of Engineering, Kalaburagi</div>
<div class="app">Timetable Management System</div>
<div class="spin"></div><div class="msg" id="m">Starting…</div>
</div></body></html>"""


def start_server() -> tuple[int, object, threading.Thread]:
    import uvicorn

    from app.main import app

    port = free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False, log_config=None)
    server = uvicorn.Server(config)
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(300):
        if alive(port, timeout=0.5):
            break
        time.sleep(0.05)
    INSTANCE.write_text(json.dumps({"port": port, "pid": os.getpid()}))
    log(f"started on port {port}, data in {DATA}")
    return port, server, th


def warm_up() -> None:
    try:
        from app.main import warm_up as w

        w()
    except Exception:
        pass


def browser_fallback(url: str) -> None:
    import webbrowser

    webbrowser.open(url)
    try:
        import tkinter as tk

        root = tk.Tk()
        root.title("PDA Timetable")
        root.geometry("420x150")
        tk.Label(root, text="Timetable Management System is running.", font=("Segoe UI", 11, "bold")).pack(pady=(16, 4))
        tk.Label(root, text=url, fg="#1b5eae").pack()
        row = tk.Frame(root)
        row.pack(pady=12)
        tk.Button(row, text="Open in browser", width=16, command=lambda: webbrowser.open(url)).pack(side="left", padx=6)
        tk.Button(row, text="Exit", width=10, command=root.destroy).pack(side="left", padx=6)
        root.mainloop()
    except Exception:
        while True:  # no GUI at all: keep serving until the process is ended
            time.sleep(3600)


def main() -> None:
    # one copy only: if the app is already running, just show it
    existing = None
    try:
        info = json.loads(INSTANCE.read_text())
        if alive(int(info["port"]), timeout=0.7):
            existing = f"http://127.0.0.1:{info['port']}/"
    except Exception:
        pass

    try:
        import webview  # Microsoft Edge WebView2 window
    except Exception as e:  # noqa: BLE001
        log(f"WebView window not available ({e}); using the default browser")
        webview = None

    if webview is None:
        if existing:
            browser_fallback(existing)
            return
        port, server, th = start_server()
        try:
            browser_fallback(f"http://127.0.0.1:{port}/")
        finally:
            server.should_exit = True
        return

    # Show the window at once with a "Starting…" screen, then load the program behind it.
    webview.settings["ALLOW_DOWNLOADS"] = True  # fallback: plain downloads go to the Downloads folder
    icon = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "static" / "brand" / "pda.ico"
    api = DesktopApi()
    window = webview.create_window(APP_TITLE, url=existing, html=None if existing else SPLASH, width=1440, height=900,
                                   min_size=(1100, 700), text_select=True, js_api=api, background_color="#f4f6fb")
    api._window = window
    state: dict = {}
    ready = threading.Event()

    def serve():
        # starts at the same time as the window, not after it
        try:
            port, server, th = start_server()
            state.update(port=port, server=server, th=th)
        except Exception as e:  # noqa: BLE001
            log(f"could not start: {e!r}")
            state["error"] = str(e)
        ready.set()

    def boot():
        if existing:
            return
        ready.wait()
        if "error" in state:
            try:
                window.evaluate_js(f"document.getElementById('m').textContent = {json.dumps('Could not start: ' + state['error'])}")
            except Exception:
                pass
            return
        window.load_url(f"http://127.0.0.1:{state['port']}/")
        threading.Thread(target=warm_up, daemon=True).start()

    if not existing:
        threading.Thread(target=serve, daemon=True).start()

    try:
        webview.start(boot, private_mode=False, storage_path=str(DATA / "webview"), icon=str(icon) if icon.exists() else None)
    finally:
        if state.get("server"):
            state["server"].should_exit = True
            state["th"].join(timeout=5)
            try:
                INSTANCE.unlink()
            except OSError:
                pass
            log("stopped")


if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        sys.path.insert(0, getattr(sys, "_MEIPASS", ""))
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    main()
