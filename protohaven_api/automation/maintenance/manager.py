"""Manages maintenance tasks - scheduling new ones, notifying techs etc."""

import datetime
import logging
import re

from protohaven_api.automation import comms
from protohaven_api.config import get_config, safe_parse_datetime, tz, tznow
from protohaven_api.integrations import airtable, tasks, wiki
from protohaven_api.integrations.models import clearance_keys, tool_clearance_keys

log = logging.getLogger("maintenance.manager")

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

REQUIRED_FIELDS = (
    "maint_ref",
    "maint_task",
    "maint_level",
    "maint_freq_days",
)

# Weight of an on-duty tech holding a clearance for the exact tool(s) a task
# covers, relative to a tech who only holds some clearance in the same area.
EXACT_CLEARANCE_WEIGHT = 2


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
        "tool_codes": _tool_codes(m),
    }


def _tool_codes(m):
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


def get_maintenance_candidates():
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


def get_maintenance_needed_tasks(now=None, candidates=None):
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


def _norm_area(area):
    """Normalize an area name for comparison across Neon and Airtable."""
    return re.sub(r"\s+", " ", str(area or "")).strip().lower()


def _tech_profiles(techs):
    """Summarize the clearances and area leads held by on-duty techs."""
    profiles = []
    seen = set()
    for t in techs or []:
        name = getattr(t, "name", None) or ""
        key = _norm_area(name)
        if key in seen:
            continue  # Same tech covering both AM and PM shifts
        seen.add(key)
        keys = set()
        for clearance in getattr(t, "clearances", None) or []:
            keys.update(clearance_keys(clearance))
            keys.update(tool_clearance_keys(clearance))
        profiles.append(
            {
                "name": name,
                "clearance_keys": keys,
                "lead_areas": {
                    _norm_area(a)
                    for a in (getattr(t, "area_lead", None) or [])
                    if str(a).strip()
                },
            }
        )
    return profiles


def _area_maps(area_by_code) -> tuple[set[str], dict[str, set[str]]]:
    """Build lookup maps for matching tasks to tech clearances and leads."""
    clearance_keys_by_area: dict[str, set[str]] = {}
    known_areas = set()
    for code, area in (area_by_code or {}).items():
        if not area:
            continue
        norm = _norm_area(area)
        known_areas.add(norm)
        clearance_keys_by_area.setdefault(norm, set()).update(tool_clearance_keys(code))
    return known_areas, clearance_keys_by_area


def _task_areas(task, area_by_code, known_areas):
    """Return the clearance keys and area display names a task covers."""
    tool_keys = set()
    areas: dict[str, str] = {}  # normalized area -> display name
    for code in task.get("tool_codes") or []:
        tool_keys.update(tool_clearance_keys(code))
        area = (area_by_code or {}).get(str(code).strip().upper())
        if area:
            areas.setdefault(_norm_area(area), str(area).strip())
    # The Asana section often names the shop area a task belongs to (e.g.
    # "Lasers"); treat it as an area when it matches a known one.
    section = str(task.get("section") or "").strip()
    if _norm_area(section) in known_areas:
        areas.setdefault(_norm_area(section), section)
    return tool_keys, areas


def _match_profiles(profiles, tool_keys, area_keys, areas):
    """Count on-duty techs able to do a task, and the leads for its areas.

    Returns the clearance score, the number of on-duty techs leading one of the
    task's areas, and a map of area display name to the names of the on-duty
    techs that lead it.
    """
    clearance_score = 0
    lead_names = set()
    leads_by_area: dict[str, list[str]] = {}
    for p in profiles:
        if tool_keys & p["clearance_keys"]:
            clearance_score += EXACT_CLEARANCE_WEIGHT
        elif area_keys & p["clearance_keys"]:
            clearance_score += 1
        for area in areas:
            if area not in p["lead_areas"]:
                continue
            lead_names.add(p["name"])
            names = leads_by_area.setdefault(areas[area], [])
            if p["name"] not in names:
                names.append(p["name"])
    return clearance_score, len(lead_names), leads_by_area


def _task_signals(task, profiles, area_by_code, maps):
    """Score how well a maintenance task matches the on-duty techs.

    Returns a dict with the normalized ``areas`` the task belongs to, the
    on-duty leads for those areas (``area_leads``, keyed by area display name),
    how many on-duty techs lead one of those areas (``lead_matches``), how many
    could work on it (``clearance_score``) and whether the task needs training
    (``training_required``).
    """
    known_areas, clearance_keys_by_area = maps
    tool_keys, areas = _task_areas(task, area_by_code, known_areas)
    area_keys = set()
    for area in areas:
        area_keys.update(clearance_keys_by_area.get(area, set()))
    clearance_score, lead_matches, leads_by_area = _match_profiles(
        profiles, tool_keys, area_keys, areas
    )
    return {
        "areas": set(areas),
        "area_leads": leads_by_area,
        "lead_matches": lead_matches,
        "clearance_score": clearance_score,
        "training_required": str(task.get("level") or "").strip().lower()
        == "training_required",
    }


def _created_at(task):
    """Return the Asana task creation time as a unix timestamp (0 if unknown)."""
    created = task.get("created_at")
    if not isinstance(created, datetime.datetime):
        return 0.0
    if created.tzinfo is None:
        created = created.replace(tzinfo=tz)
    return created.timestamp()


def _score_task(task):
    """Sort key for advertising tasks, best first.

    Area lead matches outrank everything, then tasks that fit what the on-duty
    techs are able to do, then recency (tasks that just came due are shown
    before ones that have been open a while).

    `training_required` work belongs to area leads: it's promoted for the area
    a lead on duty owns and demoted for techs who aren't that area's lead, so
    techs aren't pointed at work they'd need training for while tech_ready
    work is available.
    """
    if task["training_required"]:
        fit = 2 if task["lead_matches"] else 0
    else:
        fit = 1
    return (
        task["lead_matches"],
        fit,
        task["clearance_score"],
        _created_at(task),
        str(task.get("name") or ""),
    )


def _rank_open_tasks(open_tasks, catalog, profiles, area_by_code, maps):
    """Attach on-duty tech signals to open tasks and order best-first."""
    ranked = []
    seen = set()
    for t in open_tasks:
        if t.get("gid") in seen:
            continue  # Duplicate Asana task for the same maintenance ref
        seen.add(t.get("gid"))
        definition = catalog.get(str(t.get("maint_ref"))) or {}
        ranked.append(
            {
                "gid": t.get("gid"),
                "name": t.get("name") or definition.get("name"),
                "maint_ref": t.get("maint_ref"),
                "created_at": t.get("created_at"),
                **_task_signals(definition, profiles, area_by_code, maps),
            }
        )
    ranked.sort(key=_score_task, reverse=True)
    return ranked


def _pick_tasks(ranked, lead_counts, max_tasks):
    """Pick the best tasks, reserving some slots for on-duty area leads."""
    selected: list[dict] = []
    chosen: set = set()

    # Half the slots (at least one, when there's room) are reserved for areas
    # led by techs on duty, most lead-covered area first.
    lead_slots = min(len(lead_counts), max(1, max_tasks // 2))
    for area, _ in sorted(lead_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        if len(selected) >= lead_slots:
            break
        for task in ranked:
            if task["gid"] in chosen or area not in task["areas"]:
                continue
            selected.append(task)
            chosen.add(task["gid"])
            log.info(f"Advertising task {task['name']} for area lead {area}")
            break

    for task in ranked:
        if len(selected) >= max_tasks:
            break
        if task["gid"] in chosen:
            continue
        selected.append(task)
        chosen.add(task["gid"])
    return selected


def select_tasks_to_advertise(
    techs, max_tasks, catalog=None, maint_refs=None, area_by_code=None
):
    """Choose which open maintenance tasks to advertise to the on-duty techs.

    Every maintenance task that comes due is created in Asana immediately, so
    the Asana project usually holds many more open tasks than the daily tech
    message should show (too many options causes techs to freeze up). This
    picks at most `max_tasks` of the open tasks, using a combination of:

    1. Recency of task creation - tasks created most recently (i.e. those that
       just came due) are shown first.
    2. Clearances held by the on-duty techs - tasks the techs on shift are
       cleared for are preferred over ones they'd need training to do.
    3. Area leads - some slots are reserved for the areas led by techs on
       duty, so a lead sees work for their own area during their shift.
       `training_required` tasks are shown to those leads rather than to techs
       who aren't the area lead.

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

    profiles = _tech_profiles(techs)
    lead_counts: dict[str, int] = {}
    for p in profiles:
        for area in p["lead_areas"]:
            lead_counts[area] = lead_counts.get(area, 0) + 1

    ranked = _rank_open_tasks(
        open_tasks, catalog, profiles, area_by_code, _area_maps(area_by_code)
    )
    selected = _pick_tasks(ranked, lead_counts, max_tasks)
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
