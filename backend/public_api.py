"""Public Integration API for WorkSense AI.

A small, read-only, explicitly documented HTTP surface that other local tools
(a browser extension, a team dashboard, a personal automation) can use without
depending on the private dashboard endpoints.

Design rules:

* **Read only.**  Nothing here can change settings, delete data, or start/stop
  a tracker.
* **Workspace isolated.**  Every query is scoped exactly like the dashboard.
  ``personal``/``all`` additionally require ``include_personal=true``.
* **Privacy filtered.**  Rows whose process/title match the privacy blacklist
  are dropped, and text fields are scrubbed for e-mail addresses, card numbers
  and SSNs before they leave the process.
* **No filesystem paths.**  Screenshots are exposed by id and a relative URL,
  never by their stored path.
* **CORS allowlist.**  Only configured origins may call these routes from a
  browser.  The allowlist defaults to the project demo site and loopback.
* **Optional API key.**  When ``settings.public_api_key`` is set, every data
  endpoint requires ``X-API-Key`` (or ``Authorization: Bearer``).  Health and
  the generated docs stay open so a client can discover the contract.

The module deliberately depends only on ``config``, ``services``, ``reports``
and ``database`` so it can be tested without importing ``backend.app``.
"""
from __future__ import annotations

import hmac
import logging
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from config.privacy_rules import filter_and_redact, is_window_allowed, redact_text
from config.settings import settings
from config.workspace_rules import (
    COMPANY,
    normalize_scope,
    scope_workspaces,
)
from database.session import SessionLocal
from reports.model import build_report, workspace_label
from services.activity_service import resolve_date_range
from services.media_service import (
    media_type_for,
    safe_screenshot_file,
    thumbnail_bytes,
)

log = logging.getLogger("public_api")

PUBLIC_PREFIX = "/api/v1/public"
API_VERSION = "1.0"
APP_VERSION = "3.0"

router = APIRouter(prefix=PUBLIC_PREFIX, tags=["Public Integration API"])

# The live demo ships on the project Pages site.  Loopback origins are always
# accepted so the desktop dashboard and local tools work without configuration.
BUILTIN_ORIGINS = (
    "https://mangomrs.me",
    "https://reddisekharyadav.github.io",
    "http://localhost",
    "https://localhost",
    "http://127.0.0.1",
    "https://127.0.0.1",
    "http://[::1]",
    "https://[::1]",
    "capacitor://localhost",
)

_LOOPBACK_ORIGIN_PREFIXES = (
    "http://localhost",
    "https://localhost",
    "http://127.0.0.1",
    "https://127.0.0.1",
    "http://[::1]",
    "https://[::1]",
)


# ── CORS helpers ──────────────────────────────────────────────────────────────

def _origin_of(value: Optional[str]) -> str:
    """Reduce a URL (Origin or Referer) to a comparable ``scheme://host[:port]``."""
    text = (value or "").strip().rstrip("/")
    if not text:
        return ""
    if "://" not in text:
        return text.lower()
    try:
        from urllib.parse import urlsplit

        parsed = urlsplit(text)
        if not parsed.scheme or not parsed.netloc:
            return ""
        return f"{parsed.scheme}://{parsed.netloc}".lower().rstrip("/")
    except Exception:
        return ""


def configured_origins() -> List[str]:
    """Return the effective allowlist (configured + built-ins), normalised."""
    values: List[str] = []
    for origin in list(getattr(settings, "allowed_origins", []) or []) + list(BUILTIN_ORIGINS):
        normalised = _origin_of(origin)
        if normalised and normalised not in values:
            values.append(normalised)
    return values


def is_origin_allowed(origin: Optional[str]) -> bool:
    """True when a browser Origin/Referer may call the public API."""
    normalised = _origin_of(origin)
    if not normalised:
        return False
    allowed = configured_origins()
    if "*" in allowed:
        return True
    if normalised in allowed:
        return True
    # Allow any loopback port, not just 8765.
    return normalised.startswith(_LOOPBACK_ORIGIN_PREFIXES)


def _apply_cors_headers(headers: MutableHeaders, origin: str, *, preflight: bool = False) -> None:
    allow_origin = "*" if "*" in configured_origins() else origin
    headers["Access-Control-Allow-Origin"] = allow_origin
    headers["Vary"] = "Origin"
    if allow_origin != "*":
        headers["Access-Control-Allow-Credentials"] = "false"
    if preflight:
        headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
        headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-API-Key"
        headers["Access-Control-Max-Age"] = "600"
        headers["Access-Control-Allow-Private-Network"] = "true"
    headers["Access-Control-Expose-Headers"] = "X-API-Version, X-Request-Id"


class PublicApiCorsMiddleware:
    """CORS for ``/api/v1/public`` only.

    The dashboard's existing CORS middleware is intentionally loopback-only.
    The public API has a different, configurable allowlist, so this layer runs
    outermost and answers preflight requests itself.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or not str(scope.get("path", "")).startswith(PUBLIC_PREFIX):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        origin = headers.get("origin")
        origin_allowed = bool(origin) and is_origin_allowed(origin)

        if scope.get("method") == "OPTIONS" and headers.get("access-control-request-method"):
            if not origin_allowed:
                await Response(status_code=403)(scope, receive, send)
                return
            response = Response(status_code=204)
            _apply_cors_headers(response.headers, origin or "", preflight=True)
            await response(scope, receive, send)
            return

        if not origin_allowed:
            await self.app(scope, receive, send)
            return

        async def send_with_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                mutable = MutableHeaders(scope=message)
                _apply_cors_headers(mutable, origin or "")
                mutable["X-API-Version"] = API_VERSION
            await send(message)

        await self.app(scope, receive, send_with_cors)


# ── Auth & scope helpers ──────────────────────────────────────────────────────

def _verify_supplied_key(supplied: str, expected: str) -> bool:
    if not supplied or not expected:
        return not expected
    return hmac.compare_digest(supplied.strip(), expected)


def require_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None),
) -> bool:
    """Enforce the optional shared key.

    An empty key means the endpoint is open to allowlisted browser origins and
    local processes.  Set one before exposing the agent on a LAN or tunnel.
    """
    expected = str(getattr(settings, "public_api_key", "") or "").strip()
    if not expected:
        return True
    supplied = (x_api_key or "").strip()
    if not supplied and authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer":
            supplied = value.strip()
    if not _verify_supplied_key(supplied, expected):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key.",
            headers={"WWW-Authenticate": "X-API-Key"},
        )
    return True


def require_api_key_for_media(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None),
    api_key: Optional[str] = Query(default=None, description="Fallback for <img> tags, which cannot send headers"),
) -> bool:
    """Like :func:`require_api_key`, but also accepts ``?api_key=``.

    Screenshot bytes are often loaded by ``<img>``, which cannot attach custom
    headers.  The query fallback exists only on the two media routes.
    """
    expected = str(getattr(settings, "public_api_key", "") or "").strip()
    if not expected:
        return True
    supplied = (x_api_key or "").strip() or (api_key or "").strip()
    if not supplied and authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer":
            supplied = value.strip()
    if not _verify_supplied_key(supplied, expected):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key.",
            headers={"WWW-Authenticate": "X-API-Key"},
        )
    return True


def _resolve_scope(workspace: Optional[str], include_personal: bool) -> str:
    scope = normalize_scope(workspace or getattr(settings, "default_workspace", COMPANY), COMPANY)
    if scope in ("personal", "all") and not include_personal:
        raise HTTPException(
            status_code=403,
            detail="Personal/all workspaces require include_personal=true.",
        )
    return scope


def _frame_scope_values(scope: str) -> List[str]:
    return [value for value in scope_workspaces(scope) if value]


def _frame_allowed(frame) -> bool:
    return is_window_allowed(getattr(frame, "process_name", "") or "", getattr(frame, "window_title", "") or "")


def _safe_thumbnail_id(frame) -> Optional[int]:
    path = safe_screenshot_file(getattr(frame, "screenshot_path", "") or "")
    return frame.id if path else None


def _frame_payload(frame, scope: str, include_personal: bool) -> Dict[str, Any]:
    title = redact_text((frame.window_title or "")[:200])
    summary = redact_text((frame.analysis_summary or "")[:300])
    preview = redact_text((frame.ocr_text or "")[:500])
    allowed_thumb = _safe_thumbnail_id(frame) is not None
    thumb_query = f"?workspace={scope}"
    if include_personal:
        thumb_query += "&include_personal=true"
    return {
        "id": frame.id,
        "timestamp": frame.timestamp.isoformat() if frame.timestamp else None,
        "source": redact_text(frame.process_name or "Screen capture")[:120],
        "window_title": title,
        "category": frame.detected_category or "unknown",
        "summary": summary,
        "text_preview": preview,
        "workspace": frame.workspace or "unclassified",
        "has_thumbnail": allowed_thumb,
        "thumbnail_url": f"{PUBLIC_PREFIX}/screenshots/{frame.id}/thumbnail{thumb_query}" if allowed_thumb else None,
        "image_url": f"{PUBLIC_PREFIX}/screenshots/{frame.id}/image{thumb_query}" if allowed_thumb else None,
    }


def _sanitize_report(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Remove paths and scrub text in a report before exposing it publicly."""
    payload = dict(payload or {})

    summary = dict(payload.get("summary") or {})
    summary.pop("notes", None)
    payload["summary"] = summary

    payload["timeline"] = filter_and_redact(
        payload.get("timeline") or [],
        text_fields=("window_title", "project", "website", "application"),
    )
    payload["meetings"] = filter_and_redact(
        payload.get("meetings") or [],
        text_fields=("title", "platform"),
    )
    payload["insights"] = filter_and_redact(
        payload.get("insights") or [],
        text_fields=("summary", "app"),
    )
    payload["notes"] = [
        {**row, "content": redact_text(row.get("content"))}
        for row in payload.get("notes") or []
    ]
    payload["research_queries"] = [
        {**row, "query": redact_text(row.get("query"))}
        for row in payload.get("research_queries") or []
    ]
    payload["research_sessions"] = [
        {**row, "topic": redact_text(row.get("topic"))}
        for row in payload.get("research_sessions") or []
    ]
    payload["git_commits"] = [
        {**row, "message": redact_text(row.get("message"))}
        for row in payload.get("git_commits") or []
    ]
    # Absolute paths can reveal account names and directory layouts.
    for key in ("file_changes", "file_durations"):
        rows = []
        for row in payload.get(key) or []:
            item = dict(row)
            item.pop("file_path", None)
            if item.get("relative_path"):
                item["relative_path"] = redact_text(item["relative_path"])
            rows.append(item)
        payload[key] = rows

    projects = []
    for row in payload.get("projects") or []:
        item = dict(row)
        item.pop("path", None)
        item["project"] = redact_text(item.get("project"))
        projects.append(item)
    payload["projects"] = projects
    return payload


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/health", summary="Liveness and capability probe")
def public_health():
    """Return a tiny, non-personal status document.

    This is deliberately available without an API key and is safe to poll.
    """
    return JSONResponse(
        {
            "status": "ok",
            "api": "worksense-public",
            "api_version": API_VERSION,
            "app_version": APP_VERSION,
            "time": datetime.now().isoformat(),
            "auth_required": bool(getattr(settings, "public_api_key", "")),
            "read_only": True,
            "redaction": True,
            "workspaces": ["company", "development", "combined", "unclassified"],
            "endpoints": [
                f"{PUBLIC_PREFIX}/health",
                f"{PUBLIC_PREFIX}/daily-summary",
                f"{PUBLIC_PREFIX}/recall",
                f"{PUBLIC_PREFIX}/screenshots",
                f"{PUBLIC_PREFIX}/report",
                f"{PUBLIC_PREFIX}/openapi.json",
                f"{PUBLIC_PREFIX}/docs",
            ],
            "docs": f"{PUBLIC_PREFIX}/docs",
        }
    )


@router.get("/daily-summary", summary="Daily (or ranged) activity summary")
def public_daily_summary(
    workspace: Optional[str] = Query(default=None, description="company (default), development, combined, personal or all"),
    period: str = Query(default="daily", description="daily, weekly, monthly, custom or all"),
    date: Optional[str] = Query(default=None, description="YYYY-MM-DD shortcut for a single day"),
    start: Optional[str] = Query(default=None, description="ISO date/datetime"),
    end: Optional[str] = Query(default=None, description="ISO date/datetime"),
    days: Optional[int] = Query(default=None, ge=1, le=3660),
    include_personal: bool = Query(default=False, description="Required for personal/all scopes"),
    _auth: bool = Depends(require_api_key),
):
    """Return KPI totals, categories, projects and languages for a scope."""
    scope = _resolve_scope(workspace, include_personal)
    if date:
        start = end = date
    report = build_report(
        scope,
        period=period if not date else "custom",
        start=start,
        end=end,
        days=days,
        include_personal=include_personal,
    )
    payload = _sanitize_report(report.to_dict())
    return JSONResponse(
        {
            "api_version": API_VERSION,
            "generated_at": datetime.now().isoformat(),
            "workspace": scope,
            "workspace_label": workspace_label(scope),
            "workspaces": _frame_scope_values(scope),
            "period": payload.get("meta", {}),
            "summary": payload.get("summary", {}),
            "categories": payload.get("categories", []),
            "projects": payload.get("projects", []),
            "languages": payload.get("languages", []),
            "limitations": payload.get("limitations", []),
            "privacy": {
                "filtered": True,
                "redacted": True,
                "personal_included": bool(include_personal and scope in ("personal", "all")),
            },
        }
    )


@router.get("/recall", summary="Search captured screen memory")
def public_recall(
    q: str = Query(default="", description="Free-text query; empty returns recent frames"),
    limit: int = Query(default=20, ge=1, le=100),
    workspace: Optional[str] = Query(default=None),
    days: int = Query(default=7, ge=1, le=3660),
    include_personal: bool = Query(default=False),
    _auth: bool = Depends(require_api_key),
):
    """Search OCR/visual memory and return privacy-filtered metadata."""
    scope = _resolve_scope(workspace, include_personal)
    values = _frame_scope_values(scope)
    date_range = resolve_date_range(period="custom", days=days)

    from database.models import ScreenFrame

    matches: List[Any] = []
    session = SessionLocal()
    try:
        allowed_ids = {
            row[0]
            for row in session.query(ScreenFrame.id).filter(
                ScreenFrame.workspace.in_(values),
                ScreenFrame.timestamp >= date_range.start,
                ScreenFrame.timestamp <= date_range.end,
            ).limit(20000).all()
        }
        if q.strip():
            from ocr.search_engine import search_engine

            raw = search_engine.hybrid_search(q.strip(), limit=max(limit * 4, 60))
            ordered_ids = [item.get("id") for item in raw if item.get("id") in allowed_ids]
            if ordered_ids:
                frame_map = {
                    frame.id: frame
                    for frame in session.query(ScreenFrame).filter(ScreenFrame.id.in_(ordered_ids)).all()
                }
                matches = [frame_map[fid] for fid in ordered_ids if fid in frame_map]
        else:
            matches = (
                session.query(ScreenFrame)
                .filter(
                    ScreenFrame.workspace.in_(values),
                    ScreenFrame.timestamp >= date_range.start,
                    ScreenFrame.timestamp <= date_range.end,
                )
                .order_by(ScreenFrame.timestamp.desc())
                .limit(limit * 3)
                .all()
            )
    finally:
        session.close()

    results = [
        _frame_payload(frame, scope, include_personal)
        for frame in matches
        if _frame_allowed(frame)
    ][:limit]
    return JSONResponse(
        {
            "api_version": API_VERSION,
            "query": q,
            "workspace": scope,
            "period": date_range.as_dict(),
            "count": len(results),
            "results": results,
            "privacy": {"filtered": True, "redacted": True, "paths_hidden": True},
        }
    )


@router.get("/screenshots", summary="Recent privacy-safe screenshots")
def public_screenshots(
    limit: int = Query(default=12, ge=1, le=50),
    workspace: Optional[str] = Query(default=None),
    days: int = Query(default=7, ge=1, le=3660),
    include_personal: bool = Query(default=False),
    _auth: bool = Depends(require_api_key),
):
    """List recent frames that have a servable, non-sensitive screenshot."""
    scope = _resolve_scope(workspace, include_personal)
    values = _frame_scope_values(scope)
    date_range = resolve_date_range(period="custom", days=days)

    from database.models import ScreenFrame

    session = SessionLocal()
    try:
        frames = (
            session.query(ScreenFrame)
            .filter(
                ScreenFrame.workspace.in_(values),
                ScreenFrame.timestamp >= date_range.start,
                ScreenFrame.timestamp <= date_range.end,
                ScreenFrame.screenshot_path.isnot(None),
            )
            .order_by(ScreenFrame.timestamp.desc())
            .limit(limit * 4)
            .all()
        )
        payloads = [
            _frame_payload(frame, scope, include_personal)
            for frame in frames
            if _frame_allowed(frame) and _safe_thumbnail_id(frame) is not None
        ][:limit]
    finally:
        session.close()

    return JSONResponse(
        {
            "api_version": API_VERSION,
            "workspace": scope,
            "period": date_range.as_dict(),
            "count": len(payloads),
            "screenshots": payloads,
            "privacy": {"filtered": True, "paths_hidden": True},
        }
    )


def _screenshot_response(frame_id: int, workspace: Optional[str], include_personal: bool, thumbnail: bool):
    scope = _resolve_scope(workspace, include_personal)
    from database.models import ScreenFrame

    session = SessionLocal()
    try:
        frame = session.query(ScreenFrame).filter(ScreenFrame.id == frame_id).first()
        if frame is None or (frame.workspace or "unclassified") not in _frame_scope_values(scope):
            return JSONResponse({"detail": "Screenshot not found."}, status_code=404)
        if not _frame_allowed(frame):
            return JSONResponse({"detail": "Screenshot not found."}, status_code=404)
        path = safe_screenshot_file(frame.screenshot_path or "")
        if not path:
            return JSONResponse({"detail": "Screenshot not found."}, status_code=404)
        if thumbnail:
            data = thumbnail_bytes(path)
            if not data:
                return FileResponse(str(path), media_type=media_type_for(path), headers={"Cache-Control": "private, max-age=60"})
            return Response(
                content=data,
                media_type="image/webp",
                headers={"Cache-Control": "private, max-age=60", "Content-Disposition": "inline"},
            )
        return FileResponse(
            str(path),
            media_type=media_type_for(path),
            headers={"Cache-Control": "private, max-age=60", "Content-Disposition": "inline"},
        )
    finally:
        session.close()


@router.get("/screenshots/{frame_id}/thumbnail", summary="Screenshot thumbnail")
def public_screenshot_thumbnail(
    frame_id: int,
    workspace: Optional[str] = Query(default=None),
    include_personal: bool = Query(default=False),
    _auth: bool = Depends(require_api_key_for_media),
):
    return _screenshot_response(frame_id, workspace, include_personal, thumbnail=True)


@router.get("/screenshots/{frame_id}/image", summary="Full screenshot")
def public_screenshot_image(
    frame_id: int,
    workspace: Optional[str] = Query(default=None),
    include_personal: bool = Query(default=False),
    _auth: bool = Depends(require_api_key_for_media),
):
    return _screenshot_response(frame_id, workspace, include_personal, thumbnail=False)


@router.get("/report", summary="Full report payload")
def public_report(
    workspace: Optional[str] = Query(default=None),
    period: str = Query(default="daily"),
    date: Optional[str] = Query(default=None),
    start: Optional[str] = Query(default=None),
    end: Optional[str] = Query(default=None),
    days: Optional[int] = Query(default=None, ge=1, le=3660),
    include_personal: bool = Query(default=False),
    _auth: bool = Depends(require_api_key),
):
    """Return the same report object the dashboard renderers consume."""
    scope = _resolve_scope(workspace, include_personal)
    if date:
        start = end = date
    report = build_report(
        scope,
        period=period if not date else "custom",
        start=start,
        end=end,
        days=days,
        include_personal=include_personal,
    )
    payload = _sanitize_report(report.to_dict())
    return JSONResponse(
        {
            "api_version": API_VERSION,
            "generated_at": datetime.now().isoformat(),
            "workspace": scope,
            "workspace_label": workspace_label(scope),
            "report": payload,
            "privacy": {
                "filtered": True,
                "redacted": True,
                "paths_hidden": True,
                "personal_included": bool(include_personal and scope in ("personal", "all")),
            },
        }
    )


# ── Generated documentation ───────────────────────────────────────────────────

def public_openapi_spec() -> Dict[str, Any]:
    """Return a hand-authored OpenAPI 3.0 document for the public surface."""
    scope_param = {
        "name": "workspace",
        "in": "query",
        "schema": {"type": "string", "default": "company"},
        "description": "company (default), development, combined, personal or all.",
    }
    personal_param = {
        "name": "include_personal",
        "in": "query",
        "schema": {"type": "boolean", "default": False},
        "description": "Required before personal/all scopes are returned.",
    }
    common_responses = {
        "401": {"description": "Missing or invalid API key."},
        "403": {"description": "Scope requires include_personal=true."},
    }

    def op(summary: str, description: str, params: List[Dict[str, Any]], secured: bool = True) -> Dict[str, Any]:
        item: Dict[str, Any] = {
            "summary": summary,
            "description": description,
            "parameters": params,
            "responses": {
                "200": {
                    "description": "Success",
                    "content": {"application/json": {"schema": {"type": "object"}}},
                },
                **common_responses,
            },
        }
        if secured:
            item["security"] = [{"ApiKeyAuth": []}, {"BearerAuth": []}]
        return item

    return {
        "openapi": "3.0.3",
        "info": {
            "title": "WorkSense Public Integration API",
            "version": API_VERSION,
            "description": (
                "Read-only, privacy-filtered access to local WorkSense activity data. "
                "The agent binds to 127.0.0.1. Browser calls are limited to the "
                "configured CORS allowlist and an optional X-API-Key."
            ),
            "license": {"name": "MIT"},
        },
        "servers": [{"url": "http://127.0.0.1:8765", "description": "Local WorkSense agent"}],
        "tags": [{"name": "Public Integration API"}],
        "components": {
            "securitySchemes": {
                "ApiKeyAuth": {"type": "apiKey", "in": "header", "name": "X-API-Key"},
                "BearerAuth": {"type": "http", "scheme": "bearer"},
            },
            "schemas": {
                "Health": {"type": "object"},
                "DailySummary": {"type": "object"},
                "RecallResult": {"type": "object"},
                "Screenshot": {"type": "object"},
                "Report": {"type": "object"},
            },
        },
        "paths": {
            f"{PUBLIC_PREFIX}/health": {
                "get": {
                    "summary": "Liveness and capability probe",
                    "description": "Open without an API key; contains no personal data.",
                    "responses": {"200": {"description": "Success"}},
                }
            },
            f"{PUBLIC_PREFIX}/daily-summary": {
                "get": op(
                    "Daily activity summary",
                    "KPI totals, categories, projects and languages for one workspace scope.",
                    [
                        scope_param,
                        {"name": "period", "in": "query", "schema": {"type": "string", "default": "daily"}},
                        {"name": "date", "in": "query", "schema": {"type": "string", "format": "date"}},
                        {"name": "start", "in": "query", "schema": {"type": "string", "format": "date-time"}},
                        {"name": "end", "in": "query", "schema": {"type": "string", "format": "date-time"}},
                        {"name": "days", "in": "query", "schema": {"type": "integer", "minimum": 1, "maximum": 3660}},
                        personal_param,
                    ],
                )
            },
            f"{PUBLIC_PREFIX}/recall": {
                "get": op(
                    "Search screen memory",
                    "Hybrid OCR/vector search over privacy-filtered screen frames.",
                    [
                        {"name": "q", "in": "query", "schema": {"type": "string"}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 20, "maximum": 100}},
                        {"name": "days", "in": "query", "schema": {"type": "integer", "default": 7}},
                        scope_param,
                        personal_param,
                    ],
                )
            },
            f"{PUBLIC_PREFIX}/screenshots": {
                "get": op(
                    "Recent privacy-safe screenshots",
                    "Metadata only. Use thumbnail_url/image_url to fetch bytes.",
                    [
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 12, "maximum": 50}},
                        {"name": "days", "in": "query", "schema": {"type": "integer", "default": 7}},
                        scope_param,
                        personal_param,
                    ],
                )
            },
            f"{PUBLIC_PREFIX}/screenshots/{{frame_id}}/thumbnail": {
                "get": op(
                    "Screenshot thumbnail",
                    "WebP thumbnail, only for frames inside a WorkSense screenshot directory.",
                    [{"name": "frame_id", "in": "path", "required": True, "schema": {"type": "integer"}}, scope_param, personal_param],
                )
            },
            f"{PUBLIC_PREFIX}/screenshots/{{frame_id}}/image": {
                "get": op(
                    "Full screenshot",
                    "Original stored image, privacy-filtered and path-contained.",
                    [{"name": "frame_id", "in": "path", "required": True, "schema": {"type": "integer"}}, scope_param, personal_param],
                )
            },
            f"{PUBLIC_PREFIX}/report": {
                "get": op(
                    "Full report payload",
                    "The same structured report used by the Markdown/PDF/DOCX renderers, with paths removed.",
                    [
                        scope_param,
                        {"name": "period", "in": "query", "schema": {"type": "string", "default": "daily"}},
                        {"name": "date", "in": "query", "schema": {"type": "string", "format": "date"}},
                        {"name": "start", "in": "query", "schema": {"type": "string", "format": "date-time"}},
                        {"name": "end", "in": "query", "schema": {"type": "string", "format": "date-time"}},
                        {"name": "days", "in": "query", "schema": {"type": "integer"}},
                        personal_param,
                    ],
                )
            },
        },
    }


@router.get("/openapi.json", include_in_schema=False)
def public_openapi():
    return JSONResponse(public_openapi_spec())


_DOCS_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>WorkSense Public Integration API</title>
<style>
  :root{color-scheme:dark;--bg:#0a0e17;--panel:#111827;--line:#1f2937;--text:#e5e7eb;--muted:#94a3b8;--accent:#60a5fa;--green:#34d399;--amber:#fbbf24}
  *{box-sizing:border-box}
  body{margin:0;font-family:Inter,system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--text);line-height:1.55}
  header{padding:28px 24px;border-bottom:1px solid var(--line);background:linear-gradient(180deg,#111827,#0a0e17)}
  main{max-width:1000px;margin:0 auto;padding:24px}
  h1{margin:0 0 6px;font-size:1.6rem}
  h2{font-size:1.05rem;margin:28px 0 12px}
  p,li{color:var(--muted);font-size:.92rem}
  code,pre{font-family:"JetBrains Mono",Consolas,monospace}
  code{background:#0f172a;border:1px solid var(--line);border-radius:6px;padding:1px 6px;color:#bfdbfe;font-size:.86em}
  pre{background:#0f172a;border:1px solid var(--line);border-radius:10px;padding:14px;overflow:auto;font-size:.82rem}
  .op{border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:10px 0;background:var(--panel)}
  .op code{color:var(--green)}
  .method{display:inline-block;background:rgba(52,211,153,.12);color:var(--green);border:1px solid rgba(52,211,153,.35);border-radius:6px;padding:1px 8px;font-size:.72rem;font-weight:700;margin-right:8px}
  .lock{color:var(--amber);font-size:.75rem;margin-left:8px}
  .pill{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:2px 10px;font-size:.74rem;color:var(--muted);margin-right:6px}
  a{color:var(--accent)}
  .note{border-left:3px solid var(--accent);padding:10px 14px;background:rgba(96,165,250,.08);border-radius:0 8px 8px 0}
  footer{padding:24px;color:var(--muted);font-size:.8rem;text-align:center}
</style>
</head>
<body>
<header>
  <h1>Public Integration API</h1>
  <p>Read-only access to the WorkSense agent running on this machine. Version <code>__API_VERSION__</code>.</p>
  <div><span class="pill">127.0.0.1 only</span><span class="pill">CORS allowlist</span><span class="pill">optional X-API-Key</span><span class="pill">privacy filtered</span></div>
</header>
<main>
  <div class="note">The agent binds to <code>http://127.0.0.1:8765</code>. When an API key is configured, send <code>X-API-Key: &lt;key&gt;</code> or <code>Authorization: Bearer &lt;key&gt;</code>. Health and this page stay open. Machine-readable spec: <a href="__PREFIX__/openapi.json">openapi.json</a>.</div>

  <h2>Endpoints</h2>
  <div class="op"><span class="method">GET</span><code>__PREFIX__/health</code><p>Liveness, API version, whether a key is required. No personal data.</p></div>
  <div class="op"><span class="method">GET</span><code>__PREFIX__/daily-summary?workspace=company&amp;date=2026-12-12</code><span class="lock">key optional</span><p>KPI totals, categories, projects and languages. Add <code>include_personal=true</code> to read personal/all scopes.</p></div>
  <div class="op"><span class="method">GET</span><code>__PREFIX__/recall?q=invoice&amp;workspace=company&amp;days=7</code><span class="lock">key optional</span><p>Hybrid OCR/vector search. Returns redacted previews and relative thumbnail URLs, never filesystem paths.</p></div>
  <div class="op"><span class="method">GET</span><code>__PREFIX__/screenshots?workspace=company&amp;limit=12</code><span class="lock">key optional</span><p>Recent frames whose screenshots are safe to serve.</p></div>
  <div class="op"><span class="method">GET</span><code>__PREFIX__/screenshots/{id}/thumbnail</code><span class="lock">key optional</span><p>WebP thumbnail. Only files inside WorkSense screenshot directories are served.</p></div>
  <div class="op"><span class="method">GET</span><code>__PREFIX__/screenshots/{id}/image</code><span class="lock">key optional</span><p>Full stored image after the same containment and privacy checks.</p></div>
  <div class="op"><span class="method">GET</span><code>__PREFIX__/report?workspace=company&amp;period=daily</code><span class="lock">key optional</span><p>Structured report payload. Absolute file paths are removed and text is scrubbed.</p></div>

  <h2>Quick start</h2>
<pre>const client = new CompanyDairyClient({
  baseUrl: 'http://127.0.0.1:8765',
  apiKey: ''            // only needed when one is configured
});

const health = await client.health();
const today  = await client.dailySummary({ workspace: 'company' });
const hits   = await client.recall({ q: 'invoice', days: 7 });</pre>

  <h2>Privacy guarantees</h2>
  <ul>
    <li>Every response is workspace-scoped. <code>personal</code> and <code>all</code> need an explicit opt-in.</li>
    <li>Windows matching the privacy blacklist (password managers, banking, private browsing) are dropped.</li>
    <li>E-mail addresses, card numbers and SSNs are replaced with <code>[REDACTED]</code>.</li>
    <li>Screenshot paths are validated against the allowed roots before any bytes are served.</li>
    <li>No write endpoint exists: integrations cannot change settings or delete history.</li>
  </ul>
</main>
<footer>WorkSense AI · MIT licensed · <a href="__PREFIX__/openapi.json">OpenAPI JSON</a></footer>
</body>
</html>
"""


@router.get("/docs", response_class=HTMLResponse, include_in_schema=False)
def public_docs():
    html = (
        _DOCS_HTML.replace("__PREFIX__", PUBLIC_PREFIX)
        .replace("__API_VERSION__", API_VERSION)
    )
    return HTMLResponse(html)


__all__ = [
    "API_VERSION",
    "APP_VERSION",
    "BUILTIN_ORIGINS",
    "PUBLIC_PREFIX",
    "PublicApiCorsMiddleware",
    "configured_origins",
    "is_origin_allowed",
    "public_openapi_spec",
    "require_api_key",
    "require_api_key_for_media",
    "router",
]
