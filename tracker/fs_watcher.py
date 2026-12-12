"""Reliable filesystem change detection using watchdog.

Why this module exists
----------------------
The previous watcher inferred file changes from the *focused window title*.
That cannot see background coding agents, terminal tools, CI scripts, or files
changed while another window is focused.  This watcher observes real
filesystem events for every configured development root.

Important semantics
-------------------
* A filesystem event proves that a file changed.  It does **not** prove that a
  human typed the change.  ``FileChangeEvent`` is therefore separate from the
  estimated focused-window duration stored in ``FileEdit``.
* The responsible application is only recorded when there is reliable
  evidence: a known editor window is focused and its title contains the exact
  file name.  Otherwise the application is ``None``.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from config.settings import SESSION_ID, settings
from config.workspace_rules import UNCLASSIFIED, classifier, normalize_workspace, scope_workspaces
from tracker.file_types import (
    AI_EDITOR_NAMES,
    DEFAULT_IGNORED_DIRS,
    DEFAULT_IGNORED_PREFIXES,
    DEFAULT_IGNORED_SUFFIXES,
    detect_ide,
    get_language,
    is_tracked_file,
)

log = logging.getLogger("fs_watcher")

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer
    from watchdog.observers.polling import PollingObserver

    WATCHDOG_AVAILABLE = True
except Exception:  # pragma: no cover - exercised only when dependency missing
    FileSystemEventHandler = object  # type: ignore
    Observer = None  # type: ignore
    PollingObserver = None  # type: ignore
    WATCHDOG_AVAILABLE = False


# ── inotify budget ───────────────────────────────────────────────────────────
# A recursive inotify watch costs one kernel watch per directory.  A large
# home folder (or a root that *is* the home folder) exhausts
# fs.inotify.max_user_watches; watchdog then logs "Inotify watch limit
# reached" for every directory it cannot watch and silently stops reporting
# events.  We detect that up front, fall back to polling, and keep a single
# actionable log line instead of hundreds of warnings.

_INOTIFY_LIMIT_FILE = Path("/proc/sys/fs/inotify/max_user_watches")
_INOTIFY_EXHAUSTED = threading.Event()
_INOTIFY_WARNINGS = 0
_SCAN_CAP = 60000  # never walk more than this many directories to estimate
_HOME_SUBDIR_CANDIDATES = (
    "Documents", "Desktop", "Projects", "projects", "Code", "code",
    "Developer", "Development", "source", "src", "repos", "dev", "work",
    "workspace", "git", "Sites", "www", "htdocs",
)


def read_inotify_limit() -> Optional[int]:
    """Return fs.inotify.max_user_watches, or None when unavailable."""
    try:
        return int(_INOTIFY_LIMIT_FILE.read_text(encoding="ascii").strip())
    except Exception:
        return None


def count_directories(root: str, stop_at: int, ignored_dirs: Optional[Iterable[str]] = None) -> int:
    """Count directories below *root*, stopping once *stop_at* is reached.

    The walk is bounded so a huge home folder cannot turn startup into a
    multi-minute scan.  Ignored directories are skipped, matching what the
    observer itself would watch.
    """
    ignored = {str(d).lower() for d in (ignored_dirs or DEFAULT_IGNORED_DIRS)}
    count = 0
    stack = [root]
    while stack and count < stop_at:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    name = entry.name.lower()
                    if name in ignored:
                        continue
                    count += 1
                    if count >= stop_at:
                        break
                    stack.append(entry.path)
        except OSError:
            continue
    return count


def expand_home_root(path: str) -> List[str]:
    """Replace a bare home-directory root with its known project folders.

    Watching ``$HOME`` recursively is almost always a mistake: it spends the
    entire inotify budget on caches, browsers and package directories.  When
    the root is exactly the home directory we watch its conventional project
    folders instead.
    """
    try:
        home = os.path.abspath(os.path.expanduser("~"))
        candidate = os.path.abspath(os.path.expanduser(path))
    except Exception:
        return [path]
    if os.path.normcase(candidate) != os.path.normcase(home):
        return [path]

    existing = [
        os.path.join(home, name)
        for name in _HOME_SUBDIR_CANDIDATES
        if os.path.isdir(os.path.join(home, name))
    ]
    # Case-insensitive filesystems report both "Projects" and "projects".
    unique: List[str] = []
    seen = set()
    for path_ in existing:
        key = os.path.normcase(path_)
        if key not in seen:
            seen.add(key)
            unique.append(path_)
    existing = unique
    if existing:
        log.info(
            "Root %s is the home directory; watching %d project folder(s) instead.",
            home, len(existing),
        )
        return existing
    log.warning(
        "Root %s is the home directory and no known project folders exist; "
        "watching it recursively may exhaust inotify watches.", home,
    )
    return [home]


class _InotifySpamFilter(logging.Filter):
    """Keep one inotify-limit warning and flag the runtime fallback.

    watchdog logs one error per directory it fails to watch, which produced
    281 identical lines in the demo.  The first line is kept (and rewritten
    by the watcher into an actionable message); the rest are dropped.
    """

    def __init__(self) -> None:
        super().__init__()
        self.seen = 0

    def filter(self, record: logging.LogRecord) -> bool:
        global _INOTIFY_WARNINGS
        try:
            message = record.getMessage().lower()
        except Exception:
            return True
        if "inotify" in message and ("watch" in message or "limit" in message):
            self.seen += 1
            _INOTIFY_WARNINGS = self.seen
            if self.seen == 1:
                _INOTIFY_EXHAUSTED.set()
                return True
            return False
        return True


_SPAM_FILTER: Optional[_InotifySpamFilter] = None


def _install_inotify_spam_filter() -> None:
    global _SPAM_FILTER
    if _SPAM_FILTER is not None:
        return
    _SPAM_FILTER = _InotifySpamFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(_SPAM_FILTER)
    # Also attach to the watchdog logger so it works when the root logger is
    # configured later (frozen builds configure logging in main.py).
    logging.getLogger("watchdog").addFilter(_SPAM_FILTER)


@dataclass
class RootConfig:
    path: str
    workspace: str = "development"

    def normalized(self) -> "RootConfig":
        return RootConfig(os.path.abspath(os.path.expanduser(self.path)), normalize_workspace(self.workspace, "development"))


@dataclass
class _PendingEvent:
    file_path: str
    event_type: str
    old_path: Optional[str] = None
    first_seen: float = field(default_factory=time.monotonic)
    last_seen: float = field(default_factory=time.monotonic)
    size: Optional[int] = None
    application: Optional[str] = None
    attribution: Optional[str] = None


class _ChangeHandler(FileSystemEventHandler):
    """Translate watchdog events into debounced FileChangeEvent rows."""

    def __init__(self, watcher: "FileSystemWatcher"):
        self.watcher = watcher

    def on_created(self, event):
        self.watcher._handle_event(event, "created")

    def on_modified(self, event):
        self.watcher._handle_event(event, "modified")

    def on_deleted(self, event):
        self.watcher._handle_event(event, "deleted")

    def on_moved(self, event):
        self.watcher._handle_event(event, "moved")


class FileSystemWatcher:
    """Recursive, multi-root, debounced filesystem watcher."""

    def __init__(
        self,
        roots: Optional[Iterable[Any]] = None,
        *,
        debounce_seconds: float = 1.5,
        startup_grace: float = 1.0,
        tracked_extensions: Optional[Iterable[str]] = None,
        ignored_dirs: Optional[Iterable[str]] = None,
        session_factory: Optional[Callable[[], Any]] = None,
        active_window_provider: Optional[Callable[[], tuple]] = None,
        workspace: str = "development",
    ):
        self._lock = threading.RLock()
        self._debounce = max(0.1, float(debounce_seconds))
        self._startup_grace = max(0.0, float(startup_grace))
        self._extra_extensions = {str(e).lower() for e in (tracked_extensions or [])}
        self._ignored_dirs = {str(d).lower() for d in (ignored_dirs or DEFAULT_IGNORED_DIRS)}
        self._session_factory = session_factory
        self._active_window_provider = active_window_provider
        self._default_workspace = normalize_workspace(workspace, "development")

        raw_roots = roots if roots is not None else settings.project_roots
        self._roots: List[RootConfig] = []
        self._observer = None
        self._handler = _ChangeHandler(self)
        self._running = False
        self._stop = threading.Event()
        self._flush_thread: Optional[threading.Thread] = None
        self._pending: Dict[str, _PendingEvent] = {}
        self._recent_emits: Dict[str, float] = {}
        self._started_at = 0.0
        # Observer selection / degradation state.
        self._watch_mode = "inotify"
        self._force_polling = False
        self._poll_interval = 2.0
        self._inotify_limit: Optional[int] = None
        self._inotify_estimate: Optional[int] = None
        self._fallback_started = False
        self._degraded_reason: Optional[str] = None

        # Health/status counters.
        self._events_seen = 0
        self._events_recorded = 0
        self._events_ignored = 0
        self._events_deduplicated = 0
        self._write_errors = 0
        self._last_event_at: Optional[datetime] = None
        self._last_error: Optional[str] = None
        self._recent_errors: deque = deque(maxlen=20)

        self.set_roots(raw_roots or [])

    # ── root management ──────────────────────────────────────────────────
    def _coerce_root(self, item: Any) -> RootConfig:
        if isinstance(item, dict):
            return RootConfig(str(item.get("path", "")), normalize_workspace(item.get("workspace"), self._default_workspace))
        return RootConfig(str(item), self._default_workspace)

    def set_roots(self, roots: Iterable[Any]) -> None:
        """Replace the root list, removing duplicates/nested overlap.

        Overlapping roots are collapsed to the parent directory so the same
        file cannot be recorded twice by two observers.
        """
        configs: List[RootConfig] = []
        seen = set()
        expanded: List[Any] = []
        for item in roots or []:
            if isinstance(item, dict):
                for path in expand_home_root(str(item.get("path", ""))):
                    expanded.append({"path": path, "workspace": item.get("workspace")})
            else:
                for path in expand_home_root(str(item)):
                    expanded.append(path)

        for item in expanded:
            cfg = self._coerce_root(item).normalized()
            if not cfg.path:
                continue
            key = os.path.normcase(cfg.path)
            if key in seen:
                continue
            seen.add(key)
            configs.append(cfg)

        # Shortest first, then keep roots that are not inside an already kept
        # root.  Processing parents first ensures nested roots are collapsed
        # onto the parent instead of keeping both.
        configs.sort(key=lambda c: len(c.path))
        kept: List[RootConfig] = []
        for cfg in configs:
            nested = False
            for parent in kept:
                try:
                    if os.path.commonpath([cfg.path, parent.path]) == os.path.normpath(parent.path):
                        log.info("Watcher root %s is inside %s; using the parent only.", cfg.path, parent.path)
                        nested = True
                        break
                except Exception:
                    continue
            if not nested:
                kept.append(cfg)

        with self._lock:
            self._roots = sorted(kept, key=lambda c: c.path.lower())
            # Keep path classification aligned by workspace.  The old code
            # labelled every watcher root as development, including company
            # roots, which could pull company files into Development.
            try:
                classifier.update_rules({
                    "development_roots": [c.path for c in self._roots if c.workspace == "development"],
                    "company_roots": [c.path for c in self._roots if c.workspace == "company"],
                    "personal_roots": [c.path for c in self._roots if c.workspace == "personal"],
                })
            except Exception:
                pass

        if self._running:
            self._restart_observer()

    def add_root(self, path: str, workspace: str = "development") -> None:
        roots = [{"path": c.path, "workspace": c.workspace} for c in self._roots]
        roots.append({"path": path, "workspace": workspace})
        self.set_roots(roots)

    def remove_root(self, path: str) -> None:
        target = os.path.normcase(os.path.abspath(os.path.expanduser(path)))
        roots = [
            {"path": c.path, "workspace": c.workspace}
            for c in self._roots
            if os.path.normcase(c.path) != target
        ]
        self.set_roots(roots)

    def get_roots(self) -> List[Dict[str, Any]]:
        with self._lock:
            result = []
            for cfg in self._roots:
                exists = os.path.isdir(cfg.path)
                result.append({
                    "path": cfg.path,
                    "workspace": cfg.workspace,
                    "exists": exists,
                    "accessible": exists and os.access(cfg.path, os.R_OK),
                })
            return result

    # ── lifecycle ────────────────────────────────────────────────────────
    def _choose_observer(self):
        """Pick an observer class and its drain timeout.

        Linux inotify has a fixed budget of directory watches.  When the
        configured roots need more than ~80% of it, start with polling rather
        than letting watchdog watch part of the tree and silently miss events.
        ``WS_FS_WATCH_MODE`` (auto|inotify|polling) overrides the choice.
        """
        mode = (os.environ.get("WS_FS_WATCH_MODE") or "auto").strip().lower()
        try:
            self._poll_interval = max(0.5, float(os.environ.get("WS_FS_POLL_INTERVAL", "2.0")))
        except ValueError:
            self._poll_interval = 2.0

        if mode == "polling":
            self._watch_mode = "polling"
            log.info("Filesystem watcher: polling every %.1fs (WS_FS_WATCH_MODE=polling).", self._poll_interval)
            return PollingObserver, self._poll_interval

        if self._force_polling:
            self._watch_mode = "polling"
            self._degraded_reason = self._degraded_reason or "polling fallback after an inotify overflow"
            log.info("Filesystem watcher: polling every %.1fs after inotify overflow.", self._poll_interval)
            return PollingObserver, self._poll_interval

        if mode == "inotify" or not sys.platform.startswith("linux"):
            self._watch_mode = "inotify" if sys.platform.startswith("linux") else "native"
            return Observer, 0.1

        limit = read_inotify_limit()
        if not limit:
            self._watch_mode = "inotify"
            return Observer, 0.1

        budget = max(1, int(limit * 0.8))
        scan_cap = min(budget + 1, _SCAN_CAP)
        estimate = 0
        for cfg in self._roots:
            if not os.path.isdir(cfg.path):
                continue
            remaining = scan_cap - estimate
            if remaining <= 0:
                break
            estimate += count_directories(cfg.path, remaining, self._ignored_dirs)
        self._inotify_limit = limit
        self._inotify_estimate = estimate

        if estimate >= budget:
            self._watch_mode = "polling"
            self._degraded_reason = (
                f"{estimate}+ directories exceed the inotify budget ({limit} watches); "
                f"using polling every {self._poll_interval:.1f}s"
            )
            self._record_error(
                self._degraded_reason + ". Raise it with: "
                "sudo sysctl -w fs.inotify.max_user_watches=524288"
            )
            return PollingObserver, self._poll_interval

        self._watch_mode = "inotify"
        log.info(
            "Filesystem watcher: inotify, ~%d/%d watches used by the configured roots.",
            estimate, limit,
        )
        return Observer, 0.1

    def start(self) -> bool:
        """Idempotent start.  Returns True when an observer is running."""
        with self._lock:
            if self._running:
                return True
            if not WATCHDOG_AVAILABLE:
                self._record_error("watchdog is not installed; filesystem tracking is disabled")
                return False
            if not self._roots:
                self._record_error("No development roots configured")
                return False

            _install_inotify_spam_filter()
            observer_cls, timeout = self._choose_observer()
            # watchdog 7's Windows emitter batches events until its queue is
            # quiet for ``timeout`` seconds.  The default is 1s; under a
            # continuous build/agent write stream that can delay events
            # indefinitely.  A short drain window keeps latency bounded while
            # still coalescing bursts before they reach our debounce queue.
            try:
                self._observer = observer_cls(timeout=timeout)
            except TypeError:  # pragma: no cover - older watchdog fallback
                self._observer = observer_cls()
            scheduled = 0
            for cfg in self._roots:
                if not os.path.isdir(cfg.path):
                    self._record_error(f"Root does not exist: {cfg.path}")
                    continue
                if not os.access(cfg.path, os.R_OK):
                    self._record_error(f"Root is not readable: {cfg.path}")
                    continue
                try:
                    self._observer.schedule(self._handler, cfg.path, recursive=True)
                    scheduled += 1
                except Exception as exc:
                    self._record_error(f"Could not watch {cfg.path}: {exc}")

            if scheduled == 0:
                self._record_error("No accessible roots could be watched")
                self._observer = None
                return False

            self._stop.clear()
            self._fallback_started = False
            try:
                self._observer.start()
            except Exception as exc:
                self._record_error(f"Could not start filesystem observer: {exc}")
                self._observer = None
                return False

            self._running = True
            self._started_at = time.monotonic()
            self._flush_thread = threading.Thread(target=self._flush_loop, daemon=True, name="FileSystemWatcherFlush")
            self._flush_thread.start()
            log.info("FileSystemWatcher started with %d root(s).", scheduled)
            return True

    def stop(self) -> None:
        """Idempotent stop with a final best-effort flush."""
        with self._lock:
            if not self._running:
                return
            self._running = False
            self._stop.set()
            observer = self._observer
            self._observer = None

        if observer is not None:
            try:
                observer.stop()
                observer.join(timeout=5.0)
            except Exception as exc:
                self._record_error(f"Observer stop error: {exc}")
        flush_thread = self._flush_thread
        if flush_thread is not None and flush_thread.is_alive():
            flush_thread.join(timeout=3.0)
        self._flush_pending(force=True)
        log.info("FileSystemWatcher stopped.")

    def restart(self) -> bool:
        self.stop()
        return self.start()

    def _restart_observer(self) -> None:
        was_running = self._running
        if was_running:
            self.stop()
            self.start()

    # ── event handling ───────────────────────────────────────────────────
    def _handle_event(self, event, event_type: str) -> None:
        try:
            if getattr(event, "is_directory", False):
                self._events_ignored += 1
                return
            self._events_seen += 1
            path = str(getattr(event, "dest_path", "") or getattr(event, "src_path", "") or "")
            old_path = str(getattr(event, "src_path", "") or "") if event_type == "moved" else None
            if not path or not self._is_relevant(path):
                self._events_ignored += 1
                return

            now = time.monotonic()
            key = os.path.normcase(os.path.abspath(path))
            # Capture editor evidence at event time, not after debounce.
            # Coding agents often change files while a chat/session window is
            # focused; by flush time the user may already have switched apps.
            application, attribution = self._attribute_application(os.path.abspath(path))
            with self._lock:
                pending = self._pending.get(key)
                if pending is None:
                    self._pending[key] = _PendingEvent(
                        file_path=os.path.abspath(path),
                        event_type=event_type,
                        old_path=os.path.abspath(old_path) if old_path else None,
                        size=self._safe_size(path),
                        application=application,
                        attribution=attribution,
                    )
                else:
                    if application and (
                        not pending.application
                        or attribution == "focused_window"
                    ):
                        pending.application = application
                        pending.attribution = attribution
                    # Coalesce create+modify into create, and modify+delete into delete.
                    if pending.event_type == "created" and event_type == "modified":
                        pending.event_type = "created"
                    elif event_type == "deleted":
                        pending.event_type = "deleted"
                    elif pending.event_type == "deleted" and event_type in ("created", "modified"):
                        pending.event_type = "modified"
                    elif event_type == "moved":
                        pending.event_type = "moved"
                        pending.old_path = os.path.abspath(old_path) if old_path else pending.old_path
                    pending.last_seen = now
                    pending.size = self._safe_size(path)
        except Exception as exc:
            self._record_error(f"Filesystem event handling failed: {exc}")

    def _is_relevant(self, path: str) -> bool:
        path = os.path.abspath(path)
        name = os.path.basename(path).lower()
        if not name:
            return False
        if any(name.startswith(prefix) for prefix in DEFAULT_IGNORED_PREFIXES):
            return False
        if any(name.endswith(suffix) for suffix in DEFAULT_IGNORED_SUFFIXES):
            return False
        # Only ignore directories *inside* a configured root.  A legitimate
        # project may itself live under a parent folder named "temp" or "build";
        # the absolute path's ancestors must not disqualify every event.
        root = self._root_for(path)
        try:
            relative = os.path.relpath(path, root.path) if root else path
        except ValueError:
            relative = path
        parts = {part.lower() for part in Path(relative).parts[:-1]}
        if parts.intersection(self._ignored_dirs):
            return False
        if not is_tracked_file(path, self._extra_extensions):
            return False
        # Never record the application's own SQLite/WAL files if a root happens
        # to contain them.
        if name.endswith((".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3")):
            return False
        return True

    @staticmethod
    def _safe_size(path: str) -> Optional[int]:
        try:
            return os.path.getsize(path)
        except Exception:
            return None

    def _flush_loop(self) -> None:
        while not self._stop.wait(0.2):
            if (
                _INOTIFY_EXHAUSTED.is_set()
                and self._watch_mode == "inotify"
                and not self._fallback_started
            ):
                self._fallback_started = True
                threading.Thread(
                    target=self._switch_to_polling,
                    daemon=True,
                    name="FileSystemWatcherFallback",
                ).start()
            self._flush_pending(force=False)

    def _switch_to_polling(self) -> None:
        """Restart with a polling observer after a runtime inotify overflow."""
        try:
            log.warning(
                "inotify watch limit reached at runtime; restarting the watcher "
                "in polling mode (every %.1fs).", self._poll_interval,
            )
            self._record_error(
                "inotify watch limit reached at runtime; switched to polling. "
                "Raise it with: sudo sysctl -w fs.inotify.max_user_watches=524288"
            )
            self._degraded_reason = "inotify watch limit reached at runtime; switched to polling"
            self.stop()
            self._force_polling = True
            _INOTIFY_EXHAUSTED.clear()
            self.start()
        except Exception as exc:  # pragma: no cover - defensive
            self._record_error(f"Could not switch to polling: {exc}")

    def _flush_pending(self, force: bool = False) -> None:
        now = time.monotonic()
        ready: List[_PendingEvent] = []
        with self._lock:
            for key, pending in list(self._pending.items()):
                if force or (now - pending.last_seen) >= self._debounce:
                    ready.append(self._pending.pop(key))
        for pending in ready:
            self._persist(pending)

    def _persist(self, pending: _PendingEvent) -> None:
        try:
            from database.models import FileChangeEvent

            root_cfg = self._root_for(pending.file_path)
            workspace = root_cfg.workspace if root_cfg else self._default_workspace
            if workspace == UNCLASSIFIED:
                workspace = classifier.classify_path(pending.file_path)
            relative_path = None
            project = None
            project_root = root_cfg.path if root_cfg else None
            if root_cfg:
                try:
                    relative_path = os.path.relpath(pending.file_path, root_cfg.path)
                except Exception:
                    relative_path = None
                project = self._project_name(pending.file_path, root_cfg.path)

            application = pending.application
            attribution = pending.attribution
            if not application:
                application, attribution = self._attribute_application(
                    pending.file_path, project=project, project_root=project_root
                )
            language = get_language(pending.file_path)
            extension = Path(pending.file_path).suffix.lower() or None
            now = datetime.now()

            # Avoid identical duplicate rows produced by overlapping events.
            dedupe_key = f"{pending.event_type}:{os.path.normcase(pending.file_path)}"
            last = self._recent_emits.get(dedupe_key)
            if last is not None and (time.monotonic() - last) < self._debounce:
                self._events_deduplicated += 1
                return
            self._recent_emits[dedupe_key] = time.monotonic()
            # Bound dedupe memory on long-running installs.  Entries are only
            # consulted for one debounce window, so retaining a small multiple
            # of that window is sufficient even during a very large burst.
            if len(self._recent_emits) > 1000:
                cutoff = time.monotonic() - max(2.0, self._debounce * 2)
                for old_key, seen_at in list(self._recent_emits.items()):
                    if seen_at < cutoff:
                        self._recent_emits.pop(old_key, None)

            session_factory = self._session_factory
            if session_factory is None:
                from database.session import SessionLocal
                session_factory = SessionLocal
            session = session_factory()
            try:
                row = FileChangeEvent(
                    timestamp=now,
                    session_id=SESSION_ID,
                    workspace=workspace,
                    event_type=pending.event_type,
                    source="filesystem",
                    attribution=attribution,
                    application=application,
                    project_root=project_root,
                    project=project,
                    file_path=pending.file_path,
                    relative_path=relative_path,
                    file_name=os.path.basename(pending.file_path),
                    extension=extension,
                    language=language,
                    file_size=pending.size,
                    old_path=pending.old_path,
                    session_date=now.strftime("%Y-%m-%d"),
                )
                session.add(row)
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

            self._events_recorded += 1
            self._last_event_at = now
            log.debug(
                "File change: %s %s project=%s workspace=%s",
                pending.event_type,
                relative_path or os.path.basename(pending.file_path),
                project,
                workspace,
            )
        except Exception as exc:
            self._write_errors += 1
            self._record_error(f"Could not persist file change: {exc}")
            log.warning("Could not persist filesystem event: %s", exc)

    def _root_for(self, file_path: str) -> Optional[RootConfig]:
        candidate = os.path.normcase(os.path.abspath(file_path))
        best = None
        for cfg in self._roots:
            root = os.path.normcase(os.path.abspath(cfg.path))
            if candidate == root or candidate.startswith(root + os.sep):
                if best is None or len(root) > len(best.path):
                    best = cfg
        return best

    def _project_name(self, file_path: str, root: str) -> str:
        """Find the nearest repository/project marker, else use the root name."""
        try:
            current = Path(file_path).parent
            root_path = Path(root)
            markers = (
                ".git", "pyproject.toml", "package.json", "Cargo.toml", "go.mod",
                "pom.xml", "build.gradle", "composer.json", "Gemfile",
                "pubspec.yaml", "deno.json", "deno.jsonc", "requirements.txt",
                "setup.py", ".vscode", ".cursor", ".opencode", ".antigravity",
            )
            for _ in range(8):
                if any((current / marker).exists() for marker in markers):
                    return current.name
                if current == root_path or current.parent == current:
                    break
                current = current.parent
        except Exception:
            pass
        return Path(root).name or root

    def _attribute_application(
        self,
        file_path: str,
        project: Optional[str] = None,
        project_root: Optional[str] = None,
    ) -> tuple[Optional[str], Optional[str]]:
        """Attribute a change to an editor only with focused-window evidence.

        Strongest evidence is the exact file name in the focused editor title
        (``focused_window``).  AI coding agents such as OpenCode and
        Antigravity often edit files while a session/chat title is focused,
        so for known AI editors we also accept the focused editor window when
        the change is under a configured development root and the title names
        the project/root, or when the editor is an agent-style editor whose
        whole purpose is changing the open workspace.  That weaker evidence
        is labelled ``active_editor_window`` rather than pretending the file
        itself was focused.
        """
        if self._active_window_provider is None:
            return None, None
        try:
            proc, title = self._active_window_provider()
            editor = detect_ide(proc or "", title or "")
            if not editor:
                return None, None
            title_lower = (title or "").lower()
            basename = os.path.basename(file_path)
            if basename and basename.lower() in title_lower:
                return editor, "focused_window"

            root_cfg = self._root_for(file_path)
            if not root_cfg or root_cfg.workspace != "development":
                return None, None

            project_name = project or self._project_name(file_path, root_cfg.path)
            hints = {
                str(project_name or "").lower(),
                Path(project_root or root_cfg.path).name.lower(),
                Path(file_path).parent.name.lower(),
            }
            if any(hint and len(hint) >= 3 and hint in title_lower for hint in hints):
                return editor, "active_editor_window"
            if editor in AI_EDITOR_NAMES:
                return editor, "active_editor_window"
        except Exception:
            return None, None
        return None, None

    def _record_error(self, message: str) -> None:
        self._last_error = message
        self._recent_errors.appendleft({"time": datetime.now().isoformat(), "message": message})
        log.warning("FileSystemWatcher: %s", message)

    # ── status ───────────────────────────────────────────────────────────
    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "available": WATCHDOG_AVAILABLE,
                "running": self._running,
                "roots": self.get_roots(),
                "last_event_at": self._last_event_at.isoformat() if self._last_event_at else None,
                "events_seen": self._events_seen,
                "events_recorded": self._events_recorded,
                "events_ignored": self._events_ignored,
                "events_deduplicated": self._events_deduplicated,
                "write_errors": self._write_errors,
                "last_error": self._last_error,
                "recent_errors": list(self._recent_errors),
                "debounce_seconds": self._debounce,
                "mode": self._watch_mode,
                "degraded": bool(self._degraded_reason),
                "degraded_reason": self._degraded_reason,
                "inotify_limit": self._inotify_limit,
                "inotify_estimated_dirs": self._inotify_estimate,
                "inotify_warnings": _INOTIFY_WARNINGS,
            }


watcher = FileSystemWatcher()

__all__ = ["FileSystemWatcher", "watcher", "WATCHDOG_AVAILABLE"]
