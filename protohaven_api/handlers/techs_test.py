"""Verify proper behavior of tech lead dashboard"""

# pylint: skip-file
import json

import pytest

from protohaven_api.handlers import techs as tl
from protohaven_api.integrations.models import Member, Role
from protohaven_api.rbac import set_rbac
from protohaven_api.testing import MatchStr, d, fixture_client, setup_session


@pytest.fixture(autouse=True)
def clear_forecast_cache():
    tl._forecast_cache.clear()
    yield
    tl._forecast_cache.clear()


@pytest.fixture()
def tech_client(client):
    setup_session(client, [Role.SHOP_TECH])
    return client


@pytest.fixture()
def lead_client(client):
    setup_session(client, [Role.SHOP_TECH_LEAD])
    return client


def test_techs_all_status(lead_client, mocker):
    mocker.patch.object(tl.neon, "search_members_with_role", return_value=[])
    mocker.patch.object(tl.airtable, "get_all_tech_bios", return_value=[])
    response = lead_client.get("/techs/list")
    rep = json.loads(response.data.decode("utf8"))
    assert rep == {"tech_lead": True, "techs": []}


def test_techs_list(mocker, tech_client):
    m = Member.from_neon_search(
        {
            "Email 1": "a@b.com",
            "First Name": "Test",
            "Last Name": "Tech",
            "Shop Tech First Day": d(0).isoformat(),
            "Area Lead": "Area1",
            "Interest": "Stuff",
            "Expertise": "Things",
            "Account ID": 123,
        }
    )
    mocker.patch.object(tl.neon, "search_members_with_role", return_value=[m])
    mocker.patch.object(tl.airtable, "get_all_tech_bios", return_value=[])
    response = tech_client.get("/techs/list")
    assert response.json["techs"][0] == {
        "area_lead": [
            "Area1",
        ],
        "clearances": [],
        "email": "a@b.com",
        "expertise": "Things",
        "neon_id": 123,
        "interest": "Stuff",
        "name": "Test Tech",
        "shop_tech_first_day": "2025-01-01",
        "shop_tech_last_day": None,
        "shop_tech_shift": [
            None,
            None,
        ],
        "volunteer_bio": None,
        "volunteer_picture": None,
    }


def test_tech_update(lead_client, mocker):
    mocker.patch.object(
        tl.neon, "set_tech_custom_fields", return_value=(mocker.MagicMock(), None)
    )
    rep = lead_client.post(
        "/techs/update", json={"neon_id": "123", "interest": "stuff"}
    )
    assert rep.status_code == 200
    tl.neon.set_tech_custom_fields.assert_called_with("123", interest="stuff")


def test_tech_update_as_tech(tech_client, mocker):
    """Verify that techs have limited access to their own data"""
    mocker.patch.object(
        tl.neon, "set_tech_custom_fields", return_value=(mocker.MagicMock(), None)
    )

    # Techs cannot edit each others' fields
    rep = tech_client.post(
        "/techs/update", json={"neon_id": "123", "interest": "stuff"}
    )
    assert rep.status_code == 401
    tl.neon.set_tech_custom_fields.assert_not_called()

    # Note that only the interest field is allowed to change
    rep = tech_client.post(
        "/techs/update",
        json={"neon_id": "1234", "interest": "stuff", "area_lead": "muahaha"},
    )
    assert rep.status_code == 200
    tl.neon.set_tech_custom_fields.assert_called_with("1234", interest="stuff")


@pytest.mark.parametrize(
    "fields",
    [
        {"shop_tech_shift": ["Funday", "AM"]},
        {"shop_tech_shift": ["Sunday"]},
        {"shop_tech_shift": ["Sunday", "XM"]},
        {"shop_tech_shift": ["Sun", "AM"]},
        {"shop_tech_shift": "Tue PM extra"},
        {"shop_tech_first_day": "01/02/2024"},
        {"shop_tech_last_day": "2024-02-30"},
        {"shop_tech_first_day": 1234},
        {"shop_tech_first_day": "2024-06-01", "shop_tech_last_day": "2024-01-01"},
    ],
)
def test_tech_update_rejects_invalid_fields(lead_client, mocker, fields):
    """The roster UI uses dropdowns and date pickers, but the API is directly
    callable; reject malformed values instead of storing them"""
    mocker.patch.object(
        tl.neon, "set_tech_custom_fields", return_value=(mocker.MagicMock(), None)
    )
    rep = lead_client.post("/techs/update", json={"neon_id": "123", **fields})
    assert rep.status_code == 400
    tl.neon.set_tech_custom_fields.assert_not_called()


@pytest.mark.parametrize(
    "fields",
    [
        {"shop_tech_shift": ["Sunday", "AM"]},
        {"shop_tech_shift": ["Saturday", "PM"]},
        {"shop_tech_shift": []},
        {"shop_tech_shift": ""},
        {"shop_tech_first_day": "2024-06-01", "shop_tech_last_day": "2024-06-01"},
        {"shop_tech_first_day": "", "shop_tech_last_day": "2025-01-01"},
    ],
)
def test_tech_update_accepts_valid_fields(lead_client, mocker, fields):
    mocker.patch.object(
        tl.neon, "set_tech_custom_fields", return_value=(mocker.MagicMock(), None)
    )
    rep = lead_client.post("/techs/update", json={"neon_id": "123", **fields})
    assert rep.status_code == 200
    tl.neon.set_tech_custom_fields.assert_called_once()


def test_techs_enroll(lead_client, mocker):
    mocker.patch.object(
        tl.neon, "patch_member_role", return_value=(mocker.MagicMock(), None)
    )
    lead_client.post("/techs/enroll", json={"neon_id": "123", "enroll": True})
    tl.neon.patch_member_role.assert_called_with("123", Role.SHOP_TECH, True)


def test_techs_forecast_unprivileged(mocker, client):
    """Test techs forecast handler with various parameters"""
    mock_generate = mocker.patch.object(
        tl.tauto, "generate", return_value={"calendar_view": []}
    )
    mocker.patch.object(tl, "tznow", return_value=d(0))

    # Test default case
    resp = client.get("/techs/forecast")
    assert resp.status_code == 200
    mock_generate.assert_called_once_with(
        d(0),
        tl.DEFAULT_FORECAST_LEN,
        include_pii=False,
        include_contact_info=False,
    )

    # Test with date parameter
    tl._forecast_cache.clear()
    mock_generate.reset_mock()
    client.get("/techs/forecast?date=" + d(0).isoformat())
    mock_generate.assert_called_once_with(
        d(0),
        tl.DEFAULT_FORECAST_LEN,
        include_pii=False,
        include_contact_info=False,
    )

    # Test with custom days
    tl._forecast_cache.clear()
    mock_generate.reset_mock()
    client.get("/techs/forecast?days=7")
    mock_generate.assert_called_once_with(
        d(0), 7, include_pii=False, include_contact_info=False
    )

    # Test with invalid days
    resp = client.get("/techs/forecast?days=0")
    assert resp.status_code == 400
    assert b"Nonzero days required" in resp.data

    # Test with excessive days
    resp = client.get(f"/techs/forecast?days={tl.MAX_FORECAST_LEN + 1}")
    assert resp.status_code == 400
    assert b"must not exceed" in resp.data


def test_techs_forecast_caches_identical_requests(mocker, client):
    """Identical forecast requests reuse the TTL cache."""
    mock_generate = mocker.patch.object(
        tl.tauto, "generate", return_value={"calendar_view": []}
    )
    mocker.patch.object(tl, "tznow", return_value=d(0))

    client.get("/techs/forecast")
    client.get("/techs/forecast")

    mock_generate.assert_called_once()


def test_techs_forecast_cache_invalidated_on_override(mocker, tech_client):
    """Saving an override invalidates the cached calendar."""
    mock_generate = mocker.patch.object(
        tl.tauto, "generate", return_value={"calendar_view": []}
    )
    mocker.patch.object(tl, "tznow", return_value=d(0))
    mocker.patch.object(tl.airtable, "get_forecast_override", return_value=None)
    mocker.patch.object(
        tl.airtable, "set_forecast_override", return_value=(200, "Success")
    )
    mocker.patch.object(tl.comms, "send_discord_message")

    tech_client.get("/techs/forecast")
    assert mock_generate.call_count == 1

    rep = tech_client.post(
        "/techs/forecast/override",
        json={
            "fullname": "John Doe",
            "date": "2025-01-01",
            "ap": "AM",
            "techs": ["Tech1"],
            "orig": [],
            "received_at": "2025-01-01T12:00:00.000Z",
        },
    )
    assert rep.status_code == 200

    tech_client.get("/techs/forecast")
    assert mock_generate.call_count == 2


def test_techs_forecast_as_tech(mocker, tech_client):
    """Test techs forecast handler when logged in as tech"""
    mock_member1 = mocker.MagicMock()
    mock_member1.name = "John Doe"
    mock_member2 = mocker.MagicMock()
    mock_member2.name = "Jane Smith"
    mock_generate = mocker.patch.object(
        tl.tauto,
        "generate",
        return_value={
            "calendar_view": [
                {
                    "AM": {"people": [mock_member1, mock_member2]},
                    "PM": {
                        "people": [mock_member1],
                        "ovr": {"orig": [mock_member1, mock_member2]},
                    },
                }
            ]
        },
    )
    mocker.patch.object(tl, "tznow", return_value=d(0))
    resp = tech_client.get("/techs/forecast")
    mock_generate.assert_called_once_with(
        d(0),
        tl.DEFAULT_FORECAST_LEN,
        include_pii=True,
        include_contact_info=False,
    )
    assert resp.json["calendar_view"][0] == {
        "AM": {"people": ["John Doe", "Jane Smith"]},
        "PM": {"ovr": {"orig": ["John Doe", "Jane Smith"]}, "people": ["John Doe"]},
    }


def test_techs_event_registration_rejects_unregister(tech_client, mocker):
    """Unregister is no longer supported"""
    mock_generate = mocker.patch.object(tl.eventbrite, "generate_discount_code")

    rep = tech_client.post(
        "/techs/event",
        json={
            "event_id": "375402919237",
            "ticket_id": "test_ticket",
            "action": "unregister",
        },
    )

    assert rep.status_code == 400
    mock_generate.assert_not_called()


def test_techs_event_registration_missing_args(tech_client, mocker):
    """Test registration with missing arguments"""
    mock_generate = mocker.patch.object(tl.eventbrite, "generate_discount_code")
    assert tech_client.post("/techs/event", json={}).status_code == 400
    mock_generate.assert_not_called()


def test_techs_forecast_override_post(mocker, tech_client):
    mocker.patch.object(
        tl.airtable, "set_forecast_override", return_value=(200, "Success")
    )
    mocker.patch.object(
        tl.airtable,
        "get_forecast_override",
        return_value=("123", "2023-10-01T00:00:00.000Z"),
    )
    mocker.patch.object(tl.comms, "send_discord_message")
    response = tech_client.post(
        "/techs/forecast/override",
        json={
            "id": "123",
            "fullname": "John Doe",
            "date": "2023-10-01",
            "ap": "AM",
            "techs": ["Tech1", "Tech2"],
            "orig": ["Tech1"],
            "email": "john.doe@example.com",
            "received_at": "2023-10-01T12:00:00.000Z",
        },
    )
    assert response.status_code == 200
    assert response.data.decode() == "Success"
    tl.airtable.set_forecast_override.assert_called_once_with(
        "123",
        "2023-10-01",
        "AM",
        ["Tech1", "Tech2"],
        ["Tech1"],
        "john.doe@example.com",
        "John Doe",
    )
    tl.comms.send_discord_message.assert_called_once_with(
        MatchStr("Tech1, Tech2"), "#techs", blocking=False
    )


def test_techs_forecast_override_delete(mocker, tech_client):
    mocker.patch.object(tl.airtable, "delete_forecast_override", return_value="Deleted")
    mocker.patch.object(
        tl.airtable,
        "get_forecast_override",
        return_value=("123", "2023-10-01T00:00:00.000Z"),
    )
    mocker.patch.object(tl.comms, "send_discord_message")
    response = tech_client.delete(
        "/techs/forecast/override",
        json={
            "id": "123",
            "fullname": "John Doe",
            "date": "2023-10-01",
            "ap": "AM",
            "techs": ["Tech3"],
            "orig": ["Tech1", "Tech2"],
            "received_at": "2023-10-01T12:00:00.000Z",
        },
    )
    assert response.status_code == 200
    assert response.data.decode() == "Deleted"
    tl.comms.send_discord_message.assert_called_once_with(
        MatchStr("Tech1, Tech2"), "#techs", blocking=False
    )


def test_techs_forecast_override_post_rejects_stale_edit(mocker, tech_client):
    """Submitting an override fails if the shift was edited after the client loaded it"""
    mocker.patch.object(
        tl.airtable,
        "get_forecast_override",
        return_value=("123", "2023-10-01T13:00:00.000Z"),
    )
    set_override = mocker.patch.object(tl.airtable, "set_forecast_override")

    response = tech_client.post(
        "/techs/forecast/override",
        json={
            "id": "123",
            "fullname": "John Doe",
            "date": "2023-10-01",
            "ap": "AM",
            "techs": ["Tech1"],
            "orig": [],
            "email": "john.doe@example.com",
            "received_at": "2023-10-01T12:00:00.000Z",
        },
    )

    assert response.status_code == 409
    set_override.assert_not_called()


def test_techs_forecast_override_post_rejects_new_override_created_after_load(
    mocker, tech_client
):
    """A new override created while the modal was open must block the stale save"""
    mocker.patch.object(
        tl.airtable,
        "get_forecast_override",
        return_value=("new", "2023-10-01T12:30:00.000Z"),
    )
    set_override = mocker.patch.object(tl.airtable, "set_forecast_override")

    response = tech_client.post(
        "/techs/forecast/override",
        json={
            "fullname": "John Doe",
            "date": "2023-10-01",
            "ap": "AM",
            "techs": ["Tech1"],
            "orig": [],
            "email": "john.doe@example.com",
            "received_at": "2023-10-01T12:00:00.000Z",
        },
    )

    assert response.status_code == 409
    set_override.assert_not_called()


def test_techs_forecast_override_delete_rejects_deleted_override(mocker, tech_client):
    """Reverting an override fails if it was deleted while the modal was open"""
    mocker.patch.object(tl.airtable, "get_forecast_override", return_value=None)
    delete_override = mocker.patch.object(tl.airtable, "delete_forecast_override")

    response = tech_client.delete(
        "/techs/forecast/override",
        json={
            "id": "123",
            "fullname": "John Doe",
            "date": "2023-10-01",
            "ap": "AM",
            "orig": ["Tech1"],
            "received_at": "2023-10-01T12:00:00.000Z",
        },
    )

    assert response.status_code == 409
    delete_override.assert_not_called()


def test_techs_forecast_override_requires_received_at(mocker, tech_client):
    """Submitting an override without the client receive timestamp is rejected"""
    set_override = mocker.patch.object(tl.airtable, "set_forecast_override")

    response = tech_client.post(
        "/techs/forecast/override",
        json={
            "fullname": "John Doe",
            "date": "2023-10-01",
            "ap": "AM",
            "techs": ["Tech1"],
            "orig": [],
            "email": "john.doe@example.com",
        },
    )

    assert response.status_code == 400
    set_override.assert_not_called()


def test_techs_backfill_events(mocker, tech_client):
    """Test the techs_backfill_events handler for expected output."""
    events = []
    for name, ovr in [
        ("Event A", {"supply_cost": 10, "attendee_count": 1}),
        (
            f"{tl.TECH_ONLY_PREFIX} no registants",
            {
                "event_id": "999",
                "published": False,
                "single_registration_ticket_id": None,
            },
        ),
        (
            "Upcoming event with no registants",
            {"event_id": "875"},
        ),
        (
            "Private Instruction - ignored",
            {"event_id": "17631", "in_blocklist": lambda: True},
        ),
        ("Event B, too early", {"event_id": "124", "start_date": d(-5)}),
    ]:
        m = mocker.MagicMock(
            event_id="123",
            in_blocklist=lambda: False,
            single_registration_ticket_id="t1",
            published=True,
            registration=True,
            attendee_count=0,
            capacity=10,
            start_date=d(0),
            supply_cost=0,
        )
        m.name = name
        for k, v in ovr.items():
            setattr(m, k, v)

        m.attendees = []
        for _ in range(m.attendee_count):
            m.attendees.append(
                mocker.MagicMock(
                    valid=True, neon_id=123, name="Foo", email="a@b.com", phone=None
                )
            )
        events.append(m)

    mocker.patch.object(
        tl.eauto,
        "fetch_upcoming_events",
        return_value=events,
    )
    mocker.patch.object(tl, "tznow", return_value=d(-1, 10))
    mocker.patch.object(tl, "am_lead_role", return_value=False)

    response = tech_client.get("/techs/events")
    assert response.status_code == 200
    assert response.json["events"] == [
        {
            "attendees": [],
            "attendee_count": 1,
            "attendee_details": [],
            "attendee_emails": ["a@b.com"],
            "capacity": 10,
            "id": "123",
            "name": "Event A",
            "start": d(0).isoformat(),
            "supply_cost": 10,
            "ticket_id": "t1",
        },
        {
            "attendees": [],
            "attendee_count": 0,
            "attendee_details": [],
            "attendee_emails": [],
            "capacity": 10,
            "id": "999",
            "name": "(SHOP TECH ONLY) no registants",
            "start": d(0).isoformat(),
            "supply_cost": 0,
            "ticket_id": None,
        },
    ]


def test_techs_backfill_events_admin_attendee_details(mocker, lead_client):
    """Admins receive Eventbrite attendee details joined with Neon membership and roles"""
    m = mocker.MagicMock(
        event_id="123",
        in_blocklist=lambda: False,
        single_registration_ticket_id="t1",
        published=True,
        registration=True,
        attendee_count=1,
        capacity=10,
        start_date=d(0),
        supply_cost=0,
    )
    m.name = "Event A"
    attendee = mocker.MagicMock(valid=True)
    attendee.name = "Foo Bar"
    attendee.email = "a@b.com"
    attendee.phone = "(412) 555-0100"
    m.attendees = [attendee]

    mocker.patch.object(tl.eauto, "fetch_upcoming_events", return_value=[m])
    mocker.patch.object(tl, "tznow", return_value=d(-1, 10))
    mocker.patch.object(tl, "am_lead_role", return_value=True)
    mocker.patch.object(
        tl.neon,
        "cached_get",
        return_value={
            "123": mocker.MagicMock(
                account_current_membership_status="Active",
                roles=[{"name": "Shop Tech"}, {"name": "Instructor"}],
            )
        },
    )

    response = lead_client.get("/techs/events")
    assert response.status_code == 200
    assert response.json["events"][0]["attendee_details"] == [
        {
            "name": "Foo Bar",
            "email": "a@b.com",
            "phone": "(412) 555-0100",
            "membership_status": "active",
            "roles": ["Instructor", "Shop Tech"],
        }
    ]
    assert response.json["events"][0]["attendees"] == []
    assert response.json["events"][0]["attendee_emails"] == ["a@b.com"]


def test_neon_info_for_attendee_active_with_roles(mocker):
    """Active Neon accounts contribute status and deduped role names"""
    attendee = mocker.MagicMock(valid=True, email="a@b.com")
    mocker.patch.object(
        tl.neon,
        "cached_get",
        return_value={
            "1": mocker.MagicMock(
                account_current_membership_status="Active",
                roles=[{"name": "Shop Tech"}, {"name": "Instructor"}],
            ),
            "2": mocker.MagicMock(
                account_current_membership_status="Inactive",
                roles=[{"name": "Shop Tech"}],
            ),
        },
    )

    assert tl._neon_info_for_attendee(attendee) == {
        "membership_status": "active",
        "roles": ["Instructor", "Shop Tech"],
    }


def test_neon_info_for_attendee_inactive_without_roles(mocker):
    """Inactive Neon accounts report inactive and no roles"""
    attendee = mocker.MagicMock(valid=True, email="a@b.com")
    mocker.patch.object(
        tl.neon,
        "cached_get",
        return_value={
            "1": mocker.MagicMock(
                account_current_membership_status="Inactive", roles=None
            )
        },
    )

    assert tl._neon_info_for_attendee(attendee) == {
        "membership_status": "inactive",
        "roles": [],
    }


def test_neon_info_for_attendee_missing_neon_account(mocker):
    """Attendees without Neon accounts are shown as guests"""
    attendee = mocker.MagicMock(valid=True, email="a@b.com")
    mocker.patch.object(tl.neon, "cached_get", return_value={})

    assert tl._neon_info_for_attendee(attendee) == {
        "membership_status": "guest",
        "roles": [],
    }


def test_neon_info_for_attendee_no_membership_status(mocker):
    """Neon accounts with no membership status are shown as guests"""
    attendee = mocker.MagicMock(valid=True, email="a@b.com")
    mocker.patch.object(
        tl.neon,
        "cached_get",
        return_value={
            "1": mocker.MagicMock(account_current_membership_status=None, roles=[])
        },
    )

    assert tl._neon_info_for_attendee(attendee) == {
        "membership_status": "guest",
        "roles": [],
    }


def test_techs_backfill_events_generic_shop_tech_cannot_register(mocker, client):
    """The generic shop tech login cannot self-register for tech backfill events."""
    m = mocker.MagicMock(
        event_id="123",
        in_blocklist=lambda: False,
        single_registration_ticket_id="t1",
        published=True,
        registration=True,
        attendee_count=0,
        capacity=10,
        start_date=d(0),
        supply_cost=0,
    )
    m.name = "Event A"
    m.attendees = []

    mocker.patch.object(tl.eauto, "fetch_upcoming_events", return_value=[m])
    mocker.patch.object(tl, "tznow", return_value=d(-1, 10))
    mocker.patch.object(tl, "am_lead_role", return_value=False)
    mocker.patch.object(tl, "am_role", return_value=True)
    mocker.patch.object(tl, "am_neon_id", return_value=True)

    response = client.get("/techs/events")
    assert response.status_code == 200
    assert response.json["can_register"] is False


def test_techs_event_registration_generic_shop_tech_rejected(mocker, tech_client):
    """The generic shop tech login cannot register for events."""
    mocker.patch.object(tl, "am_neon_id", return_value=True)
    mock_generate = mocker.patch.object(tl.eventbrite, "generate_discount_code")

    rep = tech_client.post(
        "/techs/event",
        json={"event_id": "375402919237", "ticket_id": None, "action": "register"},
    )

    assert rep.status_code == 400
    mock_generate.assert_not_called()


def test_techs_event_registration_eventbrite_free(mocker, tech_client):
    """Shop techs are redirected to a free Eventbrite ticket checkout"""
    event_id = "375402919237"
    mocker.patch.object(
        tl.eauto,
        "fetch_event",
        return_value=mocker.MagicMock(
            single_registration_ticket_id="tc_free",
            ticket_options=[{"id": "tc_free", "name": "General Admission", "price": 0}],
        ),
    )
    mock_generate = mocker.patch.object(tl.eventbrite, "generate_discount_code")
    mock_register = mocker.patch.object(tl.eventbrite, "register_attendee")

    rep = tech_client.post(
        "/techs/event",
        json={"event_id": event_id, "ticket_id": None, "action": "register"},
    )

    assert rep.json == {"redirect_url": f"https://www.eventbrite.com/e/{event_id}/"}
    mock_generate.assert_not_called()
    mock_register.assert_not_called()


def test_techs_event_registration_eventbrite_paid_applies_discount(mocker, tech_client):
    """Paid Eventbrite tickets get a short-lived 100% discount and checkout URL"""
    event_id = "375402919237"
    mocker.patch.object(
        tl.eauto,
        "fetch_event",
        return_value=mocker.MagicMock(
            single_registration_ticket_id="tc_paid",
            ticket_options=[
                {"id": "tc_paid", "name": "General Admission", "price": 50}
            ],
        ),
    )
    mocker.patch.object(tl.eventbrite, "generate_discount_code", return_value="FREE100")
    mock_register = mocker.patch.object(tl.eventbrite, "register_attendee")

    rep = tech_client.post(
        "/techs/event",
        json={"event_id": event_id, "ticket_id": None, "action": "register"},
    )

    assert rep.json == {
        "redirect_url": f"https://www.eventbrite.com/e/{event_id}/?discount=FREE100"
    }
    tl.eventbrite.generate_discount_code.assert_called_once_with(
        event_id, percent_off=100, expiration_hours=4
    )
    mock_register.assert_not_called()


def test_techs_area_leads(mocker, tech_client):
    """Tests the techs_area_leads function"""
    mock_areas = ["Area1", "Area2"]
    t1 = mocker.MagicMock(
        area_lead=["Area1", "ExtraArea"],
        email="a@b.com",
        shop_tech_shift="a",
        neon_id=1,
    )
    t1.name = "Tech1"
    t2 = mocker.MagicMock(
        area_lead=["Area2"], email="c@d.com", shop_tech_shift="b", neon_id=2
    )
    t2.name = "Tech2"
    t3 = mocker.MagicMock(
        area_lead=["NonExistentArea"], email="e@f.com", shop_tech_shift="c", neon_id=3
    )
    t3.name = "Tech3"
    mocker.patch.object(
        tl,
        "_tool_areas",
        return_value=mock_areas,
    )
    mocker.patch.object(tl.neon, "search_members_with_role", return_value=[t1, t2, t3])

    response = tech_client.get("/techs/area_leads")
    assert response.status_code == 200

    expected_response = {
        "area_leads": {
            "Area1": [
                {"neon_id": 1, "name": "Tech1", "email": "a@b.com", "shift": "a"}
            ],
            "Area2": [
                {"neon_id": 2, "name": "Tech2", "email": "c@d.com", "shift": "b"}
            ],
        },
        "other_leads": {
            "ExtraArea": [
                {"neon_id": 1, "name": "Tech1", "email": "a@b.com", "shift": "a"}
            ],
            "NonExistentArea": [
                {"neon_id": 3, "name": "Tech3", "email": "e@f.com", "shift": "c"}
            ],
        },
    }

    assert response.json == expected_response


def test_techs_area_leads_noauth(mocker, client):
    """Tests the techs_area_leads function"""
    t1 = Member.from_neon_search({"First Name": "Tech", "Area Lead": "Area1"})
    mocker.patch.object(
        tl,
        "_tool_areas",
        return_value=["Area1"],
    )
    ms = mocker.patch.object(tl.neon, "search_members_with_role", return_value=[t1])
    response = client.get("/techs/area_leads")
    ms.assert_called_once_with(
        Role.SHOP_TECH, ["First Name", tl.neon.CustomField.AREA_LEAD]
    )
    assert response.status_code == 200
    assert response.json == {
        "area_leads": {
            "Area1": [
                {"neon_id": None, "name": "Tech", "email": None, "shift": [None, None]}
            ]
        },
        "other_leads": {},
    }


def test_techs_area_leads_remove_only_removes_given_area(mocker, lead_client):
    """Removing one area keeps any other areas the account leads"""
    mem = Member.from_neon_search(
        {"First Name": "Tech", "Area Lead": "Woodshop, Laser Shop"}
    )
    mocker.patch.object(tl.neon, "search_member_by_neon_id", return_value=mem)
    mock_set = mocker.patch.object(
        tl.neon, "set_tech_custom_fields", return_value=(mocker.MagicMock(), None)
    )

    rep = lead_client.post(
        "/techs/area_leads/remove", json={"neon_id": 123, "area": "Woodshop"}
    )

    assert rep.status_code == 200
    tl.neon.search_member_by_neon_id.assert_called_once_with(
        123, [tl.neon.CustomField.AREA_LEAD]
    )
    mock_set.assert_called_once_with(123, area_lead="Laser Shop")


def test_techs_area_leads_remove_last_area_clears_field(mocker, lead_client):
    """Removing the only area clears the Area Lead custom field"""
    mem = Member.from_neon_search({"First Name": "Tech", "Area Lead": "Woodshop"})
    mocker.patch.object(tl.neon, "search_member_by_neon_id", return_value=mem)
    mock_set = mocker.patch.object(
        tl.neon, "set_tech_custom_fields", return_value=(mocker.MagicMock(), None)
    )

    rep = lead_client.post(
        "/techs/area_leads/remove", json={"neon_id": 123, "area": "woodshop"}
    )

    assert rep.status_code == 200
    mock_set.assert_called_once_with(123, area_lead="")


def test_techs_area_leads_remove_rejects_bad_requests(mocker, lead_client):
    mocker.patch.object(tl.neon, "search_member_by_neon_id", return_value=None)
    mock_set = mocker.patch.object(tl.neon, "set_tech_custom_fields")

    # Missing params
    rep = lead_client.post("/techs/area_leads/remove", json={"neon_id": 123})
    assert rep.status_code == 400

    # Unknown account
    rep = lead_client.post(
        "/techs/area_leads/remove", json={"neon_id": 123, "area": "Woodshop"}
    )
    assert rep.status_code == 404
    assert "not found" in rep.data.decode()

    # Area that the account doesn't lead
    mem = Member.from_neon_search({"First Name": "Tech", "Area Lead": "Woodshop"})
    mocker.patch.object(tl.neon, "search_member_by_neon_id", return_value=mem)
    rep = lead_client.post(
        "/techs/area_leads/remove", json={"neon_id": 123, "area": "Metal Shop"}
    )
    assert rep.status_code == 400
    assert "not an area lead" in rep.data.decode()
    mock_set.assert_not_called()


def test_techs_area_leads_remove_requires_lead_role(mocker, tech_client):
    """Shop techs can't edit area lead assignments"""
    mock_set = mocker.patch.object(tl.neon, "set_tech_custom_fields")
    rep = tech_client.post(
        "/techs/area_leads/remove", json={"neon_id": 123, "area": "Woodshop"}
    )
    assert rep.status_code == 401
    mock_set.assert_not_called()


def test_new_tech_event(mocker, lead_client):
    """Test new tech-only event creation"""
    mocker.patch.object(tl, "tznow", return_value=d(0))
    mock_create_event = mocker.patch.object(
        tl.eventbrite, "create_event", return_value="123"
    )
    mock_assign_pricing = mocker.patch.object(tl.eventbrite, "assign_pricing")
    mock_publish = mocker.patch.object(
        tl.eventbrite, "set_event_scheduled_state", return_value={"published": True}
    )

    # Test valid event creation
    response = lead_client.post(
        "/techs/new_event",
        json={
            "name": "Test Event",
            "start": d(1, 14).isoformat(),
            "hours": 2,
            "capacity": 10,
        },
    )
    assert response.status_code == 200
    mock_create_event.assert_called_once_with(
        name=f"{tl.TECH_ONLY_PREFIX} Test Event",
        sessions=[(d(1, 14), d(1, 16))],
        summary="Tech-only event; created via api.protohaven.org/techs dashboard",
        max_attendees=10,
        published=False,
    )
    mock_assign_pricing.assert_called_once_with("123", 0, 10, clear_existing=True)
    mock_publish.assert_called_once_with("123", scheduled=True)

    # Test empty name
    response = lead_client.post(
        "/techs/new_event",
        json={"name": "", "start": "2025-01-01T12:00:00", "hours": 2, "capacity": 10},
    )
    assert response.status_code == 401
    assert response.data.decode() == "name field is required"

    # Test invalid start time (past)
    response = lead_client.post(
        "/techs/new_event",
        json={
            "name": "Test Event",
            "start": "2020-01-01T12:00:00",
            "hours": 2,
            "capacity": 10,
        },
    )
    assert response.status_code == 401
    assert response.data.decode() == MatchStr("must be set to a valid date")

    # Test start time outside business hours is allowed
    response = lead_client.post(
        "/techs/new_event",
        json={
            "name": "Test Event",
            "start": "2025-01-01T08:00:00",
            "hours": 2,
            "capacity": 10,
        },
    )
    assert response.status_code == 200
    assert mock_create_event.call_count == 2
    mock_create_event.assert_called_with(
        name=f"{tl.TECH_ONLY_PREFIX} Test Event",
        sessions=[(d(0, 8), d(0, 10))],
        summary="Tech-only event; created via api.protohaven.org/techs dashboard",
        max_attendees=10,
        published=False,
    )
    # Test invalid capacity (negative)
    response = lead_client.post(
        "/techs/new_event",
        json={
            "name": "Test Event",
            "start": "2025-01-01T12:00:00",
            "hours": 2,
            "capacity": -1,
        },
    )
    assert response.status_code == 401
    assert response.data.decode() == "capacity field invalid"


def test_rm_tech_event(mocker, lead_client):
    """Test deleting a techs-only event in Neon"""
    eid = "12345"
    mock_event = mocker.MagicMock(event_id=eid)
    mock_event.name = tl.TECH_ONLY_PREFIX + "Test Event"

    mocker.patch.object(tl.eauto, "fetch_event", return_value=mock_event)
    mocker.patch.object(tl.eauto, "set_event_scheduled_state", return_value={})

    response = lead_client.post("/techs/rm_event", json={"eid": eid})
    assert response.status_code == 200

    tl.eauto.fetch_event.assert_called_once_with(eid)
    tl.eauto.set_event_scheduled_state.assert_called_once_with(eid, scheduled=False)


def test_rm_tech_event_missing_eid(mocker, lead_client):
    """Test deleting a techs-only event with missing eid"""
    response = lead_client.post("/techs/rm_event", json={"eid": ""})
    assert response.status_code == 401
    assert response.data.decode("utf-8") == "eid field required"


def test_rm_tech_event_not_found(mocker, lead_client):
    """Test deleting a non-existent techs-only event"""
    eid = "12345"
    mocker.patch.object(tl.eauto, "fetch_event", return_value=None)

    response = lead_client.post("/techs/rm_event", json={"eid": eid})
    assert response.status_code == 404
    assert response.data.decode("utf-8") == f"event with eid {eid} not found"


def test_rm_tech_event_non_tech_only(mocker, lead_client):
    """Test deleting a non-tech-only event"""
    eid = "12345"
    mock_event = mocker.MagicMock(neon_id=eid)
    mock_event.name = "Test Event"

    mocker.patch.object(tl.eauto, "fetch_event", return_value=mock_event)

    response = lead_client.post("/techs/rm_event", json={"eid": eid})
    assert response.status_code == 400
    assert response.data.decode("utf-8") == MatchStr(
        "cannot delete a non-tech-only event"
    )


def test_techs_members(mocker, tech_client):
    """Test fetching member sign-ins for techs view"""
    m = mocker.MagicMock(
        status="foo",
        email="bar",
        member=True,
        clearances=[],
        violations=[],
        created=d(0),
    )
    m.name = "Test User"
    mocker.patch.object(tl.airtable, "get_signins_between", return_value=[m])
    mocker.patch.object(tl, "tznow", return_value=d(0, 14))

    def safe_parse_datetime_side_effect(date_str):
        if date_str == "2024-01-01":
            return d(1)
        elif date_str == "2024-01-05":
            return d(5)
        else:
            return d(0)  # Default for no date specified

    mocker.patch.object(
        tl, "safe_parse_datetime", side_effect=safe_parse_datetime_side_effect
    )

    rep = tech_client.get("/techs/members?start=2024-01-01")
    tl.airtable.get_signins_between.assert_called_once_with(
        d(1).replace(hour=0, minute=0, second=0),
        d(1).replace(hour=23, minute=59, second=59),
    )
    got = rep.json
    assert len(got) == 1
    assert got[0]["name"] == m.name

    # Test with end date specified
    rep = tech_client.get("/techs/members?start=2024-01-01&end=2024-01-05")
    # Check the second call (index 1) since assert_called_once_with only checks first call
    assert tl.airtable.get_signins_between.call_count == 2
    call_args = tl.airtable.get_signins_between.call_args_list[1]
    assert call_args[0] == (
        d(1).replace(hour=0, minute=0, second=0),
        d(5).replace(hour=23, minute=59, second=59),
    )
    got = rep.json
    assert len(got) == 1
    assert got[0]["name"] == m.name

    got = tech_client.get("/techs/members")
    tl.airtable.get_signins_between.assert_called_with(
        d(0).replace(hour=0, minute=0, second=0),
        d(0).replace(hour=23, minute=59, second=59),
    )
    got = rep.json
    assert len(got) == 1
    assert got[0]["name"] == m.name


def test_techs_tool_state(mocker, client):
    """Test fetching tool states with clearance code and reservable flags"""
    mocker.patch.object(
        tl.airtable,
        "get_clearance_codes",
        return_value=[
            {"id": "cc1", "code": "3D", "name": "3D Printer"},
            {"id": "cc2", "code": "MDP", "name": "Metal Drill Press"},
            {"id": "cc3", "code": None, "name": "Blank"},
        ],
    )
    mocker.patch.object(
        tl.airtable,
        "get_tools",
        return_value=[
            {
                "fields": {
                    "Tool Name": "Tool1",
                    "Name (from Shop Area)": ["Area1"],
                    "Tool Code": " 3d1 ",
                    "Reservable": True,
                }
            },
            {
                "fields": {
                    "Tool Name": "Tool2",
                    "Name (from Shop Area)": ["Area1"],
                    "Tool Code": "MDP",
                    "Reservable": False,
                }
            },
            {
                "fields": {
                    "Tool Name": "Tool3",
                    "Name (from Shop Area)": ["Area1"],
                    "Tool Code": "HT1",
                }
            },
            {
                "fields": {
                    "Tool Name": "Tool4",
                    "Name (from Shop Area)": ["Area1"],
                    "Tool Code": None,
                }
            },
        ],
    )
    response = client.get("/techs/tool_state")
    assert response.status_code == 200
    assert response.json == [
        {
            "area": ["Area1"],
            "clearance_code": "3D",
            "code": "3D1",
            "date": "",
            "message": "Unknown",
            "modified": 0,
            "name": "Tool1",
            "reservable": True,
            "status": "Unknown",
        },
        {
            "area": ["Area1"],
            "clearance_code": "MDP",
            "code": "MDP",
            "date": "",
            "message": "Unknown",
            "modified": 0,
            "name": "Tool2",
            "reservable": False,
            "status": "Unknown",
        },
        {
            "area": ["Area1"],
            "clearance_code": None,
            "code": "HT1",
            "date": "",
            "message": "Unknown",
            "modified": 0,
            "name": "Tool3",
            "reservable": False,
            "status": "Unknown",
        },
        {
            "area": ["Area1"],
            "clearance_code": None,
            "code": None,
            "date": "",
            "message": "Unknown",
            "modified": 0,
            "name": "Tool4",
            "reservable": False,
            "status": "Unknown",
        },
    ]


def test_techs_storage_subscriptions(mocker):
    mocker.patch.object(tl, "am_lead_role", return_value=True)
    mocker.patch.object(
        tl.sales,
        "get_subscription_plan_map",
        return_value={"PLAN_VAR_ID": ("Test Plan", 5000)},
    )
    mocker.patch.object(
        tl.sales,
        "get_customer_name_map",
        return_value={"TEST_CUST": ("Test Name", "a@b.com")},
    )
    mocker.patch.object(tl.airtable, "get_storage_agreements", return_value=[])
    mocker.patch.object(
        tl.sales,
        "get_subscriptions",
        return_value=[
            {
                "id": "111",
                "invoice_ids": ["001"],
                "customer_id": "TEST_CUST",
                "start_date": "2025-01-29",
                "charged_through_date": "2025-08-29",
                "status": "ACTIVE",
                "created_at": "2025-01-29T15:18:13-05:00",
                "note": "L12 locker",
                "monthly_billing_anchor_date": 29,
                "plan_variation_id": "PLAN_VAR_ID",
            },
            {  # Unknown customer, no notes
                "id": "222",
                "invoice_ids": ["002"],
                "customer_id": "12345",
                "start_date": "2025-01-29",
                "charged_through_date": "2025-08-29",
                "status": "ACTIVE",
                "created_at": "2025-01-29T15:18:13-05:00",
                "monthly_billing_anchor_date": 29,
                "plan_variation_id": "PLAN_VAR_ID",
            },
        ],
    )
    mocker.patch.object(
        tl.sales, "get_unpaid_invoices_by_id", return_value=[("001", "asdf")]
    )
    mocker.patch.object(
        tl.neon.cache,
        "get",
        side_effect=[
            {
                "a@b.com": mocker.MagicMock(
                    neon_id=123,
                    company_id=None,
                    account_current_membership_status="Active",
                )
            },
            {},
        ],
    )
    ws = mocker.MagicMock()
    tl.storage_sub_sock(ws)
    messages = [json.loads(c.args[0]) for c in ws.send.mock_calls]
    log_infos = [r["log_info"] for r in messages if "log_info" in r]
    for expected in [
        "Starting storage subscription fetch",
        "Loaded Square subscription plans",
        "Loaded Square customer directory",
        "Loaded Square unpaid invoices",
        "Loaded Airtable storage agreements",
        "Fetched 1 plans, 1 customers, 1 unpaid invoices, and 0 Airtable agreements",
        "Fetching Square subscriptions",
        "Loaded 2 Square subscriptions",
        "Done",
    ]:
        assert expected in log_infos
    resp = [r for r in messages if "log_info" not in r]
    assert resp == [
        {
            "id": "111",
            "status": "ACTIVE",
            "charged_through_date": "2025-08-29",
            "created_at": "2025-01-29T15:18:13-05:00",
            "customer": "Test Name",
            "email": "a@b.com",
            "monthly_billing_anchor_date": 29,
            "note": "L12 locker",
            "plan": "Test Plan",
            "price": 5000,
            "start_date": "2025-01-29",
            "membership_status": "Active",
            "unpaid": ["001"],
        },
        {
            "id": "222",
            "status": "ACTIVE",
            "charged_through_date": "2025-08-29",
            "created_at": "2025-01-29T15:18:13-05:00",
            "customer": "12345",
            "email": None,
            "monthly_billing_anchor_date": 29,
            "note": "",
            "plan": "Test Plan",
            "price": 5000,
            "start_date": "2025-01-29",
            "membership_status": "Unknown",
            "unpaid": [],
        },
    ]


def test_techs_door_locks(tech_client, mocker):
    """Test door locks endpoint"""
    mock_door_states = [
        {
            "name": "Front Door",
            "mac": "00:11:22:33:44:55",
            "is_online": True,
            "open_close_state": False,  # Closed
        },
        {
            "name": "Back Door",
            "mac": "AA:BB:CC:DD:EE:FF",
            "is_online": True,
            "open_close_state": True,  # Open
        },
        {
            "name": "Side Door",
            "mac": "11:22:33:44:55:66",
            "is_online": False,
            "open_close_state": False,
        },
    ]

    from datetime import datetime

    from dateutil.tz import tzoffset

    mock_time = datetime(2025, 1, 1, 12, 0, 0, tzinfo=tzoffset(None, -5 * 3600))

    mocker.patch.object(tl.wyze, "get_door_states", return_value=mock_door_states)
    mocker.patch.object(tl, "tznow", return_value=mock_time)

    response = tech_client.get("/techs/door_locks")
    assert response.status_code == 200
    data = response.json

    assert "doors" in data
    assert "timestamp" in data
    assert data["timestamp"] == "2025-01-01T12:00:00-05:00"
    assert len(data["doors"]) == 3
    assert data["doors"] == mock_door_states


def test_techs_door_locks_unauthorized(client, mocker):
    """Test door locks endpoint rejects unauthorized users"""
    # No session setup - user is not logged in
    response = client.get("/techs/door_locks")
    assert response.status_code == 401  # Unauthorized

    # Check that the response indicates login is required
    assert b"login" in response.data.lower() or b"unauthorized" in response.data.lower()


def test_techs_list_unauthenticated(mocker, client):
    """Unauthenticated callers only receive the tech's first name"""
    mocker.patch.object(
        tl.neon,
        "search_members_with_role",
        return_value=[Member.from_neon_search({"First Name": "Test"})],
    )
    mocker.patch.object(tl.airtable, "get_all_tech_bios", return_value=[])

    response = client.get("/techs/list")
    assert response.status_code == 200
    assert response.json == {
        "tech_lead": False,
        "techs": [
            {
                "area_lead": [],
                "clearances": [],
                "email": None,
                "expertise": None,
                "neon_id": None,
                "interest": None,
                "name": "Test",
                "shop_tech_first_day": None,
                "shop_tech_last_day": None,
                "shop_tech_shift": [None, None],
                "volunteer_bio": None,
                "volunteer_picture": None,
            }
        ],
    }


def test_techs_enroll_create_account(mocker, lead_client):
    """Enrollment can create a Neon account before adding the shop tech role"""
    mocker.patch.object(tl.neon, "create_member", return_value="new-neon-id")
    mocker.patch.object(
        tl.neon, "patch_member_role", return_value=(mocker.MagicMock(), None)
    )

    response = lead_client.post(
        "/techs/enroll",
        json={
            "create_account": True,
            "name": "New Person",
            "email": "new@example.com",
            "enroll": True,
        },
    )
    assert response.status_code == 200
    tl.neon.create_member.assert_called_once_with("New Person", "new@example.com")
    tl.neon.patch_member_role.assert_called_once_with(
        "new-neon-id", Role.SHOP_TECH, True
    )


def test_techs_enroll_disenroll(mocker, lead_client):
    """Enrollment endpoint can also remove the shop tech role"""
    mocker.patch.object(
        tl.neon, "patch_member_role", return_value=(mocker.MagicMock(), None)
    )

    response = lead_client.post(
        "/techs/enroll", json={"neon_id": "123", "enroll": False}
    )
    assert response.status_code == 200
    tl.neon.patch_member_role.assert_called_once_with("123", Role.SHOP_TECH, False)


def test_techs_forecast_override_generic_shop_tech_rejected(mocker, tech_client):
    """The generic shop tech login cannot modify shift overrides"""
    mocker.patch.object(tl, "am_neon_id", return_value=True)
    set_override = mocker.patch.object(tl.airtable, "set_forecast_override")

    response = tech_client.post(
        "/techs/forecast/override",
        json={
            "id": "123",
            "fullname": "Generic Shop Tech",
            "date": "2025-01-01",
            "ap": "AM",
            "techs": ["Tech1"],
            "orig": [],
            "email": "shop@example.com",
        },
    )

    assert response.status_code == 400
    set_override.assert_not_called()


def test_techs_storage_subscriptions_as_shop_tech(mocker):
    """Shop techs can load subscriptions but get no emails or unpaid invoices"""
    mocker.patch.object(tl, "am_lead_role", return_value=False)
    mocker.patch.object(tl, "am_role", return_value=True)
    mocker.patch.object(
        tl.sales,
        "get_subscription_plan_map",
        return_value={"PLAN_VAR_ID": ("Test Plan", 5000)},
    )
    mocker.patch.object(
        tl.sales,
        "get_customer_name_map",
        return_value={"TEST_CUST": ("Test Name", "a@b.com")},
    )
    mocker.patch.object(tl.airtable, "get_storage_agreements", return_value=[])
    mocker.patch.object(
        tl.sales,
        "get_subscriptions",
        return_value=[
            {
                "id": "111",
                "invoice_ids": ["001"],
                "customer_id": "TEST_CUST",
                "start_date": "2025-01-29",
                "charged_through_date": "2025-08-29",
                "status": "ACTIVE",
                "created_at": "2025-01-29T15:18:13-05:00",
                "note": "L12 locker",
                "monthly_billing_anchor_date": 29,
                "plan_variation_id": "PLAN_VAR_ID",
            }
        ],
    )
    mocker.patch.object(
        tl.sales, "get_unpaid_invoices_by_id", return_value=[("001", "asdf")]
    )
    mocker.patch.object(
        tl.neon.cache,
        "get",
        return_value={
            "a@b.com": mocker.MagicMock(
                neon_id=123,
                company_id=None,
                account_current_membership_status="Active",
            )
        },
    )

    ws = mocker.MagicMock()
    tl.storage_sub_sock(ws)
    resp = [json.loads(c.args[0]) for c in ws.send.mock_calls]
    resp = [r for r in resp if "log_info" not in r]
    assert resp == [
        {
            "id": "111",
            "status": "ACTIVE",
            "charged_through_date": "2025-08-29",
            "created_at": "2025-01-29T15:18:13-05:00",
            "customer": "Test Name",
            "email": None,
            "monthly_billing_anchor_date": 29,
            "note": "L12 locker",
            "plan": "Test Plan",
            "price": 5000,
            "start_date": "2025-01-29",
            "membership_status": "Active",
            "unpaid": [],
        }
    ]


def test_techs_storage_subscriptions_airtable_agreement(mocker):
    """Airtable-based storage agreements are serialized for the UI"""
    mocker.patch.object(tl, "am_lead_role", return_value=True)
    mocker.patch.object(tl.sales, "get_subscription_plan_map", return_value={})
    mocker.patch.object(tl.sales, "get_customer_name_map", return_value={})
    mocker.patch.object(tl.sales, "get_unpaid_invoices_by_id", return_value=[])
    mocker.patch.object(tl.sales, "get_subscriptions", return_value=[])
    mocker.patch.object(
        tl.airtable,
        "get_storage_agreements",
        return_value=[
            {
                "id": "ag1",
                "Start Date": d(0),
                "End Date": d(30),
                "Name": "Storage Agreement",
                "Email": "sa@example.com",
                "Storage ID": "S1",
                "Type": "Cage",
                "Details": "top row",
            }
        ],
    )

    ws = mocker.MagicMock()
    tl.storage_sub_sock(ws)
    resp = [json.loads(c.args[0]) for c in ws.send.mock_calls]
    resp = [r for r in resp if "log_info" not in r]
    assert resp == [
        {
            "id": "ag1",
            "status": "ACTIVE",
            "created_at": d(0).isoformat(),
            "start_date": d(0).strftime("%Y-%m-%d"),
            "charged_through_date": d(30).strftime("%Y-%m-%d"),
            "monthly_billing_anchor_date": "unknown",
            "customer": "Storage Agreement",
            "email": "sa@example.com",
            "plan": "Non-Square Agreement",
            "price": 0,
            "membership_status": "N/A",
            "note": json.dumps(
                {
                    "storage_id": "S1",
                    "storage_type": "Cage",
                    "storage_detail": "top row",
                }
            ),
            "unpaid": [],
        }
    ]


def test_techs_storage_subscriptions_airtable_agreement_missing_dates(mocker):
    """Airtable agreements without dates are shown with Unknown dates"""
    mocker.patch.object(tl, "am_lead_role", return_value=True)
    mocker.patch.object(tl.sales, "get_subscription_plan_map", return_value={})
    mocker.patch.object(tl.sales, "get_customer_name_map", return_value={})
    mocker.patch.object(tl.sales, "get_unpaid_invoices_by_id", return_value=[])
    mocker.patch.object(tl.sales, "get_subscriptions", return_value=[])
    mocker.patch.object(
        tl.airtable,
        "get_storage_agreements",
        return_value=[
            {
                "id": "ag1",
                "Start Date": None,
                "End Date": None,
                "Name": "Storage Agreement",
                "Email": "sa@example.com",
                "Storage ID": "S1",
                "Type": "Cage",
                "Details": "top row",
            }
        ],
    )

    ws = mocker.MagicMock()
    tl.storage_sub_sock(ws)
    resp = [json.loads(c.args[0]) for c in ws.send.mock_calls]
    resp = [r for r in resp if "log_info" not in r]
    assert resp == [
        {
            "id": "ag1",
            "status": "ACTIVE",
            "created_at": "",
            "start_date": "Unknown",
            "charged_through_date": "Unknown",
            "monthly_billing_anchor_date": "unknown",
            "customer": "Storage Agreement",
            "email": "sa@example.com",
            "plan": "Non-Square Agreement",
            "price": 0,
            "membership_status": "N/A",
            "note": json.dumps(
                {
                    "storage_id": "S1",
                    "storage_type": "Cage",
                    "storage_detail": "top row",
                }
            ),
            "unpaid": [],
        }
    ]


def test_techs_storage_subscriptions_fetch_error(mocker):
    """Storage subscription fetch errors are sent to the websocket client"""
    mocker.patch.object(tl, "am_lead_role", return_value=True)
    mocker.patch.object(
        tl.sales,
        "get_subscription_plan_map",
        side_effect=RuntimeError("boom"),
    )
    mocker.patch.object(tl.sales, "get_customer_name_map", return_value={})
    mocker.patch.object(tl.sales, "get_unpaid_invoices_by_id", return_value=[])
    mocker.patch.object(tl.airtable, "get_storage_agreements", return_value=[])

    ws = mocker.MagicMock()
    with pytest.raises(RuntimeError, match="boom"):
        tl.storage_sub_sock(ws)
    messages = [json.loads(c.args[0]) for c in ws.send.mock_calls]
    assert {"log_info": "Failed loading Square subscription plans"} in messages
    assert {"error": "Square subscription plans: boom"} in messages


def test_techs_storage_subscriptions_unauthorized(mocker):
    """The storage subscriptions websocket rejects logged-out users"""
    mocker.patch.object(tl, "am_lead_role", return_value=False)
    mocker.patch.object(tl, "am_role", return_value=False)

    ws = mocker.MagicMock()
    tl.storage_sub_sock(ws)
    ws.send.assert_called_once_with(json.dumps({"error": "permission denied"}))
    ws.close.assert_called_once_with()


def test_set_sub_note(mocker, tech_client):
    """Subscription notes can be saved"""
    mocker.patch.object(
        tl.sales, "set_subscription_note", return_value=(mocker.MagicMock(), None)
    )

    response = tech_client.post(
        "/techs/storage_subscriptions/123/note",
        json={"note": "  L12 locker  "},
    )
    assert response.status_code == 200
    tl.sales.set_subscription_note.assert_called_once_with("123", "L12 locker")


def test_set_sub_note_requires_note(mocker, tech_client):
    """Subscription notes cannot be blank"""
    set_note = mocker.patch.object(tl.sales, "set_subscription_note")

    response = tech_client.post(
        "/techs/storage_subscriptions/123/note", json={"note": "  "}
    )
    assert response.status_code == 400
    set_note.assert_not_called()


def test_set_sub_note_unauthorized(client, mocker):
    """Subscription note updates require a logged-in tech"""
    set_note = mocker.patch.object(tl.sales, "set_subscription_note")

    response = client.post(
        "/techs/storage_subscriptions/123/note", json={"note": "L12 locker"}
    )
    assert response.status_code == 401
    set_note.assert_not_called()


def test_techs_attendance_report(mocker, lead_client):
    """The attendance report counts on-time, late, absent, and callout shifts"""
    person = Member.from_neon_search({"First Name": "Ada", "Last Name": "Lovelace"})
    mocker.patch.object(
        tl.tauto,
        "generate",
        return_value={
            "calendar_view": [
                {
                    "date": "2025-01-01",
                    "AM": {"people": [person], "ovr": {"orig": []}},
                    "PM": {"people": [], "ovr": {"orig": []}},
                }
            ]
        },
    )
    mocker.patch.object(
        tl.airtable,
        "get_signins_between",
        return_value=[mocker.MagicMock(email="ada@example.com", created=d(0, 9))],
    )
    mocker.patch.object(
        tl.neon,
        "search_members_with_role",
        return_value=[
            Member.from_neon_search(
                {
                    "Email 1": "ada@example.com",
                    "First Name": "Ada",
                    "Last Name": "Lovelace",
                }
            )
        ],
    )

    response = lead_client.post(
        "/techs/attendance_report",
        json={"start_date": "2025-01-01", "end_date": "2025-01-01"},
    )
    assert response.status_code == 200
    assert response.json["rows"] == [
        [
            "2025-01-01",
            "AM",
            "ada lovelace",
            "ada@example.com",
            "2025-01-01 9:00 AM",
            True,
            False,
            False,
            False,
        ]
    ]
