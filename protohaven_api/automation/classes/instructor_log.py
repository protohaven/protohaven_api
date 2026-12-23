"""Validation and submission helpers for the instructor log Google Form.

The instructor dashboard's "Submit Log" tab builds a class-aware form and
submits answers to the same Google Form that instructors used to fill in by
hand (`forms/instructor_log` in config.yaml), so downstream automation (the
instructor hours spreadsheet, clearance automation, etc) keeps working.

The form's field IDs live in config.yaml and its fixed choice lists (hours,
tool clearances, feedback scales) are hardcoded below, so submitting a log is
a single POST to the form's formResponse endpoint - same as the other Google
Forms we submit to.
"""

import logging
import re
from typing import Any

from protohaven_api.config import get_config
from protohaven_api.integrations import forms, neon

log = logging.getLogger("automation.classes.instructor_log")

_EMAIL_RE = re.compile(r"^[^@\s,]+@[^@\s,]+\.[^@\s,]+$")

# The form has two pages (an "Instructor Feedback" section break), so
# submissions must declare the page history they'd have walked through.
_PAGE_HISTORY = "0,1"

# "Scheduled Class Hours" dropdown, in half-hour steps
HOURS = (
    "0",
    "0.5",
    "1",
    "1.5",
    "2",
    "2.5",
    "3",
    "3.5",
    "4",
    "4.5",
    "5",
    "5.5",
    "6",
    "6.5",
    "7",
    "7.5",
    "8",
)

# The 1-5 scale options shared by the feedback questions
FEEDBACK_RATINGS = ("1", "2", "3", "4", "5")

# Feedback scale questions, in the order they appear on the form
FEEDBACK_SCALES = {
    "confidence": {
        "prompt": (
            "At the end of the class, how confident do you think participants "
            "were with the tool(s) or techniques taught?"
        ),
        "min_label": "Not Confident",
        "max_label": "Very Confident",
    },
    "materials": {
        "prompt": (
            "How would you rate effectiveness of teaching materials (e.g., "
            "handouts, slides, demonstrations)?"
        ),
        "min_label": "Poor",
        "max_label": "Excellent",
    },
    "overall": {
        "prompt": "Overall, how would you rate the class as a teaching experience?",
        "min_label": "Poor",
        "max_label": "Excellent",
    },
}

# Checkbox options on the Google Form's tool clearances question, verbatim.
# Google silently drops answers that don't exactly match an option label, so
# these must be updated if Education Leads edit the form.
TOOL_OPTIONS = (
    "3D Printing - 3D: 3D Printers",
    "CNC Plasma - CPS: CNC Plasma Cutter",
    "CNC Router - CCR: CNC Router",
    "Digital - CAD: Fusion 360",
    "Digital - INK: Inkscape",
    "Electronics - BPS: Bench Power Supply",
    "Electronics - ERO: Reflow Oven",
    "Electronics - FGR: Function Generator",
    "Electronics - HAS: Hot Air Rework Station",
    "Electronics - MCM: Micro Mill",
    "Electronics - OSC: Oscilloscope",
    "Finishing - LPC: Large Powder Coating Oven",
    "Finishing - PDB: Powder Coating Booth",
    "Finishing - SBL: Sandblaster",
    "Finishing - SPD: Small Powder Coating Oven",
    "Forge - BGR: Belt Grinder",
    "Forge - FRG: Forge",
    "Forge - FTH: Forge Torches",
    "Forge - PHR: Power Hammer",
    "Forge - PT: Propane Tanks",
    "General Metal - ABG: Aluminium Bench Grinder",
    "General Metal - GDD: Disc Grinder",
    "General Metal - MCS: Metal Chopsaw",
    "General Metal - MDP: Metal Drill Press",
    "General Wood - MTR: Miter Saw",
    "General Wood - PNL: Panel Saw",
    "General Metal - RBP: Arbor Press",
    "General Metal - SBG: Steel Bench Grinder",
    "General Wood - SCS: Scroll Saw",
    "General Metal - SHP: Shop Press",
    "General Wood - SPS: Spindle Sander",
    "General Wood - TB: Table Saw",
    "General Metal - VMB: Vertical Metal Bandsaw",
    "General Wood - WDB: Woodworking Bandsaw",
    "General Wood - WDP: Woodshop Drill Press",
    "General Wood - WDS: Belt and Disc Sander",
    "Graphics - CHP: Cap Press",
    "Graphics - DSB: Dye Sublimation Printer",
    "Graphics - HPR: Heat Press",
    "Graphics - VLC: Vinyl Cutter",
    "Industrial Metal - CLD: Cold Saw",
    "Industrial Metal - HRB: Horizontal Bandsaw",
    "Industrial Metal - IRN: Ironworker",
    "Jewelry - JHS: Jewelry Hand Shearer",
    "Jewelry - JHT: Hand Tools (Jewelry)",
    "Jewelry - KLN: Kiln",
    "Jewelry - PKL: Pickle",
    "Jewelry - PMC: Buffer",
    "Jewelry - RLM: Rolling Mill",
    "Jewelry - RTT: Rotary Tool",
    "Jewelry - SLT: Jewelry Torch",
    "Jewelry - TMB: Tumbler",
    "Jewelry - USC: Ultrasonic Cleaner",
    "Lasers - LS: Laser (Rabbit)",
    "Lasers - TRT: Laser 3 (Trotec)",
    "Machining - MLL: Manual Mill",
    "Machining - MML: Manual Metal Lathe",
    "Machining - PGM: Pantograph Mill",
    "Machining - SRG: Surface Grinder",
    "Machining - TMH: Tormach",
    "Metrology - HTG: Height Gauge",
    "Metrology - RHT: Rockwell Hardness Tester",
    "Metrology - SFP: Surface Plate",
    "Millwork - DRS: Drum Sander",
    "Millwork - JNT: Jointer",
    "Millwork - PNR: Planer",
    "Millwork - PRT: PantoRouter",
    "Millwork - RSB: Resaw Bandsaw",
    "Millwork - RTB: Router Table",
    "Millwork - TGR: Tool Grinder",
    "Plastics - IJM: Injection Molder",
    "Plastics - PPS: Precious Plastics Shredder",
    "Plastics - VFM: Vacuum Former",
    "Sheet Metal - ESR: Electric Slip Roll",
    "Sheet Metal - HBR: Finger Brake",
    "Sheet Metal - HNR: Hand Notcher",
    "Sheet Metal - MSS: Metal Shrinker/Stretcher",
    "Sheet Metal - SHR: Shear",
    "Sheet Metal - TRP: Turret Punch",
    "Textiles - CEM: Embroidery Machine",
    "Textiles - ISG: Juki Serger",
    "Textiles - ISS: Juki Straight Stitch",
    "Textiles - IWF: Juki Walking Foot",
    "Welding - OAT: Oxy-Acetylene Torch",
    "Welding - MPL: Manual Plasma Cutter",
    "Welding - MWD: MIG Welder",
    "Welding - SPW: Spot Welder",
    "Welding - TWD: TIG Welder",
    "Welding - WGR: Tungsten Grinder",
    "Wood Lathe - WLH: Wood Lathe",
    "Tech Clearance - MAB: Maintenance (Basics)",
    "Tech Clearance - MGT: Maintenance (Gas Tanks)",
    "Tech Clearance - MLO: Maintenance (Laser Optics)",
    "Tech Clearance - RTO: Tech Orientation",
    "Tech Clearance - RDS: Tech Digital Systems",
)


class InvalidSubmission(ValueError):
    """Raised when an instructor log submission is missing or malformed"""


def split_tool_label(label: str) -> tuple[str, str, str]:
    """Split a tool option label into (area, code, name).

    Google Form tool options look like `Welding - WGR: Tungsten Grinder`.
    """
    area, sep, rest = label.partition(" - ")
    if not sep:
        area, rest = "Other", label
    code, colon, name = rest.partition(":")
    if not colon:
        return area.strip(), "", rest.strip()
    return area.strip(), code.strip().upper(), name.strip()


def tool_areas() -> list[dict[str, Any]]:
    """Tool clearance checkbox options, grouped by shop area"""
    groups: dict[str, list[dict[str, str]]] = {}
    for label in TOOL_OPTIONS:
        area, code, name = split_tool_label(label)
        groups.setdefault(area, []).append(
            {"value": label, "code": code, "name": name or label}
        )
    return [
        {
            "area": area,
            "options": sorted(options, key=lambda o: o["name"].lower()),
        }
        for area, options in sorted(groups.items())
    ]


def _session_types() -> list[str]:
    """The "was this the last session?" radio options, in form order"""
    values = get_config("forms/instructor_log/values")
    return [
        values["single_session"],
        values["multi_session_continue"],
        values["multi_session_wrapup"],
    ]


def form_options() -> dict[str, Any]:
    """Return the options and questions the log form UI needs"""
    values = get_config("forms/instructor_log/values")
    return {
        "hours": list(HOURS),
        "session_types": _session_types(),
        "session_type_defaults": {
            "single": values["single_session"],
            "continue": values["multi_session_continue"],
            "wrapup": values["multi_session_wrapup"],
        },
        "tool_areas": tool_areas(),
        "feedback": [
            {
                "key": key,
                "prompt": spec["prompt"],
                "options": list(FEEDBACK_RATINGS),
                "min_label": spec["min_label"],
                "max_label": spec["max_label"],
            }
            for key, spec in FEEDBACK_SCALES.items()
        ],
    }


def suggest_student_emails(email: str, top_n: int = 5) -> list[dict[str, Any]]:
    """Suggest Neon account emails close to a (likely mistyped) address.

    Returns `{"email", "name", "score"}` dicts, best match first. Best-effort:
    failures to reach the cache/cache server result in no suggestions.
    """
    try:
        return neon.cached_find_email_matches(email, top_n=top_n) or []
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception(f"Failed to look up similar emails for {email}")
        return []


def lookup_student(email: str) -> dict[str, Any]:
    """Vet a student email against Neon accounts.

    Used by the log form UI so instructors pick registered students instead of
    typing (and mistyping) their emails. When no account is found, close
    matches from the account cache are returned as `suggestions` so typos can
    be corrected before submitting.
    """
    email = (email or "").strip().lower()
    result: dict[str, Any] = {
        "email": email,
        "found": False,
        "name": None,
        "membership_status": "guest",
        "roles": [],
    }
    if not _EMAIL_RE.match(email):
        result["error"] = "Not a valid email address"
        result["suggestions"] = suggest_student_emails(email)
        return result
    try:
        accounts = neon.cached_get(email) or {}
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception(f"Failed to look up Neon account for {email}")
        accounts = {}
    if not accounts:
        result["suggestions"] = suggest_student_emails(email)
        return result
    info = neon.cached_membership_and_roles(email)
    result["membership_status"] = info.get("membership_status", "guest")
    result["roles"] = info.get("roles", [])
    names = sorted(
        (m.name for m in accounts.values() if getattr(m, "name", None)), key=len
    )
    result["name"] = names[0] if names else None
    result["found"] = True
    return result


def _norm_emails(value: Any, field_name: str) -> list[str]:
    """Normalize a list of student emails, rejecting malformed ones"""
    if value is None:
        return []
    if isinstance(value, str):
        value = re.split(r"[,\n]", value)
    result: list[str] = []
    bad: list[str] = []
    for raw in value:
        email = str(raw).strip().lower()
        if not email or email in ("n/a", "na", "none"):
            continue
        if not _EMAIL_RE.match(email):
            bad.append(email)
            continue
        if email not in result:
            result.append(email)
    if bad:
        raise InvalidSubmission(
            f"{field_name} contains invalid email address(es): {', '.join(bad)}"
        )
    return result


def _req_str(data: dict, key: str, label: str) -> str:
    value = str(data.get(key) or "").strip()
    if not value:
        raise InvalidSubmission(f"{label} is required")
    return value


def _hours_value(data: dict) -> str:
    """Round the submitted hours to the closest option the form accepts"""
    try:
        hours = float(data.get("hours"))
    except (TypeError, ValueError) as exc:
        raise InvalidSubmission("Class hours must be a number") from exc
    hours = min(max(hours, 0), 8)
    hours = round(hours * 2) / 2
    formatted = str(int(hours)) if float(hours).is_integer() else f"{hours:.1f}"
    if formatted not in HOURS:
        raise InvalidSubmission(f"Unsupported class hours value: {formatted}")
    return formatted


def _class_fields(data: dict[str, Any]) -> dict:
    """Validate the class name, date, hours and session type of a log"""
    class_name = _req_str(data, "class_name", "Class name")
    date = _req_str(data, "date", "Class date")[0:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        raise InvalidSubmission("Class date must be formatted YYYY-MM-DD")

    session_type = str(data.get("session_type") or "").strip()
    if not session_type:
        session_type = get_config("forms/instructor_log/values")["single_session"]
    if session_type not in _session_types():
        raise InvalidSubmission(f"Unknown session type: {session_type}")
    return {
        "class_name": class_name,
        "date": date,
        "hours": _hours_value(data),
        "session_type": session_type,
    }


def _tool_fields(data: dict[str, Any]) -> list[str]:
    """Validate tool clearances against the options on the Google Form"""
    tools = [str(t) for t in (data.get("tools") or [])]
    unknown = [t for t in tools if t not in TOOL_OPTIONS]
    if unknown:
        log.warning(f"Dropping unrecognized tool clearances: {unknown}")
    return [t for t in tools if t in TOOL_OPTIONS]


def _feedback_fields(data: dict[str, Any]) -> dict[str, str]:
    """Validate the optional instructor feedback ratings and comments"""
    feedback = data.get("feedback") or {}
    result: dict[str, str] = {}
    for key in FEEDBACK_SCALES:
        value = feedback.get(key) if isinstance(feedback, dict) else None
        if value in (None, ""):
            continue
        try:
            chosen = str(int(value))
        except (TypeError, ValueError) as exc:
            raise InvalidSubmission(f"Invalid feedback rating for {key}") from exc
        if (
            chosen not in FEEDBACK_RATINGS
        ):  # pylint: disable=unsupported-membership-test
            raise InvalidSubmission(f"Invalid feedback rating for {key}: {chosen}")
        result[key] = chosen
    comments = str((feedback or {}).get("comments") or "").strip()
    if comments:
        result["feedback_comments"] = comments
    return result


def build_form_data(
    data: dict[str, Any], instructor_name: str, instructor_email: str, event_id=None
) -> tuple[dict[str, Any], list[str]]:
    """Convert a log form submission into Google Form field values.

    `all_passed_confirmed` must be set when every listed student passed.
    Returns the form data (keyed by config.yaml form key names) and a list of
    non-fatal warnings for the instructor.
    """
    values = get_config("forms/instructor_log/values")
    class_fields = _class_fields(data)

    pass_emails = _norm_emails(data.get("pass_emails"), "Students who passed")
    fail_emails = _norm_emails(data.get("fail_emails"), "Students who did not pass")
    both = sorted(set(pass_emails) & set(fail_emails))
    if both:
        raise InvalidSubmission("Students can't both pass and fail: " + ", ".join(both))
    if pass_emails and not fail_emails and not data.get("all_passed_confirmed"):
        # Failing to notice that someone didn't pass is a common mistake, so
        # "everyone passed" has to be explicitly confirmed by the instructor.
        raise InvalidSubmission(
            "Please confirm that all students passed before submitting"
        )

    result: dict[str, Any] = {
        "email": instructor_email,
        "instructor": instructor_name,
        **class_fields,
        "pass_emails": ", ".join(pass_emails) or "N/A",
        "fail_emails": ", ".join(fail_emails) or "N/A",
        "event_id": str(event_id or "UNKNOWN"),
        "tool_codes": _tool_fields(data) or None,
    }
    if data.get("volunteer"):
        result["volunteer"] = values["volunteer_yes"]
    result.update(_feedback_fields(data))

    warnings = []
    for email in pass_emails + fail_emails:
        if not lookup_student(email)["found"]:
            warnings.append(
                f"No Neon account found for {email}; clearances won't be applied to them "
                "unless they create a Neon account later"
            )
    return result, warnings


def submit_log(
    data: dict[str, Any], instructor_name: str, instructor_email: str, event_id=None
) -> dict[str, Any]:
    """Validate and submit an instructor log to the Google Form"""
    form_data, warnings = build_form_data(
        data, instructor_name, instructor_email, event_id
    )
    rep = forms.submit_google_form(
        "instructor_log", form_data, extra_params={"pageHistory": _PAGE_HISTORY}
    )
    if getattr(rep, "status_code", 200) >= 400:
        raise RuntimeError(
            f"Google Form rejected the submission (HTTP {rep.status_code})"
        )
    return {"success": True, "warnings": warnings}
