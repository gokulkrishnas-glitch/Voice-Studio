# Voice Studio: one container serves the API and the built React frontend.
# Builds on amd64 and arm64 (Oracle Ampere) without a compiler.

FROM node:22.11.0-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12.9-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    STUDIO_DATA_DIR=/data \
    STUDIO_HOST=0.0.0.0 \
    STUDIO_PORT=8765
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt
COPY backend/ backend/
COPY assets/ assets/
COPY fixtures/ fixtures/
COPY scripts/ scripts/
COPY --from=frontend /app/frontend/dist frontend/dist
RUN useradd --uid 10001 --create-home studio \
    && mkdir -p /data /backups \
    && chown studio:studio /data /backups
USER studio
EXPOSE 8765
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('STUDIO_PORT','8765'), timeout=4)"
# One process only: the render worker and SQLite lock assume a single server
# per data directory.
CMD ["sh", "-c", "exec uvicorn backend.app:app --host \"$STUDIO_HOST\" --port \"$STUDIO_PORT\" --workers 1"]
