#!/usr/bin/env bash
set -euo pipefail

# ZeroRack by GK-Builds — Arch Linux 1-Click Installer
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
VENV_DIR="$PROJECT_DIR/.venv-arch"

echo "============================================"
echo "  ZeroRack by GK-Builds - Arch Linux Setup"
echo "============================================"

if ! command -v pacman >/dev/null 2>&1; then
  echo "Error: pacman not found. This installer is for Arch Linux / Arch-based distros."
  exit 1
fi

echo "[1/4] Installing system dependencies (Python, GTK/WebKit2GTK, Firefox, geckodriver)..."
sudo pacman -S --needed --noconfirm \
  python \
  python-pip \
  python-gobject \
  gtk3 \
  webkit2gtk-4.1 \
  gobject-introspection \
  firefox \
  geckodriver

echo "[2/4] Creating Python virtual environment (.venv-arch with system-site-packages for PyGObject)..."
if [ ! -d "$VENV_DIR" ]; then
  python -m venv --system-site-packages "$VENV_DIR"
fi

"$VENV_DIR/bin/python" -m pip install --upgrade pip

echo "[3/4] Installing CPU-only PyTorch and Python dependencies..."
"$VENV_DIR/bin/pip" install --index-url https://download.pytorch.org/whl/cpu torch torchvision
"$VENV_DIR/bin/pip" install selenium Pillow easyocr numpy beautifulsoup4 pynput groq pywebview

echo "[4/4] Creating desktop app entry (~/.local/share/applications/zerorack.desktop)..."
chmod +x "$SCRIPT_DIR/run_zerorack.sh"

APP_DIR="$HOME/.local/share/applications"
mkdir -p "$APP_DIR"
cat > "$APP_DIR/zerorack.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=ZeroRack
Comment=ZeroRack by GK-Builds - SkillRack Automation
Exec=$SCRIPT_DIR/run_zerorack.sh
Path=$PROJECT_DIR
Icon=$PROJECT_DIR/zerorack.ico
Terminal=false
Categories=Development;Utility;
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi

echo ""
echo "Setup complete! Launch ZeroRack from your app launcher or run:"
echo "  $SCRIPT_DIR/run_zerorack.sh"
