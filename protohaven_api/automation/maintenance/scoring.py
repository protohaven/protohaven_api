"""Score open maintenance tasks against the techs on duty.

Every maintenance task that comes due is created in Asana right away (see
`maintenance.manager.get_maintenance_needed_tasks`), so the Asana project
usually holds many more open tasks than the daily tech message should show.
This module holds the logic for ordering those open tasks by how well they
suit the techs on shift:

1. Area leads - techs on duty that lead a task's area see that work first, and
   `training_required` work is routed to those leads.
2. Clearances - tasks the techs on duty are cleared for are preferred over ones
   they'd need training to do.
3. Recency - tasks created most recently (i.e. those that just came due) are
   shown before ones that have been open a while.
"""

import datetime
import logging
import re
from typing import (
    AbstractSet,
    Any,
    Iterable,
    Mapping,
    NamedTuple,
    Protocol,
    Sequence,
    TypedDict,
)

from protohaven_api.config import tz
from protohaven_api.integrations.models import clearance_keys, tool_clearance_keys

log = logging.getLogger("maintenance.scoring")

# Weight of an on-duty tech holding a clearance for the exact tool(s) a task
# covers, relative to a tech who only holds some clearance in the same area.
EXACT_CLEARANCE_WEIGHT = 2


class OnDutyTech(Protocol):  # pylint: disable=too-few-public-methods
    """The attributes read from a tech on duty (see `automation.techs.techs`).

    Declared as a Protocol so callers can pass tech objects, test doubles or
    anything else shaped like one; attributes are read defensively.
    """

    name: str
    clearances: list[str]
    area_lead: list[str]


class TechProfile(TypedDict):
    """The clearances and area leads held by one on-duty tech."""

    name: str
    clearance_keys: set[str]
    lead_areas: set[str]


class AreaMaps(NamedTuple):
    """Lookup maps for matching tasks to tech clearances and leads."""

    #: Normalized names of the areas known to the shop
    known_areas: set[str]
    #: Normalized area name -> clearance keys held for that area
    clearance_keys_by_area: dict[str, set[str]]


class TaskSignals(TypedDict):
    """How well a maintenance task matches the techs on duty."""

    #: Normalized names of the areas the task belongs to
    areas: set[str]
    #: On-duty leads, keyed by the display name of the area they lead
    area_leads: dict[str, list[str]]
    #: How many on-duty techs lead one of the task's areas
    lead_matches: int
    #: How many on-duty techs hold a clearance relevant to the task
    clearance_score: int
    #: Whether the task needs training, rather than being tech ready
    training_required: bool


class AdvertisedTask(TaskSignals):
    """An open maintenance task, with the signals used to rank it."""

    gid: str
    name: str
    maint_ref: str
    created_at: datetime.datetime | None


def norm_area(area: object) -> str:
    """Normalize an area name for comparison across Neon and Airtable."""
    return re.sub(r"\s+", " ", str(area or "")).strip().lower()


def tech_profiles(techs: Iterable[OnDutyTech] | None) -> list[TechProfile]:
    """Summarize the clearances and area leads held by on-duty techs."""
    profiles: list[TechProfile] = []
    seen: set[str] = set()
    for t in techs or []:
        name = getattr(t, "name", None) or ""
        key = norm_area(name)
        if key in seen:
            continue  # Same tech covering both AM and PM shifts
        seen.add(key)
        keys: set[str] = set()
        for clearance in getattr(t, "clearances", None) or []:
            keys.update(clearance_keys(clearance))
            keys.update(tool_clearance_keys(clearance))
        profiles.append(
            {
                "name": name,
                "clearance_keys": keys,
                "lead_areas": {
                    norm_area(a)
                    for a in (getattr(t, "area_lead", None) or [])
                    if str(a).strip()
                },
            }
        )
    return profiles


def area_lead_counts(profiles: Iterable[TechProfile]) -> dict[str, int]:
    """Count how many on-duty techs lead each (normalized) area."""
    counts: dict[str, int] = {}
    for p in profiles:
        for area in p["lead_areas"]:
            counts[area] = counts.get(area, 0) + 1
    return counts


def area_maps(area_by_code: Mapping[str, str] | None) -> AreaMaps:
    """Build lookup maps for matching tasks to tech clearances and leads."""
    clearance_keys_by_area: dict[str, set[str]] = {}
    known_areas: set[str] = set()
    for code, area in (area_by_code or {}).items():
        if not area:
            continue
        norm = norm_area(area)
        known_areas.add(norm)
        clearance_keys_by_area.setdefault(norm, set()).update(tool_clearance_keys(code))
    return AreaMaps(known_areas, clearance_keys_by_area)


def task_areas(
    task: Mapping[str, Any],
    area_by_code: Mapping[str, str] | None,
    known_areas: AbstractSet[str],
) -> tuple[set[str], dict[str, str]]:
    """Return the clearance keys and area display names a task covers.

    Areas are returned as a map of normalized area name to the display name
    used in messages (e.g. "Lasers").
    """
    tool_keys: set[str] = set()
    areas: dict[str, str] = {}
    for code in task.get("tool_codes") or []:
        tool_keys.update(tool_clearance_keys(code))
        area = (area_by_code or {}).get(str(code).strip().upper())
        if area:
            areas.setdefault(norm_area(area), str(area).strip())
    # The Asana section often names the shop area a task belongs to (e.g.
    # "Lasers"); treat it as an area when it matches a known one.
    section = str(task.get("section") or "").strip()
    if norm_area(section) in known_areas:
        areas.setdefault(norm_area(section), section)
    return tool_keys, areas


def match_profiles(
    profiles: Iterable[TechProfile],
    tool_keys: AbstractSet[str],
    area_keys: AbstractSet[str],
    areas: Mapping[str, str],
) -> tuple[int, int, dict[str, list[str]]]:
    """Count on-duty techs able to do a task, and the leads for its areas.

    Returns the clearance score, the number of on-duty techs leading one of the
    task's areas, and a map of area display name to the names of the on-duty
    techs that lead it.
    """
    clearance_score = 0
    lead_names: set[str] = set()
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


def training_required(level: object) -> bool:
    """Return True when a task's maintenance level means it needs training."""
    return str(level or "").strip().lower() == "training_required"


def from_raw_task(task: Mapping[str, Any]) -> AdvertisedTask:
    """Build an `AdvertisedTask` for a task with no on-duty tech signals.

    Used when advertising the tasks that were just created in Asana (see
    `maintenance.manager.advertise_created`), so the message template sees the
    same keys as it does for a scored task.
    """
    return {
        "gid": task.get("gid"),
        "name": task.get("name"),
        "maint_ref": task.get("maint_ref") or task.get("id"),
        "created_at": task.get("created_at"),
        "areas": set(),
        "area_leads": {},
        "lead_matches": 0,
        "clearance_score": 0,
        "training_required": training_required(task.get("level")),
    }


def task_signals(
    task: Mapping[str, Any],
    profiles: Iterable[TechProfile],
    area_by_code: Mapping[str, str] | None,
    maps: AreaMaps,
) -> TaskSignals:
    """Score how well a maintenance task matches the techs on duty.

    See `TaskSignals` for the returned fields.
    """
    tool_keys, areas = task_areas(task, area_by_code, maps.known_areas)
    area_keys: set[str] = set()
    for area in areas:
        area_keys.update(maps.clearance_keys_by_area.get(area, set()))
    clearance_score, lead_matches, leads_by_area = match_profiles(
        profiles, tool_keys, area_keys, areas
    )
    return {
        "areas": set(areas),
        "area_leads": leads_by_area,
        "lead_matches": lead_matches,
        "clearance_score": clearance_score,
        "training_required": training_required(task.get("level")),
    }


def created_at(task: Mapping[str, Any]) -> float:
    """Return the Asana task creation time as a unix timestamp (0 if unknown)."""
    created = task.get("created_at")
    if not isinstance(created, datetime.datetime):
        return 0.0
    if created.tzinfo is None:
        created = created.replace(tzinfo=tz)
    return created.timestamp()


def score_task(task: AdvertisedTask) -> tuple[int, int, int, float, str]:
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
        created_at(task),
        str(task.get("name") or ""),
    )


def rank_open_tasks(
    open_tasks: Iterable[Mapping[str, Any]],
    catalog: Mapping[str, Mapping[str, Any]],
    profiles: Iterable[TechProfile],
    area_by_code: Mapping[str, str] | None,
    maps: AreaMaps,
) -> list[AdvertisedTask]:
    """Attach on-duty tech signals to open tasks and order best-first.

    `catalog` maps maintenance refs to their Bookstack definitions (see
    `maintenance.manager.get_maintenance_candidates`).
    """
    ranked: list[AdvertisedTask] = []
    seen: set[str] = set()
    for t in open_tasks:
        gid = t.get("gid")
        if gid in seen:
            continue  # Duplicate Asana task for the same maintenance ref
        seen.add(gid)
        definition = catalog.get(str(t.get("maint_ref"))) or {}
        signals = task_signals(definition, profiles, area_by_code, maps)
        ranked.append(
            {
                "gid": gid,
                "name": t.get("name") or definition.get("name"),
                "maint_ref": t.get("maint_ref"),
                "created_at": t.get("created_at"),
                "areas": signals["areas"],
                "area_leads": signals["area_leads"],
                "lead_matches": signals["lead_matches"],
                "clearance_score": signals["clearance_score"],
                "training_required": signals["training_required"],
            }
        )
    ranked.sort(key=score_task, reverse=True)
    log.debug(f"Ranked {[t['name'] for t in ranked]} for on-duty techs")
    return ranked


def pick_tasks(
    ranked: Sequence[AdvertisedTask],
    lead_counts: Mapping[str, int],
    max_tasks: int,
) -> list[AdvertisedTask]:
    """Pick the best tasks, reserving some slots for on-duty area leads."""
    selected: list[AdvertisedTask] = []
    chosen: set[str] = set()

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
