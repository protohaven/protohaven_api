"""Schema and submission helpers for the instructor log Google Form.

The instructor dashboard's "Submit Log" tab builds a class-aware form and
submits answers to the same Google Form that instructors used to fill in by
hand (`forms/instructor_log` in config.yaml), so downstream automation (the
instructor hours spreadsheet, clearance automation, etc) keeps working.

Choice options (tool clearances, class hours, feedback scales) are read from the
public Google Form definition itself, so the dashboard stays in sync with the
form whenever the Education Leads edit it. Anything we can't read from the form
is treated as a hard error by callers - the dashboard then points instructors
at the old form instead.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from protohaven_api.config import get_config
from protohaven_api.integrations import forms, neon
from protohaven_api.integrations.data.connector import get as get_connector

log = logging.getLogger("automation.classes.instructor_log")

# Google Forms embed their definition in the public viewform page as JSON
_FORM_DEF_MARKER = "var FB_PUBLIC_LOAD_DATA_ = "

# Question types used by Google Forms definitions
_QUESTION_KINDS = {
    0: "text",
    1: "paragraph",
    2: "radio",
    3: "dropdown",
    4: "checkbox",
    5: "scale",
    8: "section",  # page break
    9: "date",
}

_EMAIL_RE = re.compile(r"^[^@\s,]+@[^@\s,.]+\.[^@\s,]+$")

# Scale questions from the form's optional "Instructor Feedback" section
FEEDBACK_SCALES = ("confidence", "materials", "overall")


class InvalidSubmission(ValueError):
    """Raised when an instructor log submission is missing or malformed"""


@dataclass
class Question:  # pylint: disable=too-many-instance-attributes
    """A question on the instructor log Google Form"""

    entry: str
    title: str
    kind: str
    options: list[str] = field(default_factory=list)
    required: bool = False
    scale_labels: list[str] = field(default_factory=list)


_schema_cache: dict[str, Any] | None = None


def clear_cache():
    """Drop the cached form definition (used by tests)"""
    global _schema_cache  # pylint: disable=global-statement
    _schema_cache = None


def _fetch_form_page(url: str) -> str:
    """Fetch the public viewform page for the instructor log form"""
    rep = get_connector().google_form_submit(url, params={})
    html = getattr(rep, "text", None)
    if not html:
        raise RuntimeError(f"Failed to fetch instructor log form from {url}")
    return html


def _form_definition(html: str) -> list:
    """Return the raw question items from a Google Form page"""
    idx = html.find(_FORM_DEF_MARKER)
    if idx == -1:
        raise RuntimeError("Instructor log form definition not found in page")
    try:
        data, _ = json.JSONDecoder().raw_decode(html[idx + len(_FORM_DEF_MARKER) :])
        return data[1][1]
    except (ValueError, IndexError, TypeError) as exc:
        raise RuntimeError("Malformed instructor log form definition") from exc


def parse_form_definition(html: str) -> list[Question]:
    """Extract the questions from a Google Form's embedded definition JSON"""
    result = []
    for item in _form_definition(html):
        kind = _QUESTION_KINDS.get(item[3])
        if not kind:
            continue
        if kind == "section":
            # Page break; counted by `count_form_pages` instead
            continue
        try:
            spec = item[4][0]
        except (IndexError, TypeError):
            continue
        result.append(
            Question(
                entry=f"entry.{spec[0]}",
                title=item[1] or "",
                kind=kind,
                options=[o[0] for o in (spec[1] or [])],
                required=bool(spec[2]) if len(spec) > 2 else False,
                scale_labels=list(spec[3] or []) if kind == "scale" else [],
            )
        )
    return result


def count_form_pages(html: str) -> int:
    """Return the number of pages in a Google Form (1 + its page breaks)"""
    items = _form_definition(html)
    return 1 + sum(1 for item in items if len(item) > 3 and item[3] == 8)


def _get_schema() -> dict[str, Any]:
    """Fetch (and cache) the log form's questions and page count"""
    global _schema_cache  # pylint: disable=global-statement
    if _schema_cache is None:
        html = _fetch_form_page(get_config("forms/instructor_log/base_url"))
        questions = {q.entry: q for q in parse_form_definition(html)}
        _schema_cache = {
            "questions": {
                name: questions[entry]
                for name, entry in get_config("forms/instructor_log/keys").items()
                if entry in questions
            },
            "pages": count_form_pages(html),
        }
    return _schema_cache


def get_form_questions() -> dict[str, Question]:
    """Return instructor log form questions keyed by config.yaml field name.

    Results are cached for the lifetime of the process; the form rarely changes
    and every call otherwise requires downloading the form's HTML.
    """
    return _get_schema()["questions"]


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
    question = get_form_questions().get("tool_codes")
    if not question:
        return []
    groups: dict[str, list[dict[str, str]]] = {}
    for label in question.options:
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


def form_options() -> dict[str, Any]:
    """Fetch the options and questions the log form UI needs"""
    questions = get_form_questions()
    values = get_config("forms/instructor_log/values")
    hours = questions.get("hours")
    session_types = questions.get("session_type")
    feedback = []
    for key in FEEDBACK_SCALES:
        question = questions.get(key)
        if not question:
            continue
        feedback.append(
            {
                "key": key,
                "title": question.title,
                "options": question.options or ["1", "2", "3", "4", "5"],
                "min": question.options[0] if question.options else "1",
                "max": question.options[-1] if question.options else "5",
                "min_label": (
                    question.scale_labels[0] if len(question.scale_labels) > 0 else ""
                ),
                "max_label": (
                    question.scale_labels[1] if len(question.scale_labels) > 1 else ""
                ),
            }
        )
    return {
        "hours": hours.options if hours else [],
        "session_types": session_types.options if session_types else [],
        "session_type_defaults": {
            "single": values.get("single_session"),
            "continue": values.get("multi_session_continue"),
            "wrapup": values.get("multi_session_wrapup"),
        },
        "tool_areas": tool_areas(),
        "feedback": feedback,
    }


def form_pages() -> int:
    """Number of pages in the instructor log form"""
    return _get_schema()["pages"]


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


def _hours_value(data: dict, allowed: list[str]) -> str:
    """Round the submitted hours to the closest option the form accepts"""
    raw = data.get("hours")
    try:
        hours = float(raw)
    except (TypeError, ValueError) as exc:
        raise InvalidSubmission("Class hours must be a number") from exc
    hours = min(max(hours, 0), 8)
    hours = round(hours * 2) / 2
    formatted = str(int(hours)) if float(hours).is_integer() else f"{hours:.1f}"
    if allowed and formatted not in allowed:
        raise InvalidSubmission(f"Unsupported class hours value: {formatted}")
    return formatted


def _class_fields(data: dict[str, Any], questions: dict[str, Question]) -> dict:
    """Validate the class name, date, hours and session type of a log"""
    class_name = _req_str(data, "class_name", "Class name")
    date = _req_str(data, "date", "Class date")[0:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        raise InvalidSubmission("Class date must be formatted YYYY-MM-DD")
    hours = _hours_value(
        data, questions["hours"].options if "hours" in questions else []
    )

    session_type = str(data.get("session_type") or "").strip()
    if not session_type:
        session_type = get_config("forms/instructor_log/values")["single_session"]
    session_types = (
        questions["session_type"].options if "session_type" in questions else []
    )
    if session_types and session_type not in session_types:
        raise InvalidSubmission(f"Unknown session type: {session_type}")
    return {
        "class_name": class_name,
        "date": date,
        "hours": hours,
        "session_type": session_type,
    }


def _tool_fields(data: dict[str, Any], questions: dict[str, Question]) -> list[str]:
    """Validate tool clearances against the options on the Google Form"""
    tools = [str(t) for t in (data.get("tools") or [])]
    if "tool_codes" not in questions:
        if tools:
            log.warning("Instructor log form has no tool clearance options; dropping")
        return []
    allowed = set(questions["tool_codes"].options)
    unknown = [t for t in tools if t not in allowed]
    if unknown:
        log.warning(f"Dropping unrecognized tool clearances: {unknown}")
    return [t for t in tools if t in allowed]


def _feedback_fields(
    data: dict[str, Any], questions: dict[str, Question]
) -> dict[str, str]:
    """Validate the optional instructor feedback ratings and comments"""
    feedback = data.get("feedback") or {}
    result: dict[str, str] = {}
    for key in FEEDBACK_SCALES:
        if key not in questions:
            continue
        value = feedback.get(key) if isinstance(feedback, dict) else None
        if value in (None, ""):
            continue
        options = questions[key].options or ["1", "2", "3", "4", "5"]
        try:
            chosen = str(int(value))
        except (TypeError, ValueError) as exc:
            raise InvalidSubmission(f"Invalid feedback rating for {key}") from exc
        if chosen not in options:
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

    Returns the form data (keyed by config.yaml form key names) and a list of
    non-fatal warnings for the instructor.
    """
    values = get_config("forms/instructor_log/values")
    questions = get_form_questions()
    class_fields = _class_fields(data, questions)

    pass_emails = _norm_emails(data.get("pass_emails"), "Students who passed")
    fail_emails = _norm_emails(data.get("fail_emails"), "Students who did not pass")
    both = sorted(set(pass_emails) & set(fail_emails))
    if both:
        raise InvalidSubmission("Students can't both pass and fail: " + ", ".join(both))

    result: dict[str, Any] = {
        "email": instructor_email,
        "instructor": instructor_name,
        **class_fields,
        "pass_emails": ", ".join(pass_emails) or "N/A",
        "fail_emails": ", ".join(fail_emails) or "N/A",
        "event_id": str(event_id or "UNKNOWN"),
        "tool_codes": _tool_fields(data, questions) or None,
    }
    if data.get("volunteer"):
        result["volunteer"] = values["volunteer_yes"]
    result.update(_feedback_fields(data, questions))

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
    extra = {}
    pages = form_pages()
    if pages > 1:
        # Mirror the form's own multi-page submissions, which include every page
        # the respondent walked through.
        extra["pageHistory"] = ",".join(str(i) for i in range(pages))
    rep = forms.submit_google_form("instructor_log", form_data, extra_params=extra)
    status = getattr(rep, "status_code", None)
    if isinstance(status, int) and status >= 400:
        raise RuntimeError(f"Google Form submission failed with status {status}")
    log.info(
        f"Submitted instructor log for {instructor_email} "
        f"({form_data['class_name']}, event {form_data['event_id']})"
    )
    return {"success": True, "warnings": warnings}
