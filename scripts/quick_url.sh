#!/usr/bin/env bash
# Start (or refresh) the live alpha stack on this machine and print its public URL.
#
#   scripts/quick_url.sh            # start / refresh, print the URL
#   scripts/quick_url.sh stop       # stop the live stack (data is kept)
#
# Uses .env.live (git-ignored; copy .env.example and set POSTGRES_PASSWORD,
# STUDIO_SECURE_COOKIE=1, STUDIO_SIGNUP_DOMAINS, STUDIO_ENV_FILE=.env.live,
# STUDIO_ADMIN_PORT=8796). A Cloudflare quick tunnel gets a new random URL each
# time it starts, so this script writes the current hostname into .env.live and
# restarts the studio when it changed. Works while this machine is on and awake.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env.live ]] || { echo "Create .env.live first (see comments in this script)."; exit 1; }
export COMPOSE_PROJECT_NAME=voicestudio-live
export COMPOSE_FILE="docker-compose.yml:deploy/quick-tunnel.yml"
export COMPOSE_ENV_FILES=.env.live

if [[ "${1:-}" == "stop" ]]; then
  docker compose stop
  exit 0
fi

docker compose up -d --build >/dev/null 2>&1
url=""
for _ in $(seq 1 60); do
  url="$(docker compose logs quick-tunnel 2>&1 | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1 || true)"
  [[ -n "$url" ]] && break
  sleep 2
done
[[ -n "$url" ]] || { echo "The tunnel did not report a URL. See: docker compose logs quick-tunnel"; exit 1; }
host="${url#https://}"

current="$(grep -E '^STUDIO_PUBLIC_HOSTNAME=' .env.live | cut -d= -f2- || true)"
if [[ "$current" != "$host" ]]; then
  sed -i.bak -e "s|^STUDIO_PUBLIC_HOSTNAME=.*|STUDIO_PUBLIC_HOSTNAME=$host|" \
             -e "s|^MAIL_STUDIO_URL=.*|MAIL_STUDIO_URL=$url|" .env.live && rm -f .env.live.bak
  docker compose up -d --no-deps studio >/dev/null 2>&1
fi
for _ in $(seq 1 60); do
  [[ "$(curl -s --max-time 10 "$url/api/health" || true)" == *'"ok"'* ]] && break
  sleep 2
done
echo "$url"
