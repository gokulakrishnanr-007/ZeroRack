# ZeroRack Docker Setup (Linux / Arch Linux)

Runs ZeroRack + Firefox + EasyOCR inside an isolated container and displays the UI on your host screen via X11/XWayland.

## Prerequisites (Host)

1. Install Docker & Docker Compose (`sudo pacman -S docker docker-compose` on Arch, and `sudo systemctl enable --now docker`).
2. Allow local Docker containers to access your X11/XWayland display:
   ```bash
   xhost +local:docker
   ```

## Build & Run

From the project root (`ZeroRack` folder):

```bash
docker compose -f docker/compose.yml up --build
```

Subsequent runs:

```bash
xhost +local:docker
docker compose -f docker/compose.yml up
```

## Notes
- `zerorack_easyocr` volume caches EasyOCR's ~98 MB models across container restarts.
- If you see a GTK/display error, confirm `$DISPLAY` is set (`echo $DISPLAY`) and you ran `xhost +local:docker`.
