"""NocoDB integration (backups and other server-level operations)"""

import logging
import re
import tarfile
from os.path import getsize

from protohaven_api.integrations.airtable_base import (
    add_tar_json,
    get_nocodb_records,
    get_nocodb_schema,
)
from protohaven_api.integrations.data.connector import get as get_connector

log = logging.getLogger("integrations.nocodb")


def _slug(name: str) -> str:
    """Turn a NocoDB base/table title into a safe path component for the tar"""
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_") or "unnamed"


def _fetch_bases() -> list[dict]:
    """List all NocoDB bases visible to the configured API token.

    The v3 meta API scopes base listings to a workspace, so workspaces are
    listed first and each workspace's bases are collected in turn.
    """
    status, content = get_connector().nocodb_workspaces_request()
    if status != 200:
        raise RuntimeError("NocoDB workspace listing failed", status, content)
    bases = []
    for workspace in content.get("list", []):
        wid = workspace["id"]
        status, content = get_connector().nocodb_bases_request(wid)
        if status != 200:
            raise RuntimeError("NocoDB base listing failed", wid, status, content)
        bases += content.get("list", [])
    return bases


def _fetch_table_records(base_id: str, tbl: dict):
    """Fetch every record of a NocoDB table, addressed by base and table ID"""
    return get_nocodb_records(
        lambda params: get_connector().nocodb_records_request(
            base_id, tbl["id"], params
        ),
        f"{base_id}/{tbl.get('title') or tbl['id']}",
    )


def _unique(name: str, id_: str, seen: set[str]) -> str:
    """Disambiguate duplicate names by ID so tar entries don't overwrite"""
    if name in seen:
        name = f"{name}_{id_}"
    seen.add(name)
    return name


def _backup_base(tar: tarfile.TarFile, base: dict, base_path: str) -> None:
    """Add the schema and every table of a NocoDB base to an open tarball"""
    base_id = base["id"]
    schema = get_nocodb_schema(base_id)
    add_tar_json(tar, f"{base_path}/_schema.json", schema)

    seen: set[str] = set()
    for tbl in schema.get("list", []):
        name = _unique(_slug(tbl.get("title") or tbl["id"]), tbl["id"], seen)
        records = _fetch_table_records(base_id, tbl)
        log.info(f"Backing up {base_path}/{name}: {len(records)} records")
        add_tar_json(tar, f"{base_path}/{name}.json", records)


def fetch_nocodb_backup(dest: str) -> int:
    """Writes a tarball of all data in every NocoDB base and table.

    Bases and tables are discovered from the NocoDB metadata API rather than
    config.yaml, so tables added directly in NocoDB are backed up as well.

    Args:
        dest: the output location for the tarball
    Returns:
        File size
    """
    bases = _fetch_bases()
    log.info(f"Discovered {len(bases)} NocoDB base(s) to back up")
    with tarfile.open(dest, "w:gz") as tar:
        seen: set[str] = set()
        for base in bases:
            base_path = _unique(
                _slug(base.get("title") or base["id"]), base["id"], seen
            )
            _backup_base(tar, base, base_path)
    return getsize(dest)
