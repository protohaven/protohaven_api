"""Methods for manipulating Eventbrite event data"""

import datetime
import re
from typing import Any, Callable, Iterable, cast

from protohaven_api.config import tznow
from protohaven_api.integrations import airtable, eventbrite
from protohaven_api.integrations.data.warm_cache import WarmDict
from protohaven_api.integrations.eventbrite import EventbriteID
from protohaven_api.integrations.models import Attendee, Event
from protohaven_api.integrations.schedule_fields import (
    schedule_event_id_field,
    schedule_event_id_field_legacy,
)


def fetch_upcoming_events(
    back_days: int = 7,
    published: bool = True,
    merge_airtable: bool = False,
    attendees: bool | Callable[[Any], bool] = False,
    tickets: bool | Callable[[Any], bool] = False,
) -> Iterable[Event]:
    """Load upcoming Eventbrite events, with `back_days` of trailing event data.

    Note that querying is done based on the end date so multi-week intensives
    can still appear even if they started earlier than `back_days`.

    `tickets` is retained for API compatibility; Eventbrite search results
    already include ticket class data.
    """
    del tickets  # Eventbrite search results include ticket data by default.
    after = tznow() - datetime.timedelta(days=back_days)

    airtable_raw = (
        airtable.get_class_automation_schedule_raw() if merge_airtable else []
    )
    airtable_map = {}
    for s in airtable_raw:
        # Prefer the configured event-ID field; fall back to the legacy field
        # for rows that predate the Eventbrite migration.
        evt_id = s["fields"].get(schedule_event_id_field()) or s["fields"].get(
            schedule_event_id_field_legacy()
        )
        if evt_id:
            airtable_map[str(evt_id)] = s

    status = (
        "live,started,ended,completed"
        if published
        else "live,started,ended,completed,draft"
    )
    batches = cast(
        Iterable[list[Event]],
        eventbrite.fetch_events(
            status=status,
            batching=True,
            attendees=bool(attendees),
        ),
    )
    for batch in batches:
        for evt in batch:
            if not evt or not evt.end_date or evt.end_date < after:
                continue
            if published and not evt.published:
                continue
            evt.set_airtable_data(airtable_map.get(evt.event_id))
            yield evt


def fetch_event(event_id: EventbriteID, tickets=False, attendees=False) -> Event:
    """Fetch event info from Eventbrite"""
    return eventbrite.fetch_event(event_id, include_ticketing=(tickets or attendees))


def fetch_attendees(event_id: EventbriteID) -> Iterable[Attendee]:
    """Fetch attendee info from Eventbrite"""
    yield from eventbrite.fetch_attendees(event_id)


def set_event_scheduled_state(event_id: EventbriteID, scheduled: bool):
    """Set scheduled state on an Eventbrite event"""
    return eventbrite.set_event_scheduled_state(event_id, scheduled=scheduled)


def _norm(s):
    """Normalize a clearance, area, or class-name string for comparison."""
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def _clearance_short(value):
    """Return the canonical short clearance code for a value.

    Neon clearance values look like ``SBL: Sandblaster``, while Airtable tool
    codes look like ``SBL1`` and class clearance fields look like ``SBL``.
    Normalizing all of these to their non-numeric prefix allows comparisons
    across Neon, Airtable classes, and Airtable tools.
    """
    value = _norm(value)
    if not value:
        return None
    if ":" in value:
        value = value.split(":")[0]
    return re.sub(r"\d+$", "", value).strip().upper() or None


def _clearance_keys(value):
    """Return comparison keys for a clearance-like string.

    ``SBL: Sandblaster`` becomes ``{"sbl: sandblaster", "sbl", "sandblaster"}``
    so class clearance fields, tool names, and Neon full clearance values can
    all be matched without knowing the source format ahead of time.
    """
    value = _norm(value)
    if not value:
        return set()
    result = {value}
    if ":" in value:
        short, name = value.split(":", 1)
        result.add(short.strip())
        result.add(name.strip())
    return result


def _as_list(value):
    """Return `value` as a list of non-empty strings."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return [str(value)]


def _tool_areas(fields):
    """Extract area names from an Airtable tool row."""
    return {_norm(area) for area in _as_list(fields.get("Name (from Shop Area)"))}


def _event_areas(evt):
    """Return normalized area names for an event."""
    return {_norm(a) for a in evt.areas or []}


def _valid_attendee_emails(evt):
    """Yield normalized emails of valid (non-cancelled/refunded) attendees."""
    for attendee in evt.attendees:
        if attendee.valid and attendee.email:
            yield _norm(attendee.email)


def _event_signature(evt):
    """Return a stable signature for matching repeated classes.

    Prefer the linked Airtable Class template ID; fall back to the event name.
    """
    airtable_data = evt.airtable_data or {}
    fields = airtable_data.get("fields", {})
    class_refs = fields.get("Class")
    if class_refs:
        if isinstance(class_refs, list):
            class_refs = [
                str(r.get("id", r)) if isinstance(r, dict) else str(r)
                for r in class_refs
            ]
        elif isinstance(class_refs, dict):
            class_refs = [str(class_refs.get("id", class_refs))]
        else:
            class_refs = [str(class_refs)]
        if class_refs:
            return ("class", class_refs[0])
    return ("name", _norm(evt.name))


def _is_upcoming_event(evt, now):
    """Return True when an event should be considered upcoming for sign-in suggestions."""
    return bool(
        evt
        and evt.start_date
        and evt.start_date > now
        and evt.registration
        and not evt.in_blocklist()
    )


def _has_open_seats(evt):
    """Return True when an event has open seats, or capacity is unknown."""
    try:
        if not evt.capacity:
            return True
        return evt.attendee_count < evt.capacity
    except Exception:  # pylint: disable=broad-exception-caught
        return True


def _event_has_clearance(evt, member_clearance_keys):
    """Return True when the event grants a clearance the member already has."""
    if not member_clearance_keys:
        return False
    event_keys = set()
    for clearance in evt.clearances or []:
        event_keys.update(_clearance_keys(clearance))
    return bool(event_keys & member_clearance_keys)


def _serialize_recommendation(evt, discount_pct=0):
    """Serialize an Event into the shape shown on the sign-in success page."""
    price = evt.price
    discounted_price = (
        round(price * (100 - discount_pct) / 100, 2)
        if price is not None and discount_pct > 0
        else None
    )
    return {
        "id": evt.event_id,
        "name": evt.name,
        "description": evt.description,
        "start": evt.start_date.isoformat(),
        "humanized_start": evt.start_date.strftime("%a, %b %d, %I:%M%p"),
        "areas": _as_list(evt.areas or []),
        "clearances": _as_list(evt.clearances or []),
        "url": evt.url,
        "image_url": evt.image_url,
        "price": price,
        "discount_pct": int(discount_pct or 0),
        "discounted_price": discounted_price,
    }


class EventbriteCache(WarmDict):
    """Caches Eventbrite/Airtable class data for fast sign-in suggestions.

    Sign-in kiosks must return in well under a second, so they never call
    Eventbrite directly. This cache stores upcoming and recent events plus a
    clearance-to-area map derived from Airtable tools.
    """

    NAME = "eventbrite_classes"
    REFRESH_PD_SEC = datetime.timedelta(minutes=30).total_seconds()
    RETRY_PD_SEC = datetime.timedelta(minutes=2).total_seconds()

    def refresh(self):
        """Refresh cached Eventbrite and Airtable class data."""
        self.log.info("Beginning EventbriteCache refresh")
        events = list(
            fetch_upcoming_events(
                back_days=60,
                published=True,
                merge_airtable=True,
                attendees=True,
            )
        )
        self["events"] = events

        clearance_areas: dict[str, set[str]] = {}
        for row in airtable.get_tools():
            fields = row.get("fields", {})
            short = _clearance_short(fields.get("Tool Code"))
            if not short:
                continue
            clearance_areas.setdefault(short, set()).update(_tool_areas(fields))
        self["clearance_areas"] = clearance_areas
        self.log.info(
            f"EventbriteCache refresh complete; {len(events)} events loaded. "
            f"Next update in {self.REFRESH_PD_SEC} seconds"
        )

    def recommendations_for(  # pylint: disable=too-many-arguments,too-many-locals,too-many-branches
        self, email, clearances, discount_pct=0, now=None, limit=3
    ):
        """Return up to `limit` event suggestions for `email`.

        Preference is given to events in areas where the member already holds
        a clearance. If the member has clearances but no such events exist,
        only one event in another area is returned.
        """
        now = now or tznow()
        email = _norm(email)
        events = self.get("events", [])
        clearance_areas = self.get("clearance_areas", {})

        member_clearance_keys = set()
        cleared_areas = set()
        for clearance in clearances or []:
            member_clearance_keys.update(_clearance_keys(clearance))
            short = _clearance_short(clearance)
            if short:
                cleared_areas.update(clearance_areas.get(short, set()))
        has_clearances = bool(member_clearance_keys)

        # A member has "taken" a class recently if they attended any event
        # with the same Airtable class template (or same name as a fallback)
        # that ended in the past 60 days.
        recent_signatures = set()
        past_cutoff = now - datetime.timedelta(days=60)
        for evt in events:
            if not evt or not evt.end_date or evt.end_date >= now:
                continue
            if evt.end_date < past_cutoff:
                continue
            if email in set(_valid_attendee_emails(evt)):
                recent_signatures.add(_event_signature(evt))

        candidates = []
        for evt in events:
            if not _is_upcoming_event(evt, now):
                continue
            if email in set(_valid_attendee_emails(evt)):
                continue  # Already signed up for this event
            if _event_signature(evt) in recent_signatures:
                continue  # Took this class within the last 60 days
            if _event_has_clearance(evt, member_clearance_keys):
                continue  # Provides a clearance the member already has
            if not _has_open_seats(evt):
                continue
            candidates.append(evt)

        candidates.sort(key=lambda evt: evt.start_date)

        if has_clearances:
            preferred = [evt for evt in candidates if cleared_areas & _event_areas(evt)]
            if preferred:
                return [
                    _serialize_recommendation(evt, discount_pct)
                    for evt in preferred[:limit]
                ]
            # Fall back to a single event in a different area.
            return [
                _serialize_recommendation(evt, discount_pct) for evt in candidates[:1]
            ]

        return [
            _serialize_recommendation(evt, discount_pct) for evt in candidates[:limit]
        ]


cache = EventbriteCache()
