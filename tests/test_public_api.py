"""Tests for the read-only Public Integration API.

Covers the things an external integrator depends on: CORS allowlisting,
optional API keys, scope isolation, privacy filtering, screenshot containment,
path hiding, and the generated documentation/SDK assets.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from backend import app as backend_app
from backend.public_api import BUILTIN_ORIGINS, PUBLIC_PREFIX
from ocr.screen_capture import SCREENSHOT_DIR


def _call(path: str = "/api/v1/public/health", method: str = "GET", headers=None):
    async def run():
        transport = httpx.ASGITransport(app=backend_app.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path, headers=headers)

    return asyncio.run(run())


def _make_image(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    from PIL import Image

    image = Image.new("RGB", (48, 32), (24, 36, 54))
    image.save(path, format="WEBP")


@pytest.fixture()
def seeded_events():
    from database.models import Event
    from database.session import SessionLocal

    now = datetime.now()
    session = SessionLocal()
    try:
        session.add_all([
            Event(timestamp=now, duration=120, application="VS Code", window_title="company.py",
                  process_name="code", category="Coding", project="Alpha", workspace="company", idle=False),
            Event(timestamp=now, duration=240, application="VS Code", window_title="dev.py",
                  process_name="code", category="Coding", project="Beta", workspace="development", idle=False),
            Event(timestamp=now, duration=360, application="Notes", window_title="journal",
                  process_name="notes", category="Writing", workspace="personal", idle=False),
        ])
        session.commit()
    finally:
        session.close()


@pytest.fixture()
def seeded_frames():
    from database.models import ScreenFrame
    from database.session import SessionLocal

    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    safe_path = SCREENSHOT_DIR / "safe.webp"
    sensitive_path = SCREENSHOT_DIR / "sensitive.webp"
    _make_image(safe_path)
    _make_image(sensitive_path)

    outside_dir = SCREENSHOT_DIR.parent / "outside"
    outside_dir.mkdir(parents=True, exist_ok=True)
    outside = outside_dir / "outside.webp"
    _make_image(outside)

    now = datetime.now()
    session = SessionLocal()
    try:
        safe = ScreenFrame(
            timestamp=now,
            screenshot_path=str(safe_path),
            process_name="chrome",
            window_title="Q4 planning notes",
            ocr_text="budget forecast email alice@example.com card 4111-1111-1111-1111",
            analysis_summary="Reviewing the Q4 plan",
            detected_category="browsing",
            workspace="company",
        )
        sensitive = ScreenFrame(
            timestamp=now,
            screenshot_path=str(sensitive_path),
            process_name="chrome",
            window_title="Bank login password",
            ocr_text="secret credentials",
            analysis_summary="Sensitive",
            detected_category="browsing",
            workspace="company",
        )
        outside_frame = ScreenFrame(
            timestamp=now,
            screenshot_path=str(outside),
            process_name="code",
            window_title="Outside root",
            workspace="company",
        )
        personal = ScreenFrame(
            timestamp=now,
            screenshot_path=str(safe_path),
            process_name="notes",
            window_title="Personal journal",
            workspace="personal",
        )
        session.add_all([safe, sensitive, outside_frame, personal])
        session.commit()
        return {
            "safe": safe.id,
            "sensitive": sensitive.id,
            "outside": outside_frame.id,
            "personal": personal.id,
        }
    finally:
        session.close()


def test_health_is_open_and_reports_capabilities():
    response = _call()
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["api"] == "worksense-public"
    assert body["auth_required"] is False
    assert body["read_only"] is True
    assert f"{PUBLIC_PREFIX}/docs" in body["endpoints"]


def test_cors_preflight_allows_builtin_demo_origin():
    origin = BUILTIN_ORIGINS[0]
    response = _call(
        f"{PUBLIC_PREFIX}/health",
        method="OPTIONS",
        headers={"origin": origin, "access-control-request-method": "GET"},
    )
    assert response.status_code == 204
    assert response.headers["access-control-allow-origin"] == origin
    assert "X-API-Key" in response.headers["access-control-allow-headers"]


def test_unknown_origin_is_rejected_even_for_public_api():
    response = _call(f"{PUBLIC_PREFIX}/health", headers={"origin": "https://evil.example"})
    assert response.status_code == 403


def test_private_dashboard_still_rejects_external_origin():
    response = _call("/api/settings", headers={"origin": "https://evil.example"})
    assert response.status_code == 403


def test_public_response_has_cors_header_for_allowed_origin(seeded_events):
    origin = BUILTIN_ORIGINS[0]
    response = _call(f"{PUBLIC_PREFIX}/daily-summary", headers={"origin": origin})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin


def test_optional_api_key_is_enforced_when_configured(monkeypatch):
    monkeypatch.setattr(backend_app.settings, "public_api_key", "test-key-123")

    unauthorized = _call(f"{PUBLIC_PREFIX}/daily-summary")
    assert unauthorized.status_code == 401

    wrong = _call(f"{PUBLIC_PREFIX}/daily-summary", headers={"X-API-Key": "nope"})
    assert wrong.status_code == 401

    ok = _call(f"{PUBLIC_PREFIX}/daily-summary", headers={"X-API-Key": "test-key-123"})
    assert ok.status_code == 200

    bearer = _call(
        f"{PUBLIC_PREFIX}/daily-summary",
        headers={"Authorization": "Bearer test-key-123"},
    )
    assert bearer.status_code == 200

    # Health stays open so clients can discover the contract.
    assert _call(f"{PUBLIC_PREFIX}/health").status_code == 200


def test_daily_summary_is_workspace_isolated(seeded_events):
    company = _call(f"{PUBLIC_PREFIX}/daily-summary?workspace=company")
    assert company.status_code == 200
    assert company.json()["summary"]["active_seconds"] == 120.0

    development = _call(f"{PUBLIC_PREFIX}/daily-summary?workspace=development")
    assert development.json()["summary"]["active_seconds"] == 240.0

    combined = _call(f"{PUBLIC_PREFIX}/daily-summary?workspace=combined")
    assert combined.json()["summary"]["active_seconds"] == 360.0


def test_personal_scope_requires_explicit_opt_in(seeded_events):
    denied = _call(f"{PUBLIC_PREFIX}/daily-summary?workspace=personal")
    assert denied.status_code == 403

    allowed = _call(f"{PUBLIC_PREFIX}/daily-summary?workspace=personal&include_personal=true")
    assert allowed.status_code == 200
    assert allowed.json()["summary"]["active_seconds"] == 360.0
    assert allowed.json()["privacy"]["personal_included"] is True


def test_recall_filters_privacy_and_redacts_text(seeded_frames):
    response = _call(f"{PUBLIC_PREFIX}/recall?q=planning&workspace=company&days=30")
    assert response.status_code == 200
    body = response.json()
    ids = [row["id"] for row in body["results"]]
    assert seeded_frames["safe"] in ids
    assert seeded_frames["sensitive"] not in ids
    assert seeded_frames["personal"] not in ids

    row = next(item for item in body["results"] if item["id"] == seeded_frames["safe"])
    assert "screenshot_path" not in row
    assert "alice@example.com" not in json.dumps(body)
    assert "4111" not in json.dumps(body)
    assert "[REDACTED]" in row["text_preview"]


def test_recall_without_query_still_excludes_sensitive_and_personal(seeded_frames):
    response = _call(f"{PUBLIC_PREFIX}/recall?workspace=company&days=30")
    assert response.status_code == 200
    ids = {row["id"] for row in response.json()["results"]}
    assert seeded_frames["safe"] in ids
    assert seeded_frames["sensitive"] not in ids
    assert seeded_frames["personal"] not in ids


def test_screenshot_listing_hides_paths_and_sensitive_frames(seeded_frames):
    response = _call(f"{PUBLIC_PREFIX}/screenshots?workspace=company&days=30")
    assert response.status_code == 200
    body = response.json()
    ids = {row["id"] for row in body["screenshots"]}
    assert seeded_frames["safe"] in ids
    assert seeded_frames["sensitive"] not in ids
    assert seeded_frames["outside"] not in ids
    assert "screenshot_path" not in json.dumps(body)
    safe = next(row for row in body["screenshots"] if row["id"] == seeded_frames["safe"])
    assert safe["thumbnail_url"].startswith(f"{PUBLIC_PREFIX}/screenshots/")


def test_screenshot_endpoint_serves_only_contained_safe_frames(seeded_frames):
    safe = _call(f"{PUBLIC_PREFIX}/screenshots/{seeded_frames['safe']}/thumbnail?workspace=company")
    assert safe.status_code == 200
    assert safe.headers["content-type"].startswith("image/")

    sensitive = _call(f"{PUBLIC_PREFIX}/screenshots/{seeded_frames['sensitive']}/thumbnail?workspace=company")
    assert sensitive.status_code == 404

    outside = _call(f"{PUBLIC_PREFIX}/screenshots/{seeded_frames['outside']}/image?workspace=company")
    assert outside.status_code == 404

    wrong_scope = _call(f"{PUBLIC_PREFIX}/screenshots/{seeded_frames['safe']}/thumbnail?workspace=development")
    assert wrong_scope.status_code == 404


def test_media_accepts_query_key_for_img_tags(seeded_frames, monkeypatch):
    monkeypatch.setattr(backend_app.settings, "public_api_key", "media-key-123")

    missing = _call(f"{PUBLIC_PREFIX}/screenshots/{seeded_frames['safe']}/thumbnail?workspace=company")
    assert missing.status_code == 401

    header = _call(
        f"{PUBLIC_PREFIX}/screenshots/{seeded_frames['safe']}/thumbnail?workspace=company",
        headers={"X-API-Key": "media-key-123"},
    )
    assert header.status_code == 200

    query = _call(
        f"{PUBLIC_PREFIX}/screenshots/{seeded_frames['safe']}/thumbnail?workspace=company&api_key=media-key-123"
    )
    assert query.status_code == 200


def test_report_removes_absolute_paths_and_redacts_text():
    from database.models import Event, FileChangeEvent
    from database.session import SessionLocal

    now = datetime.now()
    session = SessionLocal()
    try:
        session.add_all([
            Event(timestamp=now, duration=60, application="Chrome",
                  window_title="Invoice for alice@example.com", category="Browsing",
                  workspace="company", idle=False),
            FileChangeEvent(timestamp=now, event_type="modified", file_name="secret.py",
                            file_path=r"C:\Users\HP\private\secret.py",
                            relative_path="src/secret.py", project="Alpha",
                            workspace="company"),
        ])
        session.commit()
    finally:
        session.close()

    response = _call(f"{PUBLIC_PREFIX}/report?workspace=company&days=30")
    assert response.status_code == 200
    text = json.dumps(response.json())
    assert r"C:\\Users\\HP" not in text
    assert "C:\\\\Users\\\\HP" not in text
    assert "alice@example.com" not in text
    assert "src/secret.py" in text


def test_generated_docs_and_openapi_are_available():
    docs = _call(f"{PUBLIC_PREFIX}/docs")
    assert docs.status_code == 200
    assert f"{PUBLIC_PREFIX}/recall" in docs.text

    spec = _call(f"{PUBLIC_PREFIX}/openapi.json")
    assert spec.status_code == 200
    body = spec.json()
    assert body["openapi"] == "3.0.3"
    assert f"{PUBLIC_PREFIX}/daily-summary" in body["paths"]
    assert "ApiKeyAuth" in body["components"]["securitySchemes"]


def test_sdk_and_demo_assets_exist():
    root = Path(__file__).resolve().parent.parent
    sdk = root / "www" / "static" / "company-dairy-client.js"
    demo = root / "www" / "integration-demo.html"
    assert sdk.is_file()
    assert demo.is_file()
    assert "CompanyDairyClient" in sdk.read_text(encoding="utf-8")
    assert "company-dairy-client.js" in demo.read_text(encoding="utf-8")
    assert (root / "docs" / "integration-demo.html").is_file()
    assert (root / "backend" / "static" / "integration-demo.html").is_file()
