#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "$0")/.." && pwd)"
requested_db="${POSTGRES_DB:-}"
if [[ -f "$repo_root/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$repo_root/.env"
  set +a
fi
if [[ -n "$requested_db" ]]; then POSTGRES_DB="$requested_db"; fi

: "${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD in the environment or local .env}"
: "${ANALYTICS_DB_PASSWORD:?Set ANALYTICS_DB_PASSWORD in the environment or local .env}"
export PGHOST="${POSTGRES_HOST:-127.0.0.1}"
export PGPORT="${POSTGRES_PORT:-5432}"
export PGUSER="${POSTGRES_USER:-supplylens}"
export PGPASSWORD="$POSTGRES_PASSWORD"
export POSTGRES_DB="${POSTGRES_DB:-supplylens}"
export ANALYTICS_DB_USER="${ANALYTICS_DB_USER:-supplylens_analyst}"

if command -v psql >/dev/null 2>&1; then
  psql --dbname "$POSTGRES_DB" --set=ON_ERROR_STOP=1 \
    --file "$repo_root/infra/bootstrap_analytics_role.sql"
else
  docker compose --file "$repo_root/docker-compose.yml" exec -T \
    -e ANALYTICS_DB_USER -e ANALYTICS_DB_PASSWORD -e POSTGRES_DB -e PGPASSWORD postgres \
    psql --username "$PGUSER" --dbname "$POSTGRES_DB" --set=ON_ERROR_STOP=1 \
    --file - < "$repo_root/infra/bootstrap_analytics_role.sql"
fi
