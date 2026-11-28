"""Regression tests for the 2026-11-28 demo findings.

Two defects were visible in the recorded demo:

* A normal (non-headless) Linux launch hung before the dashboard started
  because the modal consent dialog ran first.  Startup must never depend on
  that dialog.
* The filesystem watcher recursively watched a large home folder until
  inotify ran out of watches, then silently recorded nothing (281 warnings).
  It must detect the budget, fall back to polling, and log once.
"""
import logging
import os
import sys
from pathlib import Path

import pytest


# ── startup ordering ────────────────────────────────────────────────────────
def test_dashboard_starts_before_consent_prompt(monkeypatch):
    """The server thread must be started before any consent UI is scheduled."""
    import main as entrypoint
    from ui import status_widget

    order = []

    class FakeIcon:
        def __init__(self, *args, **kwargs):
            pass

        def run(self):
            raise KeyboardInterrupt

        def stop(self):
            pass

    class FakeMenu:
        SEPARATOR = object()

        def __init__(self, *items):
            pass

    monkeypatch.delenv("WS_HEADLESS", raising=False)
    monkeypatch.setattr(entrypoint, "Icon", FakeIcon)
    monkeypatch.setattr(entrypoint, "Menu", FakeMenu)
    monkeypatch.setattr(entrypoint, "MenuItem", lambda *a, **k: object())
    monkeypatch.setattr(entrypoint, "_start_web_server", lambda port: order.append("server"))
    monkeypatch.setattr(entrypoint, "_schedule_consent_prompt", lambda: order.append("consent"))
    monkeypatch.setattr(entrypoint, "_start_daily_report_scheduler", lambda: None)
    monkeypatch.setattr(entrypoint, "open_dashboard_when_ready", lambda *a, **k: None)
    monkeypatch.setattr(entrypoint.time, "sleep", lambda *_: None)
    monkeypatch.setattr(status_widget, "launch_widget", lambda **kwargs: None)

    with pytest.raises(KeyboardInterrupt):
        entrypoint.main([])

    assert order[:2] == ["server", "consent"], order


def test_consent_prompt_is_skipped_when_user_already_decided(monkeypatch):
    """A deliberate revoke must not re-open the modal dialog on every launch."""
    from ui import status_widget

    class FakeConsentFile:
        def exists(self):
            return True

        def read_text(self, *args, **kwargs):
            return "revoked"

    monkeypatch.setattr(status_widget, "CONSENT_FILE", FakeConsentFile())

    assert status_widget.has_consent_decision() is True
    assert status_widget.is_screen_consent_granted() is False


def test_schedule_consent_prompt_returns_immediately(monkeypatch):
    """_schedule_consent_prompt must never block the caller."""
    import main as entrypoint
    from ui import status_widget

    started = []

    class SlowDialog:
        def start(self):
            started.append(True)

    monkeypatch.delenv("WS_SKIP_CONSENT", raising=False)
    monkeypatch.setattr(entrypoint.sys, "platform", "win32")
    monkeypatch.setattr(status_widget, "has_consent_decision", lambda: False)
    monkeypatch.setattr(entrypoint.threading, "Thread", lambda **kwargs: SlowDialog())

    entrypoint._schedule_consent_prompt()
    assert started == [True]


# ── home-directory expansion ────────────────────────────────────────────────
def test_home_root_is_replaced_by_project_folders(monkeypatch, tmp_path):
    from tracker import fs_watcher as module

    (tmp_path / "Documents").mkdir()
    (tmp_path / "Projects").mkdir()
    (tmp_path / "Downloads").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    watcher = module.FileSystemWatcher(roots=[str(tmp_path)])
    roots = {os.path.normcase(r["path"]) for r in watcher.get_roots()}

    assert os.path.normcase(str(tmp_path / "Documents")) in roots
    assert os.path.normcase(str(tmp_path / "Projects")) in roots
    assert os.path.normcase(str(tmp_path / "Downloads")) not in roots
    assert os.path.normcase(str(tmp_path)) not in roots


def test_non_home_root_is_kept(monkeypatch, tmp_path):
    from tracker import fs_watcher as module

    project = tmp_path / "code" / "demo"
    project.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path / "elsewhere"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "elsewhere"))

    watcher = module.FileSystemWatcher(roots=[str(project)])
    assert [r["path"] for r in watcher.get_roots()] == [str(project)]


# ── inotify budget ──────────────────────────────────────────────────────────
@pytest.fixture
def reset_inotify_state():
    from tracker import fs_watcher as module

    module._INOTIFY_EXHAUSTED.clear()
    module._INOTIFY_WARNINGS = 0
    yield
    module._INOTIFY_EXHAUSTED.clear()
    module._INOTIFY_WARNINGS = 0


def test_watcher_uses_polling_when_inotify_budget_is_too_small(
    monkeypatch, tmp_path, reset_inotify_state
):
    from tracker import fs_watcher as module

    (tmp_path / "proj").mkdir()
    monkeypatch.setattr(module.sys, "platform", "linux")
    monkeypatch.setattr(module, "read_inotify_limit", lambda: 100)
    monkeypatch.setattr(module, "count_directories", lambda *a, **k: 500)
    monkeypatch.delenv("WS_FS_WATCH_MODE", raising=False)

    watcher = module.FileSystemWatcher(roots=[str(tmp_path / "proj")], debounce_seconds=0.1)
    try:
        assert watcher.start() is True
        status = watcher.get_status()
        assert status["mode"] == "polling"
        assert status["degraded"] is True
        assert status["inotify_limit"] == 100
        assert "inotify" in (status["last_error"] or "").lower()
    finally:
        watcher.stop()


def test_watcher_honours_forced_polling(monkeypatch, tmp_path, reset_inotify_state):
    from tracker import fs_watcher as module

    (tmp_path / "proj").mkdir()
    monkeypatch.setenv("WS_FS_WATCH_MODE", "polling")

    watcher = module.FileSystemWatcher(roots=[str(tmp_path / "proj")], debounce_seconds=0.1)
    try:
        assert watcher.start() is True
        status = watcher.get_status()
        assert status["mode"] == "polling"
        assert status["degraded"] is False
    finally:
        watcher.stop()


def test_inotify_spam_filter_keeps_one_warning(reset_inotify_state):
    from tracker import fs_watcher as module

    guard = module._InotifySpamFilter()
    record = logging.LogRecord(
        "watchdog.observers.inotify_buffer", logging.ERROR, __file__, 1,
        "Inotify watch limit reached", None, None,
    )

    assert guard.filter(record) is True
    assert guard.filter(record) is False
    assert guard.filter(record) is False
    assert module._INOTIFY_WARNINGS == 3
    assert module._INOTIFY_EXHAUSTED.is_set()

    unrelated = logging.LogRecord(
        "watchdog.observers.inotify_buffer", logging.ERROR, __file__, 1,
        "Some other watchdog error", None, None,
    )
    assert guard.filter(unrelated) is True
