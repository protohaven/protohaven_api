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
    `layouts.parts.header`).
  * `/approvals` (`approvals.blade.php`) lists pages awaiting approval using
    BookStack's list styling, with pages the viewer created, edited or previously
    approved grouped towards the top. The data behind it is cached for 60s and
    invalidated whenever an approval action is taken.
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
  * It is only rendered on the changes view (`changeNavIsChangesRequest()` in
    `change_navbar.php`), and stays hidden if a revision has no diff.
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
