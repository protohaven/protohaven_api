"""Manages maintenance tasks - scheduling new ones, notifying techs etc."""

import datetime
import logging
import re
from typing import Any, Iterable, Mapping, TypedDict

from protohaven_api.automation import comms
from protohaven_api.automation.maintenance import scoring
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


def _task_label(m: Mapping[str, Any]) -> str:
    """Return a human-readable label for a wiki maintenance task, even
    when some identifying tags are missing."""
    return (
        f"{m.get('book_slug', 'unknown book')}/"
        f"{m.get('page_slug', 'unknown page')} "
        f"(task {m.get('maint_task', 'unknown')!r}, "
        f"ref {m.get('maint_ref', 'unknown')!r})"
    )


def _wiki_record_to_candidate(m: Mapping[str, Any]) -> dict[str, Any] | None:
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
        "tool_codes": _tool_codes(m),
    }


def _tool_codes(m: Mapping[str, Any]) -> list[str]:
    """Return the normalized tool codes a maintenance task covers.

    Bookstack stores one `tool_code` tag per associated tool, which the wiki
    API surfaces as either a `tool_codes` list or a comma-separated
    `tool_code` string.
    """
    raw = m.get("tool_codes")
    if not raw:
        raw = m.get("tool_code") or []
    if isinstance(raw, str):
        raw = re.split(r"[,\n]", raw)
    return sorted({str(c).strip().upper() for c in raw if str(c).strip()})


def get_maintenance_candidates() -> list[dict[str, Any]]:
    """Loads all approved recurring maintenance task definitions from Bookstack.

    Malformed records are logged and reported to #tech-automation; they are
    skipped so one bad page can't block scheduling the rest.
    """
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
    return candidates


def get_maintenance_needed_tasks(
    now: datetime.datetime | None = None,
    candidates: Iterable[Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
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

    if candidates is None:
        candidates = get_maintenance_candidates()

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


def _status_color(status: str | None) -> str:
    """Normalize an Airtable status string to red, yellow, or green."""
    if not status:
        return ""
    return status.strip().split()[0].lower()


def get_tools_needing_maintenance() -> list[dict[str, Any]]:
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
    now: datetime.datetime | None = None, hours: int = 24
) -> dict[str, Any]:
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


def _previous_status(
    tool_id: str,
    modified_at: datetime.datetime,
    current_color: str,
    counts: Mapping[str, int],
) -> str | None:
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


class AdvertisedTasks(TypedDict):
    """The tasks chosen for the daily tech message (see
    `select_tasks_to_advertise`)."""

    #: Selected tasks in an area led by an on-duty tech
    lead_tasks: list[scoring.AdvertisedTask]
    #: The remaining selected tasks for the shift
    tasks: list[scoring.AdvertisedTask]
    #: How many open tasks the selection was made from
    open_count: int


def advertise_created(
    created: Iterable[Mapping[str, Any]], max_tasks: int
) -> AdvertisedTasks:
    """Fallback advertisement of the tasks just created in Asana.

    Used when choosing from the open tasks fails (see
    `select_tasks_to_advertise`); these tasks carry no on-duty tech signals.
    """
    created = list(created)
    return {
        "lead_tasks": [],
        "tasks": [scoring.from_raw_task(t) for t in created[:max_tasks]],
        "open_count": len(created),
    }


def select_tasks_to_advertise(
    techs: Iterable[scoring.OnDutyTech] | None,
    max_tasks: int,
    catalog: Mapping[str, Mapping[str, Any]] | None = None,
    maint_refs: Iterable[str] | None = None,
    area_by_code: Mapping[str, str] | None = None,
) -> AdvertisedTasks:
    """Choose which open maintenance tasks to advertise to the on-duty techs.

    Every maintenance task that comes due is created in Asana immediately, so
    the Asana project usually holds many more open tasks than the daily tech
    message should show (too many options causes techs to freeze up). This
    picks at most `max_tasks` of the open tasks, using a combination of area
    lead assignments, clearances held by the on-duty techs and how recently
    each task was created (see `maintenance.scoring` for the details of the
    scoring).

    `catalog` maps maintenance refs to their Bookstack definitions (see
    `get_maintenance_candidates`); `maint_refs` optionally restricts the pool
    to a specific set of refs. Returns a dict with:

      * ``lead_tasks``: selected tasks in an area led by an on-duty tech, each
        annotated with the on-duty ``area_leads`` (area name -> lead names)
      * ``tasks``: the remaining selected tasks for the shift
      * ``open_count``: how many open tasks they were chosen from
    """
    if max_tasks <= 0:
        return {"lead_tasks": [], "tasks": [], "open_count": 0}
    if catalog is None:
        catalog = {c["id"]: c for c in get_maintenance_candidates()}
    if area_by_code is None:
        area_by_code = {
            str(t["code"]).strip().upper(): t["area"]
            for t in airtable.get_tool_code_options()
            if t.get("code") and t.get("area")
        }

    open_tasks = tasks.get_open_maintenance_tasks()
    if maint_refs:
        open_tasks = [t for t in open_tasks if str(t.get("maint_ref")) in maint_refs]

    profiles = scoring.tech_profiles(techs)
    ranked = scoring.rank_open_tasks(
        open_tasks,
        catalog,
        profiles,
        area_by_code,
        scoring.area_maps(area_by_code),
    )
    selected = scoring.pick_tasks(ranked, scoring.area_lead_counts(profiles), max_tasks)
    lead_tasks = [t for t in selected if t["area_leads"]]
    log.info(
        f"Selected {len(selected)} of {len(open_tasks)} open maintenance tasks "
        f"({len(lead_tasks)} for area leads) to advertise to on-duty techs "
        f"{[p['name'] for p in profiles]}"
    )
    return {
        "lead_tasks": lead_tasks,
        "tasks": [t for t in selected if not t["area_leads"]],
        "open_count": len(open_tasks),
    }
