# Theme

The Protohaven BookStack theme lives in [`theme/`](./theme) and is mounted into
the BookStack container at `/config/www/themes/protohaven` (see
docker-compose.yaml), enabled with the `APP_THEME=protohaven` env var.

* `functions.php` is the entrypoint BookStack loads; it pulls in the rest.
* `approvals.php` implements the wiki page approval process:
  * Approvals are granted by "Wiki Approver" role members. Members with that role
    get an **Approval Actions** drop-down menu on every enrolled page with
    **Approve** (approve the latest revision), **Approve All** (approve all
    current and future revisions) and **Unapprove** (remove their own approval
    comments) buttons. The menu creates/deletes the approval comments on the
    approver's behalf, so the data format below is unchanged.
  * Approval comments remain plain page comments in the form
    `Approve #<revision>` (or `Approve #forever`; `Reject #<revision>` resets the
    approvals for that revision), so they can still be written by hand.
  * Approve/Approve All act on the page's latest revision (the one needing
    approval). Unapprove acts on the revision the viewer is currently looking at
    (the approved revision when an older one is displayed, otherwise the latest)
    and removes only the approver's own `Approve`/`Reject` comments for that
    revision, plus their `Approve #forever` comment when that is what's approving
    it. Approval comments for other revisions and discussion comments are left
    alone, and nobody else's comments are ever deleted.
  * Only pages with a `maint_*` tag (1 approval needed) or whose URL matches
    `PAGE_APPROVAL_REGEXP` (default `/tools\/*/`, 2 approvals) are enrolled.
  * Navigating to a page (`/books/<book>/page/<page>`) shows the **most recent
    approved revision** of that page. If newer revisions exist, a small banner
    links to the latest revision (`/books/<book>/page/<page>?latest=1`), which is
    where review comments (and thus approvals) are made.
  * Pages without any approved revision simply show their latest revision.
  * Approvers see a persistent banner below the header with the number of pages
    awaiting approval, the number of pages they've helped approve, and a link to
    `/approvals` (`approvals_banner.blade.php`, rendered after
    `layouts.parts.header`). An **X** on the right of that banner hides it for 14
    days (remembered in `localStorage`) before it shows up again, and pops a
    toast at the bottom of the page saying so. The toast offers **Hide forever on
    this device**, which stores a permanent flag instead and swaps the toast for
    a confirmation with an **Undo** that brings the banner straight back. Their
    **Approval Actions** menu is rendered inside
    the pending-approval banner above the page content rather than beside it.
    Approvers also get an **Approvals** entry in the top
    navbar next to Shelves/Books/Settings (`approvals_nav_link.blade.php`,
    rendered after `layouts.parts.header-links`); nobody else sees it.
  * `/approvals` (`approvals.blade.php`) lists pages awaiting approval using
    BookStack's list styling, split into **Pages you created, edited, or approved**
    and **Other pages needing approval**. Both sections are always shown and fall
    back to a "No documents." placeholder when empty. Below them, **Past
    Approvals** lists every page the logged-in user has approved (any revision,
    including pages that are now fully approved), with the revision they
    approved, when, and whether the page still needs approval. Each row links the
    page title across the full width of the row, with the book/chapter, revision
    state, approval counts and tags beneath it. The data behind it is cached for
    60s and invalidated whenever an approval action is taken.
  * All users get a "Hide approval comments" checkbox (checked by default,
    remembered in `localStorage`) above the comments list, injected by
    `approvals_comments_toggle.blade.php` before `comments.comments`. It only
    hides comments matching the approval command syntax.
  * Approval actions POST to `/approvals/<book-slug>/<page-slug>` (requires the
    Wiki Approver role and a CSRF token) and redirect back to the page. Approvers
    don't need BookStack's general comment-create permission to use them.
  * The cached /approvals data is also invalidated whenever pages, revisions or
    comments change (via the `ACTIVITY_LOGGED` theme event), so hand-written
    approval comments and page edits show up right away.
  * See https://wiki.protohaven.org/approvals for pages awaiting approval.
  * The instructor dashboard (`/instructor`) shows a reminder callout when the
    clearance docs or tool tutorials covering an instructor's class and private
    instruction clearances are missing, duplicated or awaiting approval, linking
    to `/approvals`. See `protohaven_api/automation/instructor_docs.py`.
  * The "Wiki Approver" BookStack role is synced from Neon at login
    (`oidc_roles.php`): it's granted to the Instructor, Shop Tech Lead,
    Education Lead, Maintenance Crew, Board Member and Staff Neon roles, and is
    never auto-revoked (so past approvals stay valid).
* `change_navbar.blade.php` adds a floating navbar to BookStack's revision
  "changes" view
  (`/books/<book>/page/<page>/revision/<n>/changes`), which otherwise offers no
  way to move between the changes or to tell how many there are:
  * A change is a contiguous run of the diff's inserted (`<ins>`) and removed
    (`<del>`) text, so a replaced word or phrase counts as a single change and
    changes in different paragraphs/list items are separate.
  * The navbar shows the index of the change currently being viewed alongside
    the total number of changes, kept up to date as the page is scrolled.
  * The previous/next buttons scroll the neighbouring change into view and
    flash it. They're disabled at the first/last change.
  * It floats at the bottom centre of the page, clear of BookStack's "back to
    top" flyout button in the bottom-right corner.
  * It is only rendered on the changes view (`changeNavIsChangesRequest()` in
    `change_navbar.php`), and stays hidden if a revision has no diff.
* `tool_tags.blade.php` / `tool_tags.php` add two tabs next to **Page Tags**
  in the page edit sidebar (the editor toolbox) so the tags used by Protohaven
  automation can be edited without hand-writing key/value rows:
  * **Maintenance Automation** edits the `maint_*` tags consumed by
    `protohaven_api/automation/maintenance` (`maint_task`, `maint_level`,
    `maint_asana_section`, `maint_freq_days`, `maint_ref`):
    * `maint_ref` is an auto-generated random 12-character hex hash, created as
      soon as any other maintenance field is filled in, with buttons to
      regenerate it (starts a new Asana task) or clear the whole config.
    * `maint_level` is a dropdown of the Asana tag keys from
      `asana/shop_and_maintenance_tasks/tags` (excluding `tool_report`).
    * `maint_asana_section` is a dropdown of the sections in the Asana
      shop/maintenance project.
    * `maint_freq_days` only accepts digits and clamps values below 1 on blur.
    * A status line warns about missing required tags, and notes that any
      `maint_*` tag enrolls the page in approvals (1 approval, see
      `approvals.php`).
  * The tab icons are `spanner` (built in) for **Maintenance Automation** and
    the theme's custom `icons/tools.svg` (crossed hammer and screwdriver) for
    **Tool Association**, rather than BookStack's `link` icon.
  * **Tool Association** sets `tool_code` tags using a filterable multi-select
    list of tools loaded from Airtable. Selected tools are shown as removable
    chips; codes no longer in Airtable are kept and flagged as unknown. These
    tags tell maintenance scheduling which tools a task covers, so tasks can be
    matched against the clearances and area leads of the on-duty techs.
  * The **Maintenance Automation** tab is hidden unless the page being edited
    belongs to one of the maintenance books (`bookstack/maintenance/books`;
    passed to the theme as `books` from `/wiki/maintenance_options`). The tab
    stays hidden when the page is in another book, when creating a page without
    a book, or while the book list can't be loaded (the **Tool Association**
    tab's retry reloads it). On non-maintenance pages any `maint_*` tags are
    left editable in the generic **Page Tags** tab instead of being hidden.
  * `maint_*` and `tool_code` rows are hidden from the generic **Page Tags**
    tab (with a note pointing at the new tabs) so each tag is edited in exactly
    one place; the tabs submit hidden `tags[...]` inputs with the page form so
    BookStack saves them as normal page tags.
  * Options come from the protohaven_api server (`/wiki/tool_codes` and
    `/wiki/maintenance_options`) via the theme's `/tool_tags/options` route,
    which uses Laravel's `Http` client with `PH_API_URL` (default
    `http://protohaven_api_flask:5000`) and caches responses with Laravel's
    cache (1h for tools, 24h for maintenance options). Options are loaded as
    soon as the page editor opens (so the maintenance tab can be scoped to the
    page's book), and failures are shown in the tabs with a retry button and
    are never cached; `/tool_tags/options?refresh=1` forces a refresh.
* `run_tests.php` runs the theme's PHP unit tests outside of BookStack
  (`php bookstack/theme/run_tests.php`, also run by pre-commit).

## Custom HTML head content

The contents of [`custom_head_content.html`](./custom_head_content.html) are also
stored in BookStack's *Settings > Customization > Custom HTML head content*
setting, which is where BookStack reads it from.
`init_or_update_bookstack.sh` applies the file to that setting for you; when
restoring a production backup by hand (see [Restoring backup](#restoring-backup)),
paste the contents in yourself. Approval banners
are rendered server-side by the theme, so the head content no longer contains
any approval-related JavaScript - if an older version of this file (with the
`/approvals/...` fetch script) is still in the admin setting, replace it with
this file's contents.

# Local development

BookStack runs via [docker-compose.yaml](./docker-compose.yaml), which reads
secrets from two gitignored env files in this directory:

* `db_env.secret` - `MYSQL_ROOT_PASSWORD`, `MYSQL_DATABASE=bookstackapp`,
  `MYSQL_USER=bookstack` and `MYSQL_PASSWORD` for the MariaDB container.
* `dev_env.secret` - the BookStack app config: `APP_KEY`, `APP_URL`,
  `DB_HOST=bookstack_db`, `DB_PORT=3306`, `DB_DATABASE=bookstackapp`,
  `DB_USERNAME=bookstack` and `DB_PASSWORD` (matching the above).

Don't have them? Generate them (values that are already set are kept):

```shell
./dev_secrets.sh
```

Then:

```shell
./init_or_update_bookstack.sh   # wipe local BookStack data & restore from the snapshot
./snapshot_bookstack.sh         # write db_backup.sql.gz + files_backup.tar.gz from the running stack
```

`snapshot_bookstack.sh` writes the same two files as the production `backup_wiki`
CLI command (see [Backups](#backups)) into this directory; they're gitignored
since they contain wiki data and API keys. `init_or_update_bookstack.sh` wipes
`bookstack_app_data`/`bookstack_db_data` and restores BookStack from them (it
also accepts a production backup dropped into this directory).

Once the containers are up, browse to http://localhost:6875. The `bookstack`
service requires the `protohaven` profile (see docker-compose.yaml); a brand new
(empty) database needs a `no_plugin` profile run first, as described in the
comments there.

## Logging in (OIDC)

[docker-compose.yaml](./docker-compose.yaml) sets `AUTH_METHOD=oidc` and the
`OIDC_*` variables for the `bookstack` service, pointing it at the `oidc` service
in the repository root [compose.yaml](../compose.yaml), so the dev wiki uses the
same login flow as production. They live in the compose file (rather than in
`dev_env.secret`) so the local stack always uses the local provider, even if your
copy of `dev_env.secret` has the production values in it. Start the service with:

```shell
docker compose watch oidc   # from the repository root; also brings up NocoDB
```

Nothing else is needed to get signed in: in dev the OIDC service skips the real
Neon CRM and logs you in as the fake Neon account `$NEON_DEV_ACCOUNT_ID`
(`8888` = "Tech Lead", `staff@demo.com`, from `.env.default`), using the fake
data in NocoDB. See
[oidc_service/README.md](../oidc_service/README.md#development-mode).

The service serves HTTPS with a self-signed certificate that is generated on
first start (into the gitignored `.dev_secrets` at the repository root).
BookStack refuses to talk to OIDC endpoints that aren't HTTPS, so
`trust_dev_oidc_cert.sh` installs that certificate into the container's trust
store on startup, and the public key that verifies our ID tokens is mounted at
`/dev_secrets`.

BookStack's role sync leaves the `Admin` role alone (as in production), so your
dev user won't be an admin. After your first OIDC login, grant yourself Admin:

```shell
./dev_make_admin.sh   # pass a Neon account ID to promote a different dev user
```

If you change the settings in `dev_env.secret` (or delete `.dev_secrets` to rotate
the generated keys/certificate), restart the containers to pick them up. Before
this was handled in `docker-compose.yaml`, `dev_env.secret` had to hold the OIDC
settings; any `AUTH_METHOD`/`OIDC_*` lines left in it are ignored now.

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

For a dev environment, `./init_or_update_bookstack.sh` automates all of the above
(stop containers, wipe `bookstack_app_data`/`bookstack_db_data`, load the dump
and file archive, then start BookStack).
