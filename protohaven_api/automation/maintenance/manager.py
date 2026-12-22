"""Manages maintenance tasks - scheduling new ones, notifying techs etc."""

import datetime
import logging
import re

from protohaven_api.automation import comms
from protohaven_api.config import get_config, safe_parse_datetime, tznow
from protohaven_api.integrations import airtable, tasks, wiki

log = logging.getLogger("maintenance.manager")

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

REQUIRED_FIELDS = (
    "maint_ref",
    "maint_task",
    "maint_level",
    "maint_freq_days",
)


def _task_label(m):
    """Return a human-readable label for a wiki maintenance task, even
    when some identifying tags are missing."""
    return (
        f"{m.get('book_slug', 'unknown book')}/"
        f"{m.get('page_slug', 'unknown page')} "
        f"(task {m.get('maint_task', 'unknown')!r}, "
        f"ref {m.get('maint_ref', 'unknown')!r})"
    )


def _wiki_record_to_candidate(m):
    """Convert one Bookstack maintenance record into a scheduling candidate.

    Returns None for unapproved records. Raises KeyError when required
    tags are missing and ValueError when maint_freq_days is not an integer.
    """
    if not (m.get("approval_state") or {}).get("approved_revision"):
        return None

    missing = [k for k in REQUIRED_FIELDS if k not in m or m[k] in (None, "")]
    if missing:
        raise KeyError(f"missing Bookstack tag(s): {', '.join(missing)}")

    try:
        freq = int(m["maint_freq_days"])
    except (TypeError, ValueError) as e:
        raise ValueError(
            f"maint_freq_days must be an integer, got {m['maint_freq_days']!r}"
        ) from e

    return {
        "id": m["maint_ref"],
        "origin": "Bookstack",
        "name": m["maint_task"],
        "detail": (
            f"See https://wiki.protohaven.org/books/{m['book_slug']}/page/"
            f"{m['page_slug']}"
        ),
        "level": m["maint_level"],
        "freq": freq,
        "section": m.get("maint_asana_section"),
    }


def get_maintenance_needed_tasks(now=None):
    """Fetches a list of recurring tasks from Bookstack that are due to be
    scheduled into asana for action.

    "Due"-ness is determined by the last completion of an Asana task with the same
    reference to the origin of that task.
    """
    if not now:
        now = tznow()

    log.info("Loading maintenance completion dates")
    last_completions = tasks.last_maintenance_completion_map()
    log.info(f"{len(last_completions.keys())} tasks with known last completion dates")

    log.info("Loading candidate tasks from Bookstack wiki")
    candidates = []
    errors = []
    for book in get_config("bookstack/maintenance/books"):
        for m in wiki.get_maintenance_data(book):
            try:
                candidate = _wiki_record_to_candidate(m)
            except (KeyError, TypeError, ValueError) as e:
                log.error(f"Skipping malformed maintenance task {_task_label(m)}: {e}")
                errors.append(f"- {_task_label(m)}: {e}")
                continue
            if candidate is not None:
                candidates.append(candidate)

    if errors:
        comms.send_discord_message(
            "Errors when loading maintenance tasks from Bookstack:\n"
            + "\n".join(errors),
            "#tech-automation",
            blocking=False,
        )

    log.info(f"Loaded {len(candidates)} task(s)")

    needed = []
    for c in candidates:
        log.debug(f"{c['origin']} Task {c['id']}: {c['name']}")
        last_scheduled = last_completions.get(c["id"])
        log.debug(f"{c['id']} last scheduled: {last_scheduled}")
        next_schedule = (
            last_scheduled + datetime.timedelta(days=c["freq"])
            if last_scheduled is not None
            else now
        )
        if next_schedule <= now:
            needed.append(
                {**c, "last_scheduled": last_scheduled, "next_schedule": next_schedule}
            )
            log.debug(f"Append {c}")
        else:
            log.debug(f"Skip (too early)\t{c}")
    return needed


def _status_color(status):
    """Normalize an Airtable status string to red, yellow, or green."""
    if not status:
        return ""
    return status.strip().split()[0].lower()


def get_tools_needing_maintenance():
    """Return all tools whose current status is red or yellow.

    Tools are sorted by status (red first) and then by name. Each entry
    includes the normalized ``status`` used for filtering and the full
    Airtable ``status_label`` for display.
    """
    tools = []
    seen = set()

    for tool in airtable.get_tools():
        tool_id = tool.get("id")
        if tool_id in seen:
            continue
        seen.add(tool_id)

        fields = tool.get("fields", {})
        color = _status_color(fields.get("Current Status"))
        if color not in ("red", "yellow"):
            continue

        name = (fields.get("Tool Name") or "").strip() or tool_id or "Unknown tool"
        code = (fields.get("Tool Code") or "").strip()
        if code:
            name = f"{name} ({code})"

        tools.append(
            {
                "name": name,
                "status": color,
                "status_label": (fields.get("Current Status") or "").strip()
                or "Unknown",
            }
        )

    tools.sort(key=lambda t: (t["status"], t["name"]))
    return tools


def get_recent_tool_status_changes(  # pylint: disable=too-many-locals
    now=None, hours=24
):
    """Return tools whose red/yellow/green status changed within `hours`.

    Status changes are identified by the Airtable tools table's
    ``Status last modified`` timestamp. Tool report history is used to
    determine the status immediately before each tool's latest change.

    Returns a dict with:
      - ``changed``: list of ``{"name", "status", "previous"}`` dicts
      - ``counts``: aggregate counts keyed by ``red``, ``yellow``, ``green``
    """
    if not now:
        now = tznow()

    cutoff = now - datetime.timedelta(hours=hours)
    counts = {"red": 0, "yellow": 0, "green": 0}
    changed = []
    seen = set()

    for tool in airtable.get_tools():
        tool_id = tool.get("id")
        if tool_id in seen:
            continue
        seen.add(tool_id)

        fields = tool.get("fields", {})
        color = _status_color(fields.get("Current Status"))
        if color not in counts:
            continue

        modified = fields.get("Status last modified")
        if not modified:
            continue
        try:
            modified_at = safe_parse_datetime(modified)
        except (ValueError, TypeError, OverflowError) as e:
            log.warning(
                f"Skipping tool status change with bad timestamp {modified!r}: {e}"
            )
            continue

        # ``Status last modified`` is a date-only field in NocoDB (e.g.
        # ``2026-12-10``), so it parses as midnight. Comparing midnight
        # directly against ``now - hours`` excludes changes from the
        # previous calendar day even when they occurred within the last 24h.
        # Use date granularity for date-only values instead.
        if isinstance(modified, str) and _DATE_ONLY_RE.fullmatch(modified.strip()):
            in_range = cutoff.date() <= modified_at.date() <= now.date()
        else:
            in_range = cutoff <= modified_at <= now
        if not in_range:
            continue

        previous = _previous_status(tool_id, modified_at, color, counts)

        name = (fields.get("Tool Name") or "").strip() or tool_id or "Unknown tool"
        code = (fields.get("Tool Code") or "").strip()
        if code:
            name = f"{name} ({code})"
        changed.append(
            {"name": name, "status": color, "previous": previous or "unknown"}
        )
        counts[color] += 1

    changed.sort(key=lambda c: (c["status"], c["name"]))
    return {"changed": changed, "counts": counts}


def _previous_status(tool_id, modified_at, current_color, counts):
    """Return the status before `modified_at`.

    Airtable's ``Status last modified`` is stamped by an automation that runs
    after the triggering tool report is created. The report that caused the
    status change therefore often has a ``Created`` time before
    ``modified_at`` and already has ``current_color``. Naively using the
    latest pre-change report would mistake that trigger report for the
    previous status and hide the change entirely.

    Instead, when the latest pre-change report already has the current color,
    we walk back past that report to the most recent report in a different
    color.
    """
    previous = None
    try:
        reports = [
            r
            for r in airtable.get_reports_for_tool(tool_id, back_days=90)
            if r.get("t") is not None
        ]
        reports.sort(key=lambda r: r["t"])

        latest = None
        latest_index = -1
        for i, report in enumerate(reports):
            if report["t"] >= modified_at:
                break
            color = _status_color(report.get("state"))
            if color in counts:
                latest = report
                latest_index = i

        if latest is None:
            return previous

        latest_color = _status_color(latest.get("state"))
        if latest_color != current_color:
            return latest_color

        # The latest pre-change report is already the current color; it is
        # likely the triggering report. Find the most recent report before it
        # that has a different valid color. Cap the walk-back at 50 reports so
        # very chatty tools cannot cause an unbounded scan.
        for report in reversed(reports[max(0, latest_index - 50) : latest_index]):
            color = _status_color(report.get("state"))
            if color in counts and color != current_color:
                previous = color
                break
    except Exception as e:  # pylint: disable=broad-exception-caught
        log.warning(f"Could not load report history for tool {tool_id}: {e}")
    return previous
