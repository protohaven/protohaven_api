#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
DUMP_FILE="$REPO_ROOT/nocodb/dump.sql"
DB_CONTAINER="nocodb_db"
NOCODB_CONTAINER="nocodb_frontend"

if [[ "${1:-}" == "--check" ]]; then
  if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
    echo "Docker is not available; skipping NocoDB dev database check."
    exit 0
  fi

  if ! docker ps --format '{{.Names}}' | grep -qx "$DB_CONTAINER"; then
    echo "NocoDB dev database container ($DB_CONTAINER) is not running; skipping check."
    exit 0
  fi

  if ! docker exec "$DB_CONTAINER" pg_isready -U postgres -d root_db >/dev/null 2>&1; then
    echo "NocoDB dev database is not ready; skipping check."
    exit 0
  fi

  tmp="$(mktemp)"
  trap 'rm -f "$tmp"' EXIT
  docker exec "$DB_CONTAINER" pg_dump -U postgres -d root_db > "$tmp"

  if cmp -s "$DUMP_FILE" "$tmp"; then
    echo "NocoDB dev database matches $DUMP_FILE."
    exit 0
  fi

  echo "The NocoDB dev database differs from nocodb/dump.sql." >&2
  echo "If these changes should be preserved, run:" >&2
  echo "  protohaven_api/scripts/snapshot_dev_nocodb.sh" >&2
  echo "and include the resulting nocodb/dump.sql and nocodb/nc_data.tar changes in your commit." >&2
  echo "If these changes should not be preserved, restore the database from the snapshot before committing (see nocodb/init_or_update_nocodb.sh)." >&2
  exit 1
fi

echo "Snapshotting NocoDB uploads..."
docker run --rm --volumes-from "$NOCODB_CONTAINER" -v "$REPO_ROOT/nocodb:/backup" ubuntu tar cvf /backup/nc_data.tar /usr/app/data
echo "Snapshot complete"

echo "Snapshotting NocoDB postgres DB..."
docker exec "$DB_CONTAINER" pg_dump -U postgres -d root_db > "$DUMP_FILE"
echo "Snapshot complete"
