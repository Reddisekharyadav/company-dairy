"""
Screen capture worker v5.0: Microsoft Recall Clone Engine.
- Perceptual hash deduplication via dHash (64x36 grayscale)
- WebP compressed screenshots
- Privacy-safe exclusion rules (banking, passwords, etc.)
- Microsoft Florence-2 / OmniParser AI Vision parsing
- Native Windows OCR
- Vector embeddings and sqlite-vec
"""
import os
import time
import logging
import re
import json
from threading import Thread, Event, Lock
from datetime import datetime
from pathlib import Path
from PIL import Image

log = logging.getLogger('screen_capture')

def _appdata_dir() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home())
    d = base / "WorkSense"
    d.mkdir(parents=True, exist_ok=True)
    return d

CONSENT_FILE = _appdata_dir() / 'screen_consent.txt'
SCREENSHOT_DIR = _appdata_dir() / 'screenshots'

# Privacy Blacklists
SENSITIVE_PROCESSES = {
    'keepass', '1password', 'bitwarden', 'lastpass', 'keychain',
    'credential', 'mstsc',
}
SENSITIVE_TITLES_REGEX = re.compile(
    r'(?i)(password|passcode|bank|credit card|social security|\bssn\b|pin code|'
    r'sign in|log in|login|incognito|private window|private browsing|inprivate)'
)

def is_consent_granted() -> bool:
    try:
        return CONSENT_FILE.exists() and CONSENT_FILE.read_text().strip() == 'granted'
    except Exception:
        return False

def grant_consent():
    CONSENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONSENT_FILE.write_text('granted')
    log.info('Screen capture consent granted.')

def revoke_consent():
    if CONSENT_FILE.exists():
        CONSENT_FILE.write_text('revoked')
    log.info('Screen capture consent revoked.')

def _ensure_default_desktop():
    """Ensure the calling thread is attached to the interactive Windows desktop."""
    if os.name == 'nt':
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hdesk = user32.OpenDesktopW('default', 0, False, 0x01FF)
            if hdesk:
                user32.SetThreadDesktop(hdesk)
        except Exception:
            pass

def compute_dhash(img: Image.Image) -> int:
    """Compute 64-bit dHash of an image for deduplication."""
    # Resize to 64x36 grayscale
    # Wait, dHash typically needs (W+1)xH to compute horizontal gradients
    # Let's use 9x8 for standard 64-bit hash
    resized = img.convert('L').resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(resized.getdata())
    diff = []
    for row in range(8):
        for col in range(8):
            pixel_left = pixels[row * 9 + col]
            pixel_right = pixels[row * 9 + col + 1]
            diff.append(pixel_left > pixel_right)
    
    hash_val = 0
    for idx, bit in enumerate(diff):
        if bit:
            hash_val |= (1 << idx)
    return hash_val

def hamming_distance(h1: int, h2: int) -> int:
    return bin(h1 ^ h2).count('1')

def _extract_ocr_text(image_path, win_ocr_extract=None, tesseract_extract=None) -> str:
    """OCR text for one captured frame: native Windows OCR first, Tesseract fallback.

    win_ocr_extract imports fine on Linux, but its engine is unavailable
    there, so it returns empty text. An empty native result must fall
    through to Tesseract instead of short-circuiting it — previously the
    `if win_ocr_extract: ... elif tesseract_extract:` chain meant every
    Linux frame reported 0 OCR characters even with tesseract installed.
    """
    ocr_text = ""
    if win_ocr_extract:
        try:
            ocr_data = win_ocr_extract(image_path)
            ocr_text = (ocr_data or {}).get("text", "") or ""
        except Exception as e:
            log.debug("Windows native OCR failed: %s", e)
    if not ocr_text.strip() and tesseract_extract:
        try:
            ocr_text = tesseract_extract(image_path) or ""
        except Exception as e:
            log.debug("Tesseract OCR failed: %s", e)
    return ocr_text


def has_graphical_display() -> bool:
    """Return True when a graphical display is available for screen capture."""
    if os.name == 'nt':
        return True
    import sys
    if sys.platform == 'darwin':
        return True
    return bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))


class ScreenCaptureWorker:
    def __init__(self, interval: int = 30):
        self.interval = interval
        self._stop = Event()
        self._thread = None
        self._lock = Lock()
        self.last_hash = None

    def start(self):
        if not is_consent_granted():
            log.info('Screen capture not started — consent not granted.')
            return
        if not has_graphical_display():
            log.warning('Screen capture not started — no graphical display (DISPLAY/WAYLAND_DISPLAY unset).')
            return
        with self._lock:
            if (self._thread is not None and self._thread.is_alive()
                    and not self._stop.is_set()):
                log.info('Microsoft Recall capture worker already running (interval=%ds)', self.interval)
                return
            # Give each worker its own stop event so a worker that is still
            # unwinding from a previous stop cannot be revived by a new start.
            self._stop = Event()
            stop_event = self._stop
            self._thread = Thread(target=self._run, args=(stop_event,), daemon=True)
            self._thread.start()
        log.info('Microsoft Recall capture worker started (interval=%ds)', self.interval)

    def stop(self):
        with self._lock:
            stop_event = self._stop
            thread = self._thread
        stop_event.set()
        if thread is not None:
            thread.join(timeout=3.0)

    def _save_webp(self, img: Image.Image, timestamp: datetime) -> str:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        # WebP compressed format as per OpenRecall
        fname = f"screen_{timestamp.strftime('%Y%m%d_%H%M%S')}.webp"
        fpath = SCREENSHOT_DIR / fname
        img.save(str(fpath), 'WEBP', quality=75)
        return str(fpath)

    def _run(self, stop_event: Event):
        from database.session import SessionLocal
        from database.models import ScreenFrame
        from config.settings import SESSION_ID
        from tracker.active_window import get_active_window
        from sqlalchemy import text as sa_text
        import mss

        # Optional imports — gracefully degrade if not available
        try:
            from ocr.win_ocr import extract_text as win_ocr_extract
        except Exception:
            win_ocr_extract = None

        try:
            from ocr.vision_ai import analyze_ui_frame
        except Exception:
            analyze_ui_frame = None

        try:
            from ocr.search_engine import search_engine
        except Exception:
            search_engine = None

        # Screen content analyzer — generates human-readable activity summaries
        try:
            from ocr.screen_analyzer import analyze_screen, detect_category
        except Exception:
            analyze_screen = None
            detect_category = None

        # Fallback OCR using pytesseract
        try:
            from ocr.ocr import extract_text as tesseract_extract
        except Exception:
            tesseract_extract = None

        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        session = SessionLocal()

        try:
            while not stop_event.is_set():
                if not is_consent_granted():
                    break

                _ensure_default_desktop()
                proc, title = get_active_window()
                proc = proc or ''
                title = title or ''
                
                # ── Privacy Blacklist Check ──
                if any(sp in proc.lower() for sp in SENSITIVE_PROCESSES) or SENSITIVE_TITLES_REGEX.search(title):
                    log.debug("Privacy rule triggered for %s / %s. Skipping.", proc, title)
                    stop_event.wait(self.interval)
                    continue

                ts = datetime.now()
                
                try:
                    with mss.mss() as sct:
                        monitor = sct.monitors[1]
                        sct_img = sct.grab(monitor)
                        img = Image.frombytes('RGB', sct_img.size, sct_img.bgra, 'raw', 'BGRX')

                        # ── Skip Blank / Black / Locked Screens ──
                        extrema = img.getextrema()
                        if all(max_v == 0 for _, max_v in extrema):
                            log.debug("Display is blank/locked/off. Skipping capture.")
                            stop_event.wait(self.interval)
                            continue

                        # ── Perceptual Hashing (dHash) ──
                        current_hash = compute_dhash(img)
                        is_duplicate = False
                        
                        if self.last_hash is not None:
                            distance = hamming_distance(self.last_hash, current_hash)
                            if distance <= 5:
                                is_duplicate = True
                        
                        if is_duplicate:
                            log.debug("Dedup: Frame identical to previous, skipping.")
                            stop_event.wait(self.interval)
                            continue

                        self.last_hash = current_hash
                        phash_hex = format(current_hash, '016x')

                        # ── Save WebP ──
                        webp_path = self._save_webp(img, ts)
                        file_size = os.path.getsize(webp_path)

                        # ── OCR (Windows Native → Tesseract fallback) ──
                        # _extract_ocr_text falls through to Tesseract when
                        # native OCR returns nothing: on Linux winocr imports
                        # but its engine is unavailable, so it returns "".
                        ocr_text = _extract_ocr_text(
                            webp_path, win_ocr_extract, tesseract_extract
                        )

                        # ── OmniParser & Florence-2 UI Understanding (optional) ──
                        omniparser_json_str = None
                        try:
                            if analyze_ui_frame:
                                omniparser_json_str = analyze_ui_frame(img, ocr_data=ocr_data if 'ocr_data' in locals() else None)
                        except Exception as vision_e:
                            log.debug("Vision AI failed: %s", vision_e)

                        # ── Activity Analysis (screen_analyzer) ──
                        analysis_summary = None
                        detected_category = None
                        try:
                            if analyze_screen:
                                analysis_summary = analyze_screen(ocr_text, proc, title)
                            if detect_category:
                                detected_category = detect_category(proc, title, analysis_summary)
                        except Exception as ana_e:
                            log.debug("Screen analysis failed: %s", ana_e)

                        # ── Save to Database ──
                        try:
                            from config.workspace_rules import classifier
                            frame_workspace = classifier.classify_application(
                                process=proc or '', title=title or ''
                            )
                        except Exception:
                            frame_workspace = 'unclassified'
                        frame = ScreenFrame(
                            timestamp=ts,
                            session_id=SESSION_ID,
                            session_date=ts.strftime('%Y-%m-%d'),
                            screenshot_path=webp_path,
                            file_size_bytes=file_size,
                            process_name=proc[:256],
                            window_title=title[:1024],
                            phash=phash_hex,
                            is_duplicate=is_duplicate,
                            ocr_text=ocr_text,
                            ocr_text_length=len(ocr_text),
                            analysis_summary=analysis_summary,
                            detected_category=detected_category,
                            omniparser_json=omniparser_json_str,
                            embedding_json=None,
                            workspace=frame_workspace,
                        )
                        session.add(frame)
                        session.commit()

                        # Commit the screenshot before generating embeddings.
                        # The first embedding call may download/load a model and
                        # must never make a captured frame invisible in the UI.
                        log.info("Recall frame #%s saved (%s KB, OCR %d chars, hash %s)",
                                 frame.id, round(file_size/1024, 1), len(ocr_text), phash_hex[:8])

                        # ── Index into FTS5 ──
                        try:
                            session.execute(
                                sa_text("INSERT INTO screen_frames_fts(rowid, ocr_text, window_title, analysis_summary) VALUES (:id, :txt, :title, :summary)"),
                                {"id": frame.id, "txt": ocr_text, "title": title, "summary": analysis_summary or ""}
                            )
                            session.commit()
                        except Exception as fts_e:
                            session.rollback()
                            log.debug("FTS5 indexing failed: %s", fts_e)

                        # ── Embedding + sqlite-vec index (optional) ──
                        if search_engine and ocr_text:
                            try:
                                embedding_vector = search_engine.encode(ocr_text[:2000])
                                if embedding_vector:
                                    frame.embedding_json = json.dumps(embedding_vector)
                                    session.execute(
                                        sa_text("INSERT INTO screen_frames_vec(rowid, embedding) VALUES (:id, :emb)"),
                                        {"id": frame.id, "emb": search_engine.serialize_vector(embedding_vector)}
                                    )
                                    session.commit()
                                    log.info("Recall frame #%s embedding stored", frame.id)
                            except Exception as emb_e:
                                session.rollback()
                                log.debug("Embedding/vector indexing failed: %s", emb_e)

                except Exception as e:
                    log.error('Screen capture failed: %s', e)

                stop_event.wait(self.interval)
        finally:
            session.close()
