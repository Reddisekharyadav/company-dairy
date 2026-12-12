"""Screenshot path validation and thumbnail rendering.

Shared by the local dashboard endpoint and the public integration API so both
enforce the same containment rule: only files inside the configured WorkSense
screenshot directories may ever be served.
"""
from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Iterable, Optional, Tuple

log = logging.getLogger("media_service")

THUMBNAIL_MAX_SIZE = (640, 360)


def screenshot_roots() -> list[Path]:
    from ocr.screen_capture import SCREENSHOT_DIR

    return [Path(SCREENSHOT_DIR), Path.cwd() / "screenshots"]


def safe_screenshot_file(raw_path: str) -> Optional[Path]:
    """Resolve a stored screenshot path and require it to be inside a known root."""
    if not raw_path:
        return None
    try:
        candidate = Path(raw_path).expanduser().resolve(strict=True)
        if not candidate.is_file():
            return None
        for root in screenshot_roots():
            try:
                root = root.expanduser().resolve()
            except Exception:
                continue
            if candidate.is_relative_to(root):
                return candidate
    except (OSError, ValueError):
        return None
    return None


def media_type_for(path: Path) -> str:
    return "image/webp" if path.suffix.lower() == ".webp" else "image/jpeg"


def thumbnail_bytes(path: Path, max_size: Tuple[int, int] = THUMBNAIL_MAX_SIZE) -> Optional[bytes]:
    """Return a downscaled WebP thumbnail, or None when Pillow cannot read it."""
    try:
        from PIL import Image

        with Image.open(path) as image:
            image = image.convert("RGB")
            image.thumbnail(max_size)
            buffer = io.BytesIO()
            image.save(buffer, format="WEBP", quality=80, method=4)
            return buffer.getvalue()
    except Exception as exc:
        log.debug("Thumbnail generation failed for %s: %s", path, exc)
        return None


__all__ = [
    "screenshot_roots",
    "safe_screenshot_file",
    "media_type_for",
    "thumbnail_bytes",
    "THUMBNAIL_MAX_SIZE",
]
