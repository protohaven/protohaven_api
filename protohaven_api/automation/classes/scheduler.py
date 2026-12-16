"""Methods for scheduling new classes"""

import datetime
import logging
from collections import defaultdict

from protohaven_api.automation.classes import validation as val
from protohaven_api.automation.classes.validation import ClassAreaEnv
from protohaven_api.config import get_config, safe_parse_datetime, tznow
from protohaven_api.integrations import airtable, booked, neon_base
from protohaven_api.integrations.airtable import AreaID, Interval, NeonID, RecordID
from protohaven_api.integrations.airtable_base import get_all_records

log = logging.getLogger("class_automation.scheduler")


def get_reserved_area_occupancy(
    from_date: datetime.datetime, to_date: datetime.datetime
) -> dict[AreaID, list[val.NamedInterval]]:
    """Fetches reservations between `from_date` and `to_date` and
    groups them by the area they occupy. This is intended
    to prevent class scheduling automation from colliding with
    manually-scheduled reservations on tools."""
    occupancy = defaultdict(list)
    id_to_area = {}
    for row in get_all_records("tools_and_equipment", "tools"):
        rid = row["fields"].get("BookedResourceId")
        area: AreaID = row["fields"].get("Name (from Shop Area)")
        if rid and area:
            id_to_area[str(rid)] = area
    reservations = list(booked.get_reservations(from_date, to_date)["reservations"])
    log.info(
        f"Iterating over {len(reservations)} reservations looking for"
        f" resourceIds: {list(id_to_area.keys())}"
    )
    for res in reservations:
        for area in id_to_area.get(str(res["resourceId"]), []):
            # We use "buffered" start and end date, even though
            # currently it's the same value as start/end date.
            # There may be setup/teardown time incorporated in
            # the future for reservations though.
            occupancy[area].append(
                (
                    res["bufferedStartDate"],
                    res["bufferedEndDate"],
                    f"{res['resourceName']} reservation by "
                    + f"{res['firstName']} {res['lastName']}, "
                    + "https://reserve.protohaven.org/Web/reservation/?rn="
                    + str(res["referenceNumber"]),
                )
            )
    return dict(occupancy)


def gen_class_and_area_stats(  # pylint: disable=too-many-locals
    start_date: datetime.datetime,
    end_date: datetime.datetime,
    exclude_schedule_id: str | None = None,
) -> ClassAreaEnv:
    """Build a map of when each class in the current schedule was last run, plus
    a list of times where areas are occupied, within the bounds of start_date and end_date
    """
    env = ClassAreaEnv.with_defaults()
    clearance_exclusion_range = datetime.timedelta(
        days=get_config("general/class_scheduling/clearance_exclusion_range_days")
    )

    for c in airtable.get_class_automation_schedule(include_rejected=False):
        if exclude_schedule_id and c.schedule_id == exclude_schedule_id:
            continue
        if not c.period:
            log.warning(f"Class missing template info: {c}")
            continue

        # Repeats of the class are excluded based on the start and end run date
        first = c.sessions[0][0]
        last = c.sessions[-1][0]
        # We add some wiggle room to the window to account for scheduling at e.g.
        # 5pm on Jan 1st and 3pm on Jan 7th, even if period is 7 days
        wiggle = min(datetime.timedelta(hours=12), c.period)
        exclusion_window = val.Exclusion(
            start=first - (c.period - wiggle),
            end=last + (c.period - wiggle),
            main_date=first,
            origin=c.name,
        )
        if exclusion_window.start <= end_date or exclusion_window.end >= start_date:
            log.info(f"Adding class ID {c.class_id} exclusions {exclusion_window}")
            env.exclusions[c.class_id].append(exclusion_window)

        # Clearances are excluded only based on start date, i.e. when a member
        # would have been able to register for the clearance
        wiggle = min(datetime.timedelta(hours=12), clearance_exclusion_range)
        clearance_exclusion_window = val.Exclusion(
            start=first - (clearance_exclusion_range - wiggle),
            end=first + (clearance_exclusion_range - wiggle),
            main_date=first,  # Main date is included for reference
            origin=c.name,
        )
        if (
            clearance_exclusion_window.start <= end_date
            or clearance_exclusion_window.end >= start_date
        ):
            for clr in c.clearances:
                env.clearance_exclusions[clr].append(clearance_exclusion_window)

        for t0, t1 in c.sessions:
            if val.date_range_overlaps(t0, t1, start_date, end_date):
                aoc: val.NamedInterval = (t0, t1, c.name)
                for area in c.areas:
                    env.area_occupancy[area].append(aoc)
                env.instructor_occupancy[c.instructor_email].append(aoc)

    # Also pull in data from Booked scheduler to prevent overlap with manual reservations
    reserved_dt = datetime.timedelta(minutes=30)
    reserved_occ = get_reserved_area_occupancy(
        start_date - reserved_dt, end_date + reserved_dt
    )
    log.debug(
        f"Reserved occupancy {start_date}-{end_date} +/- {reserved_dt}: {reserved_occ}"
    )
    for area, aocs in reserved_occ.items():
        env.area_occupancy[area] += aocs
    for v in env.area_occupancy.values():
        v.sort(key=lambda o: o[1])

    log.info(
        f"Computed exclusion times of {len(env.exclusions)} different classes, "
        f"{len(env.clearance_exclusions)} clearances"
    )
    log.info(
        f"Computed occupancy of {len(env.area_occupancy)} different areas, "
        f"{len(env.instructor_occupancy)} instructors"
    )

    return env


def _fmt_date(d):
    return d.strftime("%m/%d/%Y %-I:%M %p")


def validate_class(  # pylint: disable=too-many-branches, too-many-locals
    inst_id: NeonID,
    c: airtable.Class,
    sessions: list[val.Interval],
    require_teachable: bool = True,
    exclude_schedule_id: str | None = None,
) -> list[str]:
    """Validate sessions for a specific class definition.

    This is the shared validation path used by both template-backed class
    scheduling and custom events that are not backed by a Class Template row.
    """

    # ============= Basic validation of teachability ===================
    if require_teachable:
        if not c.approved:
            return [f"Class not approved ({c.class_id})"]
        if not c.schedulable:
            return [f"Class not schedulable ({c.class_id})"]
        log.info(f"#{inst_id} vs approved instructors: {c.approved_instructors}")
        if not inst_id in c.approved_instructors:
            return [f"You are not assigned to teach this class ({c.class_id})"]

    # ============== Gathering data for detailed timing checks =============
    # Time boundary for searching for reservations etc.
    start_date = min(t for tt in sessions for t in tt)
    end_date = max(t for tt in sessions for t in tt)
    env: ClassAreaEnv = gen_class_and_area_stats(
        start_date, end_date, exclude_schedule_id=exclude_schedule_id
    )

    # ============ Validate timing of the class ==============
    errors = []
    if len(sessions) != c.days:
        errors.append(
            f"{len(sessions)}d of sessions not sufficient for {c.days}d class"
        )
    else:
        for i in range(len(sessions) - 1):
            if (sessions[i + 1][0] - sessions[i][0]).total_seconds() / (24 * 3600) > 10:
                errors.append(
                    f"More than 10 days between sessions {sessions[i][0]} and {sessions[i+1][0]}"
                )

    for t1, t2 in sessions:
        if t1 >= t2:
            errors.append(f"Session start ({t1}) must be before session end ({t2})")
    if sorted(sessions, key=lambda t: t[0]) != sessions:
        errors.append("Sessions must be in chronological order")

    for i, s1 in enumerate(sessions):
        for s2 in sessions[i + 1 :]:
            if val.date_range_overlaps(*s1, *s2):
                errors.append(
                    f"Overlapping sessions {_fmt_date(s1[0])} and {_fmt_date(s2[0])}"
                )

    for i, tt in enumerate(sessions):
        valid, reason = val.validate_candidate_class_session(inst_id, tt, i, c, env)
        if not valid:
            errors.append(f"{_fmt_date(tt[0])}: {reason}")

    return errors


def validate(  # pylint: disable=too-many-branches, too-many-locals
    inst_id: NeonID,
    cls_id: RecordID,
    sessions: list[val.Interval],
    require_teachable: bool = True,
    exclude_schedule_id: str | None = None,
) -> list[str]:
    """Validates a given class template to make sure it doesn't conflict with anything.

    Admin callers can pass ``require_teachable=False`` to allow scheduling any
    class template regardless of its Airtable Approved/Schedulable flags and
    regardless of the selected instructor's current class assignments.
    """
    c = airtable.get_class_template(cls_id)
    if not c:
        return [f"Class not found ({cls_id})"]
    return validate_class(
        inst_id,
        c,
        sessions,
        require_teachable,
        exclude_schedule_id=exclude_schedule_id,
    )


def validate_custom_event(
    inst_id: NeonID,
    c: airtable.Class,
    sessions: list[val.Interval],
) -> list[str]:
    """Validate a custom event without requiring a Class Template row.

    Custom events are validated with the same timing, instructor, area, and
    holiday checks as template-backed classes, but Approved/Schedulable and
    instructor-assignment checks are intentionally skipped.
    """
    return validate_class(inst_id, c, sessions, require_teachable=False)


def format_class(cls):
    """Convert a class into bulleted representation, for email summary"""
    _, name, date = cls
    start = safe_parse_datetime(date)
    return f"- {start.strftime('%A %b %-d, %-I%p')}: {name}"


def push_class_to_schedule(inst_id: NeonID, cls_id: RecordID, sessions: list[Interval]):
    """Pushes the created schedule to airtable"""
    m = neon_base.fetch_account(inst_id)
    if not m:
        raise RuntimeError(f"Failed to fetch details of Neon account #{inst_id}")
    payload = {
        "Instructor": m.name,
        "Instructor ID": inst_id,
        "Email": m.email,
        "Sessions": ",".join([ss[0].isoformat() for ss in sessions]),
        airtable.CLASS_TEMPLATE_REF_KEY: [cls_id],
        "Confirmed": tznow().isoformat(),
    }
    log.info(f"Append class to schedule: {payload}")
    status, content = airtable.append_classes_to_schedule([payload])
    if status != 200:
        raise RuntimeError(content)
