"""Shared tarball writer for Airtable/NocoDB table dumps"""

import io
import json
import tarfile
from os.path import getsize


def _add_json(tar: tarfile.TarFile, name: str, data) -> None:
    """Add a pretty-printed JSON file to an open tar archive"""
    content = json.dumps(data, indent=2).encode("utf-8")
    info = tarfile.TarInfo(name=name)
    info.size = len(content)
    tar.addfile(tarinfo=info, fileobj=io.BytesIO(content))


def write_table_backup(dest, bases, schema_for, records_for, skip=("base_id",)):
    """Writes a tarball of every table in every base, returning its size.

    Args:
        dest: the output location for the tarball
        bases: mapping of base name to its configured tables
        schema_for: callable returning the schema of a base
        records_for: callable returning the records of a base's table
        skip: table config keys that don't name a table
    Returns:
        File size
    """
    with tarfile.open(dest, "w:gz") as tar:
        for base, tables in bases.items():
            _add_json(tar, f"{base}/_schema.json", schema_for(base))
            for table_name in tables:
                if table_name in skip:
                    continue
                _add_json(
                    tar, f"{base}/{table_name}.json", records_for(base, table_name)
                )
    return getsize(dest)
