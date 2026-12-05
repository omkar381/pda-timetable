"""The desktop app must not take every CPU thread while it generates, or the window freezes."""
from app import solver


def _cpus(monkeypatch, n):
    monkeypatch.setattr(solver.os, "cpu_count", lambda: n)


def test_desktop_leaves_two_threads_for_the_window(monkeypatch):
    monkeypatch.delenv("TT_SOLVER_WORKERS", raising=False)
    monkeypatch.setenv("TT_OFFLINE", "1")
    for cpus, want in [(2, 1), (4, 2), (6, 4), (8, 6), (12, 8), (16, 8)]:
        _cpus(monkeypatch, cpus)
        assert solver._workers() == want, cpus


def test_server_still_uses_all_threads(monkeypatch):
    monkeypatch.delenv("TT_SOLVER_WORKERS", raising=False)
    monkeypatch.delenv("TT_OFFLINE", raising=False)
    _cpus(monkeypatch, 4)
    assert solver._workers() == 4


def test_ia_tests_use_the_same_limit(monkeypatch):
    import inspect

    from app import cie

    assert "num_workers = 4" not in inspect.getsource(cie)
