"""NocoDB integration (backups and other server-level operations)"""

import logging

from protohaven_api.config import get_config
from protohaven_api.integrations.airtable_base import (
    get_all_records,
    get_nocodb_schema,
)
from protohaven_api.integrations.data.backup import write_table_backup

log = logging.getLogger("integrations.nocodb")


def fetch_nocodb_backup(dest: str) -> int:
    """Writes a tarball of all data in every configured NocoDB table.

    Args:
        dest: the output location for the tarball
    Returns:
        File size
    """
    return write_table_backup(
        dest,
        get_config("nocodb/data"),
        get_nocodb_schema,
        lambda base, table: list(get_all_records(base, table, fmt="nocodb")),
    )
