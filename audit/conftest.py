"""Records every test outcome (id, status, message) to audit/results.jsonl for the report."""
import json
import re
import time
from pathlib import Path

import common  # noqa: F401  (sets the isolated environment before anything imports the app)

OUT = Path(__file__).parent / "results.jsonl"


def pytest_sessionstart(session):
    if not OUT.exists():
        OUT.write_text("")


def pytest_runtest_logreport(report):
    if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
        m = re.search(r"test_([A-Z]+\d+)", report.nodeid)
        tid = m.group(1) if m else report.nodeid
        status = {"passed": "PASS", "failed": "FAIL", "skipped": "BLOCKED"}.get(report.outcome, report.outcome)
        if report.when == "setup" and report.outcome == "failed":
            status = "BLOCKED"
        msg = ""
        if report.outcome != "passed":
            msg = (report.longreprtext or "")[-1800:]
        with OUT.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"id": tid, "node": report.nodeid, "status": status, "secs": round(report.duration, 2), "msg": msg, "ts": time.time()}) + "\n")
