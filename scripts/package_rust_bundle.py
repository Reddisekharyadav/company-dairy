#!/usr/bin/env python3
"""Package the Rust launcher + Python backend as a polished sidecar bundle.

Layout produced:

    WorkSense[.exe]                  Rust launcher (user-facing executable)
    backend/WorkSenseBackend[.exe]   Python backend (PyInstaller onefile)
    README.txt
    SHA256SUMS.txt
    manifest.json

The release workflow also builds an embedded single-file launcher for the
direct Windows download; this script is for the zip bundle and local builds.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import stat
import sys
import zipfile
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_executable(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    try:
        mode = target.stat().st_mode
        target.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass


def is_windows_name(path: Path) -> bool:
    return path.suffix.lower() == ".exe"


def package_bundle(
    launcher: Path,
    backend: Path,
    output_dir: Path,
    *,
    launcher_name: str | None = None,
    backend_name: str | None = None,
    zip_path: Path | None = None,
    version: str = "3.0.0",
) -> dict:
    launcher = Path(launcher)
    backend = Path(backend)
    output_dir = Path(output_dir)
    if not launcher.is_file():
        raise FileNotFoundError(f"launcher not found: {launcher}")
    if not backend.is_file():
        raise FileNotFoundError(f"backend not found: {backend}")

    windows = is_windows_name(launcher) or is_windows_name(backend)
    launcher_name = launcher_name or ("WorkSense.exe" if windows else "WorkSense")
    backend_name = backend_name or (
        "WorkSenseBackend.exe" if windows else "WorkSenseBackend"
    )

    if output_dir.exists():
        shutil.rmtree(output_dir)
    (output_dir / "backend").mkdir(parents=True)

    launcher_target = output_dir / launcher_name
    backend_target = output_dir / "backend" / backend_name
    copy_executable(launcher, launcher_target)
    copy_executable(backend, backend_target)

    readme = output_dir / "README.txt"
    readme.write_text(
        "WorkSense AI\n"
        "============\n\n"
        f"Run {launcher_name} to start WorkSense. The Rust launcher starts the\n"
        "Python backend in backend/ and opens the local dashboard at\n"
        "http://127.0.0.1:8765 (or the next free fallback port).\n\n"
        "Useful commands:\n"
        f"  {launcher_name} --check\n"
        f"  {launcher_name} --no-browser\n"
        f"  {launcher_name} --headless\n\n"
        "Data stays local in the WorkSense app-data folder. Verify downloads\n"
        "with SHA256SUMS.txt.\n",
        encoding="utf-8",
    )

    files = [launcher_target, backend_target, readme]
    manifest = {
        "name": "WorkSense AI",
        "version": version,
        "launcher": {
            "path": launcher_name,
            "kind": "rust",
            "sha256": sha256(launcher_target),
            "size": launcher_target.stat().st_size,
        },
        "backend": {
            "path": f"backend/{backend_name}",
            "kind": "python-pyinstaller",
            "sha256": sha256(backend_target),
            "size": backend_target.stat().st_size,
        },
        "dashboard": "http://127.0.0.1:8765",
    }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    files.append(manifest_path)

    sums_path = output_dir / "SHA256SUMS.txt"
    sums_path.write_text(
        "".join(
            f"{sha256(path)}  {path.relative_to(output_dir).as_posix()}\n"
            for path in files
        ),
        encoding="utf-8",
    )

    if zip_path is not None:
        zip_path = Path(zip_path)
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        if zip_path.exists():
            zip_path.unlink()
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(output_dir.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(output_dir).as_posix())
        manifest["zip"] = {
            "path": str(zip_path),
            "sha256": sha256(zip_path),
            "size": zip_path.stat().st_size,
        }
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launcher", required=True, help="Rust launcher executable")
    parser.add_argument("--backend", required=True, help="Python backend executable")
    parser.add_argument("--output-dir", required=True, help="Bundle directory to create")
    parser.add_argument("--zip", dest="zip_path", help="Optional zip file to create")
    parser.add_argument("--launcher-name", help="Name inside bundle (default WorkSense[.exe])")
    parser.add_argument("--backend-name", help="Backend name inside bundle")
    parser.add_argument("--version", default="3.0.0")
    args = parser.parse_args(argv)

    try:
        manifest = package_bundle(
            Path(args.launcher),
            Path(args.backend),
            Path(args.output_dir),
            launcher_name=args.launcher_name,
            backend_name=args.backend_name,
            zip_path=Path(args.zip_path) if args.zip_path else None,
            version=args.version,
        )
    except Exception as exc:
        print(f"package_rust_bundle: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
