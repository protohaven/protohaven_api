"""Airtable basic API commands"""

import io
import json
import logging
import tarfile
from os.path import getsize
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse

from protohaven_api.integrations.data.connector import get as get_connector

log = logging.getLogger("integrations.airtable_base")


class TableNotFoundError(Exception):
    """Error for table not found"""


def _idref(rec: dict[str, Any], field: str) -> list[str]:
    """There's a difference in referencing IDs of linked fields in Airtable vs NocoDB.
    This helper normalizes both and handles the null case"""
    vv = rec["fields"].get(field)
    if vv is None:
        return []
    if isinstance(vv, dict) and "id" in vv:
        return [str(vv["id"])]
    if not isinstance(vv, list):
        raise RuntimeError(
            f"Invalid linked field data encountered for field {field}: {vv}\n"
            "Check if field is LTAR for NocodB "
            "(https://github.com/nocodb/nocodb/issues/12717#issuecomment-3739524647)"
        )
    if len(vv) > 0 and isinstance(vv[0], dict):
        return [str(v["id"]) for v in vv]
    return vv


def _refid(id_ref: str, base: str, tbl: str) -> dict[str, int] | str:
    """Use the correct Airtable/Nocodb format when inserting records with linked fields"""
    if get_connector().db_format(base, tbl) == "nocodb":
        return {"id": int(id_ref)}
    return id_ref


def get_record(base, tbl, rec):
    """Grabs a record from a named table (from config.yaml)"""
    status, content = get_connector().db_request("GET", base, tbl, rec)
    if status != 200:
        raise RuntimeError(f"Airtable fetch {base} {tbl} {rec}", status, content)
    return content


def get_airtable_schema(base):
    """Grabs schema metadata for all tables in an Airtable base"""
    status, content = get_connector().airtable_meta_request(base)
    if status != 200:
        raise RuntimeError(f"Airtable metadata fetch {base}", status, content)
    return content


def get_nocodb_schema(base_id: str):
    """Grabs schema metadata for all tables in a NocoDB base

    `base_id` is the NocoDB base ID (e.g. 'pnooicpn486i8zt'), not a name from
    config.yaml - the metadata endpoint accepts base IDs directly.
    """
    status, content = get_connector().nocodb_meta_request(base_id)
    if status != 200:
        raise RuntimeError(f"NocoDB metadata fetch {base_id}", status, content)
    return content


def add_tar_json(tar: tarfile.TarFile, name: str, data: Any) -> None:
    """Add a pretty-printed JSON file to an open tarball"""
    content = json.dumps(data, indent=2).encode("utf-8")
    info = tarfile.TarInfo(name=name)
    info.size = len(content)
    tar.addfile(tarinfo=info, fileobj=io.BytesIO(content))


def write_backup_tar(dest, data_config, get_schema, get_records, skip_tables=()):
    """Writes a tarball of schema and record dumps for every configured table.

    Args:
        dest: output location for the tarball
        data_config: mapping of base name to {table_name: table_id} from config
        get_schema: callable(base) returning schema metadata for the base
        get_records: callable(base, table_name) returning an iterable of records
        skip_tables: table names to omit (e.g. credentials or base IDs)
    Returns:
        File size
    """
    with tarfile.open(dest, "w:gz") as tar:
        for base, tables in data_config.items():
            add_tar_json(tar, f"{base}/_schema.json", get_schema(base))
            for table_name in tables:
                if table_name in skip_tables:
                    continue
                add_tar_json(
                    tar,
                    f"{base}/{table_name}.json",
                    list(get_records(base, table_name)),
                )
    return getsize(dest)


NOCODB_PAGE_SIZE = 1000


def _apply_fields_param(
    base: str, tbl: str, params: dict, fields: Iterable[str] | None
):
    """Apply field projection to a list-records query.

    NocoDB takes `fields` as a comma-separated string; Airtable expects
    repeated `fields[]` query parameters.
    """
    if not fields:
        return
    fields = list(fields)
    if get_connector().db_format(base, tbl) == "nocodb":
        params["fields"] = ",".join(fields)
    else:
        params["fields[]"] = fields


def get_nocodb_records(fetch, label: str, params: dict | None = None):
    """Collect all records from a paginated NocoDB list-records endpoint.

    Args:
        fetch: callable(params) returning (status, content) for the endpoint
        label: identifier used in error messages
        params: initial query parameters
    Returns:
        List of records
    """
    records: list[dict[str, Any]] = []
    params = dict(params or {})
    # NocoDB's default page size is very small, so request a larger page up
    # front to avoid a request per handful of records.
    params.setdefault("pageSize", NOCODB_PAGE_SIZE)
    prev_page = None
    while True:
        status, content = fetch(dict(params))
        if status == 404:
            raise TableNotFoundError(f"NocoDB fetch {label}", status, content)
        if status != 200:
            raise RuntimeError(f"NocoDB fetch {label}", status, content)
        records += content["records"]
        if "next" not in content:
            return records
        log.info(content["next"])

        parsed = parse_qs(urlparse(content["next"]).query)
        page = parsed["page"][0]
        if page == prev_page:
            raise RuntimeError(
                f"NocoDB pagination did not advance for {label} (page {page})"
            )
        prev_page = page
        params["page"] = page
        if "pageSize" in parsed:
            params["pageSize"] = parsed["pageSize"][0]


def get_all_records(
    base: str, tbl: str, params: dict = None, fmt: str = None
) -> Iterable[dict[str, Any]]:
    """Get all records for a given named table (ID in config.yaml)

    Airtable pagination uses the `offset` query parameter and has no
    documented total-record cap, so this loops until the API stops returning
    an offset. NocoDB uses `next` URLs for the same purpose.
    """
    params = dict(params or {})
    fmt = fmt or get_connector().db_format(base, tbl)
    if fmt == "nocodb":
        return get_nocodb_records(
            lambda p: get_connector().db_request(
                "GET", base, tbl, params=p, fmt="nocodb"
            ),
            f"{base} {tbl}",
            params,
        )

    records: list[dict[str, Any]] = []
    prev_page = None
    while True:
        status, content = get_connector().db_request(
            "GET", base, tbl, params=dict(params), fmt=fmt
        )
        if status == 404:
            raise TableNotFoundError(
                f"Airtable fetch {base} {tbl}",
                status,
                content,
            )
        if status != 200:
            raise RuntimeError(
                f"Airtable fetch {base} {tbl}",
                status,
                content,
            )
        records += content["records"]
        offset = content.get("offset")
        if offset is None:
            return records
        if offset == prev_page:
            raise RuntimeError(
                f"Airtable pagination did not advance for {base} {tbl} "
                f"(offset {offset})"
            )
        prev_page = offset
        params["offset"] = offset


def get_all_records_between(  # pylint: disable=too-many-arguments
    base,
    tbl,
    start_date,
    end_date,
    field="Created",
    fields: Iterable[str] | None = None,
):
    """Returns a list of all records in the table with the
    Created field timestamp after a certain date"""
    params: dict[str, Any] = {}
    if not end_date:
        return get_all_records_after(base, tbl, start_date, field, fields)

    _apply_fields_param(base, tbl, params, fields)
    if get_connector().db_format(base, tbl) == "nocodb":
        params["where"] = (
            f"({field},le,exactDate,{end_date.isoformat()})~and({field},ge,exactDate,{start_date.isoformat()})"  # pylint: disable=line-too-long
        )
    else:
        params["filterByFormula"] = (
            f"AND(IS_BEFORE({{{field}}}, '{end_date.isoformat()}'), IS_AFTER({{{field}}},'{start_date.isoformat()}'))"  # pylint: disable=line-too-long
        )

    return get_all_records(base, tbl, params)


def get_all_records_after(
    base, tbl, after_date, field="Created", fields: Iterable[str] | None = None
):
    """Returns a list of all records in the table with the
    Created field timestamp after a certain date"""
    params: dict[str, Any] = {}
    _apply_fields_param(base, tbl, params, fields)
    if get_connector().db_format(base, tbl) == "nocodb":
        params["where"] = f"({field},ge,exactDate,{after_date.isoformat()})"
    else:
        params["filterByFormula"] = f"IS_AFTER({{{field}}},'{after_date.isoformat()}')"

    return get_all_records(base, tbl, params)


def insert_records(records, base, tbl, retry_timeouts=False):
    """Inserts one or more records into a named table. the "fields" structure is
    automatically applied.

    retry_timeouts is opt-in because a timeout may occur after the remote DB
    has already committed the write, so a retry can create a duplicate record.
    """
    # Max of 10 records allowed for insertion, see
    # https://airtable.com/developers/web/api/create-records
    assert len(records) <= 10

    post_data: Any = [{"fields": d} for d in records]
    if get_connector().db_format(base, tbl) != "nocodb":
        post_data = {"records": post_data}
    return get_connector().db_request(
        "POST", base, tbl, data=post_data, retry_timeouts=retry_timeouts
    )


def update_record(data, base, tbl, rec):
    """Updates/patches a record in a named table.
    Note that this uses an API endpoint that supports multiple records,
    up to a max of 10. We could modify this to better batch data requests in the future.
    """
    post_data: Any = [{"id": rec, "fields": data}]
    if get_connector().db_format(base, tbl) != "nocodb":
        post_data = {"records": post_data}

    result = get_connector().db_request("PATCH", base, tbl, data=post_data)
    if get_connector().db_format(base, tbl) != "nocodb":
        return result

    # Nocodb doesn't return the rest of the object on an update, so we have to
    # do it in a separate request to match Airtable.
    # We rely on get_record's error handling and just pass 200 here
    return 200, get_record(base, tbl, rec)


def delete_record(base, tbl, rec):
    """Deletes a record in a named table.
    Note that this uses a NocoDB API endpoint that supports multiple records,
    up to a max of 10. We could modify this to better batch data requests in the future.
    """
    if get_connector().db_format(base, tbl) == "nocodb":
        return get_connector().db_request("DELETE", base, tbl, data=[{"id": rec}])
    return get_connector().db_request("DELETE", base, tbl, rec=rec)
