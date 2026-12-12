# WorkSense Rust launcher

This crate is the user-facing executable for WorkSense AI. The backend stays
Python: FastAPI dashboard, trackers, reports, OCR and AI features are not
rewritten in Rust.

The launcher:

1. Finds the Python backend executable, or extracts the embedded backend on
   first run for direct-download release builds.
2. Checks whether WorkSense is already running on `127.0.0.1:8765`
   (falling back to `8000`/`8080`, matching the Python backend).
3. Starts the backend once, waits for `/api/status`, and opens the dashboard.
4. Writes launcher diagnostics to the WorkSense app-data folder
   (`launcher.log` beside `worksense.log`).

## Bundle layouts

### Embedded direct executable (release)

Build the Python backend first, then build the launcher with the backend
embedded:

```bash
pyinstaller worksense_onefile.spec --noconfirm --clean
mv dist/WorkSense dist/WorkSenseBackend   # WorkSenseBackend.exe on Windows
WORKSENSE_EMBED_BACKEND="$PWD/dist/WorkSenseBackend" \
  cargo build --manifest-path rust-launcher/Cargo.toml --release
```

The resulting Rust executable is the single file users download. On first run
it extracts the Python backend to:

```text
%APPDATA%\WorkSense\backend\<fingerprint>\WorkSenseBackend.exe   (Windows)
~/WorkSense/backend/<fingerprint>/WorkSenseBackend               (Linux/macOS)
```

### Sidecar zip bundle

```text
WorkSense[.exe]                  <- Rust launcher
backend/WorkSenseBackend[.exe]   <- Python backend
README.txt
SHA256SUMS.txt
manifest.json
```

Create it with:

```bash
python scripts/package_rust_bundle.py \
  --launcher rust-launcher/target/release/worksense-launcher \
  --backend dist/WorkSenseBackend \
  --output-dir dist/bundle \
  --zip dist/WorkSense-Linux.zip
```

## Useful commands

```bash
WorkSense --check        # backend path + dashboard status, no start
WorkSense --no-browser   # start without opening the browser
WorkSense --headless     # no tray/widget/browser
WorkSense --backend /path/to/WorkSenseBackend
```

Unknown arguments after `--` are passed to the Python backend.
