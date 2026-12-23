"""Airtable integration (classes, tool state etc)"""  # pylint: disable=too-many-lines

import datetime
import json
import logging
import re
import traceback
import urllib.parse
from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from dateutil import parser as dateparser

from protohaven_api.config import get_config, safe_parse_datetime, tz, tznow
from protohaven_api.integrations.airtable_base import (
    _apply_fields_param,
    _idref,
    _refid,
    delete_record,
    get_airtable_schema,
    get_all_records,
    get_all_records_after,
    get_all_records_between,
    get_record,
    insert_records,
    update_record,
    write_backup_tar,
)
from protohaven_api.integrations.data.warm_cache import TTLCache, WarmDict
from protohaven_api.integrations.models import (
    AreaID,
    ClearanceCodeFull,
    EventID,
    NeonID,
    SignInEvent,
    ToolCode,
    clearance_short,
)

log = logging.getLogger("integrations.airtable")

# Private payload key used to pass the Class Template reference to
# append_classes_to_schedule(). The reference is used only to copy template
# fields onto the Schedule row and is not itself written to Airtable.
CLASS_TEMPLATE_REF_KEY = "_class_template_id"

# Class Template fields copied onto new Schedule rows. The Schedule table no
# longer has a ``Class`` link, so these plain fields must be populated at
# insert time.
SCHEDULE_TEMPLATE_FIELDS = (
    "Hours",
    "Days",
    "Name",
    "Period",
    "Capacity",
    "Name (from Area)",
    "Image Link",
    "Form Name (from Clearance)",
    "Price",
    "Summary (max 140 chars)",
    "Short Description",
    "What you Will Create",
    "What to Bring/Wear",
    "Clearances Earned",
    "Age Requirement",
    "Supply Cost",
    "Category",
    "Level",
)

RecordID = str
ForecastOverride = tuple[str, list[str], str]
Interval = tuple[datetime.datetime, datetime.datetime]


def csv_list(value):
    """Return a list of trimmed values from a list or comma-separated string."""
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return value or []


def _coerce_bool(value):
    """Return a boolean or None from Airtable/NocoDB bool-ish values."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes")


@dataclass
class Class:  # pylint: disable=too-many-instance-attributes
    """Represents a class template"""

    class_id: RecordID
    name: str
    hours: list[float]
    capacity: int
    price: int
    supply_cost: int
    period: datetime.timedelta
    approved: bool
    schedulable: bool
    approved_instructors: list[NeonID]
    areas: list[AreaID]
    image_link: str
    clearances: list[ClearanceCodeFull]

    @classmethod
    def resolve_hours(cls, hours, days) -> list[float]:
        """Compatibility layer to allow for rollback to previous data structure"""
        try:
            if not days:
                return [float(s) for s in str(hours).split(",") or []]
            return [float(hours)] * int(days)
        except ValueError:
            traceback.print_exc()
            return [0.0]

    @classmethod
    def from_template(cls, row):
        """Converts an airtable template row into Class"""
        f = row["fields"]
        return cls(
            class_id=str(row["id"]),
            name=f.get("Name"),
            hours=cls.resolve_hours(f.get("Hours"), f.get("Days")),
            capacity=int(f.get("Capacity") or 0),
            price=int(f.get("Price") or 0),
            supply_cost=int(f.get("Supply Cost") or 0),
            period=datetime.timedelta(days=int(f.get("Period") or 0)),
            areas=f.get("Name (from Area)") or [],
            schedulable=bool(f.get("Schedulable")),
            approved=bool(f.get("Approved")),
            image_link=f.get("Image Link"),
            clearances=csv_list(f.get("Form Name (from Clearance)")),
            approved_instructors=f.get("Neon ID (from Instructor Capabilities)") or [],
        )

    @property
    def days(self):
        """Compute number of days of the class from the hours data"""
        return len(self.hours)

    def as_response(self):
        """Return a dict that can be used as a flask response, including prefill"""
        return {
            **asdict(self),
            "period": self.period.total_seconds() / (24 * 3600),
        }


@dataclass
class ScheduledClass:  # pylint: disable=too-many-instance-attributes
    """Represents a class template with scheduling information applied"""

    schedule_id: RecordID  # Record ID for the Schedule table
    class_id: RecordID  # Class Template name (or record ID) for this Schedule row
    event_id: EventID  # Eventbrite published ID
    name: str
    hours: list[float]
    period: datetime.timedelta
    capacity: int
    supply_state: str
    areas: list[str]
    confirmed: datetime.datetime
    rejected: datetime.datetime
    image_link: str
    clearances: list[str]
    price: int
    instructor_name: str
    instructor_id: NeonID
    instructor_email: str
    sessions: list[Interval]
    volunteer: bool
    description: dict[str, str]
    published: bool | None = None

    @classmethod
    def from_schedule(cls, row):
        """Converts airtable schedule row into ScheduledClass"""
        f = row["fields"]
        hours = Class.resolve_hours(
            _unwrap(f, "Hours"),
            _unwrap(f, "Days"),
        )
        if not hours:
            raise RuntimeError(
                f"Class template data for session has no hours listed: {f}"
            )
        if not f.get("Sessions"):
            raise RuntimeError(f"Scheduled class has no Sessions field data: {f}")
        starts = [safe_parse_datetime(d) for d in f.get("Sessions").split(",")]
        if len(hours) < len(
            starts
        ):  # We need consistent lengths for pairing up data elsewhere
            hours += [hours[0]] * (len(starts) - len(hours))

        sessions = [
            (d, d + datetime.timedelta(hours=hours[i])) for i, d in enumerate(starts)
        ]
        return cls(
            schedule_id=str(row["id"]),
            class_id=_unwrap(f, "Name"),
            event_id=f.get("Event ID"),
            name=_unwrap(f, "Name"),
            hours=hours,
            period=datetime.timedelta(
                days=int(_unwrap(f, "Period") or 0),
            ),
            capacity=int(_unwrap(f, "Capacity") or 0),
            supply_state=f.get("Supply State") or "Unknown supply state",
            areas=csv_list(f.get("Name (from Area)")),
            confirmed=(
                safe_parse_datetime(f.get("Confirmed")) if f.get("Confirmed") else None
            ),
            rejected=(
                safe_parse_datetime(f.get("Rejected")) if f.get("Rejected") else None
            ),
            image_link=_unwrap(f, "Image Link"),
            clearances=csv_list(f.get("Form Name (from Clearance)")),
            price=int(_unwrap(f, "Price") or 0),
            instructor_name=f.get("Instructor") or "",
            instructor_email=(f.get("Email") or "").strip().lower(),
            instructor_id=f.get("Instructor ID") or "",
            sessions=sessions,
            volunteer=f.get("Volunteer") or False,
            description={
                k: _unwrap(f, k) or ""
                for k in (
                    "Summary (max 140 chars)",
                    "Short Description",
                    "What you Will Create",
                    "What to Bring/Wear",
                    "Clearances Earned",
                    "Age Requirement",
                )
            },
            published=_coerce_bool(_unwrap(f, "Published")),
        )

    def form_fmt_hours(self, h: float) -> str:
        """Selects the closest hour input for form data"""
        val = round(h * 2) / 2
        if val < 0:
            return "0"
        if val > 8:
            return "8"
        if val.is_integer():
            return str(int(val))
        return f"{val:.1f}"

    def prefill_form(self, pass_emails: list[str], session_idx: int = 0):
        """Return prefilled instructor log submission form"""
        # Clearances are prefilled using the option labels on the Google Form
        # itself (e.g. "Welding - TWD: TIG Welder"); if the table can't be read
        # we simply leave the tool checkboxes unselected.
        try:
            options = [
                o for area in get_instructor_log_tool_areas() for o in area["options"]
            ]
        except Exception as e:  # pylint: disable=broad-except
            log.warning(f"Unable to read instructor log form tool options: {e}")
            options = []
        tool_codes = _tool_prefill_labels(self.clearances, options)

        # Get form configuration
        form_base = get_config("forms/instructor_log/base_url")
        form_keys = get_config("forms/instructor_log/keys")
        form_values = get_config("forms/instructor_log/values")

        start_yyyy_mm_dd = self.start_time.strftime("%Y-%m-%d")
        result = f"{form_base}?usp=pp_url"
        result += (
            f"&{form_keys['instructor']}={urllib.parse.quote(self.instructor_name)}"
        )
        result += f"&{form_keys['date']}={start_yyyy_mm_dd}"
        result += (
            f"&{form_keys['hours']}={self.form_fmt_hours(self.hours[session_idx])}"
        )
        result += f"&{form_keys['class_name']}={urllib.parse.quote(self.name)}"
        if self.volunteer:
            result += (
                f"&{form_keys['volunteer']}="
                f"{urllib.parse.quote(form_values['volunteer_yes'])}"
            )
        if self.days > 1:
            session_type = (
                form_values["multi_session_wrapup"]
                if session_idx >= self.days - 1
                else form_values["multi_session_continue"]
            )
        else:
            session_type = form_values["single_session"]
        result += f"&{form_keys['session_type']}={urllib.parse.quote(session_type)}"
        result += (
            f"&{form_keys['pass_emails']}={urllib.parse.quote(', '.join(pass_emails))}"
        )
        result += f"&{form_keys['event_id']}={self.event_id or 'UNKNOWN'}"
        for tc in tool_codes:
            result += f"&{form_keys['tool_codes']}={urllib.parse.quote(tc)}"
        return result

    @property
    def start_time(self):
        """Return the start time of the class"""
        return min(s[0] for s in self.sessions)

    @property
    def end_time(self):
        """Return the very last point in time for the class (end of the last session)"""
        return max(s[1] for s in self.sessions)

    @property
    def days(self):
        """Returns days calculated from hours data"""
        return len(self.hours)

    @property
    def neon_id(self):
        """Backward compatibility: returns event_id"""
        return self.event_id

    def as_response(self, pass_emails=None):
        """Return a dict that can be used as a flask response, including prefill"""
        if not pass_emails:
            pass_emails = ["ATTENDEE_NAMES"]
        result = asdict(self)
        # Backward compatibility: include neon_id field
        result["neon_id"] = self.event_id
        return {
            **result,
            "prefill": self.prefill_form(pass_emails),
            "period": self.period.total_seconds() / (24 * 3600),
        }


def _class_refs_from_value(class_ref):
    """Normalize a Class Template reference to a list of string IDs/names."""
    if class_ref is None:
        return []
    if isinstance(class_ref, dict):
        return [str(class_ref.get("id", class_ref))]
    if not isinstance(class_ref, list):
        return [str(class_ref)]
    return [
        str(ref.get("id", ref)) if isinstance(ref, dict) else str(ref)
        for ref in class_ref
    ]


def _unwrap(row, field):
    """Lookup fields in Airtable vs Nocodb may be differently configured
    (e.g. many-to-many vs one-to-many). This causes a difference in
    data type that requires "unwrapping" many-to-many fields that are
    used as one-to-many, as in the Schedule table of airtable."""
    v = row.get(field)
    if isinstance(v, list):
        return v[0]
    return v


def get_class_automation_schedule_raw(include_rejected=True) -> Iterable[dict]:
    """Grab the current automated class schedule, raw data"""
    for row in get_all_records("class_automation", "schedule"):
        fields = row["fields"]
        if not fields.get("Sessions"):
            continue
        if not fields.get("Rejected") or include_rejected:
            yield row


def get_class_automation_schedule(include_rejected=True) -> Iterable[ScheduledClass]:
    """Grab the current automated class schedule"""
    for row in get_class_automation_schedule_raw(include_rejected):
        yield ScheduledClass.from_schedule(row)


def get_scheduled_class(rec):
    """Get the specific scheduled class row by reference"""
    result = get_record("class_automation", "schedule", rec)
    return ScheduledClass.from_schedule(result)


def get_notifications_after(tag, after_date):
    """Gets all logged targets that were sent after a specific date,
    including their date of ontification"""
    targets = defaultdict(list)
    for row in get_all_records_after("class_automation", "email_log", after_date):
        row_tag = row["fields"].get("Neon ID", "").strip()
        if isinstance(tag, re.Pattern):
            if tag.match(row_tag) is None:
                continue
        elif row_tag != str(tag):
            continue
        targets[row["fields"]["To"].lower()].append(
            safe_parse_datetime(row["fields"]["Created"])
        )
    return targets


def get_instructor_neon_id_map(require_teachable_classes=False, require_active=False):
    """Get a mapping of Neon ID to email address from the Capabilities table"""
    result = {}
    for row in get_all_records("class_automation", "capabilities"):
        fields = row["fields"]
        if fields.get("Email") is None or not fields.get("Neon ID"):
            continue
        if require_teachable_classes:
            classes = fields.get("Class") or []
            if (isinstance(classes, int) and classes > 0) or len(classes) == 0:
                continue
        if require_active and not fields.get("Active"):
            continue
        result[str(fields["Neon ID"]).strip()] = fields["Email"].strip()
    return result


def fetch_instructor_capabilities(neon_id):
    """Fetches capabilities for a specific instructor by Neon ID"""
    for row in get_all_records("class_automation", "capabilities"):
        f = row["fields"]

        # Match by Neon ID
        if str(f.get("Neon ID", "")).strip() != str(neon_id):
            continue

        result = {
            "id": str(row["id"]),
            "w9": f.get("W9 Form"),
            "direct_deposit": f.get("Direct Deposit Info"),
            "bio": f.get("Bio"),
            "classes": [],
            "private_instruction": [],
            "profile_pic": None,
        }
        log.info(str(row))
        if "Class" in f.keys():
            class_ids = _idref(row, "Class")
            result["classes"] = {
                str(c[0]): c[1] for c in zip(class_ids, f["Name (from Class)"])
            }
        if "Private Instruction" in f.keys():
            result["private_instruction"] = _idref(row, "Private Instruction")

        img = (f.get("Profile Pic") or [{"url": None}])[0]
        if img:
            result["profile_pic"] = (
                img.get("url")
                or f"{get_config('nocodb/requests/url')}/{img.get('path')}"
            )
        return result


def fetch_instructor_teachable_classes():
    """Fetch teachable classes from airtable"""
    instructor_caps: defaultdict[str, list[str]] = defaultdict(list)
    for row in get_all_records("class_automation", "capabilities"):
        fields = row["fields"]
        if not fields.get("Neon ID"):
            continue
        neon_id = str(fields["Neon ID"]).strip()
        if "Class" in fields.keys():
            instructor_caps[neon_id] += _idref(row, "Class")
    return instructor_caps


def get_all_class_templates(raw=True):
    """Get all class templates"""
    result = get_all_records("class_automation", "classes")
    if raw:
        yield from result
    for row in result:
        yield Class.from_template(row)


def get_class_template(cls_id: RecordID) -> Class:
    """Fetches a class template object from Airtable"""
    for row in get_all_class_templates():
        log.info(f"{row['id']} vs {cls_id}")
        if str(row["id"]) == str(cls_id):
            return Class.from_template(row)
    return None


def get_class_template_raw(cls_id: RecordID) -> dict | None:
    """Fetches the raw Airtable fields for a class template.

    Accepts either a Class Template record ID or class name.
    """
    name_match = None
    for row in get_all_records("class_automation", "classes"):
        if str(row["id"]) == str(cls_id):
            return row
        if name_match is None and str(row["fields"].get("Name")) == str(cls_id):
            name_match = row
    return name_match


def _schedule_payload(payload: dict) -> dict:
    """Build a Schedule payload from a Class Template reference.

    The class template reference is carried in the private
    ``CLASS_TEMPLATE_REF_KEY`` payload entry and is not inserted into the
    Schedule table. The template values are copied onto the row at insert
    time instead.

    ``Name (from Area)`` and ``Form Name (from Clearance)`` are short text
    fields on the Schedule table, so list-valued lookups from the Class
    Template are flattened to comma-separated strings before insert.
    """

    def _stringify_list_value(field, value):
        if field in ("Name (from Area)", "Form Name (from Clearance)") and isinstance(
            value, (list, tuple)
        ):
            return ", ".join(str(v) for v in value)
        return value

    cls_refs = _class_refs_from_value(payload.get(CLASS_TEMPLATE_REF_KEY))
    if not cls_refs:
        raise RuntimeError("Cannot add Schedule row without a class template reference")

    template = get_class_template_raw(cls_refs[0])
    if not template:
        raise RuntimeError(f"Class template {cls_refs[0]} not found")

    result = {
        key: value for key, value in payload.items() if key != CLASS_TEMPLATE_REF_KEY
    }
    fields = template["fields"]
    result["Name"] = _unwrap(fields, "Name")
    for field in SCHEDULE_TEMPLATE_FIELDS:
        if field in fields:
            result[field] = _stringify_list_value(field, fields[field])
    return result


def append_classes_to_schedule(payload):
    """Takes {Instructor, Email, Sessions, ...} and adds to schedule.

    The Class Template reference must be provided under
    ``CLASS_TEMPLATE_REF_KEY``; it is used to copy the template fields onto
    each Schedule row and is not written to Airtable.
    """
    assert isinstance(payload, list)
    payload = [_schedule_payload(row_payload) for row_payload in payload]
    return insert_records(payload, "class_automation", "schedule")


def append_custom_event_to_schedule(payload):
    """Insert a custom event Schedule row without a Class Template reference.

    The payload contains the plain Schedule fields directly. The frontend
    ``published`` boolean is converted to the Schedule ``Published`` field.
    """
    assert isinstance(payload, dict)
    published = bool(payload.pop("published", False))
    payload["Published"] = published
    payload.setdefault("Days", 1)
    payload.setdefault("Period", 0)
    return insert_records([payload], "class_automation", "schedule")


def get_role_intents():
    """Get all pending Discord role changes"""
    return get_all_records("people", "automation_intents")


def log_intents_notified(intents):
    """Update intent log record with the current timestamp"""
    for intent in intents:
        update_record(
            {"Last Notified": tznow().isoformat()},
            "people",
            "automation_intents",
            intent,
        )


def log_comms(tag, to, subject, status):
    """Logs the sending of comms in Airtable"""
    status, content = insert_records(
        [{"To": to, "Subject": subject, "Status": status, "Neon ID": str(tag)}],
        "class_automation",
        "email_log",
    )
    if status != 200:
        raise RuntimeError(content)


def _tool_code(v) -> str | None:
    """Normalize a tool code for matching clearance codes to tools."""
    if v is None:
        return None
    code = str(v).strip().upper()
    return code or None


def _as_list(v) -> list[str]:
    """Normalize an Airtable/NocoDB list, lookup or link field into strings.

    Lookup fields come back as lists of display values, or (through some
    NocoDB endpoints) as a JSON-encoded or comma-separated string.
    """
    if v is None:
        return []
    if isinstance(v, str):
        text = v.strip()
        if text.startswith("["):
            try:
                v = json.loads(text)
            except ValueError:
                return [text] if text else []
        else:
            return [a.strip() for a in text.split(",") if a.strip()]
    if isinstance(v, dict):
        v = [v]
    if not isinstance(v, list):
        return []
    return [str(a).strip() for a in v if str(a).strip()]


def _first_area(v) -> str | None:
    """Return the first area from Airtable/NocoDB tool area field formats."""
    areas = _as_list(v)
    return areas[0] if areas else None


def _tool_areas_by_code() -> dict[str, str]:
    """Map a clearance code to the shop area of the tool that carries it.

    Tools are coded per-machine (e.g. `SBL1`, `SBL2`) while clearance codes
    are the shared prefix (`SBL`), so codes are shortened with
    `clearance_short` before matching. Tools may also link to the clearance
    they require directly; that link is preferred when it's present.
    """
    result = {}
    for row in get_tools():
        fields = row.get("fields") or {}
        area = _first_area(fields.get("Name (from Shop Area)"))
        if not area:
            continue
        codes = [
            clearance_short(c)
            for c in _as_list(fields.get("Clearance Code (from Clearance Required)"))
        ] or [clearance_short(fields.get("Tool Code"))]
        for code in codes:
            if code and code not in result:
                result[code] = area
    return result


def _class_areas_by_code() -> dict[str, str]:
    """Map a clearance code to the area of the classes that grant it.

    Clearance Codes rows don't record an area, so it comes from the class
    templates that award the clearance (their Area), which is also what the
    instructor dashboard groups classes by.
    """
    result = {}
    for row in get_all_records("class_automation", "classes"):
        fields = row.get("fields") or {}
        area = _first_area(fields.get("Name (from Area)"))
        if not area:
            continue
        for clearance in _as_list(fields.get("Form Name (from Clearance)")):
            code = clearance_short(clearance)
            if code and code not in result:
                result[code] = area
    return result


def _clearance_areas_by_code() -> dict[str, str]:
    """Map every clearance code to the area it belongs to, from the DB.

    Classes are the most complete source (a clearance is taught by a class in
    a given area), with the shop area of the tools carrying a clearance used
    to fill in anything no class teaches.
    """
    result = _class_areas_by_code()
    for code, area in _tool_areas_by_code().items():
        result.setdefault(code, area)
    return result


# Clearance codes are edited by hand, so the instructor log form's tool
# options are re-read periodically rather than on every page load.
TOOL_OPTIONS_TTL_SEC = 600
_tool_options_cache = TTLCache(TOOL_OPTIONS_TTL_SEC)


FORM_AREA_OTHER = "Other"


def _area_label(area: str) -> str:
    """Area a clearance is grouped under, from the database alone.

    Clearances that no class grants and no tool requires have no area to group
    them by, and land in "Other".
    """
    return (area or "").strip() or FORM_AREA_OTHER


def _parse_clearance(row: dict[str, Any]) -> dict[str, str] | None:
    """Convert a Clearance Codes table row into a tool checkbox option.

    The option `value` is the exact label of the matching checkbox on the
    Google Form, which is `<area> - <Form Name>`; Google silently drops answers
    that don't match an option label, so it's rebuilt here from the table's
    "Form Name" field (e.g. `TWD: TIG Welder`) and the clearance's shop area.
    """
    form_name = str(row.get("name") or row.get("code") or "").strip()
    if not form_name:
        return None
    code = str(row.get("code") or "").strip().upper()
    if " - " in form_name:
        # Rows that already spell out the area prefix verbatim
        area, _, form_name = form_name.partition(" - ")
    else:
        area = _area_label(str(row.get("area") or ""))
    area = area.strip()
    prefixed_code, _, name = form_name.partition(":")
    return {
        "value": f"{area} - {form_name.strip()}",
        "area": area,
        "code": code or prefixed_code.strip().upper(),
        "name": name.strip() or form_name.strip(),
    }


def get_instructor_log_tool_options() -> list[dict[str, str]]:
    """Tool clearance checkbox options for the instructor log form, from the
    Class Automation > Clearance Codes table

    Cached briefly, as these are read for every class listed on the log form.
    """
    cached = _tool_options_cache.get("options")
    if cached is not None:
        return cached
    options = [o for o in map(_parse_clearance, get_clearance_codes()) if o]
    _tool_options_cache.set("options", options)
    return options


def get_instructor_log_tool_areas() -> list[dict[str, Any]]:
    """Tool clearance checkbox options for the instructor log form, grouped by
    shop area"""
    groups: dict[str, list[dict[str, str]]] = {}
    for opt in get_instructor_log_tool_options():
        groups.setdefault(opt["area"], []).append(
            {"value": opt["value"], "code": opt["code"], "name": opt["name"]}
        )
    return [
        {
            "area": area,
            "options": sorted(options, key=lambda o: o["name"].lower()),
        }
        for area, options in sorted(groups.items())
    ]


def _tool_prefill_labels(
    clearances: Iterable[str], options: Iterable[dict[str, Any]]
) -> list[str]:
    """Match class clearances to the tool checkbox labels of the Google Form.

    Clearances on a class are written as codes ("SBL"), tool names
    ("Sandblaster") or "CODE: Name" strings, so match all three.
    """
    by_code = {}
    by_name = {}
    for opt in options:
        if opt.get("code"):
            by_code[str(opt["code"]).strip().upper()] = opt["value"]
        if opt.get("name"):
            by_name[str(opt["name"]).strip().upper()] = opt["value"]
    result = []
    for clearance in clearances:
        key = str(clearance).strip()
        label = by_code.get(
            key.split(":", maxsplit=1)[0].strip().upper()
        ) or by_name.get(key.upper())
        if label:
            result.append(label)
    return result


def get_clearance_codes() -> list[dict[str, Any]]:
    """Fetch clearance codes for private instruction preferences.

    These records populate the options that instructors choose from, and the
    selected record IDs are written to the linked Private Instruction field on
    their Instructor Capabilities record.
    """
    areas = _clearance_areas_by_code()
    result = []
    for row in get_all_records("class_automation", "clearance_codes"):
        fields = row["fields"]
        code = fields.get("Code")
        result.append(
            {
                "id": str(row["id"]),
                "code": code,
                "name": fields.get("Form Name") or code,
                "area": areas.get(clearance_short(code)),
            }
        )
    return sorted(result, key=lambda c: (c["code"] or c["name"] or "").lower())


def get_class_areas() -> list[dict[str, Any]]:
    """Fetch class scheduling areas from the Tools & Equipment base.

    These records populate the Areas chip selector on the custom event form.
    """
    result = []
    for row in get_areas():
        fields = row["fields"]
        result.append({"id": str(row["id"]), "name": fields.get("Name")})
    return sorted(result, key=lambda a: (a["name"] or "").lower())


DEFAULT_CLASS_LEVELS = [
    "Workshop",
    "Beginner Project",
    "Beginner Skills",
    "Intermediate",
]


def get_class_levels() -> list[str]:
    """Return valid Level options for custom events."""
    return list(DEFAULT_CLASS_LEVELS)


def set_instructor_private_instruction(
    record_id: str, clearance_code_ids: Iterable[str]
) -> None:
    """Set the Private Instruction field on an Instructor Capabilities record.

    `clearance_code_ids` are record IDs from the Clearance Codes table.
    """
    status, content = update_record(
        {
            "Private Instruction": [
                _refid(str(c), "class_automation", "capabilities")
                for c in clearance_code_ids
            ],
        },
        "class_automation",
        "capabilities",
        record_id,
    )
    if status != 200:
        raise RuntimeError(
            f"Error updating private instruction for {record_id}: {content}"
        )


def set_instructor_notes(record_id: str, notes: str) -> None:
    """Set the Notes field on an Instructor Capabilities record."""
    status, content = update_record(
        {"Notes": notes},
        "class_automation",
        "capabilities",
        record_id,
    )
    if status != 200:
        raise RuntimeError(
            f"Error updating instructor notes for {record_id}: {content}"
        )


def respond_class_automation_schedule(eid: RecordID, pub: bool) -> ScheduledClass:
    """Confirm or unconfirm a row in the Schedule table of class automation"""
    t = tznow().isoformat()
    data = {
        "Confirmed": t if pub is True else "",
        "Rejected": t if pub is False else "",
    }
    status, result = update_record(data, "class_automation", "schedule", eid)
    if status != 200:
        raise RuntimeError(f"Error updating class schedule state for {eid}: {result}")
    return get_scheduled_class(eid)


def apply_violation_accrual(vid, accrued):
    """Sets the Accrued value of a Violation"""
    return update_record({"Accrued": accrued}, "policy_enforcement", "violations", vid)


def set_booked_resource_id(airtable_id, resource_id):
    """Set the Booked resource ID for a given tool"""
    return update_record(
        {"BookedResourceId": resource_id},
        "tools_and_equipment",
        "tools",
        airtable_id,
    )


def update_class_automation_schedule(eid: RecordID, data: dict) -> ScheduledClass:
    """Update fields on a row in the Schedule table of class automation."""
    status, result = update_record(data, "class_automation", "schedule", eid)
    if status != 200:
        raise RuntimeError(f"Error updating class schedule row {eid}: {result}")
    return get_scheduled_class(eid)


def update_class_automation_schedule_from_template(
    eid: RecordID, cls_id: RecordID, data: dict
) -> ScheduledClass:
    """Update a Schedule row and re-copy class template fields onto it.

    Schedule rows are unlinked from Class Templates, so editing a proposal
    through the scheduler must refresh the copied template fields in addition
    to the updated scheduling fields.
    """
    data = {**data, CLASS_TEMPLATE_REF_KEY: [cls_id]}
    return update_class_automation_schedule(eid, _schedule_payload(data))


def mark_schedule_supply_request(eid: RecordID, state) -> ScheduledClass:
    """Mark a Scheduled class as needing supplies or fully supplied"""
    status, result = update_record(
        {"Supply State": state},
        "class_automation",
        "schedule",
        eid,
    )
    if status != 200:
        raise RuntimeError(f"Error setting supply state for {eid}: {result}")
    return get_scheduled_class(eid)


def mark_schedule_volunteer(eid: RecordID, volunteer: bool) -> ScheduledClass:
    """Mark volunteership or desire to run the Scheduled class for pay"""
    status, result = update_record(
        {"Volunteer": volunteer}, "class_automation", "schedule", eid
    )
    if status != 200:
        raise RuntimeError(f"Error setting volunteer status for {eid}: {result}")
    return get_scheduled_class(eid)


def get_tools():
    """Get all tools in the tool DB"""
    return get_all_records("tools_and_equipment", "tools")


def get_tool_code_options() -> list[dict[str, str]]:
    """Return tools with their codes for choosing `tool_code` wiki tags.

    Codes are normalized to upper case and de-duplicated, and entries without
    a tool code are skipped. Results are sorted by tool name then code.
    """
    result = []
    seen = set()
    for row in get_tools():
        fields = row.get("fields") or {}
        code = _tool_code(fields.get("Tool Code") or fields.get("Tool_Code"))
        if not code or code in seen:
            continue
        seen.add(code)
        name = str(fields.get("Tool Name") or fields.get("Name") or "").strip()
        area = _first_area(fields.get("Name (from Shop Area)") or fields.get("Areas"))
        result.append({"code": code, "name": name, "area": area or ""})
    return sorted(result, key=lambda t: (t["name"].lower(), t["code"]))


@dataclass
class RecertConfig:  # pylint: disable=too-few-public-methods, too-many-instance-attributes
    """All metadata used to inform whether or not a member's clearance should undergo
    recertification, and how the recert happens (e.g. quiz vs instruction)"""

    tool: ToolCode
    tool_name: str
    quiz_url: str
    expiration: datetime.timedelta
    bypass_hours: int
    bypass_tools: set[ToolCode]
    bypass_cutoff: datetime.timedelta
    humanized: str

    def as_dict(self) -> dict[str, Any]:
        """Convert the instance to a dictionary for serialization."""
        return {
            "tool": self.tool,
            "tool_name": self.tool_name,
            "quiz_url": self.quiz_url,
            "expiration_sec": self.expiration.total_seconds(),
            "bypass_hours": self.bypass_hours,
            "bypass_tools": list(self.bypass_tools),
            "bypass_cutoff_sec": self.bypass_cutoff.total_seconds(),
            "humanized": self.humanized,
        }


def get_tool_recert_configs_by_code() -> dict[ToolCode, RecertConfig]:
    """Returns formatted recertification configs, keyed by tool code"""
    tool_configs = {}
    cutoff = datetime.timedelta(
        days=int(get_config("general/recertification/bypass_hours_window_days"))
    )
    for t in get_tools():
        f = t["fields"]
        if not f.get("Tool Code"):
            continue
        cfg = RecertConfig(
            tool=str(f.get("Tool Code")),
            tool_name=f.get("Tool Name") or "UNKNOWN",
            quiz_url=f.get("Recert Quiz"),
            expiration=datetime.timedelta(days=f.get("Days until Recert Needed") or 0),
            bypass_hours=int(f.get("Reservation Hours to Skip Recert") or 0),
            bypass_tools=set(
                (f.get("Tool Code (from Related Tools for Recert)") or [])
                + [f.get("Tool Code")]
            ),
            bypass_cutoff=cutoff,
            humanized=f.get("Recertification"),
        )
        if not cfg.tool or not cfg.expiration:
            continue
        tool_configs[cfg.tool] = cfg
    return tool_configs


@dataclass
class PendingRecert:
    """Represents a pending recertification in the Recertifications table in Airtable"""

    neon_id: NeonID
    tool_code: ToolCode
    inst_deadline: datetime.datetime
    res_deadline: datetime.datetime
    notified: datetime.datetime
    suspended: bool
    rec_id: RecordID | None


def get_pending_recertifications() -> Iterable[PendingRecert]:
    """Get all pending recerts"""
    for rec in get_all_records("people", "recertification"):
        if not rec["fields"].get("Tool Code"):
            continue
        yield PendingRecert(
            neon_id=str(rec["fields"]["Neon ID"]),
            tool_code=str(rec["fields"]["Tool Code"]).strip(),
            inst_deadline=dateparser.parse(
                rec["fields"]["Instruction Deadline"]
            ).astimezone(tz),
            res_deadline=dateparser.parse(
                rec["fields"]["Reservation Deadline"]
            ).astimezone(tz),
            notified=(
                dateparser.parse(rec["fields"].get("Notified")).astimezone(tz)
                if rec["fields"].get("Notified")
                else None
            ),
            suspended=bool(rec["fields"].get("Suspended")),
            rec_id=rec["id"],
        )


def insert_pending_recertification(
    neon_id: str,
    tool_code: str,
    inst_deadline: datetime.datetime,
    res_deadline: datetime.datetime,
):
    """Inserts a new recertification into the pending recertifications table"""
    return insert_records(
        [
            {
                "Neon ID": neon_id,
                "Tool Code": tool_code,
                "Instruction Deadline": inst_deadline.strftime("%Y-%m-%d"),
                "Reservation Deadline": res_deadline.strftime("%Y-%m-%d"),
            }
        ],
        "people",
        "recertification",
    )


def update_pending_recertification(
    rec: str, inst_deadline=None, res_deadline=None, suspended=None
):
    """Update pending recertification"""
    data = {}
    if inst_deadline:
        data["Instruction Deadline"] = inst_deadline.strftime("%Y-%m-%d")
    if res_deadline:
        data["Reservation Deadline"] = res_deadline.strftime("%Y-%m-%d")
    if suspended is not None:
        data["Suspended"] = suspended

    _, content = update_record(
        data,
        "people",
        "recertification",
        rec,
    )
    return content


def remove_pending_recertification(rec: str):
    """Deletes a recertification by record ID"""
    return delete_record("people", "recertification", rec)


def log_recerts_notified(recerts):
    """Update recert log record with the current timestamp"""
    for recert in recerts:
        update_record(
            {"Notified": tznow().isoformat()},
            "people",
            "recertification",
            recert,
        )


def get_reports_for_tool(airtable_id, back_days=90):
    """Fetches all tool reports tagged with a particular tool record in Airtable"""
    for r in get_all_records_after(
        "tools_and_equipment",
        "tool_reports",
        tznow() - datetime.timedelta(days=back_days),
    ):
        # Linked fields are represented differently by Airtable (list of
        # record IDs) and NocoDB (list of `{"id": ...}` objects), and the
        # record ID itself may be an int in NocoDB. Normalize both sides
        # before comparing.
        if str(airtable_id) not in {
            str(rec_id) for rec_id in _idref(r, "Equipment Record")
        }:
            continue
        yield {
            "t": safe_parse_datetime(r["fields"].get("Created")),
            "date": r["fields"].get("Created"),
            "name": r["fields"].get("Name"),
            "state": r["fields"].get("Current equipment status"),
            "email": r["fields"].get("Email"),
            "message": r["fields"].get("What's the problem?"),
            "summary": r["fields"].get("Actions taken"),
            "asana": r["fields"].get("Asana Link"),
        }


def get_areas():
    """Get all areas in the Area table"""
    return get_all_records("tools_and_equipment", "areas")


def insert_signin(evt):
    """Insert sign-in event into Airtable.

    Sign-ins are append-only log records, so on read timeout we opt into a
    retry even though the first attempt may have committed and produced a
    duplicate. A duplicate sign-in record is easier for staff to reconcile
    than a missing one.
    """
    return insert_records([evt], "people", "sign_ins", retry_timeouts=True)


def get_all_announcements():
    """Fetches and returns all announcements in the table"""
    return list(get_all_records("people", "sign_in_announcements"))


def get_all_tech_bios():
    """Fetches and returns all tech bios and photos from airtable/nocodb"""
    return list(get_all_records("people", "volunteers_staff"))


SIGNIN_FIELDS = (
    "Created",
    "Email",
    "Full Name",
    "Am Member",
    "Status",
    "Clearances",
    "Violations",
)


def get_signins_between(start, end) -> Iterable[SignInEvent | None]:
    """Fetches all sign-in data between two dates; or after `start` if `end` is None"""
    if not end:
        for rec in get_all_records_after(
            "people", "sign_ins", start, fields=SIGNIN_FIELDS
        ):
            yield SignInEvent.from_airtable(rec)
    else:
        for rec in get_all_records_between(
            "people", "sign_ins", start, end, fields=SIGNIN_FIELDS
        ):
            yield SignInEvent.from_airtable(rec)


def get_policy_sections():
    """Gets all sections of policy that require enforcement"""
    return get_all_records("policy_enforcement", "sections")


def get_policy_violations():
    """Returns all policy violations"""
    rows = get_all_records("policy_enforcement", "violations")
    return [v for v in rows if v["fields"].get("Onset")]


def get_policy_fees():
    """Returns all fees in the table"""
    rows = get_all_records("policy_enforcement", "fees")
    return [f for f in rows if f["fields"].get("Created")]


def create_fees(fees, batch_size=10):
    """Create fees for each violation and fee amount in the map"""
    data = [
        {
            "Created": t,
            "Violation": [_refid(vid, "policy_enforcement", "fees")],
            "Amount": amt,
        }
        for vid, amt, t in fees
    ]
    for i in range(0, len(data), batch_size):
        batch = data[i : i + batch_size]
        rep = insert_records(batch, "policy_enforcement", "fees")
    return rep


def _day_trunc(d):
    return d.replace(hour=0, minute=0, second=0, microsecond=0)


def _forecast_override_key(shift_start) -> str:
    """Return the calendar key (YYYY-MM-DD AM/PM) for a shift override record"""
    d = safe_parse_datetime(shift_start)
    ap = "AM" if d.hour < 12 else "PM"
    return f"{d.strftime('%Y-%m-%d')} {ap}"


def _forecast_override_fields(include_pii: bool) -> list[str]:
    """Fields needed from the forecast overrides table."""
    fields = ["Shift Start", "Override", "Last Modified"]
    if include_pii:
        fields.append("Last Modified By")
    return fields


def _forecast_override_records(start=None, end=None, include_pii=False):
    """Fetch forecast override records, optionally bounded to a date range."""
    fields = _forecast_override_fields(include_pii)
    if start is not None and end is not None:
        return get_all_records_between(
            "people",
            "shop_tech_forecast_overrides",
            start,
            end,
            field="Shift Start",
            fields=fields,
        )

    params: dict[str, Any] = {}
    _apply_fields_param("people", "shop_tech_forecast_overrides", params, fields)
    return get_all_records("people", "shop_tech_forecast_overrides", params)


def get_forecast_overrides(
    include_pii, start=None, end=None
) -> Iterable[tuple[str, ForecastOverride]]:
    """Gets forecast overrides, optionally bounded to a date range."""
    for r in _forecast_override_records(start, end, include_pii):
        if r["fields"].get("Shift Start", None) is None:
            continue
        techs = r["fields"].get("Override", "").split("\n")
        last_modified = (
            f"{r['fields'].get('Last Modified By', 'Unknown')} "
            f"on {r['fields']['Last Modified']}"
        )

        if not include_pii:  # "First name" only if no PII allowed
            techs = [t.split(" ")[0] for t in techs]
            last_modified = r["fields"]["Last Modified"]
        yield _forecast_override_key(r["fields"]["Shift Start"]), (
            r["id"],
            techs if techs != [""] else [],
            last_modified,
        )


def get_forecast_override(date, ap) -> tuple[str, str] | None:
    """Get the current record id and Last Modified timestamp for a shift override.

    Returns None when no override exists for the given shift."""
    parsed = safe_parse_datetime(date).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    end = parsed.replace(hour=23, minute=59, second=59, microsecond=999999)
    target = f"{parsed.strftime('%Y-%m-%d')} {ap.upper()}"

    records = get_all_records_between(
        "people",
        "shop_tech_forecast_overrides",
        parsed,
        end,
        field="Shift Start",
        fields=["Shift Start", "Last Modified"],
    )
    for r in records:
        if r["fields"].get("Shift Start", None) is None:
            continue
        if _forecast_override_key(r["fields"]["Shift Start"]) == target:
            return r["id"], r["fields"].get("Last Modified")
    return None


def delete_forecast_override(rec):
    """Deletes a shift override by its id"""
    _, content = delete_record("people", "shop_tech_forecast_overrides", rec)
    return content


def set_forecast_override(  # pylint: disable=too-many-arguments
    rec, date, ap, techs, orig, editor_email, editor_name
):
    """Upserts a shop tech shift override.

    Stores a delta of the override relative to the default shift people (orig).
    Lines starting with '+' indicate additions, '-' indicate removals.
    This ensures newly enrolled techs with matching default shifts
    automatically appear in previously-overridden shifts.
    """
    ap = ap.lower()
    date = safe_parse_datetime(date).replace(
        hour=10 if ap.lower() == "am" else 16, minute=0, second=0, tzinfo=tz
    )
    # Compute delta: +Name for additions, -Name for removals
    orig_set = set(orig or [])
    techs_set = set(techs or [])
    additions = sorted(techs_set - orig_set)
    removals = sorted(orig_set - techs_set)
    delta_lines = [f"+{t}" for t in additions] + [f"-{t}" for t in removals]

    # If delta is empty and an override record exists, delete it.
    # If delta is empty and no record exists, no-op.
    if not delta_lines:
        if rec is not None:
            return delete_record("people", "shop_tech_forecast_overrides", rec)
        return 200, None

    data = {
        "Shift Start": date.isoformat(),
        "Override": "\n".join(delta_lines),
        "Last Modified By": f"{editor_name} ({editor_email})",
    }
    if rec is not None:
        return update_record(data, "people", "shop_tech_forecast_overrides", rec)
    return insert_records([data], "people", "shop_tech_forecast_overrides")


def insert_quiz_result(
    submitted: datetime.datetime,
    email: str,
    tool_codes: list[str],
    data: dict,
    points_scored: int,
    points_to_pass: int,
):  # pylint: disable=too-many-arguments
    """Insert sign-in event into Airtable"""
    return insert_records(
        [
            {
                "Submitted": submitted.astimezone(tz).isoformat(),
                "Email": email,
                "Tool Codes": ",".join(tool_codes),
                "Data": json.dumps(data),
                "Points Scored": points_scored,
                "Points to Pass": points_to_pass,
            },
        ],
        "class_automation",
        "quiz_results",
    )


def get_latest_passing_quizzes_by_email_and_tool(
    after: datetime.datetime | None = None,
) -> dict[tuple[NeonID, ToolCode], datetime.datetime]:
    """Returns a dict of the most recent date a quiz was passed for a specific email and tool"""
    result: dict[tuple[NeonID, ToolCode], datetime.datetime] = {}
    for row in get_all_records("class_automation", "quiz_results"):
        f = row["fields"]
        log.info(f"row {f}")
        if int(f.get("Points Scored") or 0) < int(f.get("Points to Pass") or 999):
            log.debug("Not passing; ignoring")
            continue

        d = safe_parse_datetime(f["Submitted"])
        if after and d < after:
            continue
        for tc in f["Tool Codes"].split(","):
            k = (f["Email"].strip().lower(), tc.strip().upper())
            result[k] = d if k not in result else max(d, result[k])
    return result


def get_storage_agreements() -> Iterable[dict[str, Any]]:
    """Gets all storage agreements from Airtable"""
    for row in get_all_records("people", "storage_agreements"):
        fields = row["fields"]
        yield {
            **fields,
            "id": row["id"],
            "Start Date": (
                safe_parse_datetime(fields["Start Date"])
                if fields.get("Start Date")
                else None
            ),
            "End Date": (
                safe_parse_datetime(fields["End Date"])
                if fields.get("End Date")
                else None
            ),
        }


class AirtableCache(WarmDict):
    """Prefetches airtable data for faster lookup"""

    NAME = "airtable"
    REFRESH_PD_SEC = datetime.timedelta(hours=24).total_seconds()
    RETRY_PD_SEC = datetime.timedelta(minutes=5).total_seconds()

    def refresh(self):
        """Refresh values; called every REFRESH_PD"""
        self.log.info("Beginning AirtableCache refresh")
        self["announcements"] = get_all_announcements()
        self["violations"] = get_policy_violations()
        self.log.info(
            f"AirtableCache refresh complete; {len(self['announcements'])} announcements, "
            f"{len(self['violations'])} violations loaded. "
            f"Next update in {self.REFRESH_PD_SEC} seconds"
        )

    def violations_for(self, account_id):
        """Check member for storage violations"""
        for pv in self["violations"]:
            if str(pv["fields"].get("Neon ID")) != str(account_id) or pv["fields"].get(
                "Closure"
            ):
                continue
            yield pv

    def announcements_after(
        self, d: datetime.datetime, roles, clearances: Iterable[ClearanceCodeFull]
    ):
        """Gets all announcements, excluding those before `d`"""
        now = tznow()

        # Neon clearance data is of the format `<TOOL_CODE>: <TOOL_NAME>`.
        # announcements_after expects a set of tool names.
        log.info(f"Clearances: {clearances}")
        tool_names = [n.split(":")[1].strip() for n in clearances if ":" in n]

        for row in self["announcements"]:
            adate = safe_parse_datetime(row["fields"].get("Published", "2024-01-01"))
            if adate <= d or adate > now:
                continue

            tools = set(row["fields"].get("Tool Name (from Tool Codes)", []))
            if len(tools) > 0:
                cleared_for_tool = False
                for c in tool_names:
                    if c in tools:
                        cleared_for_tool = True
                        break
                if not cleared_for_tool:
                    continue

            for r in row["fields"].get("Roles", []):
                if r in roles:
                    yield {
                        "Title": row["fields"].get("Title"),
                        "Message": row["fields"].get("Message"),
                    }
                    break


cache = AirtableCache()


def get_all_instructor_capabilities_formatted():
    """Fetches and returns all instructor bios and photos from airtable/nocodb"""
    clearance_code_names = {c["id"]: c["name"] for c in get_clearance_codes()}
    bios = []
    for inst in get_all_records("class_automation", "capabilities"):
        fields = inst["fields"]
        bio = {
            "id": str(inst["id"]),
            "name": fields.get("Instructor") or "unknown",
            "email": fields.get("Email") or "unknown",
            "neon_id": fields.get("Neon ID") or None,
            "active": fields.get("Active") or False,
            "w9": fields.get("W9 Form"),
            "direct_deposit": fields.get("Direct Deposit Info"),
            "bio": fields.get("Bio"),
            "notes": fields.get("Notes") or "",
            "profile_pic": None,
            "classes": [],
            "private_instruction": [],
            "private_instruction_codes": csv_list(
                fields.get("Code (from Private Instruction)")
            ),
            "private_instruction_names": [],
        }

        # Handle profile picture
        img = (fields.get("Profile Pic") or [{"url": None}])[0]
        if img:
            bio["profile_pic"] = (
                img.get("url")
                or f"{get_config('nocodb/requests/url')}/{img.get('path')}"
            )

        # Handle classes
        if "Class" in fields.keys():
            class_ids = _idref(inst, "Class")
            bio["classes"] = {
                str(c[0]): c[1] for c in zip(class_ids, fields["Name (from Class)"])
            }

        # Handle private instruction tool links
        if "Private Instruction" in fields.keys():
            bio["private_instruction"] = _idref(inst, "Private Instruction")

        bio["private_instruction_names"] = [
            clearance_code_names[str(cc_id)]
            for cc_id in bio["private_instruction"]
            if str(cc_id) in clearance_code_names
        ]

        bios.append(bio)
    return bios


def fetch_airtable_backup(dest: str) -> int:
    """Writes a tarball of all data in every configured Airtable table.

    Args:
        dest: the output location for the tarball
    Returns:
        File size
    """
    return write_backup_tar(
        dest,
        get_config("airtable/data"),
        get_airtable_schema,
        get_all_records,
        skip_tables=("token", "base_id"),
    )
