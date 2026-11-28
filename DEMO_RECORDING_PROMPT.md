# Screen-recording prompt for a desktop-capable agent

Use this prompt with an agent that has real desktop control (mouse, keyboard,
screen capture) on the demo VM. It replaces the parts of the v2 recording that
went wrong: the normal Linux launch now starts the dashboard, and the file
watcher no longer dies on inotify.

Copy everything between the rules into the agent.

---

## Prompt

You are recording a product demo of **WorkSense AI**, a local-first work
tracker. You control the desktop of this machine: you can open a terminal,
click, type, and record the screen. Record at 1080p, 30 fps, with the terminal
font large enough to read. Do not edit or fabricate anything; if a step fails,
show the failure on screen and say what it means.

### Ground rules

1. Every number you show must come from the running app, not from a slide.
2. Show empty states honestly. Do not seed fake commits, files or browser
   history.
3. Keep the terminal, browser and dashboard windows open at the end, in the
   order you opened them.
4. Disclose environment limits out loud when they happen (no internet, no
   tray, unsigned binary).
5. Never upload, email or delete real data during the recording.

### 1. Download from the website (about 90 s)

- Open `https://mangomrs.me/company-dairy/` in the browser.
- Point at the **Windows** and **Linux** download buttons, then follow the
  GitHub release link (`releases/tag/latest`).
- Show the release page's `SHA-256` block for all three assets.
- Download `WorkSense-Linux.zip` and `WorkSense-Windows.zip` to `~/Downloads`.
- In a terminal, run:

  ```bash
  cd ~/Downloads
  sha256sum WorkSense-Linux.zip WorkSense-Windows.zip
  ```

  The hashes must match the release page exactly. If they do not, stop and
  report it; do not continue the demo.

### 2. Unzip (about 30 s)

```bash
unzip -o WorkSense-Linux.zip -d ~/WorkSense-linux
unzip -o WorkSense-Windows.zip -d ~/WorkSense-windows
ls -lh ~/WorkSense-linux ~/WorkSense-windows
```

Say: "One file per zip. No installer, no account, no background service."

### 3. Run on Linux (about 2 min)

```bash
cd ~/WorkSense-linux
chmod +x WorkSense-Linux
./WorkSense-Linux
```

Expected behaviour in this build:

- The log no longer stops at `WorkSense starting`. The dashboard server starts
  first and prints `Starting dashboard server thread`.
- Open `http://127.0.0.1:8765` in the browser. It must load within ~10 s.
- On Linux the dashboard shows a consent banner instead of a blocking dialog.
  Click **Dismiss** (or **Disable**), then show that Settings still reports
  screen capture off and the dashboard keeps working.

If the dashboard does **not** load, capture the last 30 lines of
`~/WorkSense/worksense.log` and stop.

Then show the headless fallback in a second terminal:

```bash
WS_HEADLESS=1 ./WorkSense-Linux
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8765/
```

Say: "On a server with no desktop session the same binary serves the dashboard
without a tray."

### 4. Windows install (about 45 s)

This machine has no Windows, so show the documented steps on screen while
narrating:

1. Extract `WorkSense-Windows.zip`.
2. Double-click `WorkSense-Windows.exe`.
3. Windows SmartScreen shows "Windows protected your PC" because the binary is
   unsigned.
4. Click **More info** → **Run anyway**.
5. The dashboard opens at `http://127.0.0.1:8765`.

State clearly: "The executable is unsigned. Code signing is still a release
blocker."

### 5. Use it (about 2 min)

- Open the dashboard, then open a mail client, the product site
  (`https://mangomrs.me/company-dairy/`), GitHub and your portfolio in the
  browser.
- Leave them open for at least 60 s so the activity tracker samples them.
- If this VM's browser has no internet, show the tunnel error on screen and
  say: "Browser History will stay empty here; this is a network limit of the
  VM, not the product."

### 6. Overview and Timeline (about 90 s)

Open every tab in this order and pause ~4 s on each:

1. Overview
2. Timeline (Recall)
3. Company Work
4. Development Work
5. Research and Search
6. File Changes and Projects
7. Browser History
8. Notes
9. Memory Search
10. Meetings
11. Reports
12. Settings and Privacy

Show the empty states where data is missing. Do not skip a tab because it is
empty.

### 7. Work (about 90 s)

- In a demo repository, make two real commits:

  ```bash
  cd ~/demo-project
  echo "demo $(date)" >> notes.txt
  git add notes.txt && git commit -m "demo: first tracked change"
  echo "demo $(date +%s)" >> notes.txt
  git add notes.txt && git commit -m "demo: second tracked change"
  ```

- Refresh the dashboard and open **Development Work**. Show both commits and
  the changed file.

### 8. Files and Reports (about 2 min)

- Open **File Changes and Projects**. Show the watcher status: it should report
  `mode: inotify` or `mode: polling`, and must not be stuck at zero events.
- If it shows polling, explain why: the home folder is too large for the
  kernel's inotify budget, so the app falls back automatically instead of
  silently missing changes.
- Generate all four report formats from the Reports tab:
  Markdown, PDF, DOCX and Excel.
- Open each file and show its size in the file manager.

### 9. Settings and privacy (about 60 s)

Show:

- 30-day retention
- Screen capture **off**
- Workspace blocklists
- The delete-data control

Explain that everything stays on the device.

### 10. Close

- Leave the dashboard, terminal, browser and report folder open.
- Say the release is a controlled pilot: unsigned builds, no clean-VM matrix
  yet, and no long soak test.

---

## Chapter list

| Time | Chapter |
|---|---|
| 00:00 | Download from the website |
| 01:30 | Unzip: one file, no installer |
| 02:00 | Run on Linux |
| 04:00 | Windows install and SmartScreen |
| 04:45 | Using it: mail, site, GitHub, portfolio |
| 06:45 | Overview and Timeline |
| 08:15 | Work: two real commits |
| 09:45 | Files and Reports |
| 11:45 | Settings and privacy |
| 12:45 | Close and honest limits |

Adjust the timestamps after recording; the order matters more than the exact
seconds.

---

## What the agent must not do

- Do not edit the recording to hide a warning.
- Do not paste hashes or sizes from this document; read them from the screen.
- Do not grant screen capture during the demo; the product must be shown with
  capture off.
- Do not send email or delete data.
