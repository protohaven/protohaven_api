"""Mock implementation of google services"""

import re

from protohaven_api.config import get_config, safe_parse_datetime, tz
from protohaven_api.integrations import airtable_base


def get_calendar(_, time_min, time_max):
    """Mocks a fetch of calendar info using NocoDB data"""
    items = []
    time_min = time_min.astimezone(tz)
    time_max = time_max.astimezone(tz)
    for row in airtable_base.get_all_records("fake_google", "calendar"):
        start = safe_parse_datetime(row["fields"]["start"])
        end = safe_parse_datetime(row["fields"]["end"])
        if end < time_min or start > time_max:
            continue
        items.append(
            {
                "summary": row["fields"]["summary"],
                "start": {"dateTime": row["fields"]["start"]},
                "end": {"dateTime": row["fields"]["end"]},
            }
        )
    return {"items": items}


# Column headers of the instructor log response sheet (`Form Responses 1`),
# matching the Google Form's questions plus the fields we fill in ourselves.
_INSTRUCTOR_HOURS_HEADERS = [
    "Timestamp",
    "Email Address",
    "Instructor Name",
    "Class Date",
    "Scheduled Class Hours",
    "Do you wish to donate your time?",
    "Class Name (Please type out full name of class)",
    "Was this the last session of a multi-session class?",
    "Protohaven emails of each student who PASSED (This should be the email address"
    " they used to sign up for the class or for their Protohaven account). If none of"
    " them passed, enter N/A.",
    "Protohaven emails of students who DID NOT pass (if any) (This should be the email"
    " address they used to sign up for the class or for their Protohaven account). If"
    " all students passed, enter N/A in this field.",
    "Which clearance(s) was covered?",
    "Which tools were cleared (if any?)",
    "Neon Event ID (please ignore)",
    # Newer rows store the instructor email here (a regular form question) while
    # historical rows only have the "Email Address" column above.
    "Instructor Email",
]

# Rows served in dev, keyed by logical sheet name (`google/sheets/ids` in
# config.yaml) then sheet/tab name. Add sample rows to `instructor_hours` if
# you need submitters in the Logged Hours / log form tabs; the "Instructor
# Email" (or legacy "Email Address") of a row must match the account you logged
# in as (`/admin/login_as?neon_id=`).
_SHEET_FIXTURES = {
    "instructor_hours": {"Form Responses 1": [_INSTRUCTOR_HOURS_HEADERS]},
}


def _first_row(cells: str) -> int:
    """Row number an A1 range starts at (e.g. 'A1300:N' -> 1300)"""
    match = re.search(r"(\d+)$", cells.partition(":")[0])
    return int(match.group(1)) if match else 1


def get_sheet_range(sheet_id: str, range_name: str) -> list[list[str]]:
    """Mocks a fetch of Google Sheets data; dev environments have no
    `token.json` service account credentials to read the real sheets."""
    ids = get_config("google/sheets/ids") or {}
    name = next((n for n, i in ids.items() if i == sheet_id), sheet_id)
    sheets = _SHEET_FIXTURES.get(name)
    if sheets is None:
        raise NotImplementedError(
            f"No dev sheet fixture for {name!r}; add one to "
            "protohaven_api/integrations/data/dev_google.py"
        )
    sheet_name, _, cells = range_name.partition("!")
    rows = sheets.get(sheet_name or "Form Responses 1", [])
    return rows[_first_row(cells) - 1 :]
