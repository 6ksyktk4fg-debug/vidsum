FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ARG DENO_VERSION=latest
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg curl unzip ca-certificates && rm -rf /var/lib/apt/lists/*
# Deno : archive selon l'architecture (x86_64 ou aarch64 ; les autres échouent ici).
RUN ARCH=$(uname -m) \
    && case "$ARCH" in x86_64|aarch64) ;; *) echo "Architecture non supportée: $ARCH" >&2; exit 1;; esac \
    && if [ $DENO_VERSION = latest ]; then URL=https://github.com/denoland/deno/releases/latest/download/deno-$ARCH-unknown-linux-gnu.zip; else URL=https://github.com/denoland/deno/releases/download/$DENO_VERSION/deno-$ARCH-unknown-linux-gnu.zip; fi \
    && curl -fsSL -o /tmp/deno.zip $URL && unzip -o /tmp/deno.zip -d /usr/local/bin && chmod +x /usr/local/bin/deno && rm -f /tmp/deno.zip && deno --version
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip install --no-cache-dir -U 'yt-dlp[default]'
COPY . .
RUN python scripts/make_icons.py && mkdir -p /data /tmp/whisper \
    && useradd -r -u 10001 -m vidsum && chown -R vidsum:vidsum /data /tmp/whisper
USER vidsum
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD curl -fsS http://127.0.0.1:8080/health || exit 1
CMD exec uvicorn app.main:app --host 0.0.0.0 --port 8080 --proxy-headers --forwarded-allow-ips '*'