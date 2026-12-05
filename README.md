# ZeroRack

**ZeroRack by GK-Builds** — a modern PyWebView + Selenium desktop automation app for SkillRack featuring a clean dashboard, floating always-on-top Mini Bar HUD, cached multi-browser startup (`Auto: Chrome → Edge → Firefox`), main-thread EasyOCR CAPTCHA solving, surgical placeholder & line-diff code editing, and 3-attempt Groq AI self-correction.

![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Arch%20Linux%20%7C%20Docker-1f2937?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)
[![Latest Release](https://img.shields.io/badge/Download-ZeroRack--Setup.exe-ea580c?style=flat-square)](https://github.com/gokulakrishnanr-007/ZeroRack/releases/latest)

> **Credits:** Built on top of the original SkillRack automation core by [mahe115](https://github.com/mahe115/Skillrack-Complete-Automation). Re-architected and extended by **GK-Builds** with the ZeroRack PyWebView UI, upfront credential/Groq API validation, cached WebDriver fast-path & masking, main-thread EasyOCR CAPTCHA loading, pre-launch language selection, Named Topic/Part Picker with 3-state progress tracking, Pause/`F8`/Skip controls, surgical diff + Python editing, and Windows/Arch/Docker packaging.

---

## Quick Start

### Option A: Windows 1-Click Installer (Recommended — No Python Required)
1. Download **`ZeroRack-Setup.exe`** from [Releases](https://github.com/gokulakrishnanr-007/ZeroRack/releases/latest).
2. Double-click **`ZeroRack-Setup.exe`** — installs per-user under `%LocalAppData%\Programs\ZeroRack` (no admin prompt) and creates Desktop + Start Menu shortcuts.
   - *SmartScreen note:* Since the installer isn't code-signed, Windows may show **"Windows protected your PC"** — click **More info → Run anyway**.
3. Make sure **Chrome, Edge, or Firefox** is installed (Edge comes pre-installed on Windows 10/11).
4. On first launch, open the **Account** tab and enter your **SkillRack Login ID**, **Password**, and **Groq API Key** (free at [console.groq.com](https://console.groq.com)) — stored locally in `frontend_settings.json`.

### Option B: Windows From Source
1. Install **Python 3.10+** (check *"Add Python to PATH"*) and have **Chrome, Edge, or Firefox** installed.
2. Double-click [`install_dependencies.bat`](install_dependencies.bat) to install dependencies and launch **ZeroRack**.
3. On subsequent runs, use [`run_bot.bat`](run_bot.bat) (or `pythonw frontend.py`).

### Option C: Arch Linux (Native)
1. Place the repo in a permanent directory (e.g. `~/Apps/ZeroRack`) and run:
   ```bash
   chmod +x arch/install_arch.sh arch/run_zerorack.sh
   ./arch/install_arch.sh
   ```
2. Launch via [`arch/run_zerorack.sh`](arch/run_zerorack.sh) (or `.venv-arch/bin/python frontend.py`).
   - *Wayland tip:* For global `F8` / `1`–`9` hotkeys outside the window, run `GDK_BACKEND=x11 ./arch/run_zerorack.sh`. See [`arch/README.md`](arch/README.md).

### Option D: Docker (Linux X11 / XWayland)
```bash
xhost +local:docker
docker compose -f docker/compose.yml up --build
```
See [`docker/README.md`](docker/README.md) for host prerequisites and volume details.

> **EasyOCR Note:** On first challenge entry, EasyOCR downloads its English recognition weights (~98 MB) under `~/.EasyOCR/model` once with live progress in Logs, then loads cached models locally on future runs.

---

## Features

- **Account Onboarding & Fast Key Checks**: Stores credentials locally in git-ignored `frontend_settings.json`. Invalid Groq API keys (`401`) or SkillRack logins are caught immediately and jump straight back to **Account** with a clear error banner.
- **Branded Launch & Auto-Topmost Mini Bar**: Shows the **ZeroRack by GK-Builds** launch screen while starting the browser, then floats the Mini Bar HUD right on top of the browser once ready.
- **Fast Multi-Browser Startup & Stealth Tweaks**: Choose `Auto (Chrome → Edge → Firefox)` or a specific browser in **Account** (uses locally cached WebDrivers and masks client-side `navigator.webdriver` / automation switches).
- **Named Topic & Part Picker + `1–9` Keypad**: Scrapes SkillRack card titles (including completed parts) into the Mini Bar with persistent progress (`✓` completed, `◐` in progress in git-ignored `bot_progress.json`; right-click any Topic/Part row to toggle `✓`). Supports top-row & Numpad `1`–`9` keys.
- **Live Controls & Hotkey**: **Pause/Resume** (global **`F8`**), **Skip**, **Stop**, and live session stats (`solved · retried · MM:SS`).
- **Smart Code Editing & Self-Correction**:
  - Replaces `// your code here` placeholders surgically, patches single-line/bug-fix diffs on existing starter code without erasing unchanged lines, and preserves Python indentation.
  - Polls SkillRack evaluation until completion and feeds compiler errors plus `Your Output` vs `Expected Output` back to Groq across up to 3 attempts.

---

## Project Structure

| Path | Purpose |
|---|---|
| [`frontend.py`](frontend.py) & [`ui/`](ui/) | PyWebView Dashboard + floating Mini Bar HUD (`index.html`, `app.js`, `styles.css`) |
| [`bot_bridge.py`](bot_bridge.py) | IPC bridge, settings/progress persistence, and non-blocking worker runner |
| [`test_main.py`](test_main.py) | Main automation controller (`UCL`), WebDriver setup, and challenge loop |
| [`navigation.py`](navigation.py) & [`login.py`](login.py) | SkillRack login, track/topic/part scraping, and smart code typing |
| [`captcha_solver.py`](captcha_solver.py) | Main-thread EasyOCR CAPTCHA solver + `Proceed` button monitor |
| [`ace_solver.py`](ace_solver.py), [`mfib_solver.py`](mfib_solver.py), [`solution_extractor.py`](solution_extractor.py), [`type_code.py`](type_code.py), [`apicall.py`](apicall.py) | Official solution extraction, Groq AI solving, Ace/MFIB solvers, and line-diff typing |
| [`ZeroRack.spec`](ZeroRack.spec), [`ZeroRackSetup.iss`](ZeroRackSetup.iss), [`build_exe.bat`](build_exe.bat) | PyInstaller bundle & Inno Setup 1-click Windows installer build |
| [`arch/`](arch/) & [`docker/`](docker/) | Arch Linux native installer and Docker X11 setup |

---

## Building the Windows `.exe` & Installer

```bat
build_exe.bat
```
Outputs `dist\ZeroRack\ZeroRack.exe` and (with Inno Setup 6 installed) compiles `dist\ZeroRack-Setup.exe` via [`ZeroRackSetup.iss`](ZeroRackSetup.iss).

---

## Security & Disclaimer

- Never commit `frontend_settings.json`, `bot_progress.json`, or paste real credentials/API keys into `config.py` or `apicall.py`.
- Built for educational and personal productivity purposes; review SkillRack's Terms of Service before use.
