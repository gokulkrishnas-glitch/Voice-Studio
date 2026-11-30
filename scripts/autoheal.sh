#!/usr/bin/env bash
# Keep the live alpha URL working on this machine. Run by launchd every 2 min
# (scripts/autoheal_install.sh). Quiet when healthy; heals a dead tunnel.
#
# * Docker not running        -> start Docker Desktop, try next round
# * this machine offline      -> do nothing (no point replacing the tunnel)
# * site answers 200          -> do nothing
# * still down after 20 s     -> scripts/quick_url.sh (new tunnel if needed),
#                                save the URL to LIVE_URL.txt, notify if it changed
# * unplugged and < 20 %      -> one notification (the site stops at 0 %)
#
# A MacBook still sleeps when its lid closes, which stops this job and kills
# the tunnel. To serve with the lid closed: sudo pmset -a disablesleep 1
# (undo: sudo pmset -a disablesleep 0); keep the Mac plugged in.
set -uo pipefail
cd "$(dirname "$0")/.."
export PATH="/usr/local/bin:/opt/homebrew/bin:/Applications/Docker.app/Contents/Resources/bin:/usr/bin:/bin:/usr/sbin:/sbin"
log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }
[[ -f .env.live ]] || { log "no .env.live; nothing to keep alive"; exit 0; }

# The live stack must be managed from one folder only (the one named in
# STUDIO_LIVE_DIR inside .env.live); a second copy would fight over it.
owner="$(grep -E '^STUDIO_LIVE_DIR=' .env.live 2>/dev/null | cut -d= -f2-)"
if [[ -n "$owner" && "$(cd "$owner" 2>/dev/null && pwd -P)" != "$(pwd -P)" ]]; then
  echo "This live site is managed from $owner, not $(pwd). Run the script there."
  exit 1
fi

# With sleep disabled the Mac serves with the lid closed until the battery is
# empty. Warn once per discharge when it drops below 20 %.
battery="$(pmset -g batt 2>/dev/null)"
if [[ "$battery" == *"discharging"* ]]; then
  pct="$(echo "$battery" | grep -oE '[0-9]+%' | head -1 | tr -d '%')"
  if [[ -n "$pct" && "$pct" -lt 20 && ! -f /tmp/voicestudio-lowbattery ]]; then
    touch /tmp/voicestudio-lowbattery
    log "battery at ${pct}% and unplugged; the live site stops when it runs out"
    osascript -e "display notification \"Plug in: the live site stops when the battery runs out.\" with title \"Voice Studio · battery ${pct}%\"" >/dev/null 2>&1 || true
  fi
else
  rm -f /tmp/voicestudio-lowbattery
fi

if ! perl -e 'alarm 15; exec @ARGV' docker info >/dev/null 2>&1; then
  log "Docker is not running; starting Docker Desktop"
  open -ga Docker
  exit 0
fi
curl -s --max-time 8 -o /dev/null https://www.cloudflare.com/cdn-cgi/trace || { log "offline; waiting"; exit 0; }

url="$(grep -E '^MAIL_STUDIO_URL=' .env.live | cut -d= -f2-)"
healthy() {
  [[ -n "$url" ]] || return 1
  [[ "$(curl -s --max-time 10 --doh-url https://1.1.1.1/dns-query -o /dev/null -w '%{http_code}' "$url/api/health" || true)" == "200" ]]
}
healthy && exit 0
sleep 20
healthy && exit 0

log "site down at ${url:-<none>}; healing"
if new="$(QUICK_URL_NO_BUILD=1 scripts/quick_url.sh 2>&1 | tail -1)" && [[ "$new" == https://* ]]; then
  log "healthy at $new"
  if [[ "$new" != "$url" ]]; then
    osascript -e "display notification \"$new\" with title \"Voice Studio has a new URL\" subtitle \"Saved in LIVE_URL.txt\"" >/dev/null 2>&1 || true
  fi
else
  log "heal failed: $new"
  exit 1
fi
