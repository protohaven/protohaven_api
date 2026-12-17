"""NocoDB integration (backups and other server-level operations)"""

import io
import json
import logging
import tarfile
from os.path import getsize

from protohaven_api.config import get_config
from protohaven_api.integrations.airtable_base import (
    get_all_records,
    get_nocodb_schema,
)

log = logging.getLogger("integrations.nocodb")


def fetch_nocodb_backup(dest: str) -> int:
    """Writes a tarball of all data in every configured NocoDB table.

    Args:
        dest: the output location for the tarball
    Returns:
        File size
    """
    with tarfile.open(dest, "w:gz") as tar:
        for base, tables in get_config("nocodb/data").items():
            schema = get_nocodb_schema(base)
            schema_content = json.dumps(schema, indent=2).encode("utf-8")
            schema_info = tarfile.TarInfo(name=f"{base}/_schema.json")
            schema_info.size = len(schema_content)
            tar.addfile(tarinfo=schema_info, fileobj=io.BytesIO(schema_content))

            for table_name, _ in tables.items():
                if table_name in ("base_id",):
                    continue
                records = list(get_all_records(base, table_name, fmt="nocodb"))
                content = json.dumps(records, indent=2).encode("utf-8")
                data_stream = io.BytesIO(content)
                info = tarfile.TarInfo(name=f"{base}/{table_name}.json")
                info.size = len(content)
                tar.addfile(tarinfo=info, fileobj=data_stream)
    return getsize(dest)
