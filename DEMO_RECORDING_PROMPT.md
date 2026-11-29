# Linux Product Demo Recording Prompt

Use this prompt with a desktop-capable agent on Linux (with an X11/Wayland display such as `:0` or Xvfb + a window manager so the floating widget renders).

Copy everything below the line into the agent.

---

Record a clean, focused **product demo video** of **WorkSense AI** on **Linux only** at **1920x1080, 30 fps**.
Skip long intro/outro text slides, skip Windows instructions, and do **not** show internal sandbox paths (like `/home/hatch/...`). Keep the terminal on a dark, high-contrast theme with UTF-8 locale (`LANG=C.UTF-8`) and ASCII dashes (`-`) if needed so no characters clip or turn into `â`.

### Ground Rules
1. Show only real, live product behaviour from the running app—no fake data or static feature slides.
2. Keep the **floating WorkSense status icon/pill** visible in the top-right corner during the demo so viewers can see the live recording dot (`● Recording`), timer, `:port` link, and `[☰]` controls.
3. Never delete real user data or send real emails during the recording.

---

### 1. Download & Launch on Linux (60-90s)
- Open `https://mangomrs.me/company-dairy/` in the browser, click to the latest GitHub Release, and download `WorkSense-Linux.zip`.
- In a clean dark terminal (large readable font, no clipped edges):
  ```bash
  cd ~/Downloads
  sha256sum WorkSense-Linux.zip
  unzip -o WorkSense-Linux.zip -d ~/WorkSense-demo
  cd ~/WorkSense-demo
  chmod +x WorkSense-Linux
  ./WorkSense-Linux
  ```
- Show the **floating WorkSense status pill** appear in the top-right corner (`● Recording  00:00:xx  :8765  [☰]`).
- Click `[☰]` on the floating widget to show all controls on Linux:
  - **Pause / Resume**
  - **Kill**
  - **Report Period** (`daily` / `weekly`)
  - **Download Report**
  - **Email Report**
  - **Open Dashboard (`http://127.0.0.1:8765`)**
- Click **Open Dashboard** (or open `http://127.0.0.1:8765`) and dismiss/grant the screen-capture banner so live capture is active.

### 2. Generate Real Activity (90s)
- **Browser & Search:** Open `https://github.com/search?q=fastapi+sqlite` and `https://mangomrs.me/company-dairy/` in the browser.
- **Files & Git:** In a demo repo (`~/demo-project`), create/edit a Python file and make 1 real `git commit`. Wait ~10-15 seconds for File Watcher + Git Watcher to pick it up.

### 3. Walk Through the Dashboard (3-4 min)
Show the live data populating in the dashboard:
- **Overview:** Active app time and workspace breakdown.
- **Browser History & Research/Search:** Show the visited URLs and the extracted search query in **Research & Search**.
- **Timeline (Recall):** Show captured frames, timestamps, and extracted OCR text.
- **Development / Files:** Show the edited file event and the new git commit.
- **Company vs Development:** Show the workspace split.

### 4. Reports & Floating Widget Controls (60s)
- Click `[☰]` on the floating status pill:
  - Click **Pause** and show the pill turn red (`● Paused`) and timer pause.
  - Click **Resume** and show it turn green (`● Recording`) again.
  - Click **Download Report** and show the generated report files (PDF / Markdown / DOCX / Excel) in the output folder.
- Open **Settings & Privacy** briefly to show retention, screen-capture toggle, and blocklists.
- Finish by clicking **Kill** on the floating widget to exit WorkSense cleanly.
