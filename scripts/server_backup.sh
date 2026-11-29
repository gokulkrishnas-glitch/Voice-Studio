#!/usr/bin/env bash
# Nightly server backup: PostgreSQL dump + media archive into ./backups/.
# Run from anywhere: scripts/server_backup.sh   (cron example in docs/deployment.md)
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
stamp="$(date +%Y%m%d-%H%M%S)"
dump="backups/db-$stamp.dump"
docker compose exec -T postgres pg_dump -U studio -d studio --format=custom > "$dump.part"
mv "$dump.part" "$dump"
echo "$dump ($(du -h "$dump" | cut -f1))"
docker compose exec -T studio python scripts/backup.py --keep 14
# Keep the newest 14 database dumps.
ls -1t backups/db-*.dump 2>/dev/null | tail -n +15 | while read -r old; do rm -f -- "$old"; done
