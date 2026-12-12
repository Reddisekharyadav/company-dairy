"""Estimated focused-window file time.

This module complements :mod:`tracker.fs_watcher`.

* ``fs_watcher`` observes **real filesystem changes** (including background
  agents, terminals and CI tools) and writes :class:`database.models.FileChangeEvent`.
* this module estimates how long an editor window with a file open stayed
  focused and writes :class:`database.models.FileEdit` with
  ``source='active_window_inference'``.

A focused editor window is **not** proof that a human typed.  The duration is an
estimate; callers must label it as such.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from config.settings import SESSION_ID, settings
from config.workspace_rules import classifier, normalize_workspace
from tracker.file_types import (
    DEFAULT_IGNORED_DIRS,
    EXT_LANG_MAP,
    IDE_PROCESS_MAP,
    TRACKED_EXTENSIONS,
    detect_ide,
    get_language,
    is_tracked_file,
)

log = logging.getLogger("file_watcher")

# Backwards-compatible aliases (older integrations imported these names).
__all__ = [
    "TRACKED_EXTENSIONS",
    "EXT_LANG_MAP",
    "IDE_PROCESS_MAP",
    "FileEditWatcher",
]


def _get_language(file_path: str) -> Optional[str]:
    return get_language(file_path)


def _get_project_root(file_path: str) -> Optional[str]:
    """Return the nearest project root containing a known marker."""
    try:
        current = Path(file_path).resolve().parent
    except Exception:
        current = Path(file_path).parent
    markers = (
        ".git", "pyproject.toml", "package.json", "Cargo.toml", "go.mod",
        "pom.xml", "build.gradle", "requirements.txt", "setup.py",
        "composer.json", "Gemfile", "pubspec.yaml", "deno.json", "deno.jsonc",
    )
    for _ in range(10):
        try:
            if any((current / marker).exists() for marker in markers):
                return str(current)
        except OSError:
            pass
        if current.parent == current:
            break
        current = current.parent
    return None


def _get_project_name(file_path: str) -> Optional[str]:
    root = _get_project_root(file_path)
    if root:
        return Path(root).name
    return None


def _detect_ide(proc_name: str, title: str = "") -> Optional[str]:
    return detect_ide(proc_name, title)


class FileEditWatcher:
    """Poll the active window and estimate focused time per open file."""

    def __init__(self, roots=None, interval: float = 5.0, workspace: Optional[str] = None):
        self.roots = [str(r) for r in (roots or settings.project_roots) if str(r).strip()]
        self.interval = max(1.0, float(interval))
        self.workspace = normalize_workspace(workspace, "development") if workspace else None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True, name="FileEditWatcher")
        self._file_durations: dict[str, float] = {}
        self._file_editors: dict[str, str] = {}
        self._last_error: Optional[str] = None
        self._running = False

    # ── lifecycle ────────────────────────────────────────────────────────
    def start(self) -> bool:
        self._stop.clear()
        with self._lock:
            if self._thread.is_alive():
                self._running = True
                return True
            self._thread = threading.Thread(target=self._run, daemon=True, name="FileEditWatcher")
            self._thread.start()
            self._running = True
        log.info("FileEditWatcher started, watching: %s", self.roots)
        return True

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread.is_alive():
            thread.join(timeout=3.0)
        self._running = False

    def set_roots(self, roots) -> None:
        self.roots = [str(r) for r in (roots or []) if str(r).strip()]

    def get_status(self) -> dict:
        return {
            "running": self._running,
            "roots": list(self.roots),
            "interval_seconds": self.interval,
            "last_error": self._last_error,
            "source": "active_window_inference",
        }

    # ── queries ──────────────────────────────────────────────────────────
    def get_recent_files(self, limit: int = 20, workspace: Optional[str] = None) -> list[dict]:
        """Return recent inferred file durations from the database."""
        try:
            from database.models import FileEdit
            from database.session import SessionLocal

            session = SessionLocal()
            try:
                query = session.query(FileEdit)
                if workspace:
                    query = query.filter(FileEdit.workspace == normalize_workspace(workspace))
                rows = query.order_by(FileEdit.timestamp.desc()).limit(max(1, min(limit, 500))).all()
                result = []
                seen = set()
                for row in rows:
                    key = row.file_path or row.file_name
                    if key in seen:
                        continue
                    seen.add(key)
                    result.append({
                        "file": row.file_name,
                        "path": row.file_path,
                        "project": row.project,
                        "language": row.language,
                        "duration_sec": row.duration_sec,
                        "editor": row.editor,
                        "workspace": row.workspace or "unclassified",
                        "source": row.source or "active_window_inference",
                        "timestamp": row.timestamp.isoformat() if row.timestamp else None,
                        "date": row.session_date,
                    })
                return result
            finally:
                session.close()
        except Exception as exc:
            log.warning("get_recent_files error: %s", exc)
            return []

    # ── worker ───────────────────────────────────────────────────────────
    def _run(self) -> None:
        from database.models import FileEdit
        from database.session import SessionLocal
        from tracker.active_window import get_active_window

        session = SessionLocal()
        last_flush: dict[str, float] = {}
        current: Optional[dict] = None

        def flush_current() -> None:
            if not current:
                return
            file_path = current["file_path"]
            duration = self._file_durations.get(file_path, 0.0)
            if duration <= 0:
                return
            last_flush[file_path] = duration
            self._record_edit(
                session,
                file_path,
                duration,
                project=current.get("project"),
                editor=current.get("editor") or self._file_editors.get(file_path),
                proc=current.get("proc") or "",
                title=current.get("title") or "",
            )

        try:
            while not self._stop.is_set():
                try:
                    proc, title = get_active_window()
                    info = self._extract_file_info(proc or "", title or "") if title else None
                    if info:
                        file_path, project, editor = info
                        if current and current["file_path"] != file_path:
                            # Do not wait for the 30s threshold when the user
                            # switches files/apps; short VS Code/OpenCode/
                            # Antigravity edits should still appear promptly.
                            flush_current()
                        current = {
                            "file_path": file_path,
                            "project": project,
                            "editor": editor,
                            "proc": proc or "",
                            "title": title or "",
                        }
                        with self._lock:
                            self._file_durations[file_path] = (
                                self._file_durations.get(file_path, 0.0) + self.interval
                            )
                            duration = self._file_durations[file_path]
                            if editor:
                                self._file_editors[file_path] = editor
                        # Flush every 30 seconds of accumulated focused time.
                        if duration - last_flush.get(file_path, 0.0) >= 30.0:
                            flush_current()
                    elif current:
                        flush_current()
                        current = None
                except Exception as exc:  # pragma: no cover - defensive
                    self._last_error = str(exc)
                    log.debug("FileEditWatcher tick error: %s", exc)
                self._stop.wait(self.interval)
        except Exception as exc:  # pragma: no cover - defensive
            self._last_error = str(exc)
            log.exception("FileEditWatcher error: %s", exc)
        finally:
            try:
                flush_current()
            except Exception:
                pass
            session.close()

    def _resolve_project_file(
        self, candidate: str, project_hint: Optional[str] = None
    ) -> tuple[str, Optional[str]]:
        """Resolve an editor title's file name against configured project roots.

        Editor titles usually contain only a base name (``app.py``), so the
        absolute path and the real project folder must be recovered from the
        watched roots.  Without this, FileEdit rows are stored as ``app.py``
        with the editor name as the project.

        If the same base name exists in more than one watched root and the title
        does not identify the project, the path is intentionally left
        unresolved instead of guessing the first root.  A wrong project is worse
        than an explicitly ambiguous row.
        """
        if os.path.isabs(candidate):
            try:
                if os.path.isfile(candidate):
                    return os.path.abspath(candidate), _get_project_name(candidate)
            except OSError:
                pass
            return candidate, None

        candidate_norm = candidate.replace("\\", "/").strip("/")
        candidate_name = Path(candidate_norm).name
        matches: list[tuple[str, str]] = []
        seen: set[str] = set()

        def add_match(path: Path, root_path: Path) -> None:
            try:
                resolved = path.resolve()
                if not resolved.is_file() or not resolved.is_relative_to(root_path):
                    return
            except (OSError, ValueError):
                return
            key = os.path.normcase(str(resolved))
            if key in seen:
                return
            seen.add(key)
            project = _get_project_name(str(resolved)) or root_path.name
            matches.append((str(resolved), project))

        for root in self.roots:
            try:
                root_path = Path(root).resolve()
            except (OSError, ValueError):
                continue
            if not root_path.is_dir():
                continue
            # Fast path: root/app.py or root/src/app.py exactly as titled.
            add_match(root_path / candidate_norm, root_path)
            # Editor titles usually show only the basename, while real files
            # live nested (src/components/Button.tsx).  Search below the
            # root with ignored/generated trees pruned and a hard cap so a
            # huge root cannot stall the 5s polling loop.
            scanned_dirs = 0
            for dirpath, dirnames, filenames in os.walk(root_path):
                scanned_dirs += 1
                if scanned_dirs > 4000 or len(matches) >= 25:
                    break
                dirnames[:] = [
                    name for name in dirnames
                    if name.lower() not in DEFAULT_IGNORED_DIRS
                ]
                if candidate_name not in filenames:
                    continue
                possible = Path(dirpath) / candidate_name
                if "/" in candidate_norm:
                    rel = possible.relative_to(root_path).as_posix()
                    if not (rel == candidate_norm or rel.endswith("/" + candidate_norm)):
                        continue
                add_match(possible, root_path)

        if not matches:
            return candidate, None

        if project_hint:
            hint = project_hint.strip().lower()
            preferred = [
                match for match in matches
                if match[1].lower() == hint
                or hint in {part.lower() for part in Path(match[0]).parts}
            ]
            if len(preferred) == 1:
                return preferred[0]
            if preferred:
                matches = preferred

        if len(matches) == 1:
            return matches[0]
        return candidate, None

    def _project_root_for_path(self, file_path: str) -> Optional[str]:
        if not os.path.isabs(file_path):
            return None
        try:
            resolved = Path(file_path).resolve()
        except OSError:
            return None
        for root in self.roots:
            try:
                root_path = Path(root).resolve()
                if resolved.is_relative_to(root_path):
                    return str(root_path)
            except (OSError, ValueError):
                continue
        return _get_project_root(file_path)

    def _extract_file_info(self, proc: str, title: str) -> Optional[tuple[str, Optional[str], Optional[str]]]:
        """Extract ``(file_path, project, ide)`` from an IDE window title."""
        if not title:
            return None

        editor = _detect_ide(proc, title)
        if not editor:
            return None

        # Editors differ in title order and separators:
        #   VS Code / Cursor:  app.py - project - Editor
        #   Antigravity:       Antigravity IDE - app.py
        #   OpenCode:          session · OpenCode / app.py · project · OpenCode
        normalised = (
            title.replace("\u2014", " - ")
            .replace("\u2013", " - ")
            .replace("\u00b7", " - ")
            .replace(" | ", " - ")
        )
        parts = [part.strip() for part in normalised.split(" - ") if part.strip()]
        if not parts:
            return None

        def clean(part: str) -> str:
            return (
                part.strip()
                .lstrip("\u25cf\u2022* ")
                .strip()
                .strip("*")
                .strip("`'\"")
                .strip()
            )

        candidate = None
        for part in parts:
            cleaned = clean(part)
            if cleaned and is_tracked_file(cleaned):
                candidate = cleaned
                break
        if not candidate:
            # Some agent titles embed the path inside a longer session name.
            for token in normalised.replace("\\", "/").split():
                cleaned = clean(token).rstrip(".,:;)")
                if "/" in cleaned and is_tracked_file(cleaned):
                    candidate = cleaned
                    break
        if not candidate:
            return None

        ide_names = {name.lower() for name in IDE_PROCESS_MAP.values()}
        ide_names.update(key.lower() for key in IDE_PROCESS_MAP)
        ide_names.update({"visual studio code", "vs code", "open code"})
        project: Optional[str] = None
        for part in parts:
            cleaned = clean(part)
            if cleaned == candidate:
                continue
            if cleaned.lower() in ide_names:
                continue
            if is_tracked_file(cleaned):
                continue
            project = cleaned
            break

        file_path, resolved_project = self._resolve_project_file(candidate, project)
        if resolved_project:
            project = resolved_project
        elif os.path.isabs(file_path):
            project = _get_project_name(file_path) or project
        return file_path, project, editor

    def _record_edit(
        self,
        session,
        file_path: str,
        duration: float,
        project: Optional[str] = None,
        editor: Optional[str] = None,
        proc: str = "",
        title: str = "",
    ) -> None:
        """Upsert the inferred duration for ``file_path`` for today."""
        from database.models import FileEdit

        try:
            today = datetime.now().strftime("%Y-%m-%d")
            workspace = self.workspace or classifier.classify_application(
                process=proc, title=title, path=file_path
            )
            if workspace == "unclassified" and project:
                # A resolved project root is reliable development evidence.
                workspace = "development"

            project_root = self._project_root_for_path(file_path)
            relative_path = None
            if project_root:
                try:
                    relative_path = os.path.relpath(file_path, project_root)
                except Exception:
                    relative_path = None

            existing = (
                session.query(FileEdit)
                .filter(
                    FileEdit.session_date == today,
                    FileEdit.file_path == file_path,
                )
                .first()
            )
            if existing:
                existing.duration_sec = duration
                existing.timestamp = datetime.now()
                existing.workspace = workspace
                if project:
                    existing.project = project
                if editor:
                    existing.editor = editor
                if project_root:
                    existing.project_root = project_root
                if relative_path:
                    existing.relative_path = relative_path
            else:
                session.add(FileEdit(
                    session_id=SESSION_ID,
                    file_path=file_path,
                    file_name=os.path.basename(file_path),
                    project=project,
                    language=get_language(file_path),
                    duration_sec=duration,
                    event_type="modified",
                    session_date=today,
                    editor=editor,
                    workspace=workspace,
                    source="active_window_inference",
                    project_root=project_root,
                    relative_path=relative_path,
                    extension=Path(file_path).suffix.lower() or None,
                ))
            session.commit()
        except Exception as exc:
            self._last_error = str(exc)
            log.debug("FileEdit record error: %s", exc)
            try:
                session.rollback()
            except Exception:
                pass
