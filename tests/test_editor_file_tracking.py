"""Regression tests for VS Code / OpenCode / Antigravity file tracking.

The user-visible bug was: files changed in VS Code, OpenCode or Antigravity
did not appear in Work/Development.  Root causes covered here:

* OpenCode/Windsurf/VSCodium were missing from the IDE process map.
* Editor/agent config files (.mdc, .code-workspace, .gitignore, .env.local,
  .vscode/launch.json) were not tracked or were ignored by directory.
* Focused-window resolution only checked root/<basename>, not nested files.
* Default roots missed Desktop/OneDrive/Projects-style locations.
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import tracker.fs_watcher as fs_watcher
from config.settings import discover_project_roots
from database.models import Base, FileChangeEvent
from tracker.file_types import detect_ide, is_tracked_file
from tracker.file_watcher import FileEditWatcher
from tracker.fs_watcher import FileSystemWatcher


class _FakeEvent:
    def __init__(self, src_path: str):
        self.src_path = src_path
        self.dest_path = ""
        self.is_directory = False


def _session_factory(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'events.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine), engine


def test_ai_editors_are_detected_by_process_and_title():
    assert detect_ide("Code.exe", "app.py - Visual Studio Code") == "VS Code"
    assert detect_ide("OpenCode.exe", "session · OpenCode") == "OpenCode"
    assert detect_ide("Antigravity IDE.exe", "Antigravity IDE - app.py") == "Antigravity IDE"
    assert detect_ide("Windsurf.exe", "app.py - Windsurf") == "Windsurf"
    assert detect_ide("VSCodium.exe", "app.py - VSCodium") == "VSCodium"
    assert detect_ide("", "app.py - project - Visual Studio Code") == "VS Code"
    assert detect_ide("powershell.exe", "app.py - Windows PowerShell") is None


def test_editor_and_agent_config_files_are_tracked():
    for path in [
        "src/app.tsx",
        ".cursor/rules/app.mdc",
        "project.code-workspace",
        ".gitignore",
        ".env.local",
        ".vscode/launch.json",
        ".opencode/agent/build.md",
        ".antigravity/rules.md",
        "Cargo.lock",
        "Dockerfile.dev",
        "LICENSE",
        "AGENTS.md",
    ]:
        assert is_tracked_file(path), path
    assert not is_tracked_file("random.lock")
    assert not is_tracked_file("image.png")


def test_opencode_and_nested_vscode_titles_resolve(tmp_path: Path):
    root = tmp_path / "Projects"
    project = root / "worksense"
    nested = project / "src" / "components"
    nested.mkdir(parents=True)
    (project / "package.json").write_text("{}\n", encoding="utf-8")
    (nested / "Button.tsx").write_text("export {}\n", encoding="utf-8")
    (project / "app.py").write_text("value = 1\n", encoding="utf-8")

    watcher = FileEditWatcher(roots=[str(root)])

    file_path, resolved_project, editor = watcher._extract_file_info(
        "Code.exe", "Button.tsx - worksense - Visual Studio Code"
    )
    assert Path(file_path) == (nested / "Button.tsx").resolve()
    assert resolved_project == "worksense"
    assert editor == "VS Code"

    file_path, resolved_project, editor = watcher._extract_file_info(
        "OpenCode.exe", "app.py · worksense · OpenCode"
    )
    assert Path(file_path) == (project / "app.py").resolve()
    assert resolved_project == "worksense"
    assert editor == "OpenCode"

    file_path, resolved_project, editor = watcher._extract_file_info(
        "Antigravity IDE.exe", "Antigravity IDE - app.py"
    )
    assert Path(file_path) == (project / "app.py").resolve()
    assert resolved_project == "worksense"
    assert editor == "Antigravity IDE"


def test_fs_watcher_records_vscode_config_and_opencode_attribution(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(fs_watcher.classifier, "update_rules", lambda updates: None)
    root = tmp_path / "worksense"
    (root / ".vscode").mkdir(parents=True)
    (root / "package.json").write_text("{}\n", encoding="utf-8")
    factory, engine = _session_factory(tmp_path)
    try:
        watcher = FileSystemWatcher(
            roots=[{"path": str(root), "workspace": "development"}],
            debounce_seconds=0.1,
            startup_grace=0.0,
            session_factory=factory,
            active_window_provider=lambda: ("OpenCode.exe", "Fix tracking · OpenCode"),
        )
        launch = root / ".vscode" / "launch.json"
        launch.write_text("{}\n", encoding="utf-8")
        app = root / "app.py"
        app.write_text("value = 1\n", encoding="utf-8")

        watcher._handle_event(_FakeEvent(str(launch)), "modified")
        watcher._handle_event(_FakeEvent(str(app)), "modified")
        watcher._flush_pending(force=True)

        session = factory()
        try:
            rows = session.query(FileChangeEvent).order_by(FileChangeEvent.file_name).all()
            assert [row.file_name for row in rows] == ["app.py", "launch.json"]
            assert all(row.workspace == "development" for row in rows)
            assert all(row.application == "OpenCode" for row in rows)
            assert all(row.attribution == "active_editor_window" for row in rows)
        finally:
            session.close()
    finally:
        engine.dispose()


def test_discover_project_roots_includes_desktop_onedrive_and_projects(tmp_path: Path):
    home = tmp_path / "home"
    for relative in [
        "Documents",
        "Desktop",
        "OneDrive/Desktop",
        "OneDrive/Projects",
        "Projects",
        "source/repos",
    ]:
        (home / relative).mkdir(parents=True)
    launch_folder = tmp_path / "Downloads"
    launch_folder.mkdir()

    roots = discover_project_roots(home=home, cwd=launch_folder, frozen=True)

    assert str(home / "Desktop") in roots
    assert str(home / "OneDrive" / "Desktop") in roots
    assert str(home / "OneDrive" / "Projects") in roots
    assert str(home / "Projects") in roots
    assert str(home / "source" / "repos") in roots
    assert str(launch_folder) not in roots
