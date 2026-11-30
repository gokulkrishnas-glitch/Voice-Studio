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

# The live stack must be managed from one folder only (the one named in
# STUDIO_LIVE_DIR inside .env.live); a second copy would fight over it.
owner="$(grep -E '^STUDIO_LIVE_DIR=' .env.live 2>/dev/null | cut -d= -f2-)"
if [[ -n "$owner" && "$(cd "$owner" 2>/dev/null && pwd -P)" != "$(pwd -P)" ]]; then
  echo "This live site is managed from $owner, not $(pwd). Run the script there."
  exit 1
fi
export COMPOSE_PROJECT_NAME=voicestudio-live
export COMPOSE_FILE="docker-compose.yml:deploy/quick-tunnel.yml"
export COMPOSE_ENV_FILES=.env.live

if [[ "${1:-}" == "stop" ]]; then
  docker compose stop
  exit 0
fi

tunnel_url() {
  docker compose logs quick-tunnel 2>&1 | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1 || true
}
# Check through public DNS-over-HTTPS: asking the system resolver for a brand
# new hostname before Cloudflare publishes it makes the OS cache "not found".
check() { curl -s --max-time 10 --doh-url https://1.1.1.1/dns-query "$@"; }
reachable() {  # any HTTP answer through Cloudflare means the tunnel is alive
  local code
  code="$(check -o /dev/null -w '%{http_code}' "$1/api/health" || true)"
  [[ "$code" != "000" && "$code" != "530" && "$code" != "502" ]]
}
wait_for_url() {
  url=""
  for _ in $(seq 1 60); do
    url="$(tunnel_url)"
    [[ -n "$url" ]] && return 0
    sleep 2
  done
  echo "The tunnel did not report a URL. See: docker compose logs quick-tunnel"; exit 1
}

if [[ -n "${QUICK_URL_NO_BUILD:-}" ]]; then
  docker compose up -d >/dev/null 2>&1
else
  docker compose up -d --build >/dev/null 2>&1
fi
wait_for_url
# A quick tunnel that lost its connection for long (sleep, network drop) is
# deleted by Cloudflare and never comes back: replace it with a fresh one.
if ! reachable "$url"; then
  docker compose up -d --no-deps --force-recreate quick-tunnel >/dev/null 2>&1
  wait_for_url
fi
host="${url#https://}"

current="$(grep -E '^STUDIO_PUBLIC_HOSTNAME=' .env.live | cut -d= -f2- || true)"
if [[ "$current" != "$host" ]]; then
  sed -i.bak -e "s|^STUDIO_PUBLIC_HOSTNAME=.*|STUDIO_PUBLIC_HOSTNAME=$host|" \
             -e "s|^MAIL_STUDIO_URL=.*|MAIL_STUDIO_URL=$url|" .env.live && rm -f .env.live.bak
  docker compose up -d --no-deps studio >/dev/null 2>&1
fi
for _ in $(seq 1 60); do
  [[ "$(check "$url/api/health" || true)" == *'"ok"'* ]] && break
  sleep 2
done
echo "$url" > LIVE_URL.txt
echo "$url"
