"""Regression tests for the v6 OCR bug: every frame reported 0 characters.

ocr/screen_capture.py preferred win_ocr_extract and only tried Tesseract
in an `elif` branch. But win_ocr imports fine on Linux while its engine
is unavailable, so it returns {"text": ""} — and the Tesseract fallback
never ran, even with tesseract installed. _extract_ocr_text must fall
through to Tesseract whenever native OCR returns nothing (or raises).
"""
from ocr.screen_capture import _extract_ocr_text


def _win_empty(path):
    return {"text": "", "lines": []}


def _win_text(path):
    return {"text": "native text", "lines": []}


def _win_raises(path):
    raise RuntimeError("winocr unavailable")


def _tess(path):
    return "tesseract text"


def test_empty_native_falls_through_to_tesseract():
    assert _extract_ocr_text("frame.webp", _win_empty, _tess) == "tesseract text"


def test_native_text_wins_over_tesseract():
    assert _extract_ocr_text("frame.webp", _win_text, _tess) == "native text"


def test_native_error_falls_through_to_tesseract():
    assert _extract_ocr_text("frame.webp", _win_raises, _tess) == "tesseract text"


def test_no_native_engine_uses_tesseract():
    assert _extract_ocr_text("frame.webp", None, _tess) == "tesseract text"


def test_both_empty_returns_empty():
    assert _extract_ocr_text("frame.webp", _win_empty, lambda p: "") == ""
    assert _extract_ocr_text("frame.webp", None, None) == ""
