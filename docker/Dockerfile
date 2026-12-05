FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYWEBVIEW_GUI=gtk \
    CUDA_VISIBLE_DEVICES="" \
    NVIDIA_VISIBLE_DEVICES=""

# System dependencies: Python, GTK/WebKit2GTK (pywebview), Firefox ESR, OpenCV/Torch libs
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    python3-pip \
    python3-venv \
    python3-gi \
    gir1.2-gtk-3.0 \
    gir1.2-webkit2-4.1 \
    firefox-esr \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    wget \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install geckodriver for fast Firefox WebDriver startup
RUN GECKO_VER=v0.35.0 && \
    wget -q "https://github.com/mozilla/geckodriver/releases/download/${GECKO_VER}/geckodriver-${GECKO_VER}-linux64.tar.gz" -O /tmp/gecko.tar.gz && \
    tar -xzf /tmp/gecko.tar.gz -C /usr/local/bin && \
    chmod +x /usr/local/bin/geckodriver && \
    rm -f /tmp/gecko.tar.gz

WORKDIR /app

# Use --system-site-packages so Debian's python3-gi (PyGObject) works inside the venv
RUN python3 -m venv --system-site-packages /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch torchvision && \
    pip install --no-cache-dir selenium Pillow easyocr numpy beautifulsoup4 pynput groq pywebview

COPY . /app

CMD ["python3", "frontend.py"]
