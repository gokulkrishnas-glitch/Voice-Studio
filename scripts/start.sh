#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -f .env ]]; then
  set -a
  source .env
  set +a
fi
studio_port="${STUDIO_PORT:-8765}"
studio_host="${STUDIO_HOST:-127.0.0.1}"
existing_pid="$(lsof -tiTCP:"$studio_port" -sTCP:LISTEN 2>/dev/null || true)"
if [[ -n "$existing_pid" ]]; then
  echo "Voice Studio is already running on port $studio_port (PID $existing_pid)."
  echo "Open that URL, or stop it with: kill $existing_pid"
  exit 0
fi
if [[ ! -x .venv/bin/python ]]; then python3 -m venv .venv; fi
if ! .venv/bin/python -c 'import fastapi, uvicorn, mutagen, miniaudio, python_multipart, numpy, lameenc' >/dev/null 2>&1; then
  .venv/bin/python -m pip install -r backend/requirements.txt
fi
if [[ ! -d frontend/node_modules ]]; then (cd frontend && npm ci); fi
(cd frontend && npm run build)
exec .venv/bin/python -m uvicorn backend.app:app --host "$studio_host" --port "$studio_port"
