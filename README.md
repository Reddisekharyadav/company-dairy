# WorkSense AI

**Intelligent Desktop Activity Tracker for Teams & Researchers**

[![Build Status](https://github.com/Reddisekharyadav/company-dairy/actions/workflows/desktop.yml/badge.svg)](https://github.com/Reddisekharyadav/company-dairy/actions)
[![Release](https://img.shields.io/github/v/release/Reddisekharyadav/company-dairy?label=latest)](https://github.com/Reddisekharyadav/company-dairy/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> 🌐 **Website:** [https://reddisekharyadav.github.io/company-dairy/](https://reddisekharyadav.github.io/company-dairy/)
> 📂 **Portfolio:** [https://myportfolio.sekhar.tech/](https://myportfolio.sekhar.tech/)

---

## ✨ What is WorkSense?

WorkSense AI is a **privacy-first, offline desktop activity tracker** that runs silently in the background and generates detailed daily reports of what you worked on. Perfect for:

- 🏢 **Company research teams** tracking daily work
- 💻 **Developers** logging coding sessions & file edits
- 📊 **Managers** who need automatic daily reports from team members
- 🎓 **Interns** documenting their work for evaluations

**Everything runs locally on your machine — no cloud, no server, no account required.**

---

## 📸 Screenshots

| Work (Company + Development) | Company | Development |
|:-:|:-:|:-:|
| ![Work](docs/screenshots/dashboard_work.png) | ![Company](docs/screenshots/dashboard_company.png) | ![Development](docs/screenshots/dashboard_development.png) |

| Browser History | File Changes & Projects | Meetings |
|:-:|:-:|:-:|
| ![Browser](docs/screenshots/dashboard_browser.png) | ![Files](docs/screenshots/dashboard_dev_files.png) | ![Meetings](docs/screenshots/dashboard_meetings.png) |

---

## 🚀 Features

| Feature | Description |
|---------|-------------|
| 🖥️ **Active Window Tracking** | Detects which app/window you are using, auto-categorized (Coding, Browsing, Communication, etc.) |
| 🗂️ **Four Workspaces** | Company, Development, Personal and Unclassified stay separate in every API, report and export; a Combined view shows Company + Development together |
| 🤖 **AI-Tool Aware** | Coding IDEs/agents (VS Code, Cursor, OpenCode, Antigravity, Windsurf) count as Development; browser AI assistants (AI Studio, ChatGPT, Gemini, Claude, Copilot, Perplexity) count as Company |
| 🌐 **Browser History** | Captures history from Chrome, Edge, and Firefox with URLs, titles, visit counts, and top sites |
| 💻 **Code File Tracking** | Tracks files changed in VS Code, OpenCode, Antigravity, Cursor, Windsurf and JetBrains IDEs — including editor/agent config files, languages, file paths, and time spent |
| 📸 **Screen Captures** | Optional periodic screenshots (consent-based, stored locally) for a visual timeline of your day |
| 📊 **Reports & Excel** | Generates Markdown, PDF, DOCX and multi-sheet Excel reports for any workspace and period |
| 📧 **Email Reports** | Optionally email reports to your manager/team via your own SMTP credentials |
| 🔒 **Local-First** | No cloud account and no telemetry. Data lives in a local SQLite file; optional email/AI features run only when you configure them |
| 🪟 **Floating Widget** | Always-on-top status pill with recording timer, port display, pause/resume, and minimize |
| 🖱️ **System Tray** | Full tray icon with right-click menu for all actions |

---

## ⬇️ Download

Download the latest standalone executable for your platform — **no Python, no dependencies, no setup required**. The user-facing executable is a small Rust launcher; the WorkSense backend remains Python and is embedded in the direct executable (the ZIP contains the same launcher plus `backend/WorkSenseBackend` for transparent inspection):

| Platform | Download |
|----------|----------|
| 🪟 **Windows** | [WorkSense-Windows.exe](https://github.com/Reddisekharyadav/company-dairy/releases/latest/download/WorkSense-Windows.exe) ([.zip](https://github.com/Reddisekharyadav/company-dairy/releases/latest/download/WorkSense-Windows.zip)) |
| 🍎 **macOS** | [WorkSense-macOS.zip](https://github.com/Reddisekharyadav/company-dairy/releases/latest/download/WorkSense-macOS.zip) |
| 🐧 **Linux** | [WorkSense-Linux.zip](https://github.com/Reddisekharyadav/company-dairy/releases/latest/download/WorkSense-Linux.zip) |

> ⚠️ **Windows SmartScreen:** Since WorkSense is open-source and not signed with a paid certificate, Windows may show a SmartScreen warning. Click **"More info"** → **"Run anyway"**. The app is 100% safe — inspect the source code yourself!

---

## 🛠️ How It Works

```
┌──────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  Background  │────▶│  SQLite Database │────▶│  Web Dashboard  │
│  Trackers    │     │  (local only)    │     │  127.0.0.1:8765 │
└──────────────┘     └──────────────────┘     └─────────────────┘
       │                                              │
       ▼                                              ▼
┌──────────────┐                              ┌─────────────────┐
│  System Tray │                              │  PDF/MD/DOCX    │
│  + Widget    │                              │  + Public API   │
└──────────────┘                              └─────────────────┘
```

1. **Launch** — Double-click `WorkSense-Windows.exe` (or unzip the Linux/macOS bundle and run `./WorkSense`). It starts tracking immediately.
2. **Floating Widget** — A small pill appears in the top-right corner showing recording status, elapsed time, and the dashboard port (`:8765`). Click `›` to minimize it to a tiny dot.
3. **Dashboard** — Open `http://127.0.0.1:8765` in any browser to see real-time activity charts, browser history, code file edits, and Public Integration API settings.
4. **Reports** — At 11:58 PM, WorkSense auto-generates a PDF report. You can also generate reports anytime from the widget or tray icon.
5. **Email** — Set Gmail App Password in environment variables and reports get emailed automatically.

---

---

## 🔌 Public Integration API (open source, read-only)

Every WorkSense install exposes a small, documented HTTP API so other tools can
use the same local data without scraping the dashboard. It is **read-only**:
there is no endpoint that changes settings, starts tracking, or deletes data.

| Endpoint | What it returns |
|----------|-----------------|
| `GET /api/v1/public/health` | Liveness, API version, whether an API key is required |
| `GET /api/v1/public/daily-summary` | KPI totals, categories, projects and languages for a workspace/day |
| `GET /api/v1/public/recall` | Hybrid OCR/vector search over screen memory (redacted previews) |
| `GET /api/v1/public/screenshots` | Recent privacy-safe screenshot metadata |
| `GET /api/v1/public/screenshots/{id}/thumbnail` | WebP thumbnail, contained to the screenshot directory |
| `GET /api/v1/public/screenshots/{id}/image` | Full stored image after the same checks |
| `GET /api/v1/public/report` | Structured report payload with absolute paths removed |

Human-readable docs are served at **`http://127.0.0.1:8765/api/v1/public/docs`**
and a machine-readable OpenAPI 3.0 document at
`/api/v1/public/openapi.json`. A live demo page is in
[`www/integration-demo.html`](www/integration-demo.html) (also published on the
project site), the dependency-free client is
[`www/static/company-dairy-client.js`](www/static/company-dairy-client.js), and
the full contract is in [`docs/PUBLIC_API.md`](docs/PUBLIC_API.md).

```bash
# Health (never contains personal data)
curl http://127.0.0.1:8765/api/v1/public/health

# Today's Company summary
curl "http://127.0.0.1:8765/api/v1/public/daily-summary?workspace=company"

# Search screen memory from the last 7 days
curl "http://127.0.0.1:8765/api/v1/public/recall?q=invoice&days=7"

# When an API key is configured
curl -H "X-API-Key: $WORKSENSE_KEY" \
  "http://127.0.0.1:8765/api/v1/public/daily-summary?workspace=development"
```

```html
<script src="/static/company-dairy-client.js"></script>
<script>
  const client = new CompanyDairyClient({
    baseUrl: 'http://127.0.0.1:8765',
    apiKey: '' // optional
  });
  const summary = await client.dailySummary({ workspace: 'company' });
  const hits = await client.recall({ q: 'roadmap', days: 7 });
</script>
```

**Isolation and privacy**

- **CORS & API key:** Manage **Allowed Browser Origins** (`ALLOWED_ORIGINS`) and generate/copy/clear an optional `X-API-Key` directly under **Settings & Privacy → Public Integration API** in the dashboard.
- Every query is workspace-scoped. `personal` and `all` require
  `include_personal=true`; the default is `company`.
- Rows matching the privacy blacklist (password managers, banking, private
  browsing, …) are dropped. E-mail addresses, card numbers and SSNs are
  replaced with `[REDACTED]`.
- Screenshot paths never leave the process: images are served by id and must
  resolve inside a WorkSense screenshot directory.
- Browser callers must match the **CORS allowlist** configured in
  *Settings → Public Integration API*. Loopback origins and the project demo
  site work by default; add your own origin for a custom dashboard.
- An optional **API key** can be generated in the same settings card. When set,
  send it as `X-API-Key` (or `Authorization: Bearer …`). Use a key whenever the
  agent is reachable from a LAN or tunnel.

---

## 🔒 Data Protection & Privacy

WorkSense is designed from the ground up to respect your privacy and protect your data.

- **100% Offline:** The application never makes outbound network requests to external servers. All data processing and report generation happens locally on your computer.
- **Local Storage:** All tracking data, browser history, and screenshots are stored securely in a local SQLite database (`events.db`) and a local `screenshots/` folder within the app directory.
- **Auto-Deletion (Data Retention):** To ensure your hard drive doesn't fill up and to protect old data, **WorkSense automatically deletes all database records and screenshots older than 30 days** every time it starts. Your historical data is naturally purged.
- **No Cloud Dependencies:** You do not need an account, and your activity is never uploaded anywhere unless you explicitly configure the SMTP emailer to send reports to your manager.

---

## 💻 OS-Specific Limitations

WorkSense supports Windows, macOS, and Linux, but due to varying OS security models, please note the following requirements:

### 🍎 macOS
macOS has strict security and privacy controls.
1. **Screen Recording Permission:** To capture periodic screenshots, macOS will prompt you to grant WorkSense "Screen Recording" permissions in *System Settings > Privacy & Security*. Without this, screenshots will be blank.
2. **Accessibility Permission:** To track the active window title, macOS requires you to grant "Accessibility" permissions to the app.
3. **Gatekeeper:** Since this is an open-source app and not signed with an Apple Developer ID, you must **Right-Click > Open** the app the first time to bypass the "Unidentified Developer" warning.

### 🐧 Linux
1. **glibc baseline:** The release binary is built on Ubuntu 22.04 and needs **glibc 2.35+** (Ubuntu 22.04, Debian 12, Fedora 36 or newer). Older distributions should build from source.
2. **Wayland vs X11:** WorkSense uses `xdotool` and `xprop` to track the active window. This works on **X11** sessions. On **Wayland** the security model prevents apps from reading other window titles, so only the dashboard, browser history, files, git and reports are usable. For full window tracking, log in to an X11 session.
3. **Execution:** Unzip the bundle, mark the launcher executable (`chmod +x WorkSense`), and run `./WorkSense`.
4. **Headless servers / containers / VMs:** The tray icon and floating widget need a desktop session. Without one, WorkSense now starts the local dashboard anyway - open <http://127.0.0.1:8765>. Global keyboard/mouse idle detection is skipped (reported as idle) instead of aborting startup, and screen capture stays off until consent is granted.
5. **Startup and consent:** The dashboard always starts first. On Windows the screen-capture dialog runs in the background; on Linux/macOS the dashboard shows a consent banner. Neither can block startup, and a previous answer is not asked again. Grant or revoke capture from the dashboard privacy panel, or set `WS_SKIP_CONSENT=1` / `WS_HEADLESS=1`. Logs are written to `~/WorkSense/worksense.log`.
6. **File tracking on large home folders:** watching `$HOME` recursively can exhaust the kernel's inotify watches. A home-directory root is reduced to its project folders, and the watcher switches to polling automatically when the tree is too large (one warning instead of hundreds). Force it with `WS_FS_WATCH_MODE=polling`.

### 🪟 Windows
1. **SmartScreen Warning:** Windows Defender SmartScreen will flag the `.exe` as an "Unrecognized app" because it is not signed with an Extended Validation (EV) Code Signing certificate. Click **"More info"** → **"Run anyway"** to bypass it.

---

## 🔧 Development Setup

```bash
# Clone
git clone https://github.com/Reddisekharyadav/company-dairy.git
cd company-dairy

# Create virtual environment
python -m venv venv
venv\Scripts\activate        # Windows
source venv/bin/activate     # macOS/Linux

# Install dependencies
pip install -r requirements.txt

# Run
python main.py
```

### Build Standalone Executable (Rust launcher + Python backend)

```bash
# 1. Build the Python backend
pip install pyinstaller
pyinstaller worksense_onefile.spec --noconfirm --clean
mv dist/WorkSense dist/WorkSenseBackend        # WorkSenseBackend.exe on Windows

# 2a. Sidecar ZIP bundle: Rust launcher + backend/WorkSenseBackend
cargo build --manifest-path rust-launcher/Cargo.toml --release
python scripts/package_rust_bundle.py \
  --launcher rust-launcher/target/release/worksense-launcher \
  --backend dist/WorkSenseBackend \
  --output-dir dist/bundle \
  --zip dist/WorkSense-Linux.zip

# 2b. Embedded direct executable: Python backend compiled into the Rust exe
WORKSENSE_EMBED_BACKEND="$PWD/dist/WorkSenseBackend" \
  cargo build --manifest-path rust-launcher/Cargo.toml --release
# Output: rust-launcher/target/release/worksense-launcher
```

---

## 📧 Email Configuration

To enable automatic email reports, set these environment variables:

```
WS_EMAIL_TO   = recipient@example.com
WS_EMAIL_USER = you@gmail.com
WS_EMAIL_PASS = xxxx xxxx xxxx xxxx   (Gmail App Password)
WS_EMAIL_SMTP = smtp.gmail.com        (optional, default)
WS_EMAIL_PORT = 587                   (optional, default)
```

---

## 📁 Project Structure

```
companydairy/
├── main.py                  # Entry point — tray icon, widget, server
├── backend/
│   ├── app.py               # FastAPI web dashboard
│   ├── public_api.py        # Read-only /api/v1/public integration API
│   └── templates/index.html # Dashboard UI
├── services/
│   └── media_service.py     # Screenshot containment + thumbnails
├── tracker/
│   ├── active_window.py     # Window detection (cross-platform)
│   ├── browser_history.py   # Chrome/Edge/Firefox history scraper
│   ├── categorizer.py       # Activity categorization
│   └── tracker.py           # Main tracking loop
├── database/
│   ├── models.py            # SQLAlchemy models
│   └── session.py           # Database session management
├── reports/
│   ├── generator.py         # PDF/MD/DOCX report generation
│   └── emailer.py           # Email sending
├── ui/
│   └── status_widget.py     # Floating widget + consent dialog
├── docs/
│   ├── index.html           # Showcase website
│   └── screenshots/         # Live screenshots
├── www/
│   ├── integration-demo.html            # Live Public API demo
│   └── static/company-dairy-client.js   # Dependency-free SDK
├── rust-launcher/           # Rust user-facing launcher/bundler
├── scripts/
│   └── package_rust_bundle.py # Rust launcher + Python backend ZIP packaging
├── .github/workflows/
│   └── desktop.yml          # CI/CD for multi-platform builds
├── worksense_onefile.spec   # PyInstaller spec for the Python backend
└── requirements.txt
```

---

## 🔗 Links

- 🌐 **Website:** [https://reddisekharyadav.github.io/company-dairy/](https://reddisekharyadav.github.io/company-dairy/)
- 📂 **Releases:** [Download Latest](https://github.com/Reddisekharyadav/company-dairy/releases/latest)
- 👤 **Portfolio:** [https://myportfolio.sekhar.tech/](https://myportfolio.sekhar.tech/)
- 💻 **GitHub:** [Reddisekharyadav](https://github.com/Reddisekharyadav)

---

## 📄 License

MIT License — see [LICENSE](LICENSE) for details.

**Built with ❤️ by [Reddi Sekhar Yadav](https://myportfolio.sekhar.tech/)**
