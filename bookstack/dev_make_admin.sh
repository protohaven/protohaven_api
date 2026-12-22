#!/usr/bin/env bash
set -euo pipefail

# Grant the BookStack "Admin" role to the dev Neon account that signs in through
# the local OIDC service, so you can manage roles, users and settings in the dev
# wiki. BookStack's role sync deliberately leaves Admin alone, so this is a
# one-time-per-user manual step (also fine to re-run).
#
# Usage: ./dev_make_admin.sh [NEON_ID]
# Defaults to $NEON_DEV_ACCOUNT_ID, or NEON_DEV_ACCOUNT_ID from ../.env.default.

echo "This script will:"
echo "  1. Find the BookStack user linked to the dev Neon account"
echo "  2. Give that user the BookStack Admin role"
echo ""

echo "Make sure you've logged into BookStack through OIDC at least once first,"
echo "otherwise the user won't exist yet."
echo ""

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONTAINER="${BOOKSTACK_DB_CONTAINER:-bookstack_db}"

NEON_ID="${1:-${NEON_DEV_ACCOUNT_ID:-}}"
if [[ -z "$NEON_ID" ]]; then
    # Same default the API and OIDC service use
    NEON_ID="$(grep -E '^NEON_DEV_ACCOUNT_ID=' "$SCRIPT_DIR/../.env.default" | tail -n1 | cut -d= -f2-)"
fi
if [[ -z "$NEON_ID" ]]; then
    echo "Error: no Neon account ID given and NEON_DEV_ACCOUNT_ID is unset."
    exit 1
fi
echo "Using dev Neon account $NEON_ID"
echo ""

# BookStack runs its own mariadb container; use the credentials it was given.
docker exec "$CONTAINER" sh -c "
  mariadb -u\"\$MYSQL_USER\" -p\"\$MYSQL_PASSWORD\" \"\$MYSQL_DATABASE\" <<SQL
INSERT INTO role_user (user_id, role_id)
  SELECT u.id, r.id FROM users u, roles r
  WHERE u.external_auth_id = '$NEON_ID' AND r.display_name = 'Admin'
    AND NOT EXISTS (
      SELECT 1 FROM role_user ru WHERE ru.user_id = u.id AND ru.role_id = r.id
    );
SELECT u.email, r.display_name AS role
  FROM role_user ru
  JOIN users u ON u.id = ru.user_id
  JOIN roles r ON r.id = ru.role_id
  WHERE u.external_auth_id = '$NEON_ID';
SQL
"

echo ""
echo "Done! BookStack roles for Neon account $NEON_ID are listed above."
