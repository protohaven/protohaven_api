"""NocoDB integration (backups and other server-level operations)"""

import logging

from protohaven_api.config import get_config
from protohaven_api.integrations.airtable_base import (
    get_all_records,
    get_nocodb_schema,
    write_backup_tar,
)

log = logging.getLogger("integrations.nocodb")


def fetch_nocodb_backup(dest: str) -> int:
    """Writes a tarball of all data in every configured NocoDB table.

    Args:
        dest: the output location for the tarball
    Returns:
        File size
    """
    return write_backup_tar(
        dest,
        get_config("nocodb/data"),
        get_nocodb_schema,
        lambda base, tbl: get_all_records(base, tbl, fmt="nocodb"),
        skip_tables=("base_id",),
    )
