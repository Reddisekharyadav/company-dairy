"""Regression tests for QA-reported Linux widget, OCR, display, and search fixes."""
from PIL import Image

from ocr.ocr import extract_text
from ocr.screen_capture import ScreenCaptureWorker, has_graphical_display
from tracker.search_extractor import extract_search_from_url


def test_ocr_extract_text_handles_missing_tesseract_gracefully(monkeypatch, tmp_path):
    img_path = tmp_path / "sample.png"
    Image.new("RGB", (20, 20), color="white").save(img_path)

    monkeypatch.setattr("ocr.ocr.pytesseract.image_to_string", lambda _img: "  hello world \n")
    assert extract_text(img_path) == "hello world"

    def _boom(_img):
        raise RuntimeError("tesseract not installed")

    monkeypatch.setattr("ocr.ocr.pytesseract.image_to_string", _boom)
    assert extract_text(img_path) == ""


def test_screen_capture_skips_when_linux_has_no_display(monkeypatch):
    monkeypatch.setattr("os.name", "posix", raising=False)
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert has_graphical_display() is False

    monkeypatch.setattr("ocr.screen_capture.is_consent_granted", lambda: True)
    worker = ScreenCaptureWorker(interval=30)
    worker.start()
    assert worker._thread is None

    monkeypatch.setenv("DISPLAY", ":99")
    assert has_graphical_display() is True


def test_extract_search_from_url_parses_github_google_and_youtube():
    assert extract_search_from_url("https://github.com/search?q=python+fastapi&type=repositories") == (
        "python fastapi",
        "GitHub",
    )
    assert extract_search_from_url("https://www.google.com/search?q=worksense+ai") == (
        "worksense ai",
        "Google",
    )
    assert extract_search_from_url("https://www.youtube.com/results?search_query=uvicorn+reload") == (
        "uvicorn reload",
        "YouTube",
    )
    assert extract_search_from_url("https://github.com/Reddisekharyadav", "Reddisekharyadav") is None
