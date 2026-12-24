"""Handlers for instructor actions on classes"""

# pylint: disable=too-many-lines

import datetime
import logging
from typing import Any, Optional, Union

from dateutil import parser as dateparser
from dateutil.relativedelta import relativedelta
from flask import Blueprint, Response, current_app, redirect, request

from protohaven_api.automation import comms, instructor_docs
from protohaven_api.automation.classes import events as eauto
from protohaven_api.automation.classes import instructor_log, scheduler
from protohaven_api.automation.classes import validation as val
from protohaven_api.commands.classes import Commands as ClassesCommands
from protohaven_api.config import get_config, safe_parse_datetime, tznow
from protohaven_api.handlers.auth import user_email, user_fullname, user_id
from protohaven_api.integrations import airtable, booked, neon, neon_base, sheets
from protohaven_api.integrations.cronicle import CronicleClient
from protohaven_api.integrations.models import Role
from protohaven_api.integrations.sheets import CLEARANCE_HDR, PASS_HDR, TOOLS_HDR
from protohaven_api.rbac import am_lead_role, am_role, require_login_role

log = logging.getLogger("handlers.instructor")

page = Blueprint("instructor", __name__, template_folder="templates")


# UI display constants from config
HIDE_UNCONFIRMED_DAYS_AHEAD = get_config(
    "general/ui_constants/hide_unconfirmed_days_ahead", 10
)
HIDE_CONFIRMED_DAYS_AFTER = get_config(
    "general/ui_constants/hide_confirmed_days_after", 10
)


def get_instructor_readiness(inst: list, caps: Optional[Any] = None) -> dict:
    """Returns a list of actions instructors need to take to be fully onboarded.
    Note: `inst` is a neon result requiring Account Current Membership Status"""
    result = {
        "neon_id": None,
        "email_status": "OK",
        "email": None,
        "airtable_id": None,
        "fullname": "unknown",
        "active_membership": "inactive",
        "discord_user": "missing",
        "capabilities_listed": "missing",
        "paperwork": "unknown",
        "profile_img": None,
        "bio": None,
    }

    if len(inst) > 1:
        result["email_status"] = f"{len(inst)} duplicate accounts in Neon"
    inst_member = inst[0]  # Get the first member from the list

    result["email"] = inst_member.email
    result["neon_id"] = inst_member.neon_id
    if inst_member.account_current_membership_status == "Active":
        result["active_membership"] = "OK"
    else:
        result["active_membership"] = inst_member.account_current_membership_status
    if inst_member.discord_user:
        result["discord_user"] = "OK"
    result["fullname"] = f"{inst_member.fname} {inst_member.lname}"
    if not caps:
        # Use Neon ID to fetch capabilities instead of name
        if result["neon_id"]:
            caps = airtable.fetch_instructor_capabilities(result["neon_id"])
        else:
            caps = None
    if caps:
        result["airtable_id"] = caps["id"]
        if len(caps["classes"]) > 0:
            result["capabilities_listed"] = "OK"
        result["classes"] = caps["classes"]
        missing_info = [
            x
            for x in [
                "W9" if not caps["w9"] else None,
                ("Direct Deposit" if not caps["direct_deposit"] else None),
                "Profile Pic" if not caps["profile_pic"] else None,
                "Bio" if not caps["bio"] else None,
            ]
            if x
        ]
        result["profile_img"] = caps["profile_pic"]
        result["bio"] = caps["bio"]
        if len(missing_info) > 0:
            result["paperwork"] = f"Missing {', '.join(missing_info)}"
        else:
            result["paperwork"] = "OK"

    return result


def resolve_id_and_email(request_email: str | None) -> tuple[str, str, Response]:
    """Returns resolved ID and email, handling overrides if proper admin role"""
    if request_email is not None:
        email = request_email.strip().lower()
        ue = user_email().strip().lower()
        if ue != email and not am_role(Role.ADMIN, Role.EDUCATION_LEAD, Role.STAFF):
            return (
                None,
                None,
                Response("Access Denied for admin parameter `email`", status=401),
            )
        # Account ID included by default
        mm = list(neon.search_members_by_email(email, fields=[]))
        if len(mm) == 0:
            return (
                None,
                None,
                Response(f"No Neon accounts with email {email.lower()}", status=404),
            )
        nid = mm[0].neon_id
    else:
        email = user_email()
        nid = user_id()
        if not email:
            return None, None, Response("You are not logged in.", status=401)
    return email, nid, None


def _resolve_instructor_email() -> tuple[Optional[str], Optional[Response]]:
    """Resolve the instructor email being viewed/edited.

    Admins, education leads, and staff may pass an `email` URL parameter to
    view or edit another instructor's preferences. Everyone else is limited
    to their own session email.
    """
    target_email = request.args.get("email")
    if target_email is not None:
        ue = user_email().strip().lower()
        if ue != target_email.strip().lower() and not am_role(
            Role.ADMIN, Role.EDUCATION_LEAD, Role.STAFF
        ):
            return None, Response(
                "Access Denied for admin parameter `email`", status=401
            )
        email = target_email
    else:
        email = user_email()
        if not email:
            return None, Response("You are not logged in.", status=401)

    return email.strip().lower(), None


@page.route("/instructor/class/templates")
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_class_templates():
    """Used in scheduling V2 to fetch instructor-relevant details about specific class templates"""
    ids = set(request.args.get("ids").split(","))
    if len(ids) == 0:
        return Response("Requires URL parameter 'ids'", status=400)
    result = {}
    for c in airtable.get_all_class_templates(raw=False):
        if str(c.class_id) in ids and c.approved and c.schedulable:
            result[c.class_id] = c.as_response()
    return result


def _neon_info_for_attendee(attendee: Any) -> dict[str, Any]:
    """Return Neon membership status and roles for an Eventbrite attendee."""
    return neon.cached_membership_and_roles(attendee.email)


def _membership_status_for_attendee(attendee: Any) -> str:
    """Return guest, active, or inactive for an attendee based on Neon data."""
    return _neon_info_for_attendee(attendee)["membership_status"]


def _attendees_response(event_id: str) -> list[dict[str, Any]]:
    """Fetch a class' Eventbrite attendees as JSON-friendly dicts, including
    Neon membership status so instructors can vet student emails."""
    try:
        attendees = list(eauto.fetch_attendees(event_id))
    except RuntimeError:
        log.warning(f"Failed to fetch event #{event_id}")
        attendees = []
    result = []
    for a in attendees:
        neon_info = _neon_info_for_attendee(a)
        result.append(
            {
                "registration_date": a.registration_date,
                "registration_status": a.registration_status,
                "user_id": a.user_id,
                "email": a.email,
                "fname": a.fname,
                "name": a.name,
                "valid": a.valid,
                "membership_status": neon_info["membership_status"],
                "roles": neon_info["roles"],
            }
        )
    return result


@page.route("/instructor/class/attendees")
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_class_attendees() -> Union[Response, list[dict[str, Any]]]:
    """Gets the attendees for a given class, by its Eventbrite ID"""
    event_id = request.args.get("id")
    if event_id is None:
        return Response("Requires URL parameter 'id'", status=400)
    return _attendees_response(event_id)


@page.route("/instructor/class")
def instructor_class_selector_redirect1() -> Any:
    """Used previously. This redirects to the new endpoint"""
    return redirect("/instructor")


@page.route("/instructor/class_selector")
def instructor_class_selector_redirect2() -> Any:
    """Used previously. This redirects to the new endpoint"""
    return redirect("/instructor")


def get_dashboard_schedule_sorted(
    neon_id, email, now=None, days_after=None
) -> list[airtable.ScheduledClass]:
    """Fetches the class schedule for an individual instructor.
    Excludes unconfirmed classes sooner than HIDE_UNCONFIRMED_DAYS_AHEAD
    as well as confirmed classes older than HIDE_CONFIRMED_DAYS_AFTER (or
    `days_after`, when given)"""
    sched = []
    if now is None:
        now = tznow()
    age_out_thresh = now - datetime.timedelta(
        days=HIDE_CONFIRMED_DAYS_AFTER if days_after is None else days_after
    )
    confirmation_thresh = now + datetime.timedelta(days=HIDE_UNCONFIRMED_DAYS_AHEAD)
    for s in airtable.get_class_automation_schedule():
        if (s.instructor_id != neon_id and s.instructor_email != email) or s.rejected:
            continue
        if s.confirmed and s.end_time <= age_out_thresh:
            continue
        if not s.confirmed and s.start_time <= confirmation_thresh:
            continue
        sched.append(s)

    sched.sort(key=lambda s: s.start_time)
    return sched


@page.route("/instructor/about")
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_about():
    """Get readiness state of instructor"""
    email = request.args.get("email")
    if email is not None:
        ue = user_email()
        if ue != email and not am_role(Role.ADMIN, Role.EDUCATION_LEAD, Role.STAFF):
            return Response("Access Denied for admin parameter `email`", status=401)
    else:
        email = user_email()
        if not email:
            return Response("You are not logged in.", status=401)
    inst = list(
        neon.search_members_by_email(
            email.lower(), fields=neon.MEMBER_SEARCH_OUTPUT_FIELDS + ["Email 1"]
        )
    )
    if len(inst) == 0:
        return Response(
            f"Instructor data not found for email {email.lower()}", status=404
        )
    return get_instructor_readiness(inst)


def _get_private_instruction_neon_id(
    email: str,
) -> tuple[Optional[str], Optional[Response]]:
    """Resolve an instructor email to a Neon ID for private instruction edits."""
    members = list(neon.search_members_by_email(email))
    if len(members) == 0:
        return None, Response(
            f"No Neon accounts with email {email.lower()}", status=404
        )
    return members[0].neon_id, None


@page.route("/instructor/private_instruction", methods=["GET"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_private_instruction():
    """Fetch private instruction options and the instructor's current selections."""
    email, err = _resolve_instructor_email()
    if err:
        return err

    neon_id, err = _get_private_instruction_neon_id(email)
    if err:
        return err

    caps = airtable.fetch_instructor_capabilities(neon_id) or {}
    return {
        "options": airtable.get_clearance_codes(),
        "selected": caps.get("private_instruction") or [],
        "airtable_id": caps.get("id"),
        "neon_id": neon_id,
    }


@page.route("/instructor/private_instruction", methods=["POST"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def set_instructor_private_instruction():
    """Update the instructor's private instruction tool preferences."""
    email, err = _resolve_instructor_email()
    if err:
        return err

    data = request.json or {}
    if "private_instruction" not in data or not isinstance(
        data["private_instruction"], list
    ):
        return Response("`private_instruction` list required in JSON body", status=400)

    neon_id, err = _get_private_instruction_neon_id(email)
    if err:
        return err

    caps = airtable.fetch_instructor_capabilities(neon_id)
    if not caps or not caps.get("id"):
        return Response(
            f"Instructor capabilities record not found for {email}", status=404
        )

    airtable.set_instructor_private_instruction(caps["id"], data["private_instruction"])
    return {"success": True}


@page.route("/instructor/wiki_docs", methods=["GET"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_wiki_docs():
    """Report wiki documentation issues for the clearances an instructor provides"""
    email, err = _resolve_instructor_email()
    if err:
        return err
    return instructor_docs.build_instructor_doc_state(email)


@page.route("/instructor/notes", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def set_instructor_notes():
    """Update roster notes on an Instructor Capabilities record."""
    data = request.json or {}
    record_id = data.get("id")
    notes = data.get("notes")
    if not record_id or not isinstance(notes, str):
        return Response("`id` and string `notes` are required in JSON body", status=400)

    airtable.set_instructor_notes(record_id, notes)
    return {"success": True}


@page.route("/instructor")
@require_login_role(Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF)
def instructor_class():
    """Return svelte compiled static page for instructor dashboard"""
    return current_app.send_static_file("svelte/instructor.html")


@page.route("/instructor/_app/immutable/<typ>/<path>")
def instructor_class_svelte_files(typ, path):
    """Return svelte compiled static page for instructor dashboard"""
    return current_app.send_static_file(f"svelte/_app/immutable/{typ}/{path}")


@page.route("/edu_lead")
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
)
def edu_lead():
    """Return svelte compiled static page for education lead console"""
    return current_app.send_static_file("svelte/edu_lead.html")


@page.route("/edu_lead/_app/immutable/<typ>/<path>")
def edu_lead_svelte_files(typ, path):
    """Return svelte compiled static assets for education lead console"""
    return current_app.send_static_file(f"svelte/_app/immutable/{typ}/{path}")


@page.route("/instructor/class_details")
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_class_details():
    """Display all class information about a particular instructor (via email)"""
    email, neon_id, rep = resolve_id_and_email(request.args.get("email"))
    if rep:
        return rep

    email = email.lower()
    sched = get_dashboard_schedule_sorted(neon_id, email)
    return {
        "schedule": [c.as_response() for c in sched],
        "now": tznow(),
        "email": email,
        "neon_id": neon_id,
    }


@page.route("/instructor/class/update", methods=["POST"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_class_update():
    """Confirm or unconfirm a class to run, by the instructor"""
    data = request.json
    eid = data["eid"]
    pub = data["pub"]
    result = airtable.respond_class_automation_schedule(eid, pub)
    return result.as_response()


@page.route("/instructor/class/supply_req", methods=["POST"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_class_supply_req():
    """Mark supplies as missing or confirmed for a class"""
    data = request.json
    eid = data["eid"]
    c = airtable.get_scheduled_class(eid)
    if not c:
        raise RuntimeError(f"Not found: class {eid}")

    state = "Supplies Requested" if data["missing"] else "Supplies Confirmed"
    result = airtable.mark_schedule_supply_request(eid, state)

    comms.send_discord_message(
        f"{user_fullname()} set {state} for "
        f"{c.name} with {c.instructor_name} "
        f"on {c.start_time.strftime('%Y-%m-%d %-I:%M %p')}",
        "#supply-automation",
        blocking=False,
    )
    return result.as_response()


@page.route("/instructor/class/volunteer", methods=["POST"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_class_volunteer():
    """Change the volunteer state of a class"""
    data = request.json
    eid = data["eid"]
    v = data["volunteer"]
    return airtable.mark_schedule_volunteer(eid, v).as_response()


@page.route("/instructor/list")
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def instructor_list():
    """Fetches instructor info with role-based field restrictions

    Returns:
    - For all users: basic instructor info (enrolled instructors only)
    - For education leads/staff/admin/board: full capabilities data
    """
    result = {
        "enrollment_map": {
            m.neon_id: m.name
            for m in neon.search_members_with_role(
                Role.INSTRUCTOR, fields=["First Name", "Last Name", "Preferred Name"]
            )
        },
        "capabilities": airtable.get_all_instructor_capabilities_formatted(),
        "classes": [
            tmpl.as_response() for tmpl in airtable.get_all_class_templates(raw=False)
        ],
    }
    return result


def _resolve_class_proposal_params():
    data = request.json
    if "cls_id" not in data:
        return (
            None,
            None,
            None,
            Response("`cls_id` required in JSON body", status=400),
            False,
        )
    cls_id = str(data["cls_id"])
    if "sessions" not in data:
        return (
            None,
            None,
            None,
            Response("`sessions` required in JSON body", status=400),
            False,
        )
    sessions: list[val.Interval] = []
    for d, t, h in data["sessions"]:
        log.info(f"Parsing session {d} {t} {h}")
        t1 = safe_parse_datetime(f"{d}T{t}")
        t2 = t1 + datetime.timedelta(hours=int(h))
        sessions.append((t1, t2))
    _, inst_id, rep = resolve_id_and_email(request.args.get("email"))

    skip_val = data.get("skip_validation") or False
    if not isinstance(skip_val, bool):  # Strict checks on validation override
        skip_val = False
    return cls_id, sessions, inst_id, rep, skip_val


@page.route("/instructor/validate", methods=["POST"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def validate_class():
    """Validates the instructor's selected class and session times, returning
    a list of error messages if anything fails validation"""
    cls_id, sessions, inst_id, rep, _ = _resolve_class_proposal_params()
    if rep:
        return rep
    log.info(f"Validating instructor {inst_id} class schedule for {cls_id}: {sessions}")
    errors = scheduler.validate(inst_id, cls_id, sessions)
    log.info(f"Result: {errors}")
    return {"valid": len(errors) == 0, "errors": errors}


@page.route("/instructor/push_class", methods=["POST"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def push_class():
    """Push specific classes to airtable, after running validation checks one last time."""
    cls_id, sessions, inst_id, rep, skip_validation = _resolve_class_proposal_params()
    if rep:
        return rep

    m = neon_base.fetch_account(inst_id)
    if not m:
        raise RuntimeError(f"Failed to fetch details of Neon account #{inst_id}")

    log.info(f"Validating instructor {inst_id} class schedule for {cls_id}: {sessions}")
    errors = scheduler.validate(inst_id, cls_id, sessions)
    log.info(f"Result: {errors}")
    if len(errors) > 0:
        if not skip_validation:
            return {"valid": len(errors) == 0, "errors": errors}

        log.info("Fetching class template for warning to edu leads")
        c = airtable.get_class_template(cls_id)
        if not c:
            raise RuntimeError(f"Failed to fetch class template {cls_id}")

        # We send a blocking notification *before* unvalidated pushes to reduce the odds
        # of the notification failing and classes getting force pushed without
        # warning to education leads.
        errors_text = "\n* ".join(errors)
        comms.send_discord_message(
            f"@EduLeads - {user_fullname()} is **bypassing validation errors** "
            "to schedule class:\n\n"
            f"* Instructor: {m.name} ({m.email})\n"
            f"* Class: {c.name} ($" + f"{c.price}, {c.capacity} students)\n"
            f"* Sessions: {', '.join([s[0].strftime('%Y-%m-%d %-I:%M %p') for s in sessions])}\n\n"
            f"Errors bypassed:\n\n* {errors_text}"
            "\n\n**This event will likely schedule by tomorrow morning** - "
            "if you think this is in error, cancel the proposed class via "
            "the [instructor dashboard](https://api.protohaven.org/instructor) "
            "and follow up immediately with the scheduling user.",
            "#education-leads",
            blocking=True,
        )

    # We automatically confirm classes pushed via instructor dashboard since the instructor
    # is the one pushing the class.
    scheduler.push_class_to_schedule(inst_id, cls_id, sessions)

    return {"valid": True, "errors": [], "success": True}


def _resolve_edu_lead_class_proposal_params():
    """Parse and resolve a class proposal submitted from the Edu Lead console."""
    data = request.json
    if "cls_id" not in data:
        return (
            None,
            None,
            None,
            Response("`cls_id` required in JSON body", status=400),
            False,
        )
    cls_id = str(data["cls_id"])
    if "sessions" not in data:
        return (
            None,
            None,
            None,
            Response("`sessions` required in JSON body", status=400),
            False,
        )

    sessions: list[val.Interval] = []
    for date_str, time_str, hours_str in data["sessions"]:
        log.info(f"Parsing session {date_str} {time_str} {hours_str}")
        start = safe_parse_datetime(f"{date_str}T{time_str}")
        end = start + datetime.timedelta(hours=int(hours_str))
        sessions.append((start, end))

    if data.get("instructor_id"):
        inst_id = str(data["instructor_id"])
    elif data.get("instructor_email"):
        members = list(
            neon.search_members_by_email(data["instructor_email"], fields=[])
        )
        if len(members) == 0:
            return (
                None,
                None,
                None,
                Response(
                    f"No Neon accounts with email {data['instructor_email'].lower()}",
                    status=404,
                ),
                False,
            )
        inst_id = members[0].neon_id
    else:
        return (
            None,
            None,
            None,
            Response(
                "`instructor_id` or `instructor_email` required in JSON body",
                status=400,
            ),
            False,
        )

    skip_val = data.get("skip_validation") or False
    if not isinstance(skip_val, bool):  # Strict checks on validation override
        skip_val = False
    return cls_id, sessions, inst_id, None, skip_val


def _csv_list(value):
    """Return a list of trimmed values from a list or comma-separated string."""
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value).strip()] if str(value).strip() else []


class CustomEventValidationError(Exception):
    """Raised when a custom event submission is invalid."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _custom_event_require(data, key):
    """Return a trimmed string value or raise a 400 validation error."""
    value = str(data.get(key) or "").strip()
    if not value:
        raise CustomEventValidationError(f"`{key}` required in JSON body")
    return value


def _custom_event_int(data, key, default=None):
    """Parse an integer field or raise a 400 validation error."""
    value = data.get(key)
    if value in (None, ""):
        if default is None:
            raise CustomEventValidationError(f"`{key}` required in JSON body")
        return default
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise CustomEventValidationError(f"`{key}` must be an integer") from exc


def _custom_event_float(data, key):
    """Parse a float field or raise a 400 validation error."""
    value = data.get(key)
    if value in (None, ""):
        raise CustomEventValidationError(f"`{key}` required in JSON body")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise CustomEventValidationError(f"`{key}` must be a number") from exc


def _custom_event_text(data, key):
    """Return a string value from the payload, defaulting to empty string."""
    return str(data.get(key) or "")


def _resolve_custom_event_params():  # pylint: disable=too-many-locals
    """Parse and validate a custom event submission from the Edu Lead console.

    Returns ``(cls, sessions, inst_id, payload)``. Raises
    ``CustomEventValidationError`` for invalid submissions.
    """
    data = request.json or {}
    name = _custom_event_require(data, "name")

    start_str = _custom_event_require(data, "start")
    try:
        start = safe_parse_datetime(start_str)
    except (ValueError, TypeError) as exc:
        raise CustomEventValidationError(f"Invalid `start`: {exc}") from exc

    hours = _custom_event_float(data, "hours")
    if hours <= 0:
        raise CustomEventValidationError("`hours` must be greater than zero")

    capacity = _custom_event_int(data, "capacity")
    if capacity < 0 or capacity > 100:
        raise CustomEventValidationError("capacity field invalid")

    price = _custom_event_int(data, "price", default=0)
    supply_cost = _custom_event_int(data, "supply_cost", default=0)
    if price < 0 or supply_cost < 0:
        raise CustomEventValidationError("price and supply_cost must be non-negative")

    inst_id = _custom_event_text(data, "instructor_id")
    if inst_id:
        inst_id = str(data["instructor_id"])
    else:
        email = data.get("instructor_email")
        if not email:
            raise CustomEventValidationError(
                "`instructor_id` or `instructor_email` required in JSON body"
            )
        members = list(neon.search_members_by_email(email, fields=[]))
        if not members:
            raise CustomEventValidationError(
                f"No Neon accounts with email {email.lower()}", status=404
            )
        inst_id = members[0].neon_id

    areas = _csv_list(data.get("areas"))
    clearances = _csv_list(data.get("clearances"))
    sessions = [(start, start + datetime.timedelta(hours=hours))]
    cls = airtable.Class(
        class_id=f"custom:{name}",
        name=name,
        hours=[hours],
        capacity=capacity,
        price=price,
        supply_cost=supply_cost,
        period=datetime.timedelta(days=0),
        approved=True,
        schedulable=True,
        approved_instructors=[],
        areas=areas,
        image_link=_custom_event_text(data, "image_link"),
        clearances=clearances,
    )
    payload = {
        "Name": name,
        "Hours": hours,
        "Days": 1,
        "Period": 0,
        "Capacity": capacity,
        "Price": price,
        "Supply Cost": supply_cost,
        "Summary (max 140 chars)": _custom_event_text(data, "summary"),
        "Short Description": _custom_event_text(data, "short_description"),
        "What you Will Create": _custom_event_text(data, "what_you_will_create"),
        "What to Bring/Wear": _custom_event_text(data, "what_to_bring_wear"),
        "Clearances Earned": _custom_event_text(data, "clearances_earned"),
        "Age Requirement": _custom_event_text(data, "age_requirement"),
        "Name (from Area)": ", ".join(areas),
        "Form Name (from Clearance)": ", ".join(clearances),
        "Image Link": _custom_event_text(data, "image_link"),
        "Category": _custom_event_text(data, "category"),
        "Level": _custom_event_text(data, "level"),
        "Sessions": start.isoformat(),
        "Confirmed": tznow().isoformat(),
        "published": bool(data.get("published")),
    }
    return cls, sessions, inst_id, payload


@page.route("/edu_lead/custom_event_options", methods=["GET"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def edu_lead_custom_event_options():
    """Fetch options for the custom event Areas, Clearances, and Level selectors."""
    return {
        "areas": airtable.get_class_areas(),
        "clearance_codes": airtable.get_clearance_codes(),
        "levels": airtable.get_class_levels(),
    }


@page.route("/edu_lead/custom_event", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def edu_lead_custom_event():
    """Create a custom Schedule row without a Class Template reference."""
    try:
        cls, sessions, inst_id, payload = _resolve_custom_event_params()
    except CustomEventValidationError as exc:
        return Response(exc.message, status=exc.status)

    log.info(
        f"Validating edu lead custom event for instructor {inst_id}: "
        f"{cls.name}: {sessions}"
    )
    errors = scheduler.validate_custom_event(inst_id, cls, sessions)
    log.info(f"Result: {errors}")
    if errors:
        return {"valid": False, "errors": errors}

    instructor_acct = neon_base.fetch_account(inst_id)
    if not instructor_acct:
        raise RuntimeError(f"Failed to fetch details of Neon account #{inst_id}")

    payload.update(
        {
            "Instructor": instructor_acct.name,
            "Instructor ID": inst_id,
            "Email": instructor_acct.email,
        }
    )
    status, content = airtable.append_custom_event_to_schedule(payload)
    if status != 200:
        log.error(f"Failed to insert custom event Schedule row: {content}")
        return Response(f"Failed to insert custom event: {content}", status=500)

    return {"valid": True, "errors": [], "success": True}


def _edu_lead_schedule_response(scheduled_class):
    """Convert a pending ScheduledClass into a JSON-friendly response."""
    return {
        "schedule_id": scheduled_class.schedule_id,
        "class_id": scheduled_class.class_id,
        "name": scheduled_class.name,
        "instructor_name": scheduled_class.instructor_name,
        "instructor_email": scheduled_class.instructor_email,
        "instructor_id": scheduled_class.instructor_id,
        "sessions": [
            [start.isoformat(), end.isoformat()]
            for start, end in scheduled_class.sessions
        ],
        "confirmed": (
            scheduled_class.confirmed.isoformat() if scheduled_class.confirmed else None
        ),
        "supply_state": scheduled_class.supply_state,
        "capacity": scheduled_class.capacity,
        "price": scheduled_class.price,
    }


@page.route("/edu_lead/schedule", methods=["GET"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def edu_lead_schedule():
    """Fetch proposed classes that have not yet been posted to Eventbrite."""
    now = tznow()
    result = [
        _edu_lead_schedule_response(c)
        for c in airtable.get_class_automation_schedule(include_rejected=False)
        if not c.event_id
        and (not c.sessions or max(end for _, end in c.sessions) > now)
    ]
    result.sort(key=lambda r: r["sessions"][0][0] if r["sessions"] else "")
    return result


@page.route("/edu_lead/validate", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def edu_lead_validate_class():
    """Validate a class proposal from the Edu Lead console.

    Unlike the instructor scheduler, teachability checks (Approved/Schedulable
    and instructor assignment) are intentionally skipped so any class template
    can be scheduled by an education lead.
    """
    cls_id, sessions, inst_id, rep, _ = _resolve_edu_lead_class_proposal_params()
    if rep:
        return rep
    schedule_id = str((request.json or {}).get("schedule_id") or "") or None
    log.info(
        f"Validating edu lead class schedule for instructor {inst_id}: "
        f"{cls_id}: {sessions} (schedule_id={schedule_id})"
    )
    errors = scheduler.validate(
        inst_id,
        cls_id,
        sessions,
        require_teachable=False,
        exclude_schedule_id=schedule_id,
    )
    log.info(f"Result: {errors}")
    return {"valid": len(errors) == 0, "errors": errors}


@page.route("/edu_lead/push_class", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def edu_lead_push_class():
    """Push a class proposed from the Edu Lead console into the Airtable schedule."""
    cls_id, sessions, inst_id, rep, skip_validation = (
        _resolve_edu_lead_class_proposal_params()
    )
    if rep:
        return rep

    instructor_acct = neon_base.fetch_account(inst_id)
    if not instructor_acct:
        raise RuntimeError(f"Failed to fetch details of Neon account #{inst_id}")

    log.info(
        f"Validating edu lead class schedule for instructor {inst_id}: "
        f"{cls_id}: {sessions}"
    )
    errors = scheduler.validate(inst_id, cls_id, sessions, require_teachable=False)
    log.info(f"Result: {errors}")
    if len(errors) > 0:
        if not skip_validation:
            return {"valid": len(errors) == 0, "errors": errors}

        template = airtable.get_class_template(cls_id)
        if not template:
            raise RuntimeError(f"Failed to fetch class template {cls_id}")
        errors_text = "\n* ".join(errors)
        comms.send_discord_message(
            f"{user_fullname()} used the **Education Lead console** to bypass "
            "validation errors and schedule class:\n\n"
            f"* Instructor: {instructor_acct.name} ({instructor_acct.email})\n"
            f"* Class: {template.name} ($"
            + f"{template.price}, {template.capacity} students)\n"
            f"* Sessions: {', '.join([s[0].strftime('%Y-%m-%d %-I:%M %p') for s in sessions])}\n\n"
            f"Errors bypassed:\n\n* {errors_text}",
            "#education-leads",
            blocking=False,
        )

    scheduler.push_class_to_schedule(inst_id, cls_id, sessions)
    return {"valid": True, "errors": [], "success": True}


@page.route("/edu_lead/update_class", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def edu_lead_update_class():
    """Update a pending class proposed from the Edu Lead console.

    The class must not yet have been posted to Eventbrite. Validation uses
    the same education-lead rules as ``push_class`` but excludes the row
    being edited so a class does not conflict with itself.
    """
    data = request.json or {}
    schedule_id = str(data.get("schedule_id") or "")
    if not schedule_id:
        return Response("`schedule_id` required in JSON body", status=400)

    try:
        existing = airtable.get_scheduled_class(schedule_id)
    except RuntimeError:
        return Response("Not found", status=404)
    if existing.event_id:
        return Response(f"Class already posted as #{existing.event_id}", status=409)

    cls_id, sessions, inst_id, rep, skip_validation = (
        _resolve_edu_lead_class_proposal_params()
    )
    if rep:
        return rep

    instructor_acct = neon_base.fetch_account(inst_id)
    if not instructor_acct:
        raise RuntimeError(f"Failed to fetch details of Neon account #{inst_id}")

    log.info(
        f"Validating edu lead update for {schedule_id} by instructor {inst_id}: "
        f"{cls_id}: {sessions}"
    )
    errors = scheduler.validate(
        inst_id,
        cls_id,
        sessions,
        require_teachable=False,
        exclude_schedule_id=schedule_id,
    )
    log.info(f"Result: {errors}")
    if len(errors) > 0:
        if not skip_validation:
            return {"valid": len(errors) == 0, "errors": errors}

        template = airtable.get_class_template(cls_id)
        if not template:
            raise RuntimeError(f"Failed to fetch class template {cls_id}")
        errors_text = "\n* ".join(errors)
        comms.send_discord_message(
            f"{user_fullname()} used the **Education Lead console** to bypass "
            "validation errors and update pending class:\n\n"
            f"* Instructor: {instructor_acct.name} ({instructor_acct.email})\n"
            f"* Class: {template.name} ($"
            + f"{template.price}, {template.capacity} students)\n"
            f"* Sessions: {', '.join([s[0].strftime('%Y-%m-%d %-I:%M %p') for s in sessions])}\n\n"
            f"Errors bypassed:\n\n* {errors_text}",
            "#education-leads",
            blocking=False,
        )

    airtable.update_class_automation_schedule_from_template(
        schedule_id,
        cls_id,
        {
            "Instructor": instructor_acct.name,
            "Instructor ID": inst_id,
            "Email": instructor_acct.email,
            "Sessions": ",".join([ss[0].isoformat() for ss in sessions]),
            "Confirmed": tznow().isoformat(),
        },
    )
    return {"valid": True, "errors": [], "success": True}


@page.route("/edu_lead/cancel_class", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def edu_lead_cancel_class():
    """Cancel a pending class by marking its Schedule row as rejected."""
    data = request.json or {}
    schedule_id = str(data.get("schedule_id") or "")
    if not schedule_id:
        return Response("`schedule_id` required in JSON body", status=400)

    try:
        pending = airtable.get_scheduled_class(schedule_id)
    except RuntimeError:
        return Response("Not found", status=404)
    if pending.event_id:
        return Response(f"Class already posted as #{pending.event_id}", status=409)

    log.warning(f"Cancelling pending class {schedule_id}: {pending.name}")
    airtable.respond_class_automation_schedule(schedule_id, pub=False)
    return {"success": True}


@page.route("/edu_lead/force_schedule", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def edu_lead_force_schedule():
    """Force-schedule a single pending class immediately.

    This uses the same Eventbrite publishing path as ``post_classes --apply``
    and sends the same class-scheduled notices.
    """
    data = request.json or {}
    schedule_id = str(data.get("schedule_id") or "")
    if not schedule_id:
        return Response("`schedule_id` required in JSON body", status=400)

    event = airtable.get_scheduled_class(schedule_id)
    if not event:
        return Response("Not found", status=404)
    if event.event_id:
        return Response(f"Class already posted as #{event.event_id}", status=409)

    cmd = ClassesCommands()
    try:
        cmd.schedule_event(
            event,
            publish=True if event.published is None else event.published,
            registration=True,
            reserve=True,
            apply=True,
        )
    except Exception as exc:  # pylint: disable=broad-exception-caught
        log.exception("Failed to force schedule class")
        return Response(f"Failed to force schedule class: {exc}", status=500)

    try:
        cmd.send_class_scheduled_alerts({event.instructor_email: [event]})
    except Exception as exc:  # pylint: disable=broad-exception-caught
        log.exception("Class posted, but class-scheduled alerts failed")
        return Response(
            f"Class posted as #{event.event_id}, but sending alerts failed: {exc}",
            status=500,
        )

    return {"success": True, "event_id": event.event_id}


@page.route("/edu_lead/post_classes", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.EDUCATION_LEAD,
    Role.STAFF,
    Role.BOARD_MEMBER,
    redirect_to_login=False,
)
def edu_lead_run_post_classes():
    """Kick off a full run of ``post_classes`` via Cronicle."""
    base_url = get_config("cronicle/base_url")
    api_key = get_config("cronicle/api_key")
    event_id = get_config("cronicle/post_classes_event_id")
    if not api_key:
        return Response("Cronicle API key is not configured", status=500)
    if not event_id:
        return Response("Cronicle post_classes event ID is not configured", status=500)

    client = CronicleClient(base_url, api_key)
    try:
        job_ids = client.run_event(event_id, None, {})
    except Exception as exc:  # pylint: disable=broad-exception-caught
        log.exception("Failed to start Cronicle post_classes")
        return Response(f"Failed to start Cronicle post_classes: {exc}", status=500)

    return {
        "success": True,
        "job_ids": job_ids,
        "job_links": [
            f"{client.base_url}/#JobDetails?id={job_id}" for job_id in job_ids
        ],
    }


@page.route("/instructor/class/neon_state", methods=["GET"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def class_neon_state():
    """Fetch the current state of the class in Neon"""
    event_id = request.args.get("id")
    if event_id is None:
        return Response("Requires URL parameter 'id'", status=400)
    evt = eauto.fetch_event(event_id)
    return {
        "publishEvent": evt.published,
        "archived": evt.archived,
    }


@page.route("/instructor/class/cancel", methods=["POST"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def cancel_class():
    """Cancel a class - fails if anyone is registered for it"""
    data = request.json
    c = airtable.get_scheduled_class(data["class_id"])
    if not c:
        return Response("Not found", status=404)

    # Only the scheduling instructor or a lead can cancel a class
    if user_email().strip().lower() != c.instructor_email and not am_lead_role():
        return Response("Access denied", status=400)

    num_attendees = len(list(eauto.fetch_attendees(c.neon_id)))
    if num_attendees > 0:
        return Response(
            f"Unable to cancel class with {num_attendees} attendee(s). Contact "
            "education@protohaven.org or reach out to #instructors on discord to cancel this class",
            status=409,
        )

    log.warning(f"Cancelling class {c.neon_id}")
    log.info(str(eauto.set_event_scheduled_state(c.neon_id, scheduled=False)))

    # Mark the Airtable schedule row as rejected so it disappears from the
    # instructor dashboard when the page is reloaded.
    c = airtable.respond_class_automation_schedule(data["class_id"], pub=False)

    if c.areas and c.sessions:
        log.warning("Attempting to delete auto-reservations")
        for interval in c.sessions:
            for res in booked.get_reservations_for_areas(interval, c.areas):
                log.info(
                    "Delete {res['referenceNumber']} resource {res['resourceId']} at "
                    f"{res['bufferedStartDate']}"
                )
                log.info(str(booked.delete_reservation(res["referenceNumber"])))

    return c.as_response()


def _resolve_submissions_email() -> tuple[Optional[str], Optional[Response]]:
    """Resolve the instructor email whose submissions should be returned."""
    return _resolve_instructor_email()


def _sub_value(sub: dict, *keys: str) -> Any:
    """Return the first present, non-empty value for the given sheet headers."""
    for key in keys:
        if key not in sub:
            continue
        value = sub[key]
        if isinstance(value, str):
            value = value.strip()
        if value not in (None, ""):
            return value
    return ""


# The instructor log Google Form used to collect the instructor's email with
# Google's built-in email question, which is stored in the response sheet under
# "Email Address". It's now a regular question titled "Instructor Email", so
# newer rows have that column instead; older rows only have the former.
INSTRUCTOR_EMAIL_HDRS = ("Instructor Email", "Email Address")


def _sub_email(sub: dict) -> str:
    """Instructor email on a log submission row, falling back to the legacy
    Email Address column when the new column is empty."""
    return str(_sub_value(sub, *INSTRUCTOR_EMAIL_HDRS)).strip().lower()


def _submissions_by_event(email: str, from_row: int = 1300) -> dict[str, list[Any]]:
    """Return instructor log submissions for `email`, keyed by Neon event ID."""
    email = email.strip().lower()
    log.info(f"Lookup submissions with instructor email {email}")
    result: dict[str, list[Any]] = {}
    for sub in sheets.get_instructor_submissions_raw(from_row=from_row):
        if _sub_email(sub) != email:
            continue
        if (
            "Neon Event ID (please ignore)" not in sub
            or not sub["Neon Event ID (please ignore)"]
        ):
            continue
        event_id = sub["Neon Event ID (please ignore)"].strip()
        result.setdefault(event_id, []).append(sub.get("Timestamp"))
    return result


@page.route("/instructor/submissions", methods=["GET"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def recent_instructor_submissions():
    """Returns instructor submissions for the logged in instructor.
    Note that not all submission through time are guaranteed to be returned
    """
    email, err = _resolve_submissions_email()
    if err:
        return err
    return _submissions_by_event(email)


@page.route("/instructor/logged_hours", methods=["GET"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_logged_hours():
    """Returns a read-only history of the logged-in instructor's submitted
    hours and clearance logs.
    """
    email, err = _resolve_submissions_email()
    if err:
        return err

    email = email.strip().lower()
    log.info(f"Lookup logged hours with instructor email {email}")
    cutoff = tznow() - relativedelta(months=6)
    logs: list[dict[str, Any]] = []
    for sub in sheets.get_instructor_submissions_raw(from_row=2):
        if _sub_email(sub) != email:
            continue
        timestamp = sub.get("Timestamp")
        if timestamp is None or timestamp < cutoff:
            continue

        logs.append(
            {
                "timestamp": sub.get("Timestamp"),
                "class_name": _sub_value(
                    sub,
                    "Class Name (Please type out full name of class)",
                    "Class Name",
                ),
                "class_date": _sub_value(sub, "Class Date"),
                "hours": _sub_value(sub, "Scheduled Class Hours"),
                "clearances": _sub_value(sub, CLEARANCE_HDR),
                "tools": _sub_value(sub, TOOLS_HDR),
                "students_passed": _sub_value(sub, PASS_HDR),
                "volunteer": _sub_value(sub, "Do you wish to donate your time?"),
                "event_id": _sub_value(sub, "Neon Event ID (please ignore)"),
            }
        )

    logs.sort(key=lambda row: row["timestamp"] or datetime.datetime.min, reverse=True)
    return {"logs": logs}


# How far back the Log tab looks for classes that may still need logging.
LOG_FORM_LOOKBACK_DAYS = 60


def _instructor_log_name(email: str) -> str:
    """Full name of the instructor filling out a log.

    The log form no longer asks instructors for their name - we take it from the
    session, falling back to Neon when an admin logs on another's behalf.
    """
    if email == (user_email() or "").strip().lower() and user_fullname():
        return user_fullname()
    return neon.cached_account_name(email)


def _log_form_class_response(c, submissions: dict[str, list[Any]]) -> dict[str, Any]:
    """Serialize a ScheduledClass for the instructor log tab.

    The Neon event ID is deliberately omitted - it's an internal reference that
    the log form fills in automatically.
    """
    return {
        "schedule_id": c.schedule_id,
        "name": c.name,
        "sessions": [
            {
                "start": s.isoformat(),
                "end": e.isoformat(),
                "hours": round((e - s).total_seconds() / 3600, 2),
            }
            for s, e in c.sessions
        ],
        "tools": airtable.tool_options_for_clearances(c.clearances),
        "volunteer": bool(c.volunteer),
        "logged": [
            t.isoformat() if hasattr(t, "isoformat") else str(t)
            for t in (submissions.get(c.event_id) or [])
            if t
        ],
        "prefill": c.prefill_form([]),
    }


@page.route("/instructor/log_form", methods=["GET"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_log_form():
    """Fetch everything the instructor dashboard's Log tab needs to render.

    The tab replaces the Google instructor log form with a class-aware UI; see
    `automation.classes.instructor_log` for how answers are forwarded.

    `schedule_id` names the class the instructor opened the tab for (from a
    class' Actions menu); it's included in the list even when it falls outside
    the log window, so the form can preselect it.
    """
    email, neon_id, rep = resolve_id_and_email(request.args.get("email"))
    if rep:
        return rep

    now = tznow()
    try:
        submissions = _submissions_by_event(email)
    except Exception:  # pylint: disable=broad-exception-caught
        # "Already logged" markers are a nicety; don't block the log tab when
        # the submissions sheet is unavailable.
        log.exception("Failed to fetch existing instructor log submissions")
        submissions = {}
    sched = [
        c
        for c in get_dashboard_schedule_sorted(
            neon_id, email, now=now, days_after=LOG_FORM_LOOKBACK_DAYS
        )
        if c.event_id and c.start_time <= now
    ]
    wanted = request.args.get("schedule_id")
    if wanted and all(c.schedule_id != wanted for c in sched):
        c, _ = _resolve_log_class(wanted)
        if c and c.event_id:
            sched.append(c)
    classes = [
        _log_form_class_response(c, submissions)
        for c in sorted(sched, key=lambda c: c.start_time, reverse=True)  # newest first
    ]

    return {
        "instructor": {"name": _instructor_log_name(email), "email": email},
        "classes": classes,
        "fallback_url": get_config("forms/instructor_log/base_url"),
        **instructor_log.form_options(),
    }


def _resolve_log_class(schedule_id: str) -> tuple[Any, Optional[Response]]:
    """Fetch a scheduled class for logging, verifying it belongs to the caller"""
    email, neon_id, rep = resolve_id_and_email(request.args.get("email"))
    if rep:
        return None, rep
    try:
        c = airtable.get_scheduled_class(schedule_id)
    except RuntimeError:
        c = None
    if not c:
        return None, Response(f"Class {schedule_id} not found", status=404)
    if c.instructor_email.strip().lower() != email and (
        not neon_id or str(c.instructor_id) != str(neon_id)
    ):
        return None, Response(
            "This class belongs to a different instructor", status=403
        )
    return c, None


@page.route("/instructor/log_form/attendees", methods=["GET"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_log_attendees():
    """Attendees of a class being logged, vetted against Neon accounts.

    Keyed by the schedule ID so the internal Neon event ID never has to be
    sent to the browser.
    """
    schedule_id = request.args.get("schedule_id")
    if not schedule_id:
        return Response("Requires URL parameter 'schedule_id'", status=400)
    c, rep = _resolve_log_class(schedule_id)
    if rep:
        return rep
    if not c.event_id:
        return []
    return _attendees_response(c.event_id)


@page.route("/instructor/log_form/student", methods=["GET"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def instructor_log_student_lookup():
    """Vet a student email (or search by name) against Neon accounts.

    `q` is what the instructor has typed so far: an email address is vetted
    against Neon, anything else is searched against cached account names.
    `email` is accepted as an alias for backwards compatibility.
    """
    query = request.args.get("q") or request.args.get("email")
    if not query:
        return Response("Requires URL parameter 'q'", status=400)
    return instructor_log.lookup_student(query)


@page.route("/instructor/log_form", methods=["POST"])
@require_login_role(
    Role.INSTRUCTOR, Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False
)
def submit_instructor_log():
    """Submit an instructor log, forwarding answers to the Google Form.

    The instructor's name and email come from their session, and the Neon event
    ID of the logged class is resolved server-side so instructors never need to
    see or type either.
    """
    email, _, rep = resolve_id_and_email(request.args.get("email"))
    if rep:
        return rep

    data = request.json or {}
    event_id = None
    schedule_id = str(data.get("schedule_id") or "")
    if schedule_id:
        c, rep = _resolve_log_class(schedule_id)
        if rep:
            return rep
        event_id = c.event_id

    try:
        return instructor_log.submit_log(
            data, _instructor_log_name(email), email, event_id
        )
    except instructor_log.InvalidSubmission as exc:
        return Response(str(exc), status=400)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        log.exception("Failed to submit instructor log")
        return Response(f"Failed to submit instructor log: {exc}", status=500)


@page.route("/instructor/clearance_quiz", methods=["POST"])
@require_login_role(Role.AUTOMATION, Role.INSTRUCTOR, redirect_to_login=False)
def log_quiz_submission():
    """Saves the results of a clearance quiz in the Quiz Results airtable

    https://wiki.protohaven.org/books/drafts/page/how-to-create-a-recertification-clearance-quiz
    """
    req = request.json
    log.info(f"Clearance quiz received: {req}")
    status, content = airtable.insert_quiz_result(
        submitted=dateparser.parse(req["submitted"]) if "submitted" in req else None,
        email=req.get("email") or None,
        points_to_pass=int(req.get("points_to_pass") or "0"),
        points_scored=int(req.get("points_scored") or "0"),
        tool_codes=req.get("tool_codes") or None,
        data=req.get("data") or {},
    )
    return {"status": status, "content": content}


@page.route("/instructor/enroll", methods=["POST"])
@require_login_role(Role.EDUCATION_LEAD, Role.STAFF, redirect_to_login=False)
def instructor_enroll():
    """Enroll a Neon account as an instructor, via email"""
    data = request.json
    create_acct = data.get("create_account", False)

    # Check if we need to create a new account
    if create_acct:
        name = data.get("name", "")
        email = data.get("email", "")
        try:
            nid = neon.create_member(name, email)
            return neon.patch_member_role(nid, Role.INSTRUCTOR, data["enroll"])
        except (RuntimeError, KeyError, ValueError) as e:
            log.error(f"Failed to create and enroll member {name} ({email}): {e}")
            return {"error": f"Failed to create account: {str(e)}"}, 500

    # Existing account enrollment/disenrollment
    return neon.patch_member_role(data["neon_id"], Role.INSTRUCTOR, data["enroll"])
