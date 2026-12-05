# ZeroRack

**Built by GK-Builds** — a modern PyWebView + Selenium desktop automation app for SkillRack featuring branded loading screens, fast cached browser startup (`Auto: Chrome → Edge → Firefox`), surgical placeholder & line-diff code editing, Python indentation preservation, 3-attempt `Your Output` vs `Expected Output` self-correction, and a floating always-on-top Mini Bar HUD.

> **Credits:** Built on top of the original SkillRack automation core by [mahe115](https://github.com/mahe115/Skillrack-Complete-Automation). Re-architected and extended by **GK-Builds** with the ZeroRack PyWebView UI, upfront credential/Groq API validation, cached WebDriver fast-path, background CPU OCR loading, pre-launch language selection, Named Topic/Part Picker with 3-state progress tracking, Pause/`F8`/Skip controls, surgical diff + Python editing, and `.exe` packaging support.

---

## Quick Start (1-Click)

### Option A: Windows 1-Click Installer (No Python Required — Recommended)
1. Download **`ZeroRack-Setup.exe`** from Releases (or build locally via [`build_exe.bat`](build_exe.bat)).
2. Double-click **`ZeroRack-Setup.exe`** — it installs under `%LocalAppData%\Programs\ZeroRack` (no admin prompt) and creates Desktop + Start Menu shortcuts.
3. Have **Chrome, Edge, or Firefox** installed on your PC (Edge is pre-installed on Windows 10/11).
4. On first launch, enter your **SkillRack Login ID**, **Password**, and **Groq API Key** (from [console.groq.com](https://console.groq.com)) in the **Account** tab — saved locally in `frontend_settings.json`.

### Option B: Run From Source (1-Click Setup)
1. Install **Python 3.10+** (check *"Add Python to PATH"* during installation) and have **Chrome, Edge, or Firefox** installed.
2. Double-click **`install_dependencies.bat`** — it installs all requirements and launches **ZeroRack**.
3. On subsequent runs, launch **`run_bot.bat`** (or `pythonw frontend.py`).

> **EasyOCR Note:** On first run, EasyOCR downloads its English recognition model under `~/.EasyOCR/model` automatically (requires internet on first run). ZeroRack runs OCR silently on CPU in the background while the browser launches, avoiding CUDA/GPU startup lag.

---

## Features

- **Account Onboarding & Fast Key Checks**: First-run setup prompts once and stores details locally in git-ignored `frontend_settings.json`. Invalid Groq API keys (`401`) or SkillRack logins are caught immediately and jump straight back to **Account** with a clear error banner.
- **Branded Launch & Auto-Topmost Mini Bar**: Shows the **ZeroRack by GK-Builds** launch screen while starting the browser, then automatically floats the Mini Bar HUD right on top of the browser once open.
- **Fast Multi-Browser Startup**: Choose `Auto (Chrome → Edge → Firefox)` or pick a specific browser in **Account** (uses locally cached WebDrivers for ~4s Chrome startup).
- **Named Topic & Part Picker + 1–9 Keypad**: Reads real SkillRack card titles directly into the Mini Bar with persistent Topic/Part progress (`✓` completed, `◐` in progress in git-ignored `bot_progress.json`; right-click any Topic/Part row to manually toggle `✓`).
- **Live Controls & Hotkey**: **Pause/Resume** (or global **`F8`** anywhere on Windows), **Skip**, **Stop**, and live session stats (`solved · retried · MM:SS`).
- **Smart Code Editing & Self-Correction**:
  - Replaces `// your code here` placeholders surgically, patches single-line/bug-fix diffs on existing starter code without erasing unchanged lines, and preserves exact indentation in Python.
  - Polls SkillRack evaluation until completion and feeds compiler errors plus `Your Output` / `Your Program Output` vs `Expected Output` back to Groq across up to 3 attempts.

---

## Building the Windows `.exe` & Installer

```bat
build_exe.bat
```
Outputs `dist\ZeroRack\ZeroRack.exe` and (if Inno Setup 6 is installed) compiles the 1-click installer `dist\ZeroRack-Setup.exe` via [`ZeroRackSetup.iss`](ZeroRackSetup.iss).

---

## Security & Disclaimer

- Never commit `frontend_settings.json`, `bot_progress.json`, or paste real credentials/API keys into `config.py` or `apicall.py`.
- Built for educational and personal productivity purposes; review SkillRack's Terms of Service before use.
