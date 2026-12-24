"""Validation and submission helpers for the instructor log Google Form.

The instructor dashboard's "Submit Log" tab builds a class-aware form and
submits answers to the same Google Form that instructors used to fill in by
hand (`forms/instructor_log` in config.yaml), so downstream automation (the
instructor hours spreadsheet, clearance automation, etc) keeps working.

The form's field IDs live in config.yaml and its fixed choice lists (hours,
feedback scales) are hardcoded below, so submitting a log is a single POST to
the form's formResponse endpoint - same as the other Google Forms we submit
to. Tool clearance choices come from the Class Automation > Clearance Codes
table instead, so Education Leads can add or rename clearances without a code
change.
"""

import datetime
import logging
import re
from typing import Any

from protohaven_api.config import get_config
from protohaven_api.integrations import airtable, forms, neon
from protohaven_api.integrations.models import EMAIL_RE

log = logging.getLogger("automation.classes.instructor_log")

# The form has two pages (an "Instructor Feedback" section break), so
# submissions must declare the page history they'd have walked through.
_PAGE_HISTORY = "0,1"

# "Scheduled Class Hours" dropdown, in half-hour steps
HOURS = tuple(f"{half_hr / 2:g}" for half_hr in range(17))

# The 1-5 scale options shared by the feedback questions
FEEDBACK_RATINGS = ("1", "2", "3", "4", "5")

# Feedback scale questions, in the order they appear on the form. The Google
# Form only words the ends of each scale, so `labels` word every rating in
# between as well - an instructor shouldn't have to guess what a bare "3"
# means.
FEEDBACK_SCALES = {
    "confidence": {
        "prompt": (
            "At the end of the class, how confident do you think participants "
            "were with the tool(s) or techniques taught?"
        ),
        "labels": {
            "1": "Not Confident",
            "2": "Slightly not confident",
            "3": "Neither confident nor unconfident",
            "4": "Confident",
            "5": "Very Confident",
        },
    },
    "materials": {
        "prompt": (
            "How would you rate effectiveness of teaching materials (e.g., "
            "handouts, slides, demonstrations)?"
        ),
        "labels": {
            "1": "Poor",
            "2": "Below average",
            "3": "Average",
            "4": "Good",
            "5": "Excellent",
        },
    },
    "overall": {
        "prompt": "Overall, how would you rate the class as a teaching experience?",
        "labels": {
            "1": "Poor",
            "2": "Below average",
            "3": "Average",
            "4": "Good",
            "5": "Excellent",
        },
    },
}


class InvalidSubmission(ValueError):
    """Raised when an instructor log submission is missing or malformed"""


# Keys into `forms/instructor_log/values` for the "was this the last session?"
# radio options, in the order the Google Form lists them
_SESSION_TYPE_KEYS = (
    "single_session",
    "multi_session_continue",
    "multi_session_wrapup",
)


def _session_types(values: dict[str, str]) -> list[str]:
    """The "was this the last session?" radio options, in form order"""
    return [values[k] for k in _SESSION_TYPE_KEYS]


def form_options() -> dict[str, Any]:
    """Return the options and questions the log form UI needs

    Tool clearance choices come from the Class Automation > Clearance Codes
    table, so Education Leads can add or rename clearances without a code
    change.
    """
    values = get_config("forms/instructor_log/values")
    session_types = _session_types(values)
    return {
        "hours": list(HOURS),
        "session_types": session_types,
        # What to preselect for single-session classes, and for the middle or
        # last session of a multi-session class
        "session_type_defaults": dict(
            zip(("single", "continue", "wrapup"), session_types)
        ),
        "tool_areas": airtable.get_instructor_log_tool_areas(),
        "feedback": [
            {
                "key": key,
                "prompt": spec["prompt"],
                "options": list(FEEDBACK_RATINGS),
                "labels": spec["labels"],
            }
            for key, spec in FEEDBACK_SCALES.items()
        ],
    }


def suggest_student_matches(query: str, top_n: int = 5) -> list[dict[str, Any]]:
    """Suggest Neon accounts matching a student name or (mistyped) email.

    Returns `{"email", "name", "score"}` dicts, best match first. Best-effort:
    failures to reach the cache/cache server result in no suggestions.
    """
    try:
        return neon.cached_find_account_matches(query, top_n=top_n) or []
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception(f"Failed to look up Neon accounts matching {query}")
        return []


def lookup_student(query: str) -> dict[str, Any]:
    """Vet a student email - or search for a student by name - in Neon.

    Used by the log form UI so instructors pick registered students instead of
    typing (and mistyping) their emails. Emails are vetted against the Neon
    account cache; anything else is treated as a name search, with matching
    accounts returned as `suggestions` to pick from. Emails with no Neon
    account also get close matches as `suggestions`, so typos can be corrected
    before submitting.
    """
    query = (query or "").strip()
    is_email = bool(EMAIL_RE.match(query.lower()))
    result: dict[str, Any] = {
        "query": query,
        "is_email": is_email,
        "email": query.lower() if is_email else None,
        "found": False,
        "name": None,
        "membership_status": None,
        "roles": [],
    }
    if not is_email:
        result["suggestions"] = suggest_student_matches(query)
        return result
    email = result["email"]
    result["membership_status"] = "guest"
    accounts = neon.cached_accounts(email)
    if not accounts:
        result["suggestions"] = suggest_student_matches(email)
        return result
    result.update(neon.account_summary(accounts))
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
        if not EMAIL_RE.match(email):
            bad.append(email)
            continue
        if email not in result:
            result.append(email)
    if bad:
        raise InvalidSubmission(
            f"{field_name} contains invalid email address(es): {', '.join(bad)}"
        )
    return result


def _label_students(emails: list[str]) -> tuple[str, list[str]]:
    """Name each student in a pass/fail list, e.g. `Eve Johnson (eve@example.com)`.

    Logs are read by people as well as by the automation, and a bare email
    address tells the Education Lead much less than a name. Emails with no
    Neon account are listed on their own and warned about, since clearances
    won't be applied to them. Returns the list and the warnings it raised.
    """
    labels = []
    warnings = []
    for email in emails:
        info = lookup_student(email)
        if not info["found"]:
            warnings.append(
                f"No Neon account found for {email}; clearances won't be applied to them "
                "unless they create a Neon account later"
            )
        labels.append(f"{info['name']} ({email})" if info.get("name") else email)
    return ", ".join(labels), warnings


def _req_str(data: dict, key: str, label: str) -> str:
    value = str(data.get(key) or "").strip()
    if not value:
        raise InvalidSubmission(f"{label} is required")
    return value


def _hours_value(data: dict) -> str:
    """Check the submitted hours are one of the options the form accepts

    The Google Form drops answers that don't match one of its "Scheduled Class
    Hours" options exactly, so anything off the half-hour grid is refused
    rather than rounded into a number the instructor didn't enter.
    """
    raw = data.get("hours")
    try:
        hours = float(raw)
    except (TypeError, ValueError) as exc:
        raise InvalidSubmission("Class hours must be a number") from exc
    formatted = f"{hours:g}"
    if formatted not in HOURS:
        raise InvalidSubmission(
            f"Class hours must be in half-hour steps from {HOURS[0]} to "
            f"{HOURS[-1]}, got {raw}"
        )
    return formatted


def _class_fields(data: dict[str, Any], values: dict[str, str]) -> dict:
    """Validate the class name, date, hours and session type of a log"""
    class_name = _req_str(data, "class_name", "Class name")
    date = _req_str(data, "date", "Class date")[0:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        raise InvalidSubmission("Class date must be formatted YYYY-MM-DD")
    try:
        parsed_date = datetime.date.fromisoformat(date)
    except ValueError as exc:
        raise InvalidSubmission(f"Class date is not a real date: {date}") from exc

    session_type = (
        str(data.get("session_type") or "").strip() or values["single_session"]
    )
    if session_type not in _session_types(values):
        raise InvalidSubmission(f"Unknown session type: {session_type}")
    return {
        "class_name": class_name,
        # The form's "Class Date" is a date question: Google Forms expects its
        # year, month and day as separate params, and rejects the submission
        # outright if the (required) date is left blank.
        "date_year": str(parsed_date.year),
        "date_month": str(parsed_date.month),
        "date_day": str(parsed_date.day),
        "hours": _hours_value(data),
        "session_type": session_type,
    }


def _tool_fields(data: dict[str, Any]) -> list[str]:
    """Validate tool clearances against the Clearance Codes table"""
    tools = [str(t) for t in (data.get("tools") or [])]
    try:
        known = {
            o["value"]
            for area in airtable.get_instructor_log_tool_areas()
            for o in area["options"]
        }
    except Exception:  # pylint: disable=broad-exception-caught
        # The options came from this same table a moment ago; if it's
        # unreachable now, trust the submission rather than dropping clearances.
        log.exception("Unable to validate tool clearances; submitting as-is")
        return tools
    unknown = [t for t in tools if t not in known]
    if unknown:
        log.warning(f"Dropping unrecognized tool clearances: {unknown}")
    return [t for t in tools if t in known]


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
    class_fields = _class_fields(data, values)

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

    pass_labels, warnings = _label_students(pass_emails)
    fail_labels, fail_warnings = _label_students(fail_emails)
    result: dict[str, Any] = {
        "email": instructor_email,
        "instructor": instructor_name,
        **class_fields,
        "pass_emails": pass_labels or "N/A",
        "fail_emails": fail_labels or "N/A",
        "event_id": str(event_id or "UNKNOWN"),
        "tool_codes": _tool_fields(data) or None,
    }
    if data.get("volunteer"):
        result["volunteer"] = values["volunteer_yes"]
    result.update(_feedback_fields(data))

    return result, warnings + fail_warnings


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
        detail = " ".join(str(getattr(rep, "text", "") or "").split())[:200]
        raise RuntimeError(
            f"Google Form rejected the submission (HTTP {rep.status_code})"
            + (f": {detail}" if detail else "")
        )
    return {"success": True, "warnings": warnings}
