"""Rust launcher bundle packaging tests (Python backend stays Python)."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from scripts.package_rust_bundle import package_bundle


def test_sidecar_bundle_layout_manifest_and_zip(tmp_path: Path):
    launcher = tmp_path / "worksense-launcher.exe"
    backend = tmp_path / "WorkSenseBackend.exe"
    launcher.write_bytes(b"rust-launcher")
    backend.write_bytes(b"python-backend")

    output = tmp_path / "bundle"
    zip_path = tmp_path / "WorkSense-Windows.zip"
    manifest = package_bundle(
        launcher,
        backend,
        output,
        zip_path=zip_path,
        version="3.0.0",
    )

    assert (output / "WorkSense.exe").read_bytes() == b"rust-launcher"
    assert (output / "backend" / "WorkSenseBackend.exe").read_bytes() == b"python-backend"
    assert (output / "README.txt").is_file()
    assert (output / "SHA256SUMS.txt").is_file()
    saved = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert saved["launcher"]["kind"] == "rust"
    assert saved["backend"]["kind"] == "python-pyinstaller"
    assert manifest["zip"]["sha256"]

    with zipfile.ZipFile(zip_path) as archive:
        names = set(archive.namelist())
    assert {
        "WorkSense.exe",
        "backend/WorkSenseBackend.exe",
        "README.txt",
        "SHA256SUMS.txt",
        "manifest.json",
    } <= names
