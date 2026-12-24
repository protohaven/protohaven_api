"""Read from google spreadsheets"""

import datetime
import io
import logging
import re
import tarfile
from os.path import getsize
from typing import Iterator

from google.oauth2 import service_account  # pylint: disable=no-name-in-module
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

from protohaven_api.config import get_config, safe_parse_datetime
from protohaven_api.integrations.data.connector import get as get_connector
from protohaven_api.integrations.models import ClearanceCodeShort, Email

log = logging.getLogger("integrations.sheets")


def _get_service_client(name: str, version: str):
    """
    The usual credentials.json uses protohaven-cli@
    protohaven-api.iam.gserviceaccount.com service account,
    managed by the `workshop` account.
    This account must have read access for the call to succeed.
    """
    creds = service_account.Credentials.from_service_account_file(
        get_config("google/token_path")
    ).with_scopes(get_config("google/scopes"))

    service = build(name, version, credentials=creds)
    return service


def get_sheet_range(sheet_id, range_name):
    """Read a range of values from a Google Sheet, via the connector (so dev
    environments can serve fixture data instead of real spreadsheets)."""
    values = get_connector().sheets_request(sheet_id, range_name)
    if not values:
        raise RuntimeError("No data found")
    return values


def _get_sheet_rows(sheet_id, range_name) -> list[list[str]]:
    """Read rows from a sheet, treating an empty range as no rows"""
    try:
        return get_sheet_range(sheet_id, range_name)
    except RuntimeError as e:
        if "No data found" not in str(e):
            raise
        return []


def get_instructor_submissions_raw(from_row=1300):
    """Get log submissions from instructors

    Reads all columns: the Google Form appends newly added questions (such as
    the instructor email question that replaced Google's built-in email
    collection) to the right of the existing ones.
    """
    sheet_id = get_config("google/sheets/ids/instructor_hours")
    headers = get_sheet_range(sheet_id, "Form Responses 1!A1:ZZ")[0]
    for row in _get_sheet_rows(sheet_id, f"Form Responses 1!A{from_row}:ZZ"):
        data = dict(zip(headers, row))
        if not data.get("Timestamp"):
            continue
        data["Timestamp"] = safe_parse_datetime(data["Timestamp"])
        yield data


PASS_HDR = "Protohaven emails of each student who PASSED (This should be the email address they used to sign up for the class or for their Protohaven account). If none of them passed, enter N/A."  # pylint: disable=line-too-long
CLEARANCE_HDR = "Which clearance(s) was covered?"
TOOLS_HDR = "Which tools were cleared (if any?)"


def get_passing_student_clearances(
    dt=None, from_row=1300
) -> Iterator[tuple[Email, list[ClearanceCodeShort], datetime.datetime]]:
    """Minimally parse and return instructor submissions after from_row in the sheet.
    Yields a sequence of clearance info for each student that passed a class.
    """
    for sub in get_instructor_submissions_raw(from_row):
        if dt is not None and sub["Timestamp"] < dt:
            continue
        emails = sub.get(PASS_HDR)
        mm = re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", emails)
        if not mm:
            log.warning(f"No valid emails parsed from row: {emails}")
        emails = [
            m.replace("(", "").replace(")", "").replace(",", "").strip() for m in mm
        ]

        tool_codes = sub.get(TOOLS_HDR)
        tool_codes = (
            # Handle e.g. "Welding - WGR: Tungsten Grinder" -> "WGR"
            [s.split(":")[0].split(" ")[-1].strip() for s in tool_codes.split(",")]
            if tool_codes
            else None
        )
        for e in emails:
            yield (e.strip().lower(), tool_codes, sub["Timestamp"])


def get_sign_ins_between(start, end):
    """Returns sign-in events between start and end dates. Not very efficient."""
    sheet_id = get_config("google/sheets/ids/welcome_waiver_form")
    headers = get_sheet_range(sheet_id, "Form Responses 1!A1:D")[0]
    # Remap long header names
    headers = [
        {
            "Email address (members must use the address from your Neon Protohaven account)": "email",  # pylint: disable=line-too-long
            "Timestamp": "timestamp",
            "First Name": "first",
            "Last Name": "last",
        }.get(h, h)
        for h in headers
    ]
    for row in get_sheet_range(sheet_id, "Form Responses 1!A12200:D"):
        data = dict(zip(headers, row))
        t = safe_parse_datetime(data["timestamp"])
        if start <= t <= end:
            data["timestamp"] = t
            yield data


def get_ops_budget_state():
    """Returns ops budgeting state from shop manager logbook"""
    sheet_id = get_config("google/sheets/ids/shop_manager_logbook")
    headers = [
        h.strip().lower()
        for row in get_sheet_range(sheet_id, "Budget Summary!A2:A")
        for h in row
    ]
    values = [
        v.strip().lower()
        for row in get_sheet_range(sheet_id, "Budget Summary!B2:B")
        for v in row
    ]
    data = dict(zip(headers, values))
    return data


def get_ops_event_log(start=None, end=None):
    """Returns all events logged in the shop manager logbook between start and end dates."""
    sheet_id = get_config("google/sheets/ids/shop_manager_logbook")
    headers = get_sheet_range(sheet_id, "Event Log!A1:E1")[0]
    for row in get_sheet_range(sheet_id, "Event Log!A2:E"):
        data = dict(zip(headers, row))
        t = safe_parse_datetime(data["Date"])
        if (not start or start <= t) and (not end or t <= end):
            data["Date"] = t
            yield data


def get_ops_inventory():
    """Returns all inventory information in the shop manager logbook"""
    sheet_id = get_config("google/sheets/ids/shop_manager_logbook")
    headers = get_sheet_range(sheet_id, "Inventory!A1:F1")[0]
    for row in get_sheet_range(sheet_id, "Inventory!A2:F"):
        d = dict(zip(headers, row))
        d["Recorded Qty"] = int(d["Recorded Qty"])
        d["Target Qty"] = int(d["Target Qty"])
        yield d


def _download_sheet(sheets_id: str):
    # create drive api client
    drive = _get_service_client("drive", "v3")
    # pylint: disable=maybe-no-member
    request = drive.files().export_media(
        fileId=sheets_id,
        mimeType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    file = io.BytesIO()
    downloader = MediaIoBaseDownload(file, request)
    done = False
    while done is False:
        _, done = downloader.next_chunk()
    return file


def fetch_sheets_backup(dest: str) -> int:
    """Writes a tarball of the sheets found in sheets/ids
    Args:
        dest: the output location for the tarball
    Returns:
        File size
    """
    with tarfile.open(dest, "w:gz") as tar:
        for [name, sheets_id] in get_config("google/sheets/ids").items():
            data_stream = _download_sheet(sheets_id)
            content = data_stream.getvalue()
            data_len = len(content)
            info = tarfile.TarInfo(name=f"{name}.xls")
            info.size = data_len
            # We pass the stream back to the beginning before adding
            data_stream.seek(0)
            tar.addfile(tarinfo=info, fileobj=data_stream)
    return getsize(dest)
