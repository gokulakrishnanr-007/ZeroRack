# ZeroRack on Arch Linux (GK-Builds)

Native Arch Linux setup (does not modify any Windows files or existing project files).

## 1-Command Install

```bash
chmod +x arch/install_arch.sh arch/run_zerorack.sh
./arch/install_arch.sh
```

What this installs:
- **System packages (`pacman`)**: `python`, `python-pip`, `python-gobject`, `gtk3`, `webkit2gtk-4.1`, `gobject-introspection`, `firefox`, `geckodriver`
- **Virtual environment (`.venv-arch`)**: CPU-only `torch` / `torchvision` + `selenium`, `easyocr`, `pywebview`, `groq`, `pynput`, `beautifulsoup4`, `Pillow`, `numpy`
- **App Launcher shortcut**: `~/.local/share/applications/zerorack.desktop`

## Run

Launch **ZeroRack** from your desktop application menu, or run:

```bash
./arch/run_zerorack.sh
```

> **Wayland note:** Global `F8` / `1`–`9` hotkeys via `pynput` work best under X11/XWayland (`GDK_BACKEND=x11 ./arch/run_zerorack.sh`). You can always use the Mini Bar buttons directly on Wayland.
