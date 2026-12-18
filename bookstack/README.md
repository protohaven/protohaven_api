# Theme

The Protohaven BookStack theme lives in [`theme/`](./theme) and is mounted into
the BookStack container at `/config/www/themes/protohaven` (see
docker-compose.yaml), enabled with the `APP_THEME=protohaven` env var.

* `functions.php` is the entrypoint BookStack loads; it pulls in the rest.
* `approvals.php` implements the wiki page approval process:
  * Approvals are granted by "Wiki Approver" role members commenting
    `Approve #<revision>` (or `Approve #forever`) on a page; `Reject #<revision>`
    resets the approvals for that revision.
  * Only pages with a `maint_*` tag (1 approval needed) or whose URL matches
    `PAGE_APPROVAL_REGEXP` (default `/tools\/*/`, 2 approvals) are enrolled.
  * Navigating to a page (`/books/<book>/page/<page>`) shows the **most recent
    approved revision** of that page. If newer revisions exist, a small banner
    links to the latest revision (`/books/<book>/page/<page>?latest=1`), which is
    where review comments (and thus approvals) are made.
  * Pages without any approved revision simply show their latest revision.
  * See https://wiki.protohaven.org/approvals for pages awaiting approval.
* `run_tests.php` runs the theme's PHP unit tests outside of BookStack
  (`php bookstack/theme/run_tests.php`, also run by pre-commit).

## Custom HTML head content

The contents of [`custom_head_content.html`](./custom_head_content.html) must be
also pasted into BookStack's admin settings (*Settings > Customization > Custom
HTML head content*), which is where BookStack reads it from. Approval banners
are rendered server-side by the theme, so the head content no longer contains
any approval-related JavaScript - if an older version of this file (with the
`/approvals/...` fetch script) is still in the admin setting, replace it with
this file's contents.

# Backups

Backups are handled via protohaven_api.cli command `backup_wiki`, run periodically via Cronicle (at https://cron.protohaven.org)

Backups are stored in the [Bookstack Backups](https://drive.google.com/drive/u/0/folders/1KMIh7uVgJvi0_C1wSizMAADFNAYGYNwW) folder of the Operations shared google drive.

Every backup is two gzipped files - one for the DB and one for file assets.

# Restoring backup

From a brand new install (with the appropriate indicated lines commented out in docker-compose.yaml):

```shell
# Just start the DB server, don't init the bookstack main server yet
docker compose up bookstack_db

# In a different terminal on the host machine, copy the backup into the mounted volume
mv /path/to/db_backup.sql.gz ./bookstack_db_data/db_backup.sql.gz

# Extract the file from the archive
gzip -d ./bookstack_db_data/db_backup.sql.gz

# Execute the restore command via docker exec so it runs in the container
docker exec -i --tty bookstack_db /bin/bash -c "mysql -u bookstack -p$DB_PASSWORD bookstackapp < /config/db_backup.sql"

# Ctrl+C to stop the DB server, then start the whole shebang
docker compose up

# There's now a `bookstack_app_data` directory. Let's decompress outside the container and move stuff in.
mv /path/to/files_backup.tar.gz /tmp/files_backup.tar.gz
tar -xvf /tmp/files_backup.tar.gz

# This should have created a /tmp/config folder. This gets mounted as /config in the container, so
# we just need to move everything inside that folder into the volume.
cp -rT /tmp/config/* ./bookstack_app_data/

```
