"""Commands for backing up external service data."""

import argparse
import functools
import logging
import tempfile
from pathlib import Path
from typing import Callable

from protohaven_api.commands.decorator import arg, command, print_yaml
from protohaven_api.config import get_config, tznow
from protohaven_api.integrations import (
    airtable,
    drive,
    eventbrite,
    neon,
    nocodb,
    sheets,
    wiki,
)
from protohaven_api.integrations.comms import Msg
from protohaven_api.integrations.cronicle import CronicleClient, schedule_backup

log = logging.getLogger("cli.backups")

DB_BACKUP_MIN_SIZE_KB = 8
WIKI_BACKUP_MIN_SIZE_KB = 1024 * 1024


class Commands:
    """Commands for backing up service data to Google Drive."""

    def _do_backup(  # pylint: disable=too-many-arguments
        self, fn: Callable[[str], int], backup_path, upload_path, parent_id, apply
    ):
        file_sz = fn(backup_path)
        log.info(f"Fetched {backup_path}; pushing to drive as {upload_path}")
        if apply:
            file_id = drive.upload_file(
                backup_path,
                "application/x-gzip-compressed",
                upload_path,
                parent_id,
            )
            log.info(f"Uploaded, id {file_id}")
        else:
            file_id = "DRY_RUN"
            file_sz = 0
        return {"drive_id": file_id, "size_kb": file_sz // 1024, "name": upload_path}

    @command(
        arg(
            "--base_url",
            help="Base URL for the Cronicle server",
            type=str,
            default=None,
        ),
        arg(
            "--api_key",
            help="Cronicle API key",
            type=str,
            required=True,
        ),
        arg(
            "--parent_id",
            help="destination folder ID",
            type=str,
            required=True,
        ),
        arg(
            "--apply",
            help="actually create the backup",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
    )
    def backup_cronicle(self, args, _):
        """Fetch and back up Cronicle event definitions to Google Drive."""
        base_url = (
            args.base_url
            or get_config("cronicle/base_url")
            or "https://cron.protohaven.org"
        )
        now = tznow()

        # Note: dest drive must be shared with protohaven-cli@protohaven-api.iam.gserviceaccount.com
        client = CronicleClient(base_url, args.api_key)
        with tempfile.TemporaryDirectory() as d:
            backup_path = Path(d) / "cronicle_backup.tar.gz"
            file_sz = schedule_backup(client, str(backup_path))
            upload_path = f"cronicle_backup_{now.isoformat()}.tar.gz"
            log.info(f"Fetched {backup_path}; pushing to drive as {upload_path}")
            if args.apply:
                file_id = drive.upload_file(
                    str(backup_path),
                    "application/x-gzip-compressed",
                    upload_path,
                    args.parent_id,
                )
                log.info(f"Uploaded, id {file_id}")
            else:
                file_id = "DRY_RUN"
                file_sz = 0
            stats = [
                {
                    "drive_id": file_id,
                    "size_kb": file_sz // 1024,
                    "name": upload_path,
                }
            ]

        print_yaml(
            Msg.tmpl(
                "cronicle_backup_summary",
                parent_id=args.parent_id,
                stats=stats,
                target="#cronicle-automation",
            )
        )
        log.info("Done")

    @command(
        arg(
            "--parent_id",
            help="destination folder ID",
            type=str,
            required=True,
        ),
        arg(
            "--apply",
            help="actually create the backup",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
        arg(
            "--category",
            help="Which category of data to back up",
            choices=["accounts"],
            type=str,
            required=True,
        ),
        arg(
            "--limit",
            help="Maximum number of accounts to include in the backup",
            type=int,
            default=None,
        ),
    )
    def backup_neon(self, args, _):
        """Fetch and back up Neon CRM data to google drive"""
        now = tznow()

        # Note: dest drive must be shared with protohaven-cli@protohaven-api.iam.gserviceaccount.com
        stats = []
        with tempfile.TemporaryDirectory() as d:
            fn = {
                "accounts": functools.partial(neon.accounts_backup, limit=args.limit),
            }[args.category]
            stats.append(
                self._do_backup(
                    fn,
                    Path(d) / f"neon_{args.category}_backup.tar.gz",
                    f"neon_{args.category}_backup_{now.isoformat()}.tar.gz",
                    args.parent_id,
                    apply=args.apply,
                )
            )
        print_yaml(
            Msg.tmpl(
                "neon_backup_summary",
                category=args.category,
                parent_id=args.parent_id,
                stats=stats,
                target="#membership-automation",
            )
        )
        log.info("Done")

    @command(
        arg(
            "--parent_id",
            help="destination folder ID",
            type=str,
            required=True,
        ),
        arg(
            "--apply",
            help="actually create the backup",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
    )
    def backup_eventbrite(self, args, _):
        """Fetch and back up Eventbrite data to google drive"""
        now = tznow()

        # Note: dest drive must be shared with protohaven-cli@protohaven-api.iam.gserviceaccount.com
        stats = []
        with tempfile.TemporaryDirectory() as d:
            stats.append(
                self._do_backup(
                    eventbrite.events_backup,
                    Path(d) / "eventbrite_events_backup.tar.gz",
                    f"eventbrite_events_backup_{now.isoformat()}.tar.gz",
                    args.parent_id,
                    apply=args.apply,
                )
            )
        print_yaml(
            Msg.tmpl(
                "eventbrite_backup_summary",
                category="events",
                parent_id=args.parent_id,
                stats=stats,
                target="#membership-automation",
            )
        )
        log.info("Done")

    @command(
        arg(
            "--parent_id",
            help="destination folder ID",
            type=str,
            required=True,
        ),
        arg(
            "--apply",
            help="actually create the backup",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
    )
    def backup_wiki(self, args, pct):
        """Fetch and back up wiki data to google drive"""
        pct.set_stages(2)
        now = tznow()

        # Note: dest drive must be shared with protohaven-cli@protohaven-api.iam.gserviceaccount.com
        stats = []
        with tempfile.TemporaryDirectory() as d:
            stats.append(
                self._do_backup(
                    wiki.fetch_db_backup,
                    Path(d) / "db_backup.sql.gz",
                    f"db_backup_{now.isoformat()}.sql.gz",
                    args.parent_id,
                    apply=args.apply,
                )
            )
            pct[0] = 1.0
            stats.append(
                self._do_backup(
                    wiki.fetch_files_backup,
                    Path(d) / "files_backup.tar.gz",
                    f"files_backup_{now.isoformat()}.tar.gz",
                    args.parent_id,
                    apply=args.apply,
                )
            )
            pct[1] = 1.0

        print_yaml(
            Msg.tmpl(
                "wiki_backup_summary",
                parent_id=args.parent_id,
                stats=stats,
                target="#docs-automation",
                alert=args.apply
                and (
                    stats[0]["size_kb"] < DB_BACKUP_MIN_SIZE_KB
                    or stats[1]["size_kb"] < WIKI_BACKUP_MIN_SIZE_KB
                ),
            )
        )
        log.info("Done")

    @command(
        arg(
            "--parent_id",
            help="destination folder ID",
            type=str,
            required=True,
        ),
        arg(
            "--apply",
            help="actually create the backup",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
    )
    def backup_sheets(self, args, pct):
        """Fetch and back up Sheets data to google drive"""
        pct.set_stages(1)
        now = tznow()

        # Note: dest drive must be shared with protohaven-cli@protohaven-api.iam.gserviceaccount.com
        stats = []
        with tempfile.TemporaryDirectory() as d:
            stats.append(
                self._do_backup(
                    sheets.fetch_sheets_backup,
                    Path(d) / "sheets_backup.gz",
                    f"sheets_backup_{now.isoformat()}.gz",
                    args.parent_id,
                    apply=args.apply,
                )
            )
            pct[0] = 1.0

        print_yaml(
            Msg.tmpl(
                "sheets_backup_summary",
                parent_id=args.parent_id,
                stats=stats,
                target="#docs-automation",
            )
        )
        log.info("Done")

    @command(
        arg(
            "--parent_id",
            help="destination folder ID",
            type=str,
            required=True,
        ),
        arg(
            "--apply",
            help="actually create the backup",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
    )
    def backup_airtable(self, args, pct):
        """Fetch and back up Airtable data to google drive"""
        pct.set_stages(1)
        now = tznow()

        # Note: dest drive must be shared with protohaven-cli@protohaven-api.iam.gserviceaccount.com
        stats = []
        with tempfile.TemporaryDirectory() as d:
            stats.append(
                self._do_backup(
                    airtable.fetch_airtable_backup,
                    Path(d) / "airtable_backup.tar.gz",
                    f"airtable_backup_{now.isoformat()}.tar.gz",
                    args.parent_id,
                    apply=args.apply,
                )
            )
            pct[0] = 1.0

        print_yaml(
            Msg.tmpl(
                "airtable_backup_summary",
                parent_id=args.parent_id,
                stats=stats,
                target="#docs-automation",
            )
        )
        log.info("Done")

    @command(
        arg(
            "--parent_id",
            help="destination folder ID",
            type=str,
            required=True,
        ),
        arg(
            "--apply",
            help="actually create the backup",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
    )
    def backup_nocodb(self, args, pct):
        """Fetch and back up all NocoDB bases and tables (discovered from the
        NocoDB schema) to google drive"""
        pct.set_stages(1)
        now = tznow()

        # Note: dest drive must be shared with protohaven-cli@protohaven-api.iam.gserviceaccount.com
        stats = []
        with tempfile.TemporaryDirectory() as d:
            stats.append(
                self._do_backup(
                    nocodb.fetch_nocodb_backup,
                    Path(d) / "nocodb_backup.tar.gz",
                    f"nocodb_backup_{now.isoformat()}.tar.gz",
                    args.parent_id,
                    apply=args.apply,
                )
            )
            pct[0] = 1.0

        print_yaml(
            Msg.tmpl(
                "nocodb_backup_summary",
                parent_id=args.parent_id,
                stats=stats,
                target="#docs-automation",
            )
        )
        log.info("Done")
