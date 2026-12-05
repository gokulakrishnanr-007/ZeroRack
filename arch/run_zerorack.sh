#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
VENV_PY="$PROJECT_DIR/.venv-arch/bin/python"

if [ ! -x "$VENV_PY" ]; then
  echo "ZeroRack Arch environment not found. Run: $SCRIPT_DIR/install_arch.sh"
  exit 1
fi

cd "$PROJECT_DIR"
export PYWEBVIEW_GUI="${PYWEBVIEW_GUI:-gtk}"
export CUDA_VISIBLE_DEVICES=""
export NVIDIA_VISIBLE_DEVICES=""

# Note: If running on Wayland and F8 / 1-9 global hotkeys don't trigger outside the window,
# launch with XWayland: GDK_BACKEND=x11 ./arch/run_zerorack.sh
exec "$VENV_PY" "$PROJECT_DIR/frontend.py" "$@"
