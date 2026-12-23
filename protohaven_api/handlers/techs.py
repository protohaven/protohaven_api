# pylint: disable=too-many-lines
"""Site for tech leads to manage shop techs"""

import datetime
import json
import logging
import re
from collections import defaultdict
from concurrent import futures
from functools import lru_cache
from typing import Any

from flask import Blueprint, Response, current_app, redirect, request, session
from flask_sock import Sock

from protohaven_api.automation import comms
from protohaven_api.automation.classes import events as eauto
from protohaven_api.automation.techs import techs as tauto
from protohaven_api.config import get_config, safe_parse_datetime, tz, tznow
from protohaven_api.integrations import (
    airtable,
    eventbrite,
    neon,
    sales,
    wiki,
    wyze,
)
from protohaven_api.integrations.data.warm_cache import TTLCache
from protohaven_api.integrations.models import Role
from protohaven_api.rbac import am_lead_role, am_neon_id, am_role, require_login_role

page = Blueprint("techs", __name__, template_folder="templates")


log = logging.getLogger("handlers.techs")


@page.route("/tech_lead")
def techs_selector():
    """Used previously. This redirects to the new endpoint"""
    return redirect("/techs")


@page.route("/techs")
def techs_dash():
    """Return svelte compiled static page for dashboard"""
    return current_app.send_static_file("svelte/techs.html")


@page.route("/_app/immutable/<typ>/<path>")
def techs_dash_svelte_files(typ, path):
    """Return svelte compiled static page for dashboard"""
    return current_app.send_static_file(f"svelte/_app/immutable/{typ}/{path}")


TECH_ONLY_PREFIX = "(SHOP TECH ONLY)"

# Some areas we exclude from results as they are never needed during operations.
EXCLUDED_AREAS = [
    "Back Yard",
    "Kitchen",
    "Digital",
    "Design Hub",
    "Hand Tools",
    "Staff Room",
    "Maintenance",
    "Conference Room",
    "Design Classroom",
    "Class Supplies",
    "Custodial Room",
    "Rack Storage",
    "Right Restroom",
    "Left Restroom",
    "Other",
    "Rental Room",
]


def _neon_info_for_attendee(attendee: Any) -> dict[str, Any]:
    """Best-effort join of Neon membership status and roles for an Eventbrite attendee."""
    return neon.cached_membership_and_roles(attendee.email)


def _clearance_for_tool(code: str | None, clearance_codes: set[str]) -> str | None:
    """Resolve a tool code to its matching Clearance Codes entry, or None."""
    if not code:
        return None
    canonical = code.rstrip("0123456789")
    if canonical in clearance_codes:
        return canonical
    return code if code in clearance_codes else None


def _fetch_tool_states(now):
    tool_states = []
    now = now.astimezone(tz)
    clearance_codes = {
        str(row["code"]).strip().upper()
        for row in airtable.get_clearance_codes()
        if row.get("code") and str(row["code"]).strip()
    }
    for t in airtable.get_tools():
        fields = t["fields"]
        status = fields.get("Current Status") or "Unknown"
        msg = fields.get("Status Message") or "Unknown"
        modified = fields.get("Status last modified")
        date = modified or ""
        if modified:
            modified = (now - safe_parse_datetime(modified)).days
            date = safe_parse_datetime(date).strftime("%Y-%m-%d")
        else:
            modified = 0
        raw_code = fields.get("Tool Code")
        code = (
            str(raw_code).strip().upper()
            if raw_code and str(raw_code).strip()
            else None
        )
        tool_states.append(
            {
                "status": status,
                "name": fields["Tool Name"],
                "area": fields["Name (from Shop Area)"],
                "code": code,
                "clearance_code": _clearance_for_tool(code, clearance_codes),
                "reservable": bool(fields.get("Reservable", False)),
                "modified": modified,
                "message": msg,
                "date": date,
            }
        )
    return tool_states


@page.route("/techs/tool_state")
def techs_tool_state():
    """Fetches info on current state of tools"""
    return _fetch_tool_states(tznow())


@page.route("/techs/docs_state")
def techs_docs_state():
    """Fetches the state of documentation for all tool pages in the wiki"""
    return wiki.get_tool_docs_summary()


@page.route("/techs/members")
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.SHOP_TECH,
    redirect_to_login=False,
)
def techs_members():
    """Fetches sign-in information for members within a date range"""
    start_raw = request.values.get("start")
    start = (safe_parse_datetime(start_raw) if start_raw else tznow()).replace(
        hour=0, minute=0, second=0, tzinfo=tz
    )

    end_raw = request.values.get("end")
    if end_raw:
        end = safe_parse_datetime(end_raw).replace(
            hour=23, minute=59, second=59, tzinfo=tz
        )
    else:
        end = start.replace(hour=23, minute=59, second=59)

    log.info(f"Fetching signins from {start} to {end}")
    return [
        {
            k: getattr(s, k)
            for k in (
                "name",
                "status",
                "email",
                "member",
                "clearances",
                "violations",
                "created",
            )
        }
        for s in airtable.get_signins_between(start, end)
    ]


@lru_cache(maxsize=1)
def _tool_areas():
    return {
        a["fields"]["Name"].strip()
        for a in airtable.get_areas()
        if a["fields"]["Name"] not in EXCLUDED_AREAS
    }


@page.route("/techs/area_leads")
def techs_area_leads():
    """Fetches the mapping of areas to area leads"""
    areas = _tool_areas()
    area_map: dict[str, list[dict[str, Any]]] = {a: [] for a in areas}
    extras_map = defaultdict(list)

    fields = [
        "First Name",
        neon.CustomField.AREA_LEAD,
    ]

    if am_role(Role.SHOP_TECH) or am_lead_role():
        fields = fields + [
            "Last Name",
            "Preferred Name",
            "Email 1",
            neon.CustomField.PRONOUNS,
            neon.CustomField.SHOP_TECH_SHIFT,
        ]

    for t in neon.search_members_with_role(Role.SHOP_TECH, fields):
        for a in t.area_lead:
            data = {
                "neon_id": t.neon_id,
                "name": t.name,
                "email": t.email,
                "shift": t.shop_tech_shift,
            }
            if a not in area_map:
                extras_map[a].append(data)
            else:
                area_map[a].append(data)
    return {"area_leads": area_map, "other_leads": dict(extras_map)}


@page.route("/techs/area_leads/remove", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def techs_area_leads_remove():
    """Unsets a single area lead assignment on a Neon account, leaving any
    other areas that account leads intact"""
    data = request.json or {}
    nid = data.get("neon_id")
    area = str(data.get("area") or "").strip()
    if not nid or not area:
        return Response("neon_id and area are required", status=400)

    member = neon.search_member_by_neon_id(nid, [neon.CustomField.AREA_LEAD])
    if not member:
        return Response(f"Neon account {nid} not found", status=404)

    remaining = [a for a in member.area_lead if a.strip().lower() != area.lower()]
    if len(remaining) == len(member.area_lead):
        return Response(
            f"Neon account {nid} is not an area lead for {area}", status=400
        )

    return neon.set_tech_custom_fields(nid, area_lead=", ".join(remaining))


DEFAULT_FORECAST_LEN = 14
MAX_FORECAST_LEN = 60
FORECAST_CACHE_TTL_SEC = 600


_forecast_cache = TTLCache(FORECAST_CACHE_TTL_SEC)


@page.route("/techs/forecast")
def techs_forecast():
    """Provide advance notice of the level of staffing of tech shifts"""
    date_raw = request.args.get("date")
    if date_raw is None:
        date = tznow()
    else:
        date = safe_parse_datetime(date_raw)
    date = date.replace(hour=0, minute=0, second=0, microsecond=0)
    forecast_len = int(request.args.get("days", DEFAULT_FORECAST_LEN))
    if forecast_len <= 0:
        return Response("Nonzero days required for forecast", status=400)
    if forecast_len > MAX_FORECAST_LEN:
        return Response(
            f"Forecast length must not exceed {MAX_FORECAST_LEN} days", status=400
        )

    include_pii = am_role(Role.SHOP_TECH) or am_lead_role()
    cache_key = (date.strftime("%Y-%m-%d"), forecast_len, include_pii)
    cached = _forecast_cache.get(cache_key)
    if cached is not None:
        return cached

    result = tauto.generate(
        date,
        forecast_len,
        include_pii=include_pii,
        include_contact_info=False,
    )
    # Extract names from Member class objects
    for d in result["calendar_view"]:
        for ap in ("AM", "PM"):
            d[ap]["people"] = [p.name for p in d[ap]["people"]]
            if "ovr" in d[ap]:
                d[ap]["ovr"]["orig"] = [p.name for p in d[ap]["ovr"]["orig"]]
    _forecast_cache.set(cache_key, result)
    return result


def _remove_discord_formatting(s: str) -> str:
    return re.sub(r"[_*#]", "", s.replace("\n", ""))


def _notify_override(name, shift, techs):
    """Sends notification of state of class to the techs and instructors channels
    when a tech (un)registers to backfill a class."""
    techs = [
        _remove_discord_formatting(t) for t in techs
    ]  # Remove formatting to allow for bold syntax
    msg = (
        f"**On duty {shift}: {', '.join(techs)}** "
        f"({name} edited via [/techs](https://api.protohaven.org/techs#cal))"
    )
    comms.send_discord_message(msg, "#techs", blocking=False)


def _override_conflict(  # pylint: disable=too-many-return-statements
    date, ap, expected_id, received_at
):
    """Return a 409 response if the shift override changed since the client loaded it."""
    current = airtable.get_forecast_override(date, ap)
    if current is None:
        if expected_id is not None:
            return Response(
                "This shift override was changed by someone else. Please refresh and try again.",
                status=409,
            )
        return None

    current_id, current_modified = current
    if expected_id is None or current_id != expected_id:
        return Response(
            "This shift override was changed by someone else. Please refresh and try again.",
            status=409,
        )

    if not current_modified or not received_at:
        return None
    try:
        current_time = safe_parse_datetime(current_modified)
        received_time = safe_parse_datetime(received_at)
    except (TypeError, ValueError):
        return Response("Invalid modification timestamp", status=400)
    if current_time > received_time:
        return Response(
            "This shift override was changed by someone else. Please refresh and try again.",
            status=409,
        )
    return None


@page.route("/techs/forecast/override", methods=["POST", "DELETE"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.SHOP_TECH,
    redirect_to_login=False,
)
def techs_forecast_override():  # pylint: disable=too-many-return-statements
    """Update/remove forecast overrides on shop tech forecast"""
    # We want to know who's modifying the schedule, not just the generic shop tech user
    if am_neon_id(get_config("general/shop_tech_neon_id")):
        return Response(
            "Generic shop tech user is not allowed to modify the shift schedule. "
            "Please log in as a specific tech to change the schedule.",
            status=400,
        )

    data = request.json
    _id = data.get("id")
    fullname = data.get("fullname")
    date = data.get("date")
    ap = data.get("ap")
    techs = data.get("techs")
    orig = data.get("orig")
    received_at = data.get("received_at")
    if not received_at:
        return Response("Missing received_at timestamp", status=400)

    conflict = _override_conflict(date, ap, _id, received_at)
    if conflict:
        return conflict

    if request.method == "POST":
        status, content = airtable.set_forecast_override(
            _id,
            date,
            ap,
            techs,
            data.get("orig"),
            data.get("email"),
            fullname,
        )
        if status != 200:
            return Response(content, status=status)
        _forecast_cache.clear()
        _notify_override(fullname, f"{date} {ap}", techs)
        return content
    if request.method == "DELETE":
        ret = airtable.delete_forecast_override(data["id"])
        _forecast_cache.clear()
        if ret:
            _notify_override(fullname, f"{date} {ap}", orig)
        return ret

    return Response(f"Method {request.method} not supported", status=400)


@page.route("/techs/list")
def techs_list():
    """Fetches tech info and lead status of observer"""
    fields: list[str | int] = [
        "First Name",
    ]
    if am_role(Role.SHOP_TECH) or am_lead_role():
        fields += [
            "Email 1",
            "Last Name",
            "Preferred Name",
            neon.CustomField.PRONOUNS,
            neon.CustomField.SHOP_TECH_SHIFT,
            neon.CustomField.SHOP_TECH_FIRST_DAY,
            neon.CustomField.SHOP_TECH_LAST_DAY,
            neon.CustomField.AREA_LEAD,
            neon.CustomField.INTEREST,
            neon.CustomField.EXPERTISE,
            neon.CustomField.CLEARANCES,
        ]
    techs_results = []
    for m in neon.search_members_with_role(
        Role.SHOP_TECH, fields, merge_bios=airtable.get_all_tech_bios()
    ):
        t = {
            k: getattr(m, k)
            for k in (
                "neon_id",
                "name",
                "email",
                "clearances",
                "shop_tech_first_day",
                "shop_tech_last_day",
                "area_lead",
                "interest",
                "expertise",
                "shop_tech_shift",
                "volunteer_bio",
                "volunteer_picture",
            )
        }
        # Convert back from date so it's properly displayed as text
        if t["shop_tech_first_day"] is not None:
            t["shop_tech_first_day"] = t["shop_tech_first_day"].strftime("%Y-%m-%d")
        if t["shop_tech_last_day"] is not None:
            t["shop_tech_last_day"] = t["shop_tech_last_day"].strftime("%Y-%m-%d")
        techs_results.append(t)

    return {"tech_lead": am_lead_role(), "techs": techs_results}


TECH_SHIFT_DAYS = (
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)

DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _valid_shift(value: Any) -> bool:
    """Verify a shop tech shift is blank or a full weekday name followed by AM
    or PM"""
    if isinstance(value, list):
        value = " ".join(str(v) for v in value if v)
    if not isinstance(value, str):
        return False
    parts = value.split()
    if len(parts) == 0:
        return True  # Blank shift ("None" in the roster UI) clears the field
    if len(parts) != 2 or parts[1].upper() not in ("AM", "PM"):
        return False
    return parts[0].lower() in TECH_SHIFT_DAYS


def _valid_date(value: Any) -> bool:
    """Verify a value is blank or a YYYY-MM-DD date"""
    if not isinstance(value, str):
        return False
    if not value.strip():
        return True
    if not DATE_ONLY_RE.match(value.strip()):
        return False
    try:
        datetime.datetime.strptime(value.strip(), "%Y-%m-%d")
    except ValueError:
        return False
    return True


def validate_tech_fields(body: dict[str, Any]) -> str | None:
    """Returns an error message if any tech field value is malformed, else None.
    The roster UI restricts these fields to dropdowns and date pickers, but the
    API can be called directly, so the same constraints apply here."""
    if "shop_tech_shift" in body and not _valid_shift(body["shop_tech_shift"]):
        return (
            "Invalid shop tech shift; expected a weekday and AM/PM (e.g. 'Sunday AM')"
        )

    for field, label in (
        ("shop_tech_first_day", "first day"),
        ("shop_tech_last_day", "last day"),
    ):
        if field in body and not _valid_date(body[field]):
            return f"Invalid {label}; expected YYYY-MM-DD or blank"

    first_day = str(body.get("shop_tech_first_day") or "").strip()
    last_day = str(body.get("shop_tech_last_day") or "").strip()
    if first_day and last_day and last_day < first_day:
        return "Last day cannot be before first day"
    return None


@page.route("/techs/update", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.SHOP_TECH,
    redirect_to_login=False,
)
def tech_update():
    """Update the custom fields of a shop tech in Neon"""
    data = request.json
    nid = data["neon_id"]

    if am_lead_role():
        editable_fields: tuple[str, ...] = (
            "shop_tech_shift",
            "area_lead",
            "interest",
            "expertise",
            "shop_tech_first_day",
            "shop_tech_last_day",
        )
    else:
        if am_neon_id(nid):
            # Techs editing their own data can only edit a subset of fields
            editable_fields = ("interest", "expertise")
        else:
            return Response("Access Denied", status=401)

    body = {k: v for k, v in data.items() if k in editable_fields}
    err = validate_tech_fields(body)
    if err:
        return Response(err, status=400)
    return neon.set_tech_custom_fields(nid, **body)


@page.route("/techs/new_event", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def new_tech_event():
    """Create a new techs-only event in Eventbrite"""
    data = request.json
    log.info(f"new_event with data {data}")
    if str(data["name"]).strip() == "":
        log.info("Name field required")
        return Response("name field is required", status=401)
    log.info("Parsing date")
    d = safe_parse_datetime(data["start"]).replace(tzinfo=tz)
    hours = int(data["hours"])
    log.info(f"Parsed {d}, hours {hours}")
    if not d or d < tznow():
        return Response(
            "start must be set to a valid date in the future",
            status=401,
        )
    log.info("checking capacity")
    capacity = int(data["capacity"])
    if capacity < 0 or capacity > 100:
        return Response("capacity field invalid", status=401)
    log.info(f"Creating event with data {data}")
    event_id = eventbrite.create_event(
        name=f"{TECH_ONLY_PREFIX} {data['name']}",
        sessions=[(d, d + datetime.timedelta(hours=hours))],
        summary="Tech-only event; created via api.protohaven.org/techs dashboard",
        max_attendees=capacity,
        published=False,  # Do NOT list this in the regular event browser
    )
    eventbrite.assign_pricing(event_id, 0, capacity, clear_existing=True)
    return eventbrite.set_event_scheduled_state(event_id, scheduled=True)


@page.route("/techs/rm_event", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def rm_tech_event():
    """Delete a techs-only event in Eventbrite"""
    data = request.json
    eid = str(data["eid"])
    if eid.strip() == "":
        return Response("eid field required", status=401)
    evt = eauto.fetch_event(eid)
    if not evt:
        return Response(f"event with eid {eid} not found", status=404)
    if not evt.name.startswith(TECH_ONLY_PREFIX):
        return Response(
            f"cannot delete a non-tech-only event missing prefix {TECH_ONLY_PREFIX}",
            status=400,
        )

    return eauto.set_event_scheduled_state(evt.event_id, scheduled=False)


@page.route("/techs/enroll", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def techs_enroll():
    """Enroll a Neon account in the shop tech program, via email"""
    data = request.json

    # Check if we need to create a new account
    if data.get("create_account", False):
        name = data.get("name", "")
        email = data.get("email", "")
        try:
            nid = neon.create_member(name, email)
        except (RuntimeError, KeyError, ValueError) as e:
            log.error(f"Failed to create and enroll member {name} ({email}): {e}")
            return {"error": f"Failed to create account: {str(e)}"}, 500
    else:
        nid = data["neon_id"]
    return neon.patch_member_role(nid, Role.SHOP_TECH, data["enroll"])


@page.route("/techs/events")
def techs_backfill_events():
    """Returns the list of available events for tech backfill.
    Logic matches automation.classes.builder.Action.FOR_TECHS
    """
    for_techs = []
    now = tznow()
    is_admin = am_lead_role()
    is_generic_shop_tech = am_neon_id(get_config("general/shop_tech_neon_id"))

    def _keep(evt):
        if evt.in_blocklist():
            return False
        tech_only_event = evt.name.startswith(TECH_ONLY_PREFIX) and evt.registration
        tech_backfill_event = (
            evt.published
            and evt.registration
            and evt.start_date - datetime.timedelta(days=1) < now < evt.start_date
        )

        if not tech_only_event and not tech_backfill_event:
            return False

        return True

    # Should dedupe logic with builder.py eventually.
    # We look for unpublished events too since those may be tech events
    for evt in eauto.fetch_upcoming_events(  # pylint: disable=too-many-nested-blocks
        published=False, merge_airtable=True, attendees=_keep, tickets=_keep
    ):
        if not _keep(evt):
            continue

        # attendee_count requires attendee data to have been fetched,
        # so we have to additionally check here
        if evt.name.startswith(TECH_ONLY_PREFIX) or evt.attendee_count > 0:
            # Get attendee details for admins. Eventbrite attendees don't have
            # Neon account IDs, so de-registration moves to email.
            attendee_details = []
            for attendee in evt.attendees:
                if attendee.valid:
                    detail = {
                        "name": attendee.name,
                        "email": attendee.email,
                        "phone": attendee.phone,
                    }
                    if is_admin:
                        detail.update(_neon_info_for_attendee(attendee))
                    attendee_details.append(detail)

            for_techs.append(
                {
                    "id": evt.event_id,
                    "ticket_id": evt.single_registration_ticket_id,
                    "name": evt.name,
                    "attendees": [],
                    "attendee_emails": [
                        a["email"] for a in attendee_details if a.get("email")
                    ],
                    "attendee_count": len(attendee_details),
                    "attendee_details": attendee_details if is_admin else [],
                    "capacity": evt.capacity,
                    "start": evt.start_date.isoformat(),
                    "supply_cost": evt.supply_cost or 0,
                }
            )

    return {
        "events": for_techs,
        "can_register": (am_role(Role.SHOP_TECH) or am_lead_role())
        and not is_generic_shop_tech,
        "can_edit": am_lead_role()
        or am_role(Role.EDUCATION_LEAD)
        or am_role(Role.STAFF),
        "is_admin": is_admin,
    }


@page.route("/techs/event", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.STAFF,
    Role.EDUCATION_LEAD,
    Role.SHOP_TECH,
    redirect_to_login=False,
)
def techs_event_registration():  # pylint: disable=too-many-return-statements,too-many-branches,too-many-locals,too-many-statements
    """Register a shop tech for an event"""
    # We want to know who's modifying the schedule, not just the generic shop tech user
    if am_neon_id(get_config("general/shop_tech_neon_id")):
        return Response(
            "Generic shop tech user is not allowed to register for events. "
            "Please log in as a specific tech, then retry.",
            status=400,
        )

    account_id = session["neon_id"]
    data = request.json
    event_id = data.get("event_id")
    ticket_id = data.get("ticket_id")
    action = data.get("action")

    log.info(f"Attempt to register for event: {account_id} {data}")
    if not account_id:
        return Response("Not logged in", status=401)
    if not event_id:
        return Response("event_id required", status=400)
    if action != "register":
        return Response("action must be 'register'", status=400)

    evt = eauto.fetch_event(event_id, tickets=True)
    eb_ticket_id = ticket_id or evt.single_registration_ticket_id
    if not eb_ticket_id:
        return Response(
            "No Eventbrite ticket class found for registration",
            status=400,
        )
    ticket = next(
        (t for t in evt.ticket_options if str(t["id"]) == str(eb_ticket_id)),
        None,
    )
    if ticket is None:
        return Response(
            f"Ticket class {eb_ticket_id} not found for event {event_id}",
            status=400,
        )
    redirect_url = f"https://www.eventbrite.com/e/{event_id}/"
    if ticket["price"] > 0:
        discount_code = eventbrite.generate_discount_code(
            event_id, percent_off=100, expiration_hours=4
        )
        redirect_url += f"?discount={discount_code}"
    return {"redirect_url": redirect_url}


def setup_sock_routes(app):
    """Set up all websocket routes; called by main.py"""
    sock = Sock(app)
    sock.route("/techs/storage_subscriptions")(storage_sub_sock)


def storage_sub_sock(ws):  # pylint: disable=too-many-locals,too-many-statements
    """Fetch tabular data about storage subscriptions in Square

    This offers a more "storage forward" interface vs Square, which is only
    sorted by customer name and shows a bunch of cancelled stuff too.
    """

    if not (am_lead_role() or am_role(Role.SHOP_TECH)):
        ws.send(json.dumps({"error": "permission denied"}))
        ws.close()
        return

    def _ws_log(s):
        log.info(s)
        ws.send(json.dumps({"log_info": s}))

    _ws_log("Starting storage subscription fetch")
    all_fetches = []
    pending: dict[futures.Future[Any], str] = {}
    with futures.ThreadPoolExecutor() as executor:

        def _submit(name, fn, *args, **kwargs):
            fut = executor.submit(fn, *args, **kwargs)
            all_fetches.append(fut)
            pending[fut] = name

        _submit("Square subscription plans", sales.get_subscription_plan_map)
        # We need the email despite PII limitations in order to lookup membership info
        _submit(
            "Square customer directory",
            sales.get_customer_name_map,
            include_pii=True,
            include_email=True,
        )

        def _get_unpaid_invoices():
            return dict(sales.get_unpaid_invoices_by_id())

        def _get_storage_agreements():
            return list(airtable.get_storage_agreements())

        _submit("Square unpaid invoices", _get_unpaid_invoices)
        _submit("Airtable storage agreements", _get_storage_agreements)

        while pending:
            done, _ = futures.wait(pending, timeout=1)
            for fut in done:
                name = pending.pop(fut)
                try:
                    fut.result()
                except Exception as e:
                    _ws_log(f"Failed loading {name}")
                    ws.send(json.dumps({"error": f"{name}: {e}"}))
                    raise
                _ws_log(f"Loaded {name}")
            if pending:
                _ws_log(f"Still loading {', '.join(pending.values())}")

    sub_plan_map, cust_map, unpaid_invoices, storage_agreements = [
        f.result() for f in all_fetches
    ]
    _ws_log(
        f"Fetched {len(sub_plan_map)} plans, {len(cust_map)} customers, "
        f"{len(unpaid_invoices)} unpaid invoices, and "
        f"{len(storage_agreements)} Airtable agreements"
    )
    for a in storage_agreements:
        start_date = a["Start Date"]
        end_date = a["End Date"]
        ws.send(
            json.dumps(
                {
                    "id": a["id"],
                    "status": "ACTIVE",
                    "created_at": start_date.isoformat() if start_date else "",
                    "start_date": (
                        start_date.strftime("%Y-%m-%d") if start_date else "Unknown"
                    ),
                    "charged_through_date": (
                        end_date.strftime("%Y-%m-%d") if end_date else "Unknown"
                    ),
                    "monthly_billing_anchor_date": "unknown",
                    "customer": a.get("Name") or "N/A",
                    "email": (
                        a.get("Email") if am_lead_role() else None
                    ),  # Only tech leads / admins
                    "plan": "Non-Square Agreement",
                    "price": 0,
                    "membership_status": "N/A",
                    "note": json.dumps(
                        {
                            "storage_id": a.get("Storage ID"),
                            "storage_type": a.get("Type"),
                            "storage_detail": a.get("Details"),
                        }
                    ),
                    "unpaid": [],
                }
            )
        )
    log.info("Fetching and looping through subscriptions")
    _ws_log("Fetching Square subscriptions")
    n_loaded = 0
    for sub in sales.get_subscriptions():
        unpaid = [i for i in (sub.get("invoice_ids") or []) if i in unpaid_invoices]

        # Include not only active subscriptions, but cancelled subs
        # that haven't been fully paid out.
        if sub["status"].upper() != "ACTIVE" and not (unpaid and am_lead_role()):
            continue

        plan, price = sub_plan_map.get(
            sub["plan_variation_id"], (sub["plan_variation_id"], 0)
        )
        cust_name, cust_email = cust_map.get(sub["customer_id"]) or (
            sub["customer_id"],
            None,
        )

        # Also attempt to get the membership state, to identify non-members using storage.
        # We avoid re-fetching if missing because neon is heckin' slow and it times out the request
        mem_statuses = [
            (m.account_current_membership_status or None)
            for m in (
                neon.cached_get(cust_email, fetch_if_missing=False) or {}
            ).values()
            if m.neon_id != m.company_id
        ]
        status = "Unknown"
        for check_status in ("Active", "Future", "Inactive"):
            if check_status in mem_statuses:
                status = check_status
                break

        ws.send(
            json.dumps(
                {
                    "id": sub["id"],
                    "status": sub["status"],
                    "created_at": sub["created_at"],
                    "start_date": sub["start_date"],
                    "charged_through_date": sub["charged_through_date"],
                    "monthly_billing_anchor_date": sub.get(
                        "monthly_billing_anchor_date"
                    )
                    or "unknown",
                    "customer": cust_name,
                    "email": (
                        cust_email if am_lead_role() else None
                    ),  # Only tech leads / admins
                    "plan": plan,
                    "price": price,
                    "membership_status": status,
                    "note": sub.get("note") or "",
                    "unpaid": (unpaid if am_lead_role() else []),
                }
            )
        )
        n_loaded += 1
        if n_loaded % 10 == 0:
            _ws_log(f"Loaded {n_loaded} Square subscriptions")
    if n_loaded:
        _ws_log(f"Loaded {n_loaded} Square subscriptions")
    _ws_log("Done")
    ws.close()


@page.route("/techs/storage_subscriptions/<sub_id>/note", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.STAFF,
    Role.EDUCATION_LEAD,
    Role.SHOP_TECH,
    redirect_to_login=False,
)
def set_sub_note(sub_id):
    """Sets the note on a square subscription"""
    data = request.json
    note = data.get("note").strip()
    if not note or not sub_id:
        return Response("note and subscription ID reqiured", 400)
    log.info(f"Setting storage subscription {sub_id} note to {note}")
    return sales.set_subscription_note(sub_id, note)


@page.route("/techs/door_locks")
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.SHOP_TECH,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def techs_door_locks():
    """Fetches the current state of all door locks"""
    door_states = list(wyze.get_door_states())
    # Add timestamp for when the data was fetched
    return {
        "doors": door_states,
        "timestamp": tznow().isoformat(),
    }


@page.route("/techs/attendance_report", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD, Role.STAFF, Role.EDUCATION_LEAD, redirect_to_login=False
)
def run_attendance_report():  # pylint: disable=too-many-locals, too-many-statements
    """Runs a simple attendance report. Counts on-time shifts, callouts, and no-shows"""
    data = request.json
    start = safe_parse_datetime(data["start_date"])
    end = safe_parse_datetime(data["end_date"])
    log.info(f"Fetching attendance report from {start} to {end}")

    numdays = (end - start).days + 1  # fencepost error fix
    print(f"Running from {start} to {end} ({numdays} days)")

    def analyze(date, shift, callout, sign_ins):
        day_end = date + datetime.timedelta(hours=24)
        shift_start = date.replace(hour=10 if shift == "AM" else 16, minute=0, second=0)
        shift_late = shift_start + datetime.timedelta(minutes=10)
        outcome = {
            "On Time": False,
            "Late": False,
            "Absent": False,
            "Callout": callout,
            "Earliest": None,
        }

        if callout:
            return outcome

        # On time if the sign in for the day is earlier than the start of shift
        # Late if the sign in time for the day is 10min after the start of the shift
        # Absent if zero sign ins for the day
        # Callout if original shift includes them, but override does not

        # Precondition: sign in data is in ascending date order
        for evt in sign_ins:
            if evt < date:
                continue
            if evt > day_end:
                break
            if not outcome["Earliest"]:
                outcome["Earliest"] = evt
            if evt < shift_late:
                outcome["On Time"] = True
                return outcome
            if evt >= shift_late:
                outcome["Late"] = True
                return outcome

        outcome["Absent"] = True
        return outcome

    def fetch_tech_email_map():
        tech_email_map = defaultdict(list)
        for t in neon.search_members_with_role(
            Role.SHOP_TECH,
            fields=["Email 1", "Email 2", "Email 3", "First Name", "Last Name"],
        ):
            name = f"{t.legal_fname} {t.lname}".lower()
            for e in ["Email 1", "Email 2", "Email 3"]:
                if t.neon_search_data.get(e):
                    tech_email_map[name].append(t.neon_search_data[e])
        return tech_email_map

    def get_signins_by_email():
        sign_ins_by_email = defaultdict(list)
        for rec in airtable.get_signins_between(start, end):
            sign_ins_by_email[rec.email.lower().strip()].append(rec.created)
        return {k: sorted(v) for k, v in sign_ins_by_email.items()}

    log.info("Generating shift schedule")
    shifts = tauto.generate(start, numdays, True)["calendar_view"]
    log.info("Shift schedule generated")

    sign_ins_by_email = get_signins_by_email()
    log.info("Sign ins collected")

    tech_email_map = fetch_tech_email_map()
    log.info("Tech emails fetched")
    log.info(str(list(tech_email_map.keys())))

    result = []
    for day_data in shifts:
        log.info(f"Processing {day_data['date']}")
        date = safe_parse_datetime(day_data["date"])
        for ap in ("AM", "PM"):
            orig = {
                f"{p.legal_fname} {p.lname}".lower()
                for p in day_data[ap].get("ovr", {}).get("orig", [])
            }
            people = {
                f"{p.legal_fname} {p.lname}".lower() for p in day_data[ap]["people"]
            }
            for person in people.union(orig):
                emails = tech_email_map.get(person) or []
                if not emails or len(emails) == 0:
                    log.error(f"No email for {person}; continuing with error")
                    emails.append("ERR_NO_EMAIL")
                signins = []
                for e in emails:
                    signins += sign_ins_by_email.get(e.strip().lower(), [])

                outcome = analyze(
                    date, ap, person in orig and person not in people, signins
                )

                earliest = (
                    (outcome["Earliest"].astimezone(tz).strftime("%Y-%m-%d %-I:%M %p"))
                    if outcome.get("Earliest")
                    else ""
                )

                result.append(
                    (
                        date.strftime("%Y-%m-%d"),
                        ap,
                        person,
                        ";".join(emails),
                        earliest,
                        outcome["On Time"],
                        outcome["Late"],
                        outcome["Absent"],
                        outcome["Callout"],
                    )
                )
    log.info("Done!")
    return {
        "header": [
            "Date",
            "Shift",
            "Name",
            "Email",
            "Earliest Sign In",
            "On Time",
            "Late",
            "Absent",
            "Callout",
        ],
        "rows": result,
    }
