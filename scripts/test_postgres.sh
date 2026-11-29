#!/usr/bin/env bash
# Run the whole test suite against a throwaway PostgreSQL in Docker.
#   scripts/test_postgres.sh
set -euo pipefail
cd "$(dirname "$0")/.."
name="voice-studio-test-pg"
port="${PG_TEST_PORT:-55439}"
docker rm -f "$name" >/dev/null 2>&1 || true
docker run -d --name "$name" -e POSTGRES_USER=studio -e POSTGRES_PASSWORD=test \
  -e POSTGRES_DB=studio -p "127.0.0.1:$port:5432" postgres:17.11-alpine >/dev/null
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT
for _ in $(seq 1 60); do
  docker exec "$name" pg_isready -U studio -d studio >/dev/null 2>&1 && break
  sleep 1
done
sleep 1
export STUDIO_DATABASE_URL="postgresql://studio:test@127.0.0.1:$port/studio"
# "auto" gives every test directory its own schema, migrated on first use.
STUDIO_DATABASE_SCHEMA=auto .venv/bin/python -m unittest discover -s tests "$@"
