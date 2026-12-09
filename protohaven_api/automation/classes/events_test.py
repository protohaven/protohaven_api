"""Tests for event automation module"""

import json

from protohaven_api.automation.classes import events as eauto
from protohaven_api.testing import d


def test_fetch_upcoming_events_eventbrite_only(mocker):
    """Upcoming events come from Eventbrite and are merged with Airtable"""
    mocker.patch.object(eauto, "tznow", return_value=d(0))
    mock_event = mocker.Mock(end_date=d(1), event_id="event_1", published=True)
    mock_fetch = mocker.patch.object(
        eauto.eventbrite,
        "fetch_events",
        return_value=[[mock_event]],
    )
    airtable_row = {"fields": {"Event ID": "event_1", "Name": "Test"}}
    mocker.patch.object(
        eauto.airtable,
        "get_class_automation_schedule_raw",
        return_value=[airtable_row],
    )

    got = list(eauto.fetch_upcoming_events(merge_airtable=True))

    assert got == [mock_event]
    mock_fetch.assert_called_once_with(
        status="live,started,ended,completed",
        batching=True,
        attendees=False,
    )
    mock_event.set_airtable_data.assert_called_once_with(airtable_row)


def test_fetch_upcoming_events_published_filter(mocker):
    """published=True filters out unlisted Eventbrite events"""
    mocker.patch.object(eauto, "tznow", return_value=d(0))
    listed = mocker.Mock(end_date=d(1), event_id="listed", published=True)
    unlisted = mocker.Mock(end_date=d(2), event_id="unlisted", published=False)
    mock_fetch = mocker.patch.object(
        eauto.eventbrite,
        "fetch_events",
        return_value=[[listed, unlisted]],
    )

    assert list(eauto.fetch_upcoming_events(published=True)) == [listed]
    assert list(eauto.fetch_upcoming_events(published=False)) == [listed, unlisted]
    assert mock_fetch.call_args_list == [
        mocker.call(
            status="live,started,ended,completed", batching=True, attendees=False
        ),
        mocker.call(
            status="live,started,ended,completed,draft",
            batching=True,
            attendees=False,
        ),
    ]


def test_fetch_upcoming_events_filters_stale_events(mocker):
    """Events whose end date is before the trailing window are skipped"""
    mocker.patch.object(eauto, "tznow", return_value=d(0))
    stale = mocker.Mock(end_date=d(-8), event_id="stale", published=True)
    current = mocker.Mock(end_date=d(1), event_id="current", published=True)
    mocker.patch.object(
        eauto.eventbrite,
        "fetch_events",
        return_value=[[stale, current]],
    )

    assert list(eauto.fetch_upcoming_events()) == [current]


def test_fetch_upcoming_events_attendees_callable(mocker):
    """A callable attendees selector is treated as truthy by Eventbrite"""
    mocker.patch.object(eauto, "tznow", return_value=d(0))
    mock_event = mocker.Mock(end_date=d(1), event_id="event_1", published=True)
    mock_fetch = mocker.patch.object(
        eauto.eventbrite,
        "fetch_events",
        return_value=[[mock_event]],
    )

    list(eauto.fetch_upcoming_events(attendees=lambda evt: False))
    mock_fetch.assert_called_once_with(
        status="live,started,ended,completed", batching=True, attendees=True
    )


def test_airtable_merge_prefers_event_id_then_neon_id(mocker):
    """Airtable rows match the configured event-ID field first, then legacy."""
    mocker.patch.object(eauto, "schedule_event_id_field", return_value="Event ID")
    mocker.patch.object(eauto, "schedule_event_id_field_legacy", return_value="Neon ID")
    mocker.patch.object(eauto, "tznow", return_value=d(0))
    eb_event = mocker.Mock(end_date=d(1), event_id="eb_1", published=True)
    legacy_event = mocker.Mock(end_date=d(2), event_id="neon_1", published=True)
    mocker.patch.object(
        eauto.eventbrite,
        "fetch_events",
        return_value=[[eb_event, legacy_event]],
    )
    eb_row = {"fields": {"Event ID": "eb_1", "Neon ID": "wrong", "Name": "EB"}}
    legacy_row = {"fields": {"Neon ID": "neon_1", "Name": "Legacy"}}
    mocker.patch.object(
        eauto.airtable,
        "get_class_automation_schedule_raw",
        return_value=[eb_row, legacy_row],
    )

    got = list(eauto.fetch_upcoming_events(merge_airtable=True))
    assert got == [eb_event, legacy_event]
    eb_event.set_airtable_data.assert_called_once_with(eb_row)
    legacy_event.set_airtable_data.assert_called_once_with(legacy_row)


def test_fetch_event_eventbrite_only(mocker):
    """fetch_event delegates to Eventbrite with ticketing when requested"""
    mock_fetch = mocker.patch.object(eauto.eventbrite, "fetch_event", return_value=1)
    assert eauto.fetch_event("123", tickets=True, attendees=False) == 1
    mock_fetch.assert_called_once_with("123", include_ticketing=True)


def test_fetch_attendees_eventbrite_only(mocker):
    """fetch_attendees delegates to Eventbrite"""
    mock_fetch = mocker.patch.object(
        eauto.eventbrite, "fetch_attendees", return_value=["a1", "a2"]
    )
    assert list(eauto.fetch_attendees("123")) == ["a1", "a2"]
    mock_fetch.assert_called_once_with("123")


def test_set_event_scheduled_state_eventbrite_only(mocker):
    """set_event_scheduled_state delegates to Eventbrite"""
    mock_set = mocker.patch.object(
        eauto.eventbrite, "set_event_scheduled_state", return_value={"ok": True}
    )
    assert eauto.set_event_scheduled_state("123", scheduled=False) == {"ok": True}
    mock_set.assert_called_once_with("123", scheduled=False)


def _recommendation_event(evt_id, start, end, name="Class", capacity=10):
    """Build an Event instance suitable for recommendation tests."""
    evt = eauto.Event.from_eventbrite_search(
        {
            "id": evt_id,
            "name": {"text": name},
            "summary": "desc",
            "start": {"utc": start.isoformat()},
            "end": {"utc": end.isoformat()},
            "status": "live",
            "listed": True,
            "capacity": capacity,
            "logo": {},
            "ticket_classes": [
                {
                    "id": f"ticket-{evt_id}",
                    "name": "General Admission",
                    "free": False,
                    "cost": {"major_value": "50"},
                    "quantity_total": capacity,
                    "quantity_sold": 0,
                }
            ],
        }
    )
    evt.set_attendee_data([])
    return evt


def _attendee(email, attendee_id):
    return {
        "id": attendee_id,
        "profile": {"email": email, "first_name": "A", "last_name": "B"},
    }


def _cache(events, clearance_areas=None):
    c = eauto.EventbriteCache()
    c["events"] = events
    c["clearance_areas"] = clearance_areas or {}
    return c


def test_recommendations_returns_up_to_three_upcoming_events():
    """Recommendations are sorted and capped at three when there are no clearances."""
    events = [
        _recommendation_event("3", d(3), d(4), "Third"),
        _recommendation_event("1", d(1), d(2), "First"),
        _recommendation_event("2", d(2), d(3), "Second"),
        _recommendation_event("4", d(4), d(5), "Fourth"),
    ]
    got = _cache(events).recommendations_for("a@b.com", [], now=d(0))
    assert [g["id"] for g in got] == ["1", "2", "3"]


def test_recommendations_include_price_and_member_discount():
    """Recommendations include the class price and member-specific discount."""
    events = [_recommendation_event("1", d(1), d(2), "First")]
    got = _cache(events).recommendations_for("a@b.com", [], discount_pct=20, now=d(0))
    assert got[0]["price"] == 50.0
    assert got[0]["discount_pct"] == 20
    assert got[0]["discounted_price"] == 40.0


def test_recommendations_omit_discount_when_not_eligible():
    """No member discount is included when discount_pct is zero."""
    events = [_recommendation_event("1", d(1), d(2), "First")]
    got = _cache(events).recommendations_for("a@b.com", [], now=d(0))
    assert got[0]["price"] == 50.0
    assert got[0]["discount_pct"] == 0
    assert got[0]["discounted_price"] is None


def test_recommendations_include_events_without_airtable_schedule_entry():
    """Special Eventbrite events with no schedule row are still eligible."""
    special = _recommendation_event("special", d(1), d(2), "Special Event")
    special.airtable_data = {}
    scheduled = _recommendation_event("scheduled", d(2), d(3), "Scheduled Class")
    scheduled.airtable_data = {"fields": {"Class": ["cls-scheduled"]}}

    got = _cache([special, scheduled]).recommendations_for("a@b.com", [], now=d(0))
    assert [g["id"] for g in got] == ["special", "scheduled"]
    assert got[0]["areas"] == []
    assert got[0]["clearances"] == []


def test_recommendations_excludes_existing_signup():
    """Events the signee already signed up for are not recommended."""
    signed_up = _recommendation_event("1", d(1), d(2), "First")
    signed_up.set_attendee_data([_attendee("a@b.com", "att1")])
    other = _recommendation_event("2", d(2), d(3), "Second")

    got = _cache([signed_up, other]).recommendations_for("a@b.com", [], now=d(0))
    assert [g["id"] for g in got] == ["2"]


def test_recommendations_excludes_recent_class_by_airtable_template():
    """Taking the same Airtable class within 60 days suppresses future sessions."""
    past = _recommendation_event("past", d(-2), d(-1), "Wood Basics")
    past.airtable_data = {"fields": {"Class": ["cls-wood"]}}
    past.set_attendee_data([_attendee("a@b.com", "att-past")])

    upcoming = _recommendation_event("up", d(1), d(2), "Wood Basics")
    upcoming.airtable_data = {"fields": {"Class": ["cls-wood"]}}

    got = _cache([past, upcoming]).recommendations_for("a@b.com", [], now=d(0))
    assert got == []


def test_recommendations_excludes_clearance_already_held():
    """Classes granting a clearance the member already has are hidden."""
    redundant = _recommendation_event("1", d(1), d(2), "SBL Clearance Class")
    redundant.airtable_data = {
        "fields": {"Form Name (from Clearance) (from Class)": ["SBL"]}
    }
    useful = _recommendation_event("2", d(2), d(3), "Open Class")

    got = _cache([redundant, useful]).recommendations_for(
        "a@b.com", ["SBL: Sandblaster"], now=d(0)
    )
    assert [g["id"] for g in got] == ["2"]


def test_recommendations_prefers_cleared_areas():
    """Members with clearances see events in their cleared areas when available."""
    cleared = _recommendation_event("1", d(1), d(2), "Wood Class")
    cleared.airtable_data = {"fields": {"Name (from Area) (from Class)": ["Woodshop"]}}
    other = _recommendation_event("2", d(2), d(3), "Metal Class")
    other.airtable_data = {"fields": {"Name (from Area) (from Class)": ["Metal Shop"]}}

    got = _cache([other, cleared], {"SBL": {"Woodshop"}}).recommendations_for(
        "a@b.com", ["SBL: Sandblaster"], now=d(0)
    )
    assert [g["id"] for g in got] == ["1"]


def test_recommendations_falls_back_to_one_different_area_event():
    """When no cleared-area events exist, only one other-area event is shown."""
    other = _recommendation_event("1", d(1), d(2), "Metal Class")
    other.airtable_data = {"fields": {"Name (from Area) (from Class)": ["Metal Shop"]}}
    other2 = _recommendation_event("2", d(2), d(3), "Metal Class 2")
    other2.airtable_data = {"fields": {"Name (from Area) (from Class)": ["Metal Shop"]}}

    got = _cache([other2, other], {"SBL": {"Woodshop"}}).recommendations_for(
        "a@b.com", ["SBL: Sandblaster"], now=d(0)
    )
    assert [g["id"] for g in got] == ["1"]


def test_recommendations_suppressed_for_48h_after_last_impression():
    """Members should not see classes again within 48 hours."""
    events = [_recommendation_event("1", d(2), d(3), "First")]
    state = json.dumps({"impressed_at": d(0).isoformat(), "signatures": []})
    got = _cache(events).recommendations_for(
        "a@b.com", [], now=d(1, h=23), recommendation_state=state
    )
    assert got == []


def test_recommendations_allowed_after_48h():
    """The suppression window ends at exactly 48 hours."""
    events = [_recommendation_event("1", d(3), d(4), "First")]
    state = json.dumps({"impressed_at": d(0).isoformat(), "signatures": []})
    got = _cache(events).recommendations_for(
        "a@b.com", [], now=d(2), recommendation_state=state
    )
    assert [g["id"] for g in got] == ["1"]


def test_recommendations_suppressed_after_opt_out():
    """Members who opted out never see recommendations again."""
    events = [_recommendation_event("1", d(1), d(2), "First")]
    got = _cache(events).recommendations_for(
        "a@b.com", [], now=d(0), recommendation_state="opted out 2025-01-01"
    )
    assert got == []


def test_recommendations_avoid_templates_from_last_impression():
    """Classes sharing a template with the prior impression are skipped."""
    shown = _recommendation_event("1", d(4), d(5), "Wood Basics")
    shown.airtable_data = {"fields": {"Class": ["cls-wood"]}}
    other = _recommendation_event("2", d(4), d(5), "Metal Basics")

    state = json.dumps(
        {
            "impressed_at": d(0).isoformat(),
            "signatures": [["class", "cls-wood"]],
        }
    )
    got = _cache([shown, other]).recommendations_for(
        "a@b.com", [], now=d(3), recommendation_state=state
    )
    assert [g["id"] for g in got] == ["2"]


def test_build_recommendation_state_includes_signatures():
    """Impression state persists timestamp and template signatures."""
    state = json.loads(
        eauto.build_recommendation_state(
            [
                {"signature": ["class", "cls-wood"]},
                {"signature": ["name", "metal basics"]},
            ],
            now=d(0),
        )
    )
    assert state["impressed_at"] == d(0).isoformat()
    assert state["signatures"] == [
        ["class", "cls-wood"],
        ["name", "metal basics"],
    ]


def test_parse_recommendation_state_ignores_garbage():
    """Arbitrary text in the custom field is treated as no prior impression."""
    for value in (
        None,
        "",
        "   ",
        "garbage",
        "[1, 2, 3]",
        "null",
        '{"impressed_at": 123, "signatures": ["bad", ["only-one"]]}',
    ):
        parsed = eauto.parse_recommendation_state(value)
        if isinstance(value, str) and value.strip().startswith("{"):
            # Valid JSON objects are tolerated, with malformed internals ignored.
            assert parsed is not None
            assert parsed["opted_out"] is False
            assert parsed["impressed_at"] is None
            assert parsed["signatures"] == set()
        else:
            assert parsed is None


def test_recommendations_ignore_garbage_state():
    """Arbitrary custom-field text does not suppress recommendations."""
    events = [_recommendation_event("1", d(1), d(2), "First")]
    got = _cache(events).recommendations_for(
        "a@b.com", [], now=d(0), recommendation_state="not valid json"
    )
    assert [g["id"] for g in got] == ["1"]


def test_event_signature_ignores_class_when_unlinked(mocker):
    """Unlinked event signatures use the event name instead of Class."""
    mocker.patch.object(eauto, "linked_schedule_fields_enabled", return_value=False)
    evt = mocker.Mock(airtable_data={"fields": {"Class": ["cls-wood"]}})
    evt.name = "Wood Basics"
    assert eauto._event_signature(evt) == (  # pylint: disable=protected-access
        "name",
        "wood basics",
    )
