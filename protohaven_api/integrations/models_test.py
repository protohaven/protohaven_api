"""Various objects representing physical and digital entities."""

# pylint: disable=too-many-lines

import datetime
import json
from collections import namedtuple

import pytest
from dateutil import tz as dtz

from protohaven_api.config import safe_parse_datetime
from protohaven_api.integrations import models
from protohaven_api.integrations.models import (
    Attendee,
    Event,
    Member,
    Membership,
    NoAttendeeDataError,
    Role,
    SignInEvent,
)
from protohaven_api.testing import d, idfn


def test_from_neon_fetch():
    """Test Member.from_neon_fetch with valid and empty data"""
    data = {"individualAccount": {"accountId": "123"}}
    m = Member.from_neon_fetch(data)
    assert m.neon_raw_data == data
    assert Member.from_neon_fetch(None) is None


def test_attendee_phone_from_eventbrite():
    """Attendee.phone reads phone fields from Eventbrite profile data."""
    a = Attendee(
        eventbrite_data={
            "profile": {
                "first_name": "Ada",
                "last_name": "Lovelace",
                "email": "ada@example.com",
                "home_phone": "(412) 555-0100",
            }
        }
    )
    assert a.phone == "(412) 555-0100"


def test_from_neon_search():
    """Test Member.from_neon_search with valid and empty data"""
    data = {"Account ID": "123", "First Name": "Test"}
    m = Member.from_neon_search(data)
    assert m.neon_search_data == data
    assert Member.from_neon_search(None) is None


def test_is_company():
    """Test Member.is_company for company and individual accounts"""
    company_data = {"companyAccount": {"account_id": "foo"}}
    m = Member(neon_raw_data=company_data)
    assert m.is_company()
    m.neon_raw_data = {"individualAccount": {"account_id": "foo"}}
    assert not m.is_company()


def test_membership_level(mocker):
    """Test membership level fetcher, also that it ignores failed memberships"""
    m = Member(neon_search_data={"Membership Level": None})
    assert not m.membership_level
    m.neon_search_data["Membership Level"] = "AMP"
    assert m.membership_level == "AMP"
    del m.neon_search_data["Membership Level"]
    with pytest.raises(
        RuntimeError
    ):  # Key not present in search -> try membership data -> fail, no data
        print(m.membership_level)
    mocker.patch.object(models, "tznow", return_value=d(1))
    m.neon_membership_data = [
        {
            "termStartDate": d(0).isoformat(),
            "termEndDate": d(2).isoformat(),
            "membershipLevel": {"name": "Foo"},
            "status": "SUCCEEDED",
        },
        {
            "termStartDate": d(2).isoformat(),
            "termEndDate": d(4).isoformat(),
            "membershipLevel": {"name": "Bar"},
            "status": "FAILED",
        },
    ]
    assert m.membership_level == "Foo"


@pytest.mark.parametrize(
    "is_company, status, want",
    [
        (True, "Active", False),
        (False, "Active", True),
        (False, "Future", True),
        (False, "Inactive", False),
    ],
)
def test_can_reserve_tools(mocker, is_company, status, want):
    """Test various member conditions and whether they are allowed to reserve tools"""
    m = Member()
    mocker.patch.object(m, "account_current_membership_status", status)
    mocker.patch.object(m, "is_company", return_value=is_company)
    assert m.can_reserve_tools() == want


def test_sign_in_recommendations_field():
    """Sign In Recommendations resolves like other text custom fields."""
    m = Member(neon_search_data={"Sign In Recommendations": "STATE"})
    assert m.sign_in_recommendations == "STATE"

    m = Member(
        neon_raw_data={
            "individualAccount": {
                "accountCustomFields": [
                    {"id": "170", "name": "Sign In Recommendations", "value": "RAW"}
                ]
            }
        }
    )
    assert m.sign_in_recommendations == "RAW"


def test_set_sign_in_recommendations_updates_raw_and_search_data():
    """Cache updates must be serialized back through both Member data views."""
    m = Member(
        neon_search_data={},
        neon_raw_data={"individualAccount": {"accountCustomFields": []}},
    )
    m.set_sign_in_recommendations("opted out 2025-01-01")
    assert m.neon_search_data["Sign In Recommendations"] == "opted out 2025-01-01"
    assert m.neon_raw_data["individualAccount"]["accountCustomFields"] == [
        {
            "id": "170",
            "name": "Sign In Recommendations",
            "value": "opted out 2025-01-01",
        }
    ]

    m.set_sign_in_recommendations("updated")
    assert (
        m.neon_raw_data["individualAccount"]["accountCustomFields"][0]["value"]
        == "updated"
    )


def test_fname():
    """Test Member.fname property"""
    data = {"individualAccount": {"primaryContact": {"firstName": "Test"}}}
    m = Member(neon_raw_data=data)
    assert m.fname == "Test"


def test_lname():
    """Test Member.lname property"""
    data = {"individualAccount": {"primaryContact": {"lastName": "Test"}}}
    m = Member(neon_raw_data=data)
    assert m.lname == "Test"


def test_shop_tech_metadata():
    """Test Member tech metadata"""
    data = {
        "individualAccount": {
            "accountCustomFields": [
                {
                    "name": "Expertise",
                    "value": "expertises",
                },
                {
                    "name": "Interest",
                    "value": "interesting things",
                },
            ]
        }
    }
    m = Member(neon_raw_data=data)
    assert m.expertise == "expertises"
    assert m.interest == "interesting things"


def test_shop_tech_shift_spelling_correction():
    """Test shift parsing"""
    data = {
        "individualAccount": {
            "accountCustomFields": [
                {
                    "name": "Shop Tech Shift",
                    "value": "  SuNdAy   am   ",
                }
            ]
        }
    }
    m = Member(neon_raw_data=data)
    assert m.shop_tech_shift == ("Sunday", "AM")


Tc = namedtuple("Tc", "desc,first,preferred,last,pronouns,want")


@pytest.mark.parametrize(
    "tc",
    [
        Tc("basic", "first", "preferred", "last", "a/b", "preferred last (a/b)"),
        Tc("no pronouns or preferred", "first", "", "last", "", "first last"),
        Tc("preferred is last name", "first", "last", "last", "", "last"),
        Tc("only first name", "first", None, None, None, "first"),
    ],
    ids=idfn,
)
def test_name(tc):
    """Confirm expected behavior of nickname resolution from Neon data"""
    search_data = {
        "First Name": tc.first,
        "Preferred Name": tc.preferred,
        "Last Name": tc.last,
        "Pronouns": tc.pronouns,
    }
    m = Member(neon_search_data=search_data)
    assert m.name == tc.want


def test_emails():
    """Test Member.emails property"""
    data = {
        "individualAccount": {
            "primaryContact": {"email1": "one@test.com", "email2": "two@test.com"}
        }
    }
    m = Member(neon_raw_data=data)
    assert m.emails == ["one@test.com", "two@test.com"]
    del data["individualAccount"]["primaryContact"]
    assert not m.emails


def test_phones():
    """Test Member.phones property"""
    # Test with fetch data (neon_raw_data)
    data = {
        "individualAccount": {
            "primaryContact": {"phone1": "(555) 123-4567", "phone2": "(555) 987-6543"}
        }
    }
    m = Member(neon_raw_data=data)
    assert m.phones == ["(555) 123-4567", "(555) 987-6543"]
    assert m.phone == "(555) 123-4567"

    # Test with search data (neon_search_data)
    m = Member(
        neon_search_data={"Phone 1": "(555) 111-2222", "Phone 2": "(555) 333-4444"}
    )
    assert m.phones == ["(555) 111-2222", "(555) 333-4444"]
    assert m.phone == "(555) 111-2222"

    # Test with mixed data - search data should take precedence
    m = Member(
        neon_raw_data={
            "individualAccount": {
                "primaryContact": {
                    "phone1": "(555) 123-4567",
                    "phone2": "(555) 987-6543",
                }
            }
        },
        neon_search_data={"Phone 1": "(555) 999-0000", "Phone 3": "(555) 888-7777"},
    )
    assert m.phones == [
        "(555) 999-0000",
        "(555) 888-7777",
        "(555) 123-4567",
        "(555) 987-6543",
    ]
    assert m.phone == "(555) 999-0000"

    # Test with no phone data
    m = Member(neon_raw_data={"individualAccount": {"primaryContact": {}}})
    assert m.phones == []
    assert m.phone is None

    # Test with empty phone strings
    m = Member(
        neon_raw_data={
            "individualAccount": {
                "primaryContact": {
                    "phone1": "",
                    "phone2": "  ",
                    "phone3": "(555) 123-4567",
                }
            }
        }
    )
    assert m.phones == ["(555) 123-4567"]
    assert m.phone == "(555) 123-4567"


def test_zero_cost_ok_until():
    """Test zero_cost_ok_until property with valid and invalid dates"""
    m = Member(
        neon_raw_data={
            "individualAccount": {
                "accountCustomFields": [
                    {
                        "name": "Zero-Cost Membership OK Until Date",
                        "value": d(1).isoformat(),
                    }
                ]
            }
        }
    )
    assert m.zero_cost_ok_until == d(1)
    m.neon_raw_data["individualAccount"]["accountCustomFields"][0]["value"] = "invalid"
    assert m.zero_cost_ok_until is None


def test_neon_id():
    """Test neon_id property from both raw and search data"""
    raw_data = {"individualAccount": {"accountId": "123"}}
    search_data = {"Account ID": "456"}
    m = Member.from_neon_fetch(raw_data)
    assert m.neon_id == "123"
    m = Member.from_neon_search(search_data)
    assert m.neon_id == "456"


def test_roles():
    """Test roles property with various input scenarios"""
    # Test with search data containing pipe-separated roles
    member = Member().from_neon_search({"API server role": "Admin|Shop Tech"})
    assert member.roles == [Role.ADMIN, Role.SHOP_TECH]

    # Test with custom field optionValues
    member = Member().from_neon_fetch(
        {
            "individualAccount": {
                "accountCustomFields": [
                    {"name": "API server role", "optionValues": [{"name": "Admin"}]}
                ]
            }
        }
    )
    assert member.roles == [Role.ADMIN]

    # Test with no roles data
    member = Member()
    assert member.roles is None

    # Test with empty search data
    member = Member()
    member.neon_search_data = {"API server role": ""}
    assert member.roles is None

    # Test with invalid role name
    member = Member()
    member.neon_search_data = {"API server role": "invalid|Admin"}
    assert member.roles == [Role.ADMIN]


def test_has_open_seats_below_price():
    """Test ticket quantity is returned if under max price"""
    evt = Event.from_eventbrite_search(
        {
            "ticket_classes": [
                {
                    "id": 123,
                    "name": "General",
                    "free": False,
                    "cost": {"major_value": "50.00"},
                    "quantity_total": 7,
                    "quantity_sold": 2,
                },
                {
                    "id": 345,
                    "name": "General Admission",
                    "free": False,
                    "cost": {"major_value": "80.00"},
                    "quantity_total": 4,
                    "quantity_sold": 2,
                },
            ]
        }
    )
    assert evt.has_open_seats_below_price(100) == 5
    assert evt.has_open_seats_below_price(49) == 0


def test_none_vs_empty_ticket_data():
    """Ensure no tickets is handled differently than ticket data not fetched"""
    evt = Event()
    with pytest.raises(RuntimeError):
        print(evt.single_registration_ticket_id)
    evt.eventbrite_data = {"ticket_classes": []}
    assert evt.single_registration_ticket_id is None


def test_eventbrite_single_registration_ticket_id_prefers_free():
    """Eventbrite 'General Admission' tickets are recognized and free tickets win"""
    evt = Event.from_eventbrite_search(
        {
            "ticket_classes": [
                {
                    "id": "paid",
                    "name": "General Admission",
                    "free": False,
                    "cost": {"major_value": "10.00"},
                    "quantity_total": 10,
                    "quantity_sold": 0,
                },
                {
                    "id": "free",
                    "name": "General Admission",
                    "free": True,
                    "cost": None,
                    "quantity_total": 10,
                    "quantity_sold": 0,
                },
            ]
        }
    )
    assert evt.single_registration_ticket_id == "free"

    evt.eventbrite_data["ticket_classes"] = evt.eventbrite_data["ticket_classes"][:1]
    assert evt.single_registration_ticket_id == "paid"


def test_latest_membership_when_no_memberships(mocker):
    """Fetch the latest membership in the member data"""
    member = Member()
    mocker.patch.object(models, "tznow", return_value=d(0))
    member.set_membership_data([])
    assert not member.latest_membership()


def test_latest_membership(mocker):
    """Fetch the latest membership in the member data"""
    member = Member()
    mocker.patch.object(models, "tznow", return_value=d(0))
    member.neon_membership_data = [
        {
            "termStartDate": d(1).isoformat(),
            "id": 123,
            "membershipLevel": {"name": "A"},
            "status": "SUCCEEDED",
        },
        {
            "termStartDate": d(3).isoformat(),
            "id": 456,
            "membershipLevel": {"name": "B"},
            "status": "SUCCEEDED",
        },
        {
            "termStartDate": d(2).isoformat(),
            "id": 789,
            "membershipLevel": {"name": "C"},
            "status": "SUCCEEDED",
        },
        {
            "termStartDate": d(5).isoformat(),
            "id": 999,
            "membershipLevel": {"name": "C"},
            "status": "FAILED",
        },
    ]
    assert member.latest_membership(successful_only=True).neon_id == 456


def test_volunteer_bio_and_picture():
    """Ensure parsing of volunteer airtable data"""
    member = Member()
    member.airtable_bio_data = {
        "fields": {
            "Picture": [{"thumbnails": {"large": {"url": "want"}}}],
            "Bio": "This is a bio",
        },
    }
    assert member.volunteer_bio == "This is a bio"
    assert member.volunteer_picture == "want"

    # Also test Nocodb signed path
    member.airtable_bio_data = {
        "fields": {
            "Picture": [{"thumbnails": {"large": {"signedPath": "abc"}}}],
        },
    }
    assert member.volunteer_picture == "http://localhost:8080/abc"


def test_event_properties():  # pylint: disable=too-many-statements
    """Test all public @property methods of Event class"""
    start = d(0, 18)
    end = d(0, 21)

    eventbrite = {
        "id": "456",
        "name": {"text": "Test Event"},
        "summary": "summary",
        "capacity": 10,
        "start": {"utc": start.isoformat()},
        "end": {"utc": end.isoformat()},
        "url": "https://example.com",
        "status": "live",
        "listed": True,
        "ticket_classes": [
            {
                "id": 111,
                "name": "General",
                "cost": {"major_value": "10.00"},
                "quantity_total": 10,
                "quantity_sold": 1,
            }
        ],
    }
    airtable = {
        "fields": {
            "Email": "test@example.com",
            "Instructor": "Test Instructor",
            "Supply Cost": "10.00",
            "Volunteer": ["Yes"],
            "Supply State": "Ordered",
            "Category": "Test Category",
            "Level": "Test Level",
        }
    }
    eb_attendees = [
        {
            "id": 1,
            "cancelled": False,
            "refunded": False,
            "profile": {
                "first_name": "first",
                "last_name": "last",
                "email": "A@b.COM     ",
            },
        }
    ]

    evt = Event.from_eventbrite_search(eventbrite)
    evt.set_attendee_data(eb_attendees)
    evt.set_airtable_data(airtable)

    # Test properties
    assert evt.event_id == "456"
    assert evt.name == "Test Event"
    assert evt.description == "summary"
    assert evt.capacity == 10
    assert evt.archived is False
    assert evt.published is True
    assert evt.registration is True
    assert evt.start_utc == start.astimezone(dtz.UTC)
    assert evt.end_utc == end.astimezone(dtz.UTC)
    assert evt.start_date == start
    assert evt.end_date == end
    at = list(evt.attendees)[0]
    assert at.name == "first last"
    assert at.email == "a@b.com"
    assert list(evt.ticket_options) == [
        {
            "id": 111,
            "name": "General",
            "price": 10,
            "sold": 1,
            "total": 10,
        }
    ]
    assert evt.attendee_count == 1
    assert evt.occupancy == 0.1
    assert evt.in_blocklist() is False
    assert evt.has_open_seats_below_price(15) == 9
    assert evt.single_registration_ticket_id == 111
    assert evt.url
    assert evt.instructor_email == "test@example.com"
    assert evt.instructor_name == "Test Instructor"
    assert evt.supply_cost == "10.00"
    assert evt.volunteer == "Yes"
    assert evt.supply_state == "Ordered"
    assert evt.display_category == "Test Category"
    assert evt.display_level == "Test Level"


def test_event_set_airtable_data_without_supply_cost():
    """Airtable rows without supply-cost lookups still merge into events."""
    evt = Event()
    evt.set_airtable_data(
        {"fields": {"Email": "a@b.com", "Instructor": "Instructor Name"}}
    )
    assert evt.instructor_email == "a@b.com"
    assert evt.instructor_name == "Instructor Name"
    assert evt.supply_cost is None


def test_event_areas_normalizes_single_string():
    """Single area strings are treated as a one-element list."""
    evt = Event()
    evt.set_airtable_data(
        {
            "fields": {
                "Email": "a@b.com",
                "Instructor": "Instructor Name",
                "Name (from Area)": "Woodshop",
            }
        }
    )
    assert evt.areas == ["Woodshop"]


def test_event_areas_splits_comma_separated_short_text():
    """Short-text area fields may hold comma-separated names."""
    evt = Event()
    evt.set_airtable_data(
        {
            "fields": {
                "Email": "a@b.com",
                "Instructor": "Instructor Name",
                "Name (from Area)": "Woodshop, Metal Shop",
                "Form Name (from Clearance)": "SBL, TLY",
            }
        }
    )
    assert evt.areas == ["Woodshop", "Metal Shop"]
    assert evt.clearances == ["SBL", "TLY"]


def test_event_sessions_falls_back_when_days_is_zero():
    """Days=0 still yields the Airtable session time."""
    evt = Event()
    evt.set_airtable_data(
        {
            "fields": {
                "Email": "a@b.com",
                "Instructor": "Instructor Name",
                "Sessions": "2025-01-01T18:00:00-05:00",
                "Hours": "3",
                "Days": "0",
            }
        }
    )
    assert evt.sessions == [
        (
            datetime.datetime.fromisoformat("2025-01-01T18:00:00-05:00"),
            datetime.datetime.fromisoformat("2025-01-01T18:00:00-05:00")
            + datetime.timedelta(hours=3),
        )
    ]


def test_event_plain_schedule_fields():
    """Event reads plain Schedule field names."""
    evt = Event()
    evt.set_airtable_data(
        {
            "fields": {
                "Email": "a@b.com",
                "Instructor": "Instructor Name",
                "Sessions": "2025-01-01T18:00:00-05:00",
                "Hours": "3",
                "Days": "0",
                "Name (from Area)": "Woodshop",
                "Form Name (from Clearance)": ["SBL"],
                "Category": "Wood",
                "Level": "Beginner",
                "Supply Cost": "10.00",
            }
        }
    )

    assert evt.areas == ["Woodshop"]
    assert evt.clearances == ["SBL"]
    assert evt.display_category == "Wood"
    assert evt.display_level == "Beginner"
    assert evt.supply_cost == "10.00"
    assert evt.sessions == [
        (
            datetime.datetime.fromisoformat("2025-01-01T18:00:00-05:00"),
            datetime.datetime.fromisoformat("2025-01-01T18:00:00-05:00")
            + datetime.timedelta(hours=3),
        )
    ]


def test_event_url():
    """Confirm Eventbrite URL building behavior"""
    e = Event()
    e.eventbrite_data = {"id": 12345}
    assert e.url == "https://www.eventbrite.com/e/12345/"


def test_event_capacity_none_vs_zero():
    """Ensure a distinction between no capacity and no data"""
    e = Event()
    e.eventbrite_data = {"capacity": None}
    assert e.capacity is None
    e.eventbrite_data["capacity"] = 0
    assert e.capacity == 0


def test_event_ticket_options_free():
    """Ensure that missing `cost.major_value` on free events is handled"""
    e = Event()
    e.eventbrite_data = {
        "ticket_classes": [
            {
                "free": True,
                "id": 111,
                "name": "General",
                "cost": {},
                "quantity_total": 10,
                "quantity_sold": 1,
            }
        ],
    }
    assert list(e.ticket_options)[0]["price"] == 0


def test_event_price():
    """Event price prefers General Admission and handles missing data."""
    e = Event.from_eventbrite_search(
        {
            "ticket_classes": [
                {
                    "id": 1,
                    "name": "Supporter",
                    "free": False,
                    "cost": {"major_value": "100"},
                    "quantity_total": 10,
                    "quantity_sold": 0,
                },
                {
                    "id": 2,
                    "name": "General Admission",
                    "free": False,
                    "cost": {"major_value": "50"},
                    "quantity_total": 10,
                    "quantity_sold": 0,
                },
            ]
        }
    )
    assert e.price == 50.0

    e.eventbrite_data = None
    assert e.price is None


def test_none_vs_zero_attendee_count():
    """Specifically test handling of attendee count on various falsey data"""
    e = Event()
    e.eventbrite_data = {"ticket_classes": [{"quantity_sold": 0}]}
    assert e.attendee_count == 0
    e.eventbrite_attendee_data = []
    assert e.attendee_count == 0


def test_sign_in_event_from_airtable():
    """Test creating SignInEvent from airtable data"""
    data = {
        "fields": {
            "Created": "2024-01-01T12:00:00Z",
            "Clearances": "laser, 3dprinter",
            "Violations": "safety, cleanup",
            "Am Member": True,
            "Email": "test@EXAMPLE.com    ",
            "Status": "active",
            "Full Name": "Test User",
        }
    }
    event = SignInEvent.from_airtable(data)
    assert event is not None
    assert event.member is True
    assert event.email == "test@example.com"
    assert event.status == "active"
    assert event.name == "Test User"
    assert event.clearances == ["laser", "3dprinter"]
    assert event.violations == ["safety", "cleanup"]
    assert event.created == safe_parse_datetime("2024-01-01T12:00:00Z").astimezone(
        dtz.UTC
    )


def test_sign_in_event_empty_airtable():
    """Test creating SignInEvent from empty airtable data"""
    event = SignInEvent.from_airtable(None)
    assert event is None


def test_sign_in_event_empty_fields():
    """Test SignInEvent with empty optional fields"""
    data = {
        "fields": {
            "Created": "2024-01-01T12:00:00Z",
            "Clearances": None,
            "Violations": None,
            "Am Member": False,
            "Email": None,
            "Status": None,
            "Full Name": None,
        }
    }
    event = SignInEvent.from_airtable(data)
    assert event.clearances == []
    assert event.violations == []
    assert event.member is False
    assert event.email == "UNKNOWN"
    assert event.status == "UNKNOWN"
    assert event.name == ""


def test_sign_in_event_absent_fields():
    """Test SignInEvent with missing optional fields"""
    data = {
        "fields": {
            "Created": "2024-01-01T12:00:00Z",
            "Am Member": False,
            "Email": None,
            "Status": None,
            "Full Name": None,
        }
    }
    event = SignInEvent.from_airtable(data)
    assert event.clearances == []
    assert event.violations == []
    assert event.member is False
    assert event.email == "UNKNOWN"
    assert event.status == "UNKNOWN"
    assert event.name == ""


def test_event_missing_attendee_data():
    """Ensure distinction between no data and no attendees"""
    e = Event()
    with pytest.raises(NoAttendeeDataError):
        print(e.occupancy)
    e.eventbrite_data = {"capacity": 0}
    e.eventbrite_attendee_data = []
    assert e.attendee_count == 0
    assert e.occupancy == 0


def test_event_attendee_count_from_eb_qty_sold():
    """Check that eventbrite ticket class data can inform
    attendee count"""
    e = Event()
    e.eventbrite_data = {
        "ticket_classes": [
            {"quantity_sold": 1},
            {"quantity_sold": 2},
            {"quantity_sold": 3},
        ]
    }
    assert e.attendee_count == 6


def test_eventbrite_attendee_count_prefers_fetched_attendees():
    """Fetched Eventbrite attendee data is more accurate than quantity_sold"""
    e = Event()
    e.eventbrite_data = {"ticket_classes": [{"quantity_sold": 0}]}
    e.set_attendee_data(
        [
            {"id": "1", "cancelled": False, "refunded": False},
            {"id": "2", "cancelled": True, "refunded": False},
        ]
    )
    assert e.attendee_count == 1


def test_sign_in_event_invalid_attribute():
    """Test accessing invalid attribute raises AttributeError"""
    data = {"fields": {"Created": "2024-01-01T12:00:00Z"}}
    event = SignInEvent.from_airtable(data)
    with pytest.raises(AttributeError):
        _ = event.invalid_attr


def test_event_attendee_generator_data():
    """Ensure attendee generators are safely handled when passed to the Event model"""
    e = Event()

    def attendees_gen():
        yield {"id": 123, "cancelled": False, "refunded": False}

    e.set_attendee_data(attendees_gen())
    assert e.attendee_count == 1
    assert (
        e.attendee_count == 1
    )  # Called a second time, shouldn't exhaust the generator
    for a in e.attendees:
        assert a.user_id == 123


def test_image_url():
    """Test image_url property returns correct values based on available data"""
    # Test with eventbrite_data containing logo URL
    e = Event()
    e.eventbrite_data = {"logo": {"url": "https://example.com/logo.png"}}
    assert e.image_url == "https://example.com/logo.png"

    # Test with eventbrite_data but no logo URL
    e.eventbrite_data = {"logo": {}}
    assert e.image_url is None

    # Test with no eventbrite_data
    e.eventbrite_data = None
    assert e.image_url is None


def test_event_discount_pct():
    """Test event_discount_pct returns correct percentages based
    on membership status, income based rate, and membership level"""

    # Test non-active membership returns 0
    class MockMember(Member):
        """Mock the member so we can set fields"""

        income_based_rate = None
        account_current_membership_status = None
        membership_level = None

    obj = MockMember()
    obj.account_current_membership_status = "Inactive"
    obj.income_based_rate = "Extremely Low Income - 70%"
    obj.membership_level = "General Membership"
    assert obj.event_discount_pct() == 0

    # Test Extremely Low Income - 70%
    obj.account_current_membership_status = "Active"
    obj.income_based_rate = "Extremely Low Income - 70%"
    obj.membership_level = "General Membership"
    assert obj.event_discount_pct() == 70

    # Test Very Low Income - 50%
    obj.income_based_rate = "Very Low Income - 50%"
    obj.membership_level = "General Membership"
    assert obj.event_discount_pct() == 50

    # Test Instructor level returns 50 regardless of IBR
    obj.income_based_rate = None
    obj.membership_level = "Instructor"
    assert obj.event_discount_pct() == 50

    # Test Low Income - 20%
    obj.income_based_rate = "Low Income - 20%"
    obj.membership_level = "Some Other Level"
    assert obj.event_discount_pct() == 20

    # Test eligible membership levels return 20 - try a few
    for level in Member.MEMBERSHIP_DISCOUNT_LEVELS:
        obj.income_based_rate = None
        obj.membership_level = level
        assert obj.event_discount_pct() == 20

    # Test non-eligible membership level returns 0
    obj.membership_level = "Some Other Level"
    assert obj.event_discount_pct() == 0

    # Test that IBR takes precedence over membership level
    obj.income_based_rate = "Extremely Low Income - 70%"
    obj.membership_level = "General Membership"
    assert obj.event_discount_pct() == 70

    obj.income_based_rate = "Very Low Income - 50%"
    assert obj.event_discount_pct() == 50

    obj.income_based_rate = "Low Income - 20%"
    assert obj.event_discount_pct() == 20


def test_member_nfc_token_ids_empty(mocker):
    """Test nfc_token_ids returns empty list when field is not set"""
    mocker.patch.object(models.Member, "_get_custom_field", return_value=None)
    m = models.Member()
    assert m.nfc_token_ids == []


def test_member_nfc_token_ids_with_data(mocker):
    """Test nfc_token_ids parses JSON array of token enrollments"""
    data = [{"timestamp": "2024-01-01T12:00:00Z", "nfc_id": "abc123"}]
    mocker.patch.object(
        models.Member, "_get_custom_field", return_value=json.dumps(data)
    )
    m = models.Member()
    assert m.nfc_token_ids == data


def test_member_nfc_token_ids_invalid_json(mocker):
    """Test nfc_token_ids returns empty list for invalid JSON"""
    mocker.patch.object(models.Member, "_get_custom_field", return_value="not json")
    m = models.Member()
    assert m.nfc_token_ids == []


def test_membership_without_end_date_is_not_lapsed():
    """Open-ended memberships should compare safely with tz-aware now."""
    assert not Membership().is_lapsed(d(0))


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, set()),
        ("", set()),
        ("   ", set()),
        ("SBL", {"sbl"}),
        ("SBL: Sandblaster", {"sbl: sandblaster", "sbl", "sandblaster"}),
        (
            "  sbl  :  Sand   Blaster ",
            {"sbl : sand blaster", "sbl", "sand blaster"},
        ),
        ("LS1: Laser 1", {"ls1: laser 1", "ls1", "laser 1"}),
        (123, {"123"}),
    ],
)
def test_clearance_keys(value, expected):
    """Clearance keys normalize values and expose short/full variants"""
    assert models.clearance_keys(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        ("SBL1", "SBL"),
        ("SBL: Sandblaster", "SBL"),
        ("sbl: Sandblaster", "SBL"),
        ("LASER", "LASER"),
        ("", None),
        (None, None),
        ("  FRG2  ", "FRG"),
    ],
)
def test_clearance_short(value, expected):
    """Tool codes and Neon clearances reduce to the same short code"""
    assert models.clearance_short(value) == expected


def test_tool_clearance_keys():
    """Tool codes map to the clearance keys held by cleared members"""
    assert models.tool_clearance_keys("SBL1") == {"sbl"}
    assert models.tool_clearance_keys("") == set()


@pytest.mark.parametrize(
    "term,expected",
    [
        ("ELI", "ELI"),
        ("AMP - VLI", "VLI"),
        ("LI", "LI"),
        ("General Membership", None),
        ("", None),
        (None, None),
    ],
)
def test_amp_bracket_for_term(term, expected):
    """Membership terms name the income bracket they're billed at"""
    assert models.amp_bracket_for_term(term) == expected


@pytest.mark.parametrize(
    "rate,expected",
    [
        ("Extremely Low Income - 70%", "ELI"),
        ("Very Low Income - 50%", "VLI"),
        ("Low Income - 20%", "LI"),
        # "Extremely Low Income" contains "Low Income", so longest names win
        ("Extremely Low Income", "ELI"),
        ("", None),
        (None, None),
    ],
)
def test_amp_bracket_for_income_rate(rate, expected):
    """The Income Based Rate field is matched to its AMP bracket"""
    assert models.amp_bracket_for_income_rate(rate) == expected


@pytest.mark.parametrize(
    "rate,term,expected",
    [
        ("Extremely Low Income - 70%", "ELI", True),
        ("Very Low Income - 50%", "ELI", False),
        ("Low Income - 20%", "ELI", False),
        # A lower verified income than needed still covers the bracket
        ("Extremely Low Income - 70%", "VLI", True),
        ("Low Income - 20%", "VLI", False),
        ("Low Income - 20%", "LI", True),
        ("Very Low Income - 50%", "LI", True),
        ("Low Income - 20%", "General Membership", False),
        ("Unrecognized - 0%", "LI", False),
    ],
)
def test_amp_income_covers(rate, term, expected):
    """Verified income must meet or exceed the bracket a membership grants"""
    assert models.amp_income_covers(rate, term) is expected
