#!/usr/bin/env bash
set -euo pipefail

# (Re)initialize the BookStack dev stack from the snapshots written by
# ./snapshot_bookstack.sh (bookstack/db_backup.sql.gz and
# bookstack/files_backup.tar.gz).
#
# See also README.md > Restoring backup, which describes the same restore done
# by hand (e.g. for production backups downloaded from Google Drive).

echo "This script will:"
echo "  1. Stop the BookStack containers (if running) and delete any existing BookStack data"
echo "  2. Load dev/snapshotted data (db_backup.sql.gz and files_backup.tar.gz in this directory)"
echo "  3. Launch BookStack as docker containers."
echo ""

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMPOSE_FILE="$SCRIPT_DIR/docker-compose.yaml"
APP_DATA_DIR="$SCRIPT_DIR/bookstack_app_data"
DB_DATA_DIR="$SCRIPT_DIR/bookstack_db_data"
FILES_BACKUP="$SCRIPT_DIR/files_backup.tar.gz"
HEAD_CONTENT_FILE="$SCRIPT_DIR/custom_head_content.html"
DB_CONTAINER="bookstack_db"
DOCKER_NETWORK="protohaven_api_default"

if ! command -v docker &> /dev/null; then
    echo "Error: 'docker' command not found. Please install Docker."
    exit 1
fi

if ! docker compose version &> /dev/null; then
    echo "Error: 'docker compose' command not found. Please install Docker Compose."
    exit 1
fi

# db_backup.sql.gz is what snapshot_bookstack.sh (and the prod backup_wiki CLI
# command) produce; a plain db_backup.sql is also accepted.
if [[ -f "$SCRIPT_DIR/db_backup.sql.gz" ]]; then
    DB_BACKUP="$SCRIPT_DIR/db_backup.sql.gz"
elif [[ -f "$SCRIPT_DIR/db_backup.sql" ]]; then
    DB_BACKUP="$SCRIPT_DIR/db_backup.sql"
else
    echo "Error: no db_backup.sql.gz (or db_backup.sql) found in $SCRIPT_DIR"
    echo "Copy a backup in, or run ./snapshot_bookstack.sh against a running"
    echo "BookStack dev stack to create one."
    exit 1
fi

if [[ ! -f "$FILES_BACKUP" ]]; then
    echo "Error: no files_backup.tar.gz found in $SCRIPT_DIR"
    echo "Copy a backup in, or run ./snapshot_bookstack.sh against a running"
    echo "BookStack dev stack to create one."
    exit 1
fi

# Both of these are gitignored because they hold secrets. The DB credentials in
# db_env.secret double as the BookStack app's DB credentials in dev_env.secret.
# dev_secrets.sh generates any that are missing (randomly) so a fresh checkout
# can be brought up without asking a colleague for their copies.
if [[ ! -f "$SCRIPT_DIR/db_env.secret" || ! -f "$SCRIPT_DIR/dev_env.secret" ]]; then
    echo " ====== Generating missing secret files with ./dev_secrets.sh... ====== "
    "$SCRIPT_DIR/dev_secrets.sh"
fi

if ! grep -qE '^[[:space:]]*(export[[:space:]]+)?MYSQL_USER=' "$SCRIPT_DIR/db_env.secret"; then
    echo "Error: MYSQL_USER is not set in $SCRIPT_DIR/db_env.secret."
    echo "MYSQL_USER, MYSQL_PASSWORD and MYSQL_DATABASE are needed to both create"
    echo "the BookStack database and to load the dump into it."
    exit 1
fi

read -r -p "Proceed? Enter to continue, Ctrl+C to cancel:"

HDR=" ====== "

# docker-compose.yaml puts the bookstack services behind the 'protohaven'
# (theme-applied) and 'no_plugin' (initial setup) profiles. The two bookstack
# services share the container name 'bookstack', so only one profile can be
# enabled at a time - hence the separate up/down helpers.
compose() {
    docker compose -f "$COMPOSE_FILE" --profile protohaven "$@"
}

compose_down() {
    docker compose -f "$COMPOSE_FILE" --profile protohaven down --remove-orphans
    docker compose -f "$COMPOSE_FILE" --profile no_plugin down --remove-orphans
}

# The stack joins this external network, which is normally created by the root
# compose.yaml. Create it here so BookStack can be brought up on its own.
if ! docker network inspect "$DOCKER_NETWORK" &> /dev/null; then
    echo -e "$HDR Creating missing docker network $DOCKER_NETWORK... $HDR"
    docker network create "$DOCKER_NETWORK" > /dev/null
fi

# If you already have a running instance of BookStack and wish to re-initialize,
# first we must stop the containers and delete the data. This also removes
# containers started under the 'no_plugin' profile (e.g. bookstack_initial_setup).
echo -e "$HDR Stopping any existing BookStack instance and deleting data (if any)... $HDR"
compose_down
rm -rf "$APP_DATA_DIR" "$DB_DATA_DIR"

# Start and load the database dump before BookStack has a chance to migrate itself
# into an empty DB:
echo -e "$HDR Starting MariaDB... $HDR"
compose up -d bookstack_db

wait_for_db() {
    local deadline=$((SECONDS + 180))
    while (( SECONDS < deadline )); do
        if docker exec "$DB_CONTAINER" sh -c \
            'mariadb -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" -e "SELECT 1"' &> /dev/null; then
            return 0
        fi
        sleep 2
    done
    return 1
}

if ! wait_for_db; then
    echo "Error: MariaDB did not become ready in time. Check 'docker logs $DB_CONTAINER'."
    exit 1
fi

# Runs the SQL on stdin against the BookStack database. The MariaDB credentials
# are expanded inside the container, where db_env.secret's MYSQL_USER,
# MYSQL_PASSWORD and MYSQL_DATABASE are part of the environment.
db_exec() {
    docker exec -i "$DB_CONTAINER" sh -c \
        'exec mariadb -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "${MYSQL_DATABASE:-bookstackapp}"'
}

echo -e "$HDR Loading database data from $(basename "$DB_BACKUP")... $HDR"
if [[ "$DB_BACKUP" == *.gz ]]; then
    gzip -dc "$DB_BACKUP"
else
    cat "$DB_BACKUP"
fi | db_exec

# BookStack stores *Settings > Customization > Custom HTML head content* in the
# `settings` table; apply bookstack/custom_head_content.html so a freshly
# initialized wiki is styled like production without clicking through the admin
# UI. This runs before BookStack starts, so there's no cache to invalidate.
if [[ -f "$HEAD_CONTENT_FILE" ]]; then
    echo -e "$HDR Applying custom HTML head content... $HDR"
    {
        printf "DELETE FROM settings WHERE setting_key = 'app-custom-head';\n"
        printf "INSERT INTO settings (setting_key, value, type, created_at, updated_at)"
        printf " VALUES ('app-custom-head', '"
        sed -e 's/\\/\\\\/g' -e "s/'/\\\\'/g" "$HEAD_CONTENT_FILE"
        printf "', 'string', NOW(), NOW());\n"
    } | db_exec
fi

# Load the files into the app volume before BookStack inits it. A production
# backup tars absolute /config/www paths (stored as config/www/...) while
# snapshot_bookstack.sh tars relative www paths, so strip /config when we see it.
echo -e "$HDR Unpacking files_backup.tar.gz... $HDR"
mkdir -p "$APP_DATA_DIR"
first_entry="$(tar -tzf "$FILES_BACKUP" | head -n1)" || true
if [[ "$first_entry" == config/* || "$first_entry" == /config/* ]]; then
    echo "Detected production-style backup (paths under /config); stripping /config prefix."
    tar -xzf "$FILES_BACKUP" -C "$APP_DATA_DIR" --strip-components=1 \
        --exclude='config/www/.env' \
        --exclude='config/www/framework' \
        --exclude='config/www/themes'
else
    tar -xzf "$FILES_BACKUP" -C "$APP_DATA_DIR" \
        --exclude='www/.env' \
        --exclude='www/framework' \
        --exclude='www/themes'
fi

echo -e "$HDR Starting BookStack... $HDR"
compose up -d

echo ""
echo ""
echo "Done! Browse to http://localhost:6875 once BookStack has finished starting up"
echo "(watch progress with 'docker logs -f bookstack')."
echo ""
echo "Notes:"
echo "- Users, passwords and page content come from the restored snapshot. If you need"
echo "  a basic-auth admin user, see the comments in docker-compose.yaml about the"
echo "  'no_plugin' profile."
echo "- The Protohaven theme is bind-mounted from ./theme, so theme changes show up"
echo "  after a restart ('docker restart bookstack' or 'docker compose watch')."
