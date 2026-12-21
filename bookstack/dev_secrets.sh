#!/usr/bin/env bash
set -euo pipefail

# Create (or top up) the gitignored secret env files that docker-compose.yaml
# reads: db_env.secret and dev_env.secret. Any value that isn't already
# specified is randomly generated, so this is safe to run repeatedly and a
# fresh checkout can start BookStack without hunting down a colleague's copy.
#
# OIDC login is *not* configured here; docker-compose.yaml sets it so the local
# stack always authenticates against the local oidc service.

echo "This script will:"
echo "  1. Generate any missing values in bookstack/db_env.secret"
echo "  2. Generate any missing values in bookstack/dev_env.secret"
echo ""

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DB_ENV_FILE="$SCRIPT_DIR/db_env.secret"
APP_ENV_FILE="$SCRIPT_DIR/dev_env.secret"

# The oidc service generates its dev secrets here, and both compose files bind
# mount it. Create it now so docker doesn't create it for us as root.
mkdir -p "$SCRIPT_DIR/../.dev_secrets"

rand_hex() {
    openssl rand -hex "${1:-24}" 2> /dev/null || head -c "${1:-24}" /dev/urandom | od -An -tx1 | tr -d ' \n'
}

rand_app_key() {
    local raw
    raw="$(openssl rand -base64 32 2> /dev/null || head -c 32 /dev/urandom | base64 | tr -d '\n')"
    printf 'base64:%s' "$raw"
}

value_of() { # value_of FILE KEY
    local line
    line="$(grep -E "^[[:space:]]*$2=" "$1" 2> /dev/null | tail -n1 || true)"
    printf '%s' "${line#*=}"
}

ensure() { # ensure FILE KEY [VALUE]
    local file="$1" key="$2" value="${3:-}"
    if [[ -n "$(value_of "$file" "$key")" ]]; then
        return 0
    fi
    if [[ -z "$value" ]]; then
        value="$(rand_hex 24)"
    fi
    if [[ -f "$file" ]] && grep -qE "^[[:space:]]*$key=" "$file"; then
        local tmp
        tmp="$(mktemp)"
        sed -E "s|^[[:space:]]*$key=.*\$|$key=$value|" "$file" > "$tmp"
        mv "$tmp" "$file"
    else
        printf '%s=%s\n' "$key" "$value" >> "$file"
    fi
    echo "  Set $key in $(basename "$file")"
}

# MariaDB container config
ensure "$DB_ENV_FILE" MYSQL_ROOT_PASSWORD
ensure "$DB_ENV_FILE" MYSQL_DATABASE bookstackapp
ensure "$DB_ENV_FILE" MYSQL_USER bookstack
ensure "$DB_ENV_FILE" MYSQL_PASSWORD

# BookStack app config. The DB credentials must match the ones above.
ensure "$APP_ENV_FILE" APP_KEY "$(rand_app_key)"
ensure "$APP_ENV_FILE" APP_URL http://localhost:6875
ensure "$APP_ENV_FILE" DB_HOST bookstack_db
ensure "$APP_ENV_FILE" DB_PORT 3306
ensure "$APP_ENV_FILE" DB_DATABASE "$(value_of "$DB_ENV_FILE" MYSQL_DATABASE)"
ensure "$APP_ENV_FILE" DB_USERNAME "$(value_of "$DB_ENV_FILE" MYSQL_USER)"
ensure "$APP_ENV_FILE" DB_PASSWORD "$(value_of "$DB_ENV_FILE" MYSQL_PASSWORD)"

echo ""
echo "Done! Secrets are in $(basename "$DB_ENV_FILE") and $(basename "$APP_ENV_FILE") (gitignored)."
