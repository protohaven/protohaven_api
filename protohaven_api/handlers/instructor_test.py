"""Verify proper behavior of instructor pages"""

# pylint: skip-file
import datetime
import json

import pytest

from protohaven_api import rbac
from protohaven_api.config import safe_parse_datetime, tz
from protohaven_api.handlers import instructor
from protohaven_api.testing import d, fixture_client


@pytest.fixture(name="inst_client")
def fixture_inst_client(client):
    with client.session_transaction() as session:
        session["neon_account"] = {
            "individualAccount": {
                "accountCustomFields": [
                    {
                        "name": "API server role",
                        "optionValues": [{"name": "Instructor"}],
                    },
                ],
                "primaryContact": {
                    "firstName": "First",
                    "lastName": "Last",
                    "email1": "foo@bar.com",
                },
            }
        }
    return client


@pytest.fixture(name="lead_client")
def fixture_lead_client(client):
    from protohaven_api.integrations.models import Role
    from protohaven_api.testing import setup_session

    setup_session(client, [Role.SHOP_TECH_LEAD])
    return client


def test_class_no_clearances():
    """Ensure that a class without clearances still loads the page."""
    pytest.skip("todo")


TEST_EMAIL = "test@email.com"
TEST_ID = "12345"
now = datetime.datetime.now()


def test_dashboard_schedule(mocker):
    """Confirm behavior of shown and hidden schedule items for the instructor dashboard"""

    def _sched(_id, email=TEST_EMAIL, start=now, confirmed=None, rejected=None):
        """Create and return a fake Airtable schedule record"""
        start = start.astimezone(tz)
        end = start + datetime.timedelta(hours=3)
        return mocker.MagicMock(
            spec=True,
            schedule_id=_id,
            instructor_id=None,
            instructor_email=email,
            sessions=[(start, end)],
            start_time=start,
            end_time=end,
            confirmed=confirmed,
            rejected=rejected,
        )

    mocker.patch.object(instructor, "tznow", return_value=d(0))
    mocker.patch.object(
        instructor.airtable,
        "get_class_automation_schedule",
        return_value=[
            _sched(
                "Unconfirmed, too close HIDDEN",
                confirmed=None,
                start=d(instructor.HIDE_UNCONFIRMED_DAYS_AHEAD - 1),
            ),
            _sched(
                "Email mismatch",
                email="nomatch",
                start=d(instructor.HIDE_UNCONFIRMED_DAYS_AHEAD + 1),
            ),
            _sched(
                "Unconfirmed, not too close",
                confirmed=None,
                start=d(instructor.HIDE_UNCONFIRMED_DAYS_AHEAD + 1),
            ),
            _sched(
                "Confirmed, too old HIDDEN",
                confirmed=d(0),
                start=d(-instructor.HIDE_CONFIRMED_DAYS_AFTER - 1),
            ),
            _sched(
                "Confirmed, after run, not too old",
                confirmed=now,
                start=d(-instructor.HIDE_CONFIRMED_DAYS_AFTER + 1),
            ),
            _sched(
                "Rejected",
                rejected=now,
                start=d(-instructor.HIDE_UNCONFIRMED_DAYS_AHEAD + 1),
            ),
            _sched("Bad email", confirmed=now, start=now, email="bad@bad.com"),
        ],
    )
    got = {
        g.schedule_id
        for g in instructor.get_dashboard_schedule_sorted(TEST_ID, TEST_EMAIL)
    }
    assert got == {"Unconfirmed, not too close", "Confirmed, after run, not too old"}


def test_instructor_class_attendees(inst_client, mocker):
    # Create a mock Attendee object
    mock_attendee = mocker.MagicMock()
    mock_attendee.user_id = 123
    mock_attendee.email = "attendee@example.com"
    mock_attendee.fname = "John"
    mock_attendee.name = "John Doe"
    mock_attendee.valid = True
    mock_attendee.registration_status = "SUCCEEDED"
    mock_attendee.registration_date = "YYYY-MM-DD"

    mocker.patch.object(
        instructor.eauto, "fetch_attendees", return_value=[mock_attendee]
    )
    mocker.patch.object(
        instructor.neon,
        "cached_get",
        return_value={
            "123": mocker.MagicMock(
                account_current_membership_status="Active",
                roles=[{"name": "Instructor"}, {"name": "Shop Tech"}],
            )
        },
    )
    result = inst_client.get("/instructor/class/attendees?id=12345")
    assert result.status_code == 200
    rep = json.loads(result.data.decode("utf8"))
    # Check the structure matches what the handler returns
    assert len(rep) == 1
    assert rep[0]["user_id"] == 123
    assert rep[0]["email"] == "attendee@example.com"
    assert rep[0]["membership_status"] == "active"
    assert rep[0]["roles"] == ["Instructor", "Shop Tech"]
    assert rep[0]["registration_status"] == "SUCCEEDED"
    assert rep[0]["registration_date"] == "YYYY-MM-DD"


def test_instructor_class_attendees_membership_statuses(mocker, inst_client):
    """Membership status resolves to guest, active, or inactive."""

    def attendee(email, user_id):
        a = mocker.MagicMock()
        a.email = email
        a.user_id = user_id
        a.fname = "First"
        a.name = "First Last"
        a.valid = True
        a.registration_status = "SUCCEEDED"
        a.registration_date = "YYYY-MM-DD"
        return a

    mocker.patch.object(
        instructor.eauto,
        "fetch_attendees",
        return_value=[
            attendee("active@example.com", 111),
            attendee("inactive@example.com", 222),
            attendee("guest@example.com", 333),
            attendee("nomembership@example.com", 444),
        ],
    )

    def cached_get(email, **kwargs):
        if email == "active@example.com":
            return {"111": mocker.MagicMock(account_current_membership_status="Active")}
        if email == "inactive@example.com":
            return {
                "222": mocker.MagicMock(account_current_membership_status="Inactive")
            }
        if email == "nomembership@example.com":
            return {"444": mocker.MagicMock(account_current_membership_status=None)}
        return {}

    mocker.patch.object(instructor.neon, "cached_get", side_effect=cached_get)

    result = inst_client.get("/instructor/class/attendees?id=375402919237")
    assert result.status_code == 200
    rep = json.loads(result.data.decode("utf8"))
    assert [a["membership_status"] for a in rep] == [
        "active",
        "inactive",
        "guest",
        "guest",
    ]
    assert [a["roles"] for a in rep] == [[], [], [], []]


def test_instructor_about_from_session(inst_client, mocker):
    mocker.patch.object(instructor.neon, "search_members_by_email", return_value=[{}])
    mocker.patch.object(instructor, "get_instructor_readiness")
    rep = inst_client.get("/instructor/about")
    assert rep.status_code == 200
    instructor.neon.search_members_by_email.assert_called_with(
        "foo@bar.com", fields=mocker.ANY
    )


def test_instructor_about_both_email_and_session(mocker, inst_client):
    """Being logged in as an instructor should not preclude them from using
    the url param if it's their own email"""
    rbac.set_rbac(True)
    mocker.patch.object(rbac, "get_roles", return_value=[rbac.Role.INSTRUCTOR["name"]])
    mocker.patch.object(
        instructor.neon, "search_members_by_email", return_value=["test"]
    )
    mocker.patch.object(instructor, "get_instructor_readiness")

    rep = inst_client.get("/instructor/about?email=a@b.com")
    assert rep.status == "401 UNAUTHORIZED"

    rep = inst_client.get("/instructor/about?email=foo@bar.com")
    assert rep.status == "200 OK"


def test_class_details_both_email_and_session(mocker, inst_client):
    """Being logged in as an instructor should not preclude them from using
    the url param if it's their own email"""
    rbac.set_rbac(True)
    mocker.patch.object(rbac, "get_roles", return_value=[rbac.Role.INSTRUCTOR["name"]])
    mocker.patch.object(instructor, "get_dashboard_schedule_sorted")
    mocker.patch.object(
        instructor.neon,
        "search_members_by_email",
        return_value=[mocker.MagicMock(neon_id="12345")],
    )

    rep = inst_client.get("/instructor/class_details?email=a@b.com")
    assert rep.status == "401 UNAUTHORIZED"

    rep = inst_client.get("/instructor/class_details?email=foo@bar.com")
    assert rep.status == "200 OK"


def test_cancel_class_deletes_auto_reservations(mocker, inst_client):
    """Cancelling a class deletes its auto-reservations."""
    c = mocker.MagicMock()
    c.instructor_email = "foo@bar.com"
    c.neon_id = "12345"
    c.areas = ["Area1"]
    c.sessions = [
        (
            datetime.datetime(2025, 1, 15, 18, 0),
            datetime.datetime(2025, 1, 15, 21, 0),
        )
    ]
    c.as_response.return_value = {"event_id": "12345", "name": "Test Class"}

    mocker.patch.object(instructor.airtable, "get_scheduled_class", return_value=c)
    mocker.patch.object(
        instructor.airtable, "respond_class_automation_schedule", return_value=c
    )
    mocker.patch.object(instructor.eauto, "fetch_attendees", return_value=[])
    mocker.patch.object(
        instructor.eauto, "set_event_scheduled_state", return_value=True
    )
    get_reservations = mocker.patch.object(
        instructor.booked,
        "get_reservations_for_areas",
        return_value=[
            {
                "referenceNumber": "res-1",
                "resourceId": "resource-1",
                "bufferedStartDate": "2025-01-15",
            }
        ],
    )
    delete_reservation = mocker.patch.object(
        instructor.booked, "delete_reservation", return_value=True
    )

    rep = inst_client.post("/instructor/class/cancel", json={"class_id": "sched-1"})

    assert rep.status_code == 200
    assert rep.json == {"event_id": "12345", "name": "Test Class"}
    instructor.airtable.respond_class_automation_schedule.assert_called_once_with(
        "sched-1", pub=False
    )
    get_reservations.assert_called_once_with(c.sessions[0], c.areas)
    delete_reservation.assert_called_once_with("res-1")


def test_get_instructor_readiness_all_bad(mocker):
    mocker.patch.object(instructor, "airtable")
    instructor.airtable.fetch_instructor_capabilities.return_value = None
    result = instructor.get_instructor_readiness(
        [
            mocker.MagicMock(
                spec=True,
                neon_id=12345,
                email="a@b.com",
                account_current_membership_status="Inactive",
                fname="First",
                lname="Last",
                discord_user=None,
            ),
            mocker.MagicMock(
                spec=True,
                neon_id=12346,
                email="a@b.com",
                fname="Duplicate",
                lname="Person",
                discord_user=None,
            ),
        ]
    )
    # Verify fetch_instructor_capabilities was called with neon_id
    instructor.airtable.fetch_instructor_capabilities.assert_called_once_with(12345)
    assert result == {
        "airtable_id": None,
        "neon_id": 12345,
        "fullname": "First Last",
        "active_membership": "Inactive",
        "discord_user": "missing",
        "email": "a@b.com",
        "email_status": "2 duplicate accounts in Neon",
        "capabilities_listed": "missing",
        "paperwork": "unknown",
        "profile_img": None,
        "bio": None,
    }


def test_get_instructor_readiness_all_ok(mocker):
    mocker.patch.object(instructor, "airtable")
    instructor.airtable.fetch_instructor_capabilities.return_value = {
        "id": "inst_id",
        "classes": [1, 2, 3],
        "w9": "<file>",
        "direct_deposit": "<file>",
        "profile_pic": "<url>",
        "bio": "test bio",
    }
    result = instructor.get_instructor_readiness(
        [
            mocker.MagicMock(
                neon_id=12345,
                email="a@b.com",
                account_current_membership_status="Active",
                fname="First",
                lname="Last",
                discord_user="discord_user",
            ),
        ]
    )
    # Verify fetch_instructor_capabilities was called with neon_id
    instructor.airtable.fetch_instructor_capabilities.assert_called_once_with(12345)
    assert result == {
        "airtable_id": "inst_id",
        "neon_id": 12345,
        "fullname": "First Last",
        "active_membership": "OK",
        "discord_user": "OK",
        "email_status": "OK",
        "email": "a@b.com",
        "capabilities_listed": "OK",
        "classes": [1, 2, 3],
        "paperwork": "OK",
        "profile_img": "<url>",
        "bio": "test bio",
    }


def test_instructor_class_supply_req(mocker, inst_client):
    """Test marking supplies as missing or confirmed for a class"""
    mcls = mocker.MagicMock(
        instructor_name="Instructor Name",
        start_time=d(0),
    )
    mcls.name = "Class Name"

    mocker.patch.object(instructor.airtable, "get_scheduled_class", return_value=mcls)
    msched = mocker.MagicMock()
    msched.as_response.return_value = "Foo"
    mocker.patch.object(
        instructor.airtable, "mark_schedule_supply_request", return_value=msched
    )
    mocker.patch.object(instructor.comms, "send_discord_message")

    response = inst_client.post(
        "/instructor/class/supply_req", json={"eid": "class123", "missing": True}
    )

    assert response.status_code == 200
    instructor.airtable.get_scheduled_class.assert_called_once_with("class123")
    instructor.airtable.mark_schedule_supply_request.assert_called_once_with(
        "class123", "Supplies Requested"
    )
    instructor.comms.send_discord_message.assert_called_once()


def test_log_quiz_submission(mocker, inst_client):
    """Test logging quiz submission to airtable"""
    mock_insert = mocker.patch.object(
        instructor.airtable, "insert_quiz_result", return_value=(None, None)
    )

    test_data = {
        "data": {"Question1": "Answer1", "Question2": "Answer2"},
        "tool_codes": ["LS1", "LS2"],
        "email": "foo@bar.com",
        "points_to_pass": "5",
        "points_scored": "3",
        "submitted": d(0).isoformat(),
    }

    response = inst_client.post("/instructor/clearance_quiz", json=test_data)
    mock_insert.assert_called_once_with(
        submitted=d(0),
        email="foo@bar.com",
        tool_codes=["LS1", "LS2"],
        data={"Question1": "Answer1", "Question2": "Answer2"},
        points_scored=3,
        points_to_pass=5,
    )
    assert response.status_code == 200


def test_instructor_submissions(mocker, inst_client):
    """Test the instructor submissions handler"""
    # Mock the sheets module
    mock_sheets = mocker.patch.object(instructor, "sheets")

    # Create mock submissions data
    now = datetime.datetime.now()
    mock_submissions = [
        {
            "Timestamp": now,
            # Newer submissions store the instructor email here
            "Instructor Email": "foo@bar.com",
            "Email Address": "",
            "Neon Event ID (please ignore)": "EVENT123",
            "Class Name": "Woodworking 101",
            "Students Passed": "3",
        },
        {
            "Timestamp": now + datetime.timedelta(hours=1),
            # Historical submissions only have the legacy column
            "Email Address": "foo@bar.com",
            "Neon Event ID (please ignore)": "EVENT456",
            "Class Name": "Metalworking 101",
            "Students Passed": "5",
        },
        {
            "Timestamp": now + datetime.timedelta(hours=2),
            "Instructor Email": "foo@bar.com",
            "Neon Event ID (please ignore)": "EVENT123",  # Same event, different submission
            "Class Name": "Woodworking 101 - Advanced",
            "Students Passed": "2",
        },
        {
            "Timestamp": now + datetime.timedelta(hours=3),
            "Instructor Email": "other@bar.com",  # Different instructor
            "Neon Event ID (please ignore)": "EVENT789",
            "Class Name": "Ceramics 101",
            "Students Passed": "2",
        },
        {
            "Timestamp": now + datetime.timedelta(hours=4),
            # Empty new column falls back to the legacy one
            "Instructor Email": "",
            "Email Address": "foo@bar.com",
            # Missing Neon Event ID
            "Class Name": "3D Printing 101",
            "Students Passed": "4",
        },
    ]

    # Set up the mock to return our test data
    mock_sheets.get_instructor_submissions_raw.return_value = mock_submissions

    # Test with logged-in user (foo@bar.com)
    response = inst_client.get("/instructor/submissions")
    assert response.status_code == 200

    # Parse the response
    data = json.loads(response.data)

    # Should have 2 event IDs for foo@bar.com
    assert len(data) == 2

    # Check that EVENT123 and EVENT456 are in the results
    assert "EVENT123" in data
    assert "EVENT456" in data

    # Verify the data structure - each event ID should have a list of timestamps
    assert isinstance(data["EVENT123"], list)
    assert len(data["EVENT123"]) == 2  # Two submissions for EVENT123
    # Check that we have timestamps (they will be serialized as strings by Flask)
    assert isinstance(data["EVENT123"][0], str)
    assert isinstance(data["EVENT123"][1], str)

    assert isinstance(data["EVENT456"], list)
    assert len(data["EVENT456"]) == 1
    assert isinstance(data["EVENT456"][0], str)

    # Test with email parameter (same as logged-in user)
    response = inst_client.get("/instructor/submissions?email=foo@bar.com")
    assert response.status_code == 200

    # Test with email parameter (different user - should fail without admin role)
    response = inst_client.get("/instructor/submissions?email=other@bar.com")
    assert response.status_code == 401

    # Test with admin role accessing other user's submissions
    mocker.patch.object(rbac, "get_roles", return_value=[rbac.Role.ADMIN["name"]])
    response = inst_client.get("/instructor/submissions?email=other@bar.com")
    assert response.status_code == 200
    data = json.loads(response.data)
    # Should have 1 event ID for other@bar.com
    assert len(data) == 1
    assert "EVENT789" in data
    assert isinstance(data["EVENT789"], list)
    assert len(data["EVENT789"]) == 1
    assert isinstance(data["EVENT789"][0], str)


def test_sub_email_prefers_new_column_falls_back_to_legacy():
    """Instructor email comes from the new column, or the legacy one if empty"""
    assert (
        instructor._sub_email(
            {"Instructor Email": " New@Bar.com ", "Email Address": "old@bar.com"}
        )
        == "new@bar.com"
    )
    assert (
        instructor._sub_email({"Instructor Email": "", "Email Address": "Old@Bar.com"})
        == "old@bar.com"
    )
    assert instructor._sub_email({"Email Address": "old@bar.com"}) == "old@bar.com"
    assert instructor._sub_email({}) == ""


def test_instructor_logged_hours(mocker, inst_client):
    """Test the instructor logged hours handler"""
    mock_sheets = mocker.patch.object(instructor, "sheets")

    now = datetime.datetime.now(tz=tz)
    mock_submissions = [
        {
            "Timestamp": now - datetime.timedelta(days=300),
            "Email Address": "foo@bar.com",
            "Class Name (Please type out full name of class)": "Ancient Woodworking",
            "Class Date": "2024-11-01",
            "Scheduled Class Hours": "2",
            instructor.PASS_HDR: "N/A",
            "Neon Event ID (please ignore)": "EVENT_OLD",
        },
        {
            "Timestamp": now,
            # Historical row: email only in the legacy column
            "Email Address": "foo@bar.com",
            "Class Name (Please type out full name of class)": "Woodworking 101",
            "Class Date": "2025-01-02",
            "Scheduled Class Hours": "3",
            instructor.CLEARANCE_HDR: "Woodshop",
            instructor.TOOLS_HDR: "Table Saw",
            instructor.PASS_HDR: "student@example.com",
            "Do you wish to donate your time?": "No",
            "Neon Event ID (please ignore)": "EVENT123",
        },
        {
            "Timestamp": now + datetime.timedelta(hours=1),
            # Newer row: email in the "Instructor Email" column
            "Instructor Email": "foo@bar.com",
            "Email Address": "",
            "Class Name": "Metalworking 101",
            "Class Date": "2025-01-03",
            "Scheduled Class Hours": "4",
            instructor.TOOLS_HDR: "Metal Chopsaw",
            instructor.PASS_HDR: "N/A",
            "Do you wish to donate your time?": "Yes",
            # No Neon Event ID should still be included in logged-hours view.
        },
        {
            "Timestamp": now + datetime.timedelta(hours=2),
            # Another instructor, identified by the new column
            "Instructor Email": "other@bar.com",
            "Class Name (Please type out full name of class)": "Ceramics 101",
            "Scheduled Class Hours": "2",
            instructor.TOOLS_HDR: "Kiln",
            instructor.PASS_HDR: "student2@example.com",
            "Neon Event ID (please ignore)": "EVENT789",
        },
    ]
    mock_sheets.get_instructor_submissions_raw.return_value = mock_submissions

    response = inst_client.get("/instructor/logged_hours")
    assert response.status_code == 200

    data = json.loads(response.data)
    assert len(data["logs"]) == 2
    assert all(row["class_name"] != "Ancient Woodworking" for row in data["logs"])
    mock_sheets.get_instructor_submissions_raw.assert_called_once_with(from_row=2)

    latest, older = data["logs"]
    assert latest["class_name"] == "Metalworking 101"
    assert latest["hours"] == "4"
    assert latest["tools"] == "Metal Chopsaw"
    assert latest["students_passed"] == "N/A"
    assert latest["volunteer"] == "Yes"
    assert latest["event_id"] == ""

    assert older["class_name"] == "Woodworking 101"
    assert older["class_date"] == "2025-01-02"
    assert older["hours"] == "3"
    assert older["clearances"] == "Woodshop"
    assert older["tools"] == "Table Saw"
    assert older["students_passed"] == "student@example.com"
    assert older["volunteer"] == "No"
    assert older["event_id"] == "EVENT123"

    # Admins may request another instructor's log history.
    mocker.patch.object(rbac, "get_roles", return_value=[rbac.Role.ADMIN["name"]])
    response = inst_client.get("/instructor/logged_hours?email=other@bar.com")
    assert response.status_code == 200
    data = json.loads(response.data)
    assert len(data["logs"]) == 1
    assert data["logs"][0]["class_name"] == "Ceramics 101"


def test_instructor_private_instruction_get(mocker, inst_client):
    """Instructors can fetch their current private instruction selections."""
    mocker.patch.object(
        instructor.neon,
        "search_members_by_email",
        return_value=[mocker.MagicMock(neon_id="123")],
    )
    mocker.patch.object(
        instructor.airtable,
        "fetch_instructor_capabilities",
        return_value={"id": "cap1", "private_instruction": ["cc1"]},
    )
    mocker.patch.object(
        instructor.airtable,
        "get_clearance_codes",
        return_value=[{"id": "cc1", "code": "WOD", "name": "Woodshop"}],
    )

    response = inst_client.get("/instructor/private_instruction")
    assert response.status_code == 200
    assert response.json == {
        "options": [{"id": "cc1", "code": "WOD", "name": "Woodshop"}],
        "selected": ["cc1"],
        "airtable_id": "cap1",
        "neon_id": "123",
    }


def test_instructor_private_instruction_post(mocker, inst_client):
    """Instructors can save their private instruction selections."""
    mocker.patch.object(
        instructor.neon,
        "search_members_by_email",
        return_value=[mocker.MagicMock(neon_id="123")],
    )
    mocker.patch.object(
        instructor.airtable,
        "fetch_instructor_capabilities",
        return_value={"id": "cap1", "private_instruction": []},
    )
    update = mocker.patch.object(
        instructor.airtable, "set_instructor_private_instruction"
    )

    response = inst_client.post(
        "/instructor/private_instruction",
        json={"private_instruction": ["cc1", "cc2"]},
    )
    assert response.status_code == 200
    assert response.json == {"success": True}
    update.assert_called_once_with("cap1", ["cc1", "cc2"])


def test_instructor_private_instruction_post_requires_list(mocker, inst_client):
    """Private instruction saves are rejected without a list body."""
    response = inst_client.post(
        "/instructor/private_instruction", json={"private_instruction": "cc1"}
    )
    assert response.status_code == 400


def test_instructor_list(mocker, lead_client):
    """Test instructor list endpoint"""
    from protohaven_api.integrations.models import Member

    m = Member.from_neon_search(
        {
            "Email 1": "instructor@test.com",
            "First Name": "Test",
            "Last Name": "Instructor",
            "Account ID": 456,
        }
    )
    mocker.patch.object(instructor.neon, "search_members_with_role", return_value=[m])
    mocker.patch.object(
        instructor.airtable,
        "get_all_instructor_capabilities_formatted",
        return_value=[],
    )
    # Mock get_all_class_templates for class templates
    mocker.patch.object(instructor.airtable, "get_all_class_templates", return_value=[])

    response = lead_client.get("/instructor/list")
    assert response.status_code == 200
    assert response.json == {
        "capabilities": [],
        "classes": [],
        "enrollment_map": {"456": "Test Instructor"},
    }


def test_edu_lead_page_requires_admin_role(inst_client):
    """Education Lead console is not available to regular instructors."""
    response = inst_client.get("/edu_lead")
    assert response.status_code == 401


def test_edu_lead_page_allows_shop_tech_lead(lead_client, mocker):
    """Shop tech leads can access the education lead console."""
    mock_send = mocker.patch.object(
        lead_client.application, "send_static_file", return_value="svelte html"
    )

    response = lead_client.get("/edu_lead")
    assert response.status_code == 200
    assert response.data == b"svelte html"
    mock_send.assert_called_once_with("svelte/edu_lead.html")


def test_edu_lead_page_serves_svelte(client, mocker):
    """Education Lead console serves its compiled Svelte page."""
    from protohaven_api.integrations.models import Role
    from protohaven_api.testing import setup_session

    setup_session(client, [Role.EDUCATION_LEAD])
    mock_send = mocker.patch.object(
        client.application, "send_static_file", return_value="svelte html"
    )

    response = client.get("/edu_lead")
    assert response.status_code == 200
    assert response.data == b"svelte html"
    mock_send.assert_called_once_with("svelte/edu_lead.html")


def test_instructor_enroll(inst_client, mocker):
    """Test instructor enrollment endpoint"""
    # Mock the patch_member_role function
    mock_response = (mocker.MagicMock(), None)
    mocker.patch.object(
        instructor.neon, "patch_member_role", return_value=mock_response
    )

    # Test enrollment - should fail because inst_client doesn't have education lead role
    response = inst_client.post(
        "/instructor/enroll", json={"neon_id": "123", "enroll": True}
    )

    # Should return 401 or redirect since user doesn't have education lead role
    assert response.status_code in [401, 302]


def test_instructor_enroll_with_education_lead(client, mocker):
    """Test instructor enrollment endpoint with education lead role"""
    from protohaven_api.integrations.models import Role
    from protohaven_api.testing import setup_session

    # Setup session with education lead role
    setup_session(client, [Role.EDUCATION_LEAD])

    # Mock the patch_member_role function
    mock_response = (mocker.MagicMock(), None)
    mocker.patch.object(
        instructor.neon, "patch_member_role", return_value=mock_response
    )

    # Test enrollment
    response = client.post(
        "/instructor/enroll", json={"neon_id": "123", "enroll": True}
    )

    instructor.neon.patch_member_role.assert_called_with(
        "123", instructor.Role.INSTRUCTOR, True
    )
    assert response.status_code == 200


def test_instructor_enroll_create_account(client, mocker):
    """Test instructor enrollment with account creation"""
    from protohaven_api.integrations.models import Role
    from protohaven_api.testing import setup_session

    # Setup session with education lead role
    setup_session(client, [Role.EDUCATION_LEAD])

    # Mock functions
    mocker.patch.object(instructor.neon, "create_member", return_value="789")
    mock_response = (mocker.MagicMock(), None)
    mocker.patch.object(
        instructor.neon, "patch_member_role", return_value=mock_response
    )

    # Test enrollment with account creation
    response = client.post(
        "/instructor/enroll",
        json={
            "name": "New Instructor",
            "email": "new@test.com",
            "enroll": True,
            "create_account": True,
        },
    )

    instructor.neon.create_member.assert_called_with("New Instructor", "new@test.com")
    instructor.neon.patch_member_role.assert_called_with(
        "789", instructor.Role.INSTRUCTOR, True
    )
    assert response.status_code == 200


def test_validate_class_ok(inst_client, mocker):
    m1 = mocker.patch.object(instructor.scheduler, "validate", return_value=[])
    mocker.patch.object(
        instructor, "resolve_id_and_email", return_value=(None, "abc", None)
    )
    rep = inst_client.post(
        "/instructor/validate",
        json={
            "cls_id": "123",
            "sessions": [
                ("2026-01-01", "8:00", 3),
                ("2026-01-02", "14:00", "1"),
            ],
        },
    )
    assert rep.status_code == 200
    assert rep.json == {"valid": True, "errors": []}
    m1.assert_called_with(
        "abc",
        "123",
        [
            (
                safe_parse_datetime("2026-01-01T8:00"),
                safe_parse_datetime("2026-01-01T11:00"),
            ),
            (
                safe_parse_datetime("2026-01-02T14:00"),
                safe_parse_datetime("2026-01-02T15:00"),
            ),
        ],
    )


def test_validate_class_err(inst_client, mocker):
    m1 = mocker.patch.object(
        instructor.scheduler, "validate", return_value=["err1", "err2"]
    )
    mocker.patch.object(
        instructor, "resolve_id_and_email", return_value=(None, "abc", None)
    )
    rep = inst_client.post(
        "/instructor/validate",
        json={
            "cls_id": "123",
            "sessions": [
                ("2026-01-01", "8:00", 3),
            ],
        },
    )
    assert rep.status_code == 200
    assert rep.json == {"valid": False, "errors": ["err1", "err2"]}


def test_resolve_id_and_email_nologin(mocker):
    mocker.patch.object(instructor, "user_email", return_value=None)
    mocker.patch.object(instructor, "user_id", return_value=None)
    email, nid, rep = instructor.resolve_id_and_email(None)
    assert not email
    assert not nid
    assert rep.status_code == 401


def test_resolve_id_and_email_normal(mocker):
    mocker.patch.object(instructor, "user_email", return_value="a@b.com")
    mocker.patch.object(instructor, "user_id", return_value="123")
    assert instructor.resolve_id_and_email(None) == ("a@b.com", "123", None)


def test_resolve_id_and_email_ovr_noadmin(mocker):
    mocker.patch.object(instructor, "user_email", return_value="a@b.com")
    mocker.patch.object(instructor, "user_id", return_value="123")
    mocker.patch.object(instructor, "am_role", return_value=False)
    assert instructor.resolve_id_and_email("c@d.com") == (None, None, mocker.ANY)


def test_resolve_id_and_email_ovr_ok(mocker):
    mocker.patch.object(instructor, "user_email", return_value="a@b.com")
    mocker.patch.object(instructor, "user_id", return_value="123")
    mocker.patch.object(instructor, "am_role", return_value=True)
    m1 = mocker.patch.object(
        instructor.neon,
        "search_members_by_email",
        return_value=[mocker.MagicMock(neon_id="456")],
    )
    assert instructor.resolve_id_and_email("c@d.com") == ("c@d.com", "456", None)
    m1.assert_called_with("c@d.com", fields=[])


def test_instructor_class_update_mark_unavailable(inst_client, mocker):
    """The instructor can mark a not-yet-posted class as unavailable."""
    msched = mocker.MagicMock()
    msched.as_response.return_value = {"event_id": "111", "rejected": True}
    mocker.patch.object(
        instructor.airtable, "respond_class_automation_schedule", return_value=msched
    )

    rep = inst_client.post(
        "/instructor/class/update", json={"eid": "sched-1", "pub": False}
    )

    assert rep.status_code == 200
    assert rep.json == {"event_id": "111", "rejected": True}
    instructor.airtable.respond_class_automation_schedule.assert_called_once_with(
        "sched-1", False
    )


def test_instructor_class_volunteer(inst_client, mocker):
    """Instructors can switch a class between volunteer and paid states."""
    msched = mocker.MagicMock()
    msched.as_response.return_value = "ok"
    mark = mocker.patch.object(
        instructor.airtable, "mark_schedule_volunteer", return_value=msched
    )

    for v in (True, False):
        rep = inst_client.post(
            "/instructor/class/volunteer", json={"eid": "sched-1", "volunteer": v}
        )
        assert rep.status_code == 200

    assert mark.call_args_list == [
        mocker.call("sched-1", True),
        mocker.call("sched-1", False),
    ]


def test_instructor_class_supply_req_confirmed(inst_client, mocker):
    """The missing=False branch marks supplies as confirmed."""
    mcls = mocker.MagicMock(instructor_name="Instructor Name", start_time=d(0))
    mcls.name = "Class Name"

    mocker.patch.object(instructor.airtable, "get_scheduled_class", return_value=mcls)
    msched = mocker.MagicMock()
    msched.as_response.return_value = "Foo"
    mark = mocker.patch.object(
        instructor.airtable, "mark_schedule_supply_request", return_value=msched
    )
    send = mocker.patch.object(instructor.comms, "send_discord_message")

    response = inst_client.post(
        "/instructor/class/supply_req", json={"eid": "class123", "missing": False}
    )

    assert response.status_code == 200
    mark.assert_called_once_with("class123", "Supplies Confirmed")
    send.assert_called_once()


def test_instructor_enroll_disenroll(client, mocker):
    """Instructor disenrollment (enroll=False) hits the Neon role API."""
    from protohaven_api.integrations.models import Role
    from protohaven_api.testing import setup_session

    setup_session(client, [Role.EDUCATION_LEAD])
    mocker.patch.object(instructor.neon, "patch_member_role", return_value={"ok": True})

    rep = client.post("/instructor/enroll", json={"neon_id": "123", "enroll": False})

    assert rep.status_code == 200
    instructor.neon.patch_member_role.assert_called_with(
        "123", instructor.Role.INSTRUCTOR, False
    )


def test_push_class_rejects_validation_errors_without_override(inst_client, mocker):
    """Validation errors block a push unless the instructor opts into an override."""
    mocker.patch.object(
        instructor, "resolve_id_and_email", return_value=(None, "abc", None)
    )
    mocker.patch.object(instructor.scheduler, "validate", return_value=["err1"])
    mocker.patch.object(
        instructor.neon_base, "fetch_account", return_value=mocker.MagicMock()
    )
    push = mocker.patch.object(instructor.scheduler, "push_class_to_schedule")

    rep = inst_client.post(
        "/instructor/push_class",
        json={
            "cls_id": "123",
            "sessions": [("2026-01-05", "18:00", 3)],
        },
    )

    assert rep.status_code == 200
    assert rep.json == {"valid": False, "errors": ["err1"]}
    push.assert_not_called()


def test_push_class_override_alerts_education_leads(inst_client, mocker):
    """A validation override sends a blocking alert to #education-leads."""
    mocker.patch.object(
        instructor, "resolve_id_and_email", return_value=(None, "abc", None)
    )
    mocker.patch.object(instructor.scheduler, "validate", return_value=["err1"])
    mocker.patch.object(
        instructor.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(name="Test Instructor", email="a@b.com"),
    )
    c = mocker.MagicMock()
    c.name = "Class Name"
    c.price = 5
    c.capacity = 6
    mocker.patch.object(instructor.airtable, "get_class_template", return_value=c)
    push = mocker.patch.object(instructor.scheduler, "push_class_to_schedule")
    send = mocker.patch.object(instructor.comms, "send_discord_message")

    rep = inst_client.post(
        "/instructor/push_class",
        json={
            "cls_id": "123",
            "sessions": [("2026-01-05", "18:00", 3)],
            "skip_validation": True,
        },
    )

    assert rep.status_code == 200
    assert rep.json == {"valid": True, "errors": [], "success": True}
    push.assert_called_once()
    assert send.call_args[0][1] == "#education-leads"
    assert send.call_args[1]["blocking"] is True


def test_edu_lead_schedule_returns_pending(lead_client, mocker):
    """The edu lead schedule endpoint returns only proposed, unposted classes."""
    now = datetime.datetime.now(tz=tz)
    future_start = now + datetime.timedelta(days=5)
    future_end = future_start + datetime.timedelta(hours=3)
    past_start = now - datetime.timedelta(days=5)
    past_end = past_start + datetime.timedelta(hours=3)

    posted = mocker.MagicMock()
    posted.event_id = "evt_1"
    past_pending = mocker.MagicMock()
    past_pending.schedule_id = "sched_past"
    past_pending.class_id = "cls_past"
    past_pending.name = "Past Pending Class"
    past_pending.instructor_name = "Test Instructor"
    past_pending.instructor_email = "a@b.com"
    past_pending.instructor_id = "123"
    past_pending.sessions = [(past_start, past_end)]
    past_pending.confirmed = None
    past_pending.supply_state = "OK"
    past_pending.capacity = 6
    past_pending.price = 90
    past_pending.event_id = None

    pending = mocker.MagicMock()
    pending.schedule_id = "sched_1"
    pending.class_id = "cls_1"
    pending.name = "Pending Class"
    pending.instructor_name = "Test Instructor"
    pending.instructor_email = "a@b.com"
    pending.instructor_id = "123"
    pending.sessions = [(future_start, future_end)]
    pending.confirmed = d(0)
    pending.supply_state = "OK"
    pending.capacity = 6
    pending.price = 90
    pending.event_id = None

    mocker.patch.object(
        instructor.airtable,
        "get_class_automation_schedule",
        return_value=[posted, past_pending, pending],
    )

    rep = lead_client.get("/edu_lead/schedule")

    assert rep.status_code == 200
    assert rep.json == [
        {
            "schedule_id": "sched_1",
            "class_id": "cls_1",
            "name": "Pending Class",
            "instructor_name": "Test Instructor",
            "instructor_email": "a@b.com",
            "instructor_id": "123",
            "sessions": [[future_start.isoformat(), future_end.isoformat()]],
            "confirmed": d(0).isoformat(),
            "supply_state": "OK",
            "capacity": 6,
            "price": 90,
        }
    ]


def test_edu_lead_validate_skips_teachability(lead_client, mocker):
    """Edu lead validation skips the instructor-only teachability checks."""
    validate = mocker.patch.object(instructor.scheduler, "validate", return_value=[])

    rep = lead_client.post(
        "/edu_lead/validate",
        json={
            "cls_id": "123",
            "instructor_id": "abc",
            "sessions": [("2026-01-05", "18:00", 3)],
        },
    )

    assert rep.status_code == 200
    assert rep.json == {"valid": True, "errors": []}
    validate.assert_called_once()
    assert validate.call_args[0][:3] == (
        "abc",
        "123",
        [
            (
                safe_parse_datetime("2026-01-05T18:00"),
                safe_parse_datetime("2026-01-05T21:00"),
            )
        ],
    )
    assert validate.call_args[1] == {
        "require_teachable": False,
        "exclude_schedule_id": None,
    }


def test_edu_lead_push_class(lead_client, mocker):
    """Edu lead push creates a proposed schedule row for the selected instructor."""
    mocker.patch.object(instructor.scheduler, "validate", return_value=[])
    mocker.patch.object(
        instructor.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(name="Test Instructor", email="a@b.com"),
    )
    push = mocker.patch.object(instructor.scheduler, "push_class_to_schedule")

    rep = lead_client.post(
        "/edu_lead/push_class",
        json={
            "cls_id": "123",
            "instructor_id": "abc",
            "sessions": [("2026-01-05", "18:00", 3)],
        },
    )

    assert rep.status_code == 200
    assert rep.json == {"valid": True, "errors": [], "success": True}
    push.assert_called_once_with(
        "abc",
        "123",
        [
            (
                safe_parse_datetime("2026-01-05T18:00"),
                safe_parse_datetime("2026-01-05T21:00"),
            )
        ],
    )


def test_edu_lead_update_class(lead_client, mocker):
    """Edu lead update edits a pending Schedule row and excludes it from validation."""
    mocker.patch.object(
        instructor.airtable,
        "get_scheduled_class",
        return_value=mocker.MagicMock(event_id=None),
    )
    validate = mocker.patch.object(instructor.scheduler, "validate", return_value=[])
    acct = mocker.MagicMock()
    acct.name = "Test Instructor"
    acct.email = "a@b.com"
    mocker.patch.object(instructor.neon_base, "fetch_account", return_value=acct)
    update = mocker.patch.object(
        instructor.airtable, "update_class_automation_schedule_from_template"
    )
    mocker.patch.object(instructor, "tznow", return_value=d(0))

    rep = lead_client.post(
        "/edu_lead/update_class",
        json={
            "schedule_id": "sched_1",
            "cls_id": "123",
            "instructor_id": "abc",
            "sessions": [("2026-01-05", "18:00", 3)],
        },
    )

    assert rep.status_code == 200
    assert rep.json == {"valid": True, "errors": [], "success": True}
    assert validate.call_args[0][:3] == (
        "abc",
        "123",
        [
            (
                safe_parse_datetime("2026-01-05T18:00"),
                safe_parse_datetime("2026-01-05T21:00"),
            )
        ],
    )
    assert validate.call_args[1] == {
        "require_teachable": False,
        "exclude_schedule_id": "sched_1",
    }
    update.assert_called_once_with(
        "sched_1",
        "123",
        {
            "Instructor": "Test Instructor",
            "Instructor ID": "abc",
            "Email": "a@b.com",
            "Sessions": safe_parse_datetime("2026-01-05T18:00").isoformat(),
            "Confirmed": d(0).isoformat(),
        },
    )


def test_edu_lead_update_class_validation_error(lead_client, mocker):
    """Edu lead update returns validation errors without writing to Airtable."""
    mocker.patch.object(
        instructor.airtable,
        "get_scheduled_class",
        return_value=mocker.MagicMock(event_id=None),
    )
    mocker.patch.object(instructor.scheduler, "validate", return_value=["err1"])
    mocker.patch.object(
        instructor.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(name="Test Instructor", email="a@b.com"),
    )
    update = mocker.patch.object(
        instructor.airtable, "update_class_automation_schedule_from_template"
    )

    rep = lead_client.post(
        "/edu_lead/update_class",
        json={
            "schedule_id": "sched_1",
            "cls_id": "123",
            "instructor_id": "abc",
            "sessions": [("2026-01-05", "18:00", 3)],
        },
    )

    assert rep.status_code == 200
    assert rep.json == {"valid": False, "errors": ["err1"]}
    update.assert_not_called()


def test_edu_lead_update_class_rejects_posted_class(lead_client, mocker):
    """Edu lead update refuses to edit a class that was already posted."""
    posted = mocker.MagicMock()
    posted.event_id = "evt_1"
    mocker.patch.object(instructor.airtable, "get_scheduled_class", return_value=posted)
    validate = mocker.patch.object(instructor.scheduler, "validate")

    rep = lead_client.post(
        "/edu_lead/update_class",
        json={
            "schedule_id": "sched_1",
            "cls_id": "123",
            "instructor_id": "abc",
            "sessions": [("2026-01-05", "18:00", 3)],
        },
    )

    assert rep.status_code == 409
    assert rep.data == b"Class already posted as #evt_1"
    validate.assert_not_called()


def test_edu_lead_cancel_class(lead_client, mocker):
    """Edu lead cancel marks a pending Schedule row as rejected."""
    pending = mocker.MagicMock()
    pending.event_id = None
    pending.name = "Pending Class"
    mocker.patch.object(
        instructor.airtable, "get_scheduled_class", return_value=pending
    )
    respond = mocker.patch.object(
        instructor.airtable, "respond_class_automation_schedule"
    )

    rep = lead_client.post("/edu_lead/cancel_class", json={"schedule_id": "sched_1"})

    assert rep.status_code == 200
    assert rep.json == {"success": True}
    respond.assert_called_once_with("sched_1", pub=False)


def test_edu_lead_cancel_class_rejects_posted_class(lead_client, mocker):
    """Edu lead cancel refuses to cancel a class that was already posted."""
    posted = mocker.MagicMock()
    posted.event_id = "evt_1"
    mocker.patch.object(instructor.airtable, "get_scheduled_class", return_value=posted)
    respond = mocker.patch.object(
        instructor.airtable, "respond_class_automation_schedule"
    )

    rep = lead_client.post("/edu_lead/cancel_class", json={"schedule_id": "sched_1"})

    assert rep.status_code == 409
    assert rep.data == b"Class already posted as #evt_1"
    respond.assert_not_called()


def test_edu_lead_custom_event_options(lead_client, mocker):
    """Custom event options are fetched from class automation tables."""
    mocker.patch.object(
        instructor.airtable,
        "get_class_areas",
        return_value=[{"id": "area1", "name": "Woodshop"}],
    )
    mocker.patch.object(
        instructor.airtable,
        "get_clearance_codes",
        return_value=[{"id": "cc1", "code": "WOD", "name": "Woodshop"}],
    )
    mocker.patch.object(
        instructor.airtable,
        "get_class_levels",
        return_value=["Beginner Skills", "Intermediate"],
    )

    rep = lead_client.get("/edu_lead/custom_event_options")
    assert rep.status_code == 200
    assert rep.json == {
        "areas": [{"id": "area1", "name": "Woodshop"}],
        "clearance_codes": [{"id": "cc1", "code": "WOD", "name": "Woodshop"}],
        "levels": ["Beginner Skills", "Intermediate"],
    }


def test_edu_lead_custom_event_rejects_missing_fields(lead_client, mocker):
    """Custom event parsing errors are returned before validation runs."""
    insert = mocker.patch.object(instructor.airtable, "append_custom_event_to_schedule")

    rep = lead_client.post(
        "/edu_lead/custom_event",
        json={
            "start": "2099-01-01T18:00",
            "hours": 3,
            "capacity": 6,
            "instructor_id": "abc",
        },
    )

    assert rep.status_code == 400
    assert rep.data == b"`name` required in JSON body"
    insert.assert_not_called()


def test_edu_lead_custom_event_validation_error(lead_client, mocker):
    """Custom events return validation errors without inserting a Schedule row."""
    mocker.patch.object(
        instructor.scheduler,
        "validate_custom_event",
        return_value=["Start time is in the past"],
    )
    insert = mocker.patch.object(instructor.airtable, "append_custom_event_to_schedule")

    rep = lead_client.post(
        "/edu_lead/custom_event",
        json={
            "name": "Custom Event",
            "start": "2099-01-01T18:00",
            "hours": 3,
            "capacity": 6,
            "instructor_id": "abc",
        },
    )

    assert rep.status_code == 200
    assert rep.json == {"valid": False, "errors": ["Start time is in the past"]}
    insert.assert_not_called()


def test_edu_lead_custom_event_creates_schedule_row(lead_client, mocker):
    """A valid custom event is inserted directly into the Schedule table."""
    mocker.patch.object(instructor.scheduler, "validate_custom_event", return_value=[])
    acct = mocker.MagicMock()
    acct.name = "Test Instructor"
    acct.email = "a@b.com"
    mocker.patch.object(instructor.neon_base, "fetch_account", return_value=acct)
    insert = mocker.patch.object(
        instructor.airtable, "append_custom_event_to_schedule", return_value=(200, None)
    )

    rep = lead_client.post(
        "/edu_lead/custom_event",
        json={
            "name": "Custom Event",
            "start": "2099-01-01T18:00",
            "hours": 3,
            "capacity": 6,
            "price": 25,
            "supply_cost": 5,
            "published": False,
            "instructor_id": "abc",
            "areas": "Woodshop",
            "clearances": "SBL",
        },
    )

    assert rep.status_code == 200
    assert rep.json == {"valid": True, "errors": [], "success": True}
    assert insert.call_args[0][0]["Name"] == "Custom Event"
    assert insert.call_args[0][0]["Instructor"] == "Test Instructor"
    assert insert.call_args[0][0]["Email"] == "a@b.com"
    assert insert.call_args[0][0]["published"] is False


def test_edu_lead_force_schedule(lead_client, mocker):
    """Force scheduling a pending class posts it immediately and sends alerts."""
    event = mocker.MagicMock()
    event.event_id = None
    event.instructor_email = "a@b.com"
    event.published = None
    mocker.patch.object(instructor.airtable, "get_scheduled_class", return_value=event)
    cmd = mocker.MagicMock()
    mocker.patch.object(instructor, "ClassesCommands", return_value=cmd)

    rep = lead_client.post("/edu_lead/force_schedule", json={"schedule_id": "sched_1"})

    assert rep.status_code == 200
    assert rep.json == {"success": True, "event_id": event.event_id}
    cmd.schedule_event.assert_called_once_with(
        event,
        publish=True,
        registration=True,
        reserve=True,
        apply=True,
    )
    cmd.send_class_scheduled_alerts.assert_called_once_with({"a@b.com": [event]})


def test_edu_lead_run_post_classes(lead_client, mocker):
    """The Cronicle kickoff endpoint starts the configured post_classes event."""
    mocker.patch.object(
        instructor,
        "get_config",
        side_effect=lambda key: {
            "cronicle/base_url": "https://cron.example",
            "cronicle/api_key": "key",  # pragma: allowlist secret
            "cronicle/post_classes_event_id": "evt_post_classes",
        }[key],
    )
    client_cls = mocker.patch.object(instructor, "CronicleClient")
    client = client_cls.return_value
    client.base_url = "https://cron.example"
    client.run_event.return_value = ["j1"]

    rep = lead_client.post("/edu_lead/post_classes", json={})

    assert rep.status_code == 200
    assert rep.json == {
        "success": True,
        "job_ids": ["j1"],
        "job_links": ["https://cron.example/#JobDetails?id=j1"],
    }
    client.run_event.assert_called_once_with("evt_post_classes", None, {})


def test_instructor_wiki_docs_from_session(mocker, inst_client):
    """Instructors can fetch the wiki doc state for their own clearances."""
    mocker.patch.object(
        instructor.instructor_docs,
        "build_instructor_doc_state",
        return_value={"total_issues": 1, "issues": []},
    )
    response = inst_client.get("/instructor/wiki_docs")
    assert response.status_code == 200
    assert response.json == {"total_issues": 1, "issues": []}
    instructor.instructor_docs.build_instructor_doc_state.assert_called_once_with(
        "foo@bar.com"
    )


def test_instructor_wiki_docs_impersonation(mocker, inst_client):
    """Admins and leads may ask for another instructor's wiki doc state"""
    rbac.set_rbac(True)
    mocker.patch.object(rbac, "get_roles", return_value=[rbac.Role.INSTRUCTOR["name"]])
    mocker.patch.object(
        instructor.instructor_docs, "build_instructor_doc_state", return_value={}
    )

    response = inst_client.get("/instructor/wiki_docs?email=other@b.com")
    assert response.status == "401 UNAUTHORIZED"

    response = inst_client.get("/instructor/wiki_docs?email=foo@bar.com")
    assert response.status == "200 OK"

    mocker.patch.object(rbac, "get_roles", return_value=[rbac.Role.STAFF["name"]])
    response = inst_client.get("/instructor/wiki_docs?email=other@b.com")
    assert response.status == "200 OK"
    instructor.instructor_docs.build_instructor_doc_state.assert_called_with(
        "other@b.com"
    )


def test_instructor_wiki_docs_requires_login(client):
    """Logged out requests are rejected"""
    assert client.get("/instructor/wiki_docs").status_code in (401, 302)


def _log_form_class(
    mocker,
    schedule_id="rec1",
    name="Woodworking Basics",
    event_id="EVT1",
    email="foo@bar.com",
    start=None,
    volunteer=True,
    clearances=None,
):
    """Build a fake ScheduledClass for log form tests"""
    start = start or d(-1, 10)
    end = start + datetime.timedelta(hours=3)
    c = mocker.MagicMock(
        schedule_id=schedule_id,
        event_id=event_id,
        instructor_email=email,
        instructor_id="999",
        sessions=[(start, end)],
        start_time=start,
        end_time=end,
        volunteer=volunteer,
        clearances=clearances if clearances is not None else ["SBL"],
    )
    c.name = name
    c.prefill_form.return_value = "https://forms.example/prefill"
    return c


LOG_FORM_OPTIONS = {
    "hours": ["0", "3"],
    "session_types": ["Nope, just a single session class"],
    "tool_areas": [
        {
            "area": "Welding",
            "options": [
                {
                    "value": "Welding - TWD: TIG Welder",
                    "code": "TWD",
                    "name": "TIG Welder",
                }
            ],
        }
    ],
    "feedback": [
        {
            "key": "confidence",
            "prompt": "How confident were participants?",
            "options": ["1", "2", "3", "4", "5"],
            "labels": {"1": "Not Confident", "5": "Very Confident"},
        }
    ],
}


def test_instructor_log_form(mocker, inst_client):
    """The log tab gets classes, options and instructor details, but no Neon ID"""
    mocker.patch.object(
        instructor,
        "get_dashboard_schedule_sorted",
        return_value=[_log_form_class(mocker)],
    )
    mocker.patch.object(
        instructor,
        "_submissions_by_event",
        return_value={"EVT1": [d(-1, 12)]},
    )
    mocker.patch.object(
        instructor.instructor_log, "form_options", return_value=LOG_FORM_OPTIONS
    )

    mocker.patch.object(
        instructor.airtable,
        "tool_options_for_clearances",
        return_value=["Welding - TWD: TIG Welder"],
    )

    response = inst_client.get("/instructor/log_form")
    assert response.status_code == 200
    rep = response.json
    assert rep["instructor"] == {"name": "First Last", "email": "foo@bar.com"}
    assert rep["fallback_url"].endswith("/viewform")
    assert rep["hours"] == LOG_FORM_OPTIONS["hours"]
    assert rep["tool_areas"] == LOG_FORM_OPTIONS["tool_areas"]
    assert rep["feedback"] == LOG_FORM_OPTIONS["feedback"]

    (cls,) = rep["classes"]  # pylint: disable=unbalanced-tuple-unpacking
    assert cls["schedule_id"] == "rec1"
    assert cls["name"] == "Woodworking Basics"
    # Clearances are sent as the Google Form checkbox labels they tick, so the
    # UI doesn't have to match them itself
    assert cls["tools"] == ["Welding - TWD: TIG Welder"]
    assert cls["volunteer"] is True
    assert cls["sessions"] == [
        {
            "start": d(-1, 10).isoformat(),
            "end": (d(-1, 10) + datetime.timedelta(hours=3)).isoformat(),
            "hours": 3.0,
        }
    ]
    assert cls["logged"] == [d(-1, 12).isoformat()]
    assert cls["prefill"] == "https://forms.example/prefill"
    # The internal Neon event ID shouldn't be exposed to instructors
    assert "event_id" not in cls
    assert "EVT1" not in json.dumps(rep)


def test_instructor_log_form_submissions_unavailable(mocker, inst_client):
    """The tab still loads when the submissions sheet can't be read"""
    mocker.patch.object(
        instructor,
        "get_dashboard_schedule_sorted",
        return_value=[_log_form_class(mocker)],
    )
    mocker.patch.object(
        instructor, "_submissions_by_event", side_effect=RuntimeError("no token.json")
    )
    mocker.patch.object(
        instructor.instructor_log, "form_options", return_value=LOG_FORM_OPTIONS
    )
    response = inst_client.get("/instructor/log_form")
    assert response.status_code == 200
    assert len(response.json["classes"]) == 1
    assert response.json["classes"][0]["logged"] == []


def test_instructor_log_form_skips_unposted_and_future_classes(mocker, inst_client):
    """Only classes that have run and were posted to Eventbrite can be logged"""
    mocker.patch.object(
        instructor,
        "get_dashboard_schedule_sorted",
        return_value=[
            _log_form_class(mocker, schedule_id="unposted", event_id=None),
            _log_form_class(
                mocker,
                schedule_id="future",
                start=instructor.tznow() + datetime.timedelta(days=1),
            ),
            _log_form_class(mocker, schedule_id="ok", event_id="EVT2"),
        ],
    )
    mocker.patch.object(instructor, "_submissions_by_event", return_value={})
    mocker.patch.object(
        instructor.instructor_log, "form_options", return_value=LOG_FORM_OPTIONS
    )
    rep = inst_client.get("/instructor/log_form").json
    assert [c["schedule_id"] for c in rep["classes"]] == ["ok"]


def test_instructor_log_form_includes_requested_class(mocker, inst_client):
    """A class named by `schedule_id` is listed even outside the log window

    The Classes tab offers Submit Log for every class with an Eventbrite event,
    including ones too old (or not yet run) for the usual log window, so the
    form can preselect whichever the instructor picked.
    """
    mocker.patch.object(
        instructor,
        "get_dashboard_schedule_sorted",
        return_value=[_log_form_class(mocker, schedule_id="recent")],
    )
    mocker.patch.object(
        instructor.airtable,
        "get_scheduled_class",
        return_value=_log_form_class(
            mocker, schedule_id="ancient", start=d(-90, 10), event_id="EVT2"
        ),
    )
    mocker.patch.object(instructor, "_submissions_by_event", return_value={})
    mocker.patch.object(
        instructor.instructor_log, "form_options", return_value=LOG_FORM_OPTIONS
    )
    mocker.patch.object(
        instructor.airtable,
        "tool_options_for_clearances",
        return_value=[],
    )

    rep = inst_client.get("/instructor/log_form?schedule_id=ancient").json
    assert [c["schedule_id"] for c in rep["classes"]] == ["recent", "ancient"]

    # Classes the caller doesn't own aren't added
    mocker.patch.object(
        instructor.airtable,
        "get_scheduled_class",
        return_value=_log_form_class(
            mocker, schedule_id="theirs", email="who@else.com"
        ),
    )
    rep = inst_client.get("/instructor/log_form?schedule_id=theirs").json
    assert [c["schedule_id"] for c in rep["classes"]] == ["recent"]


def test_instructor_log_student_lookup(mocker, inst_client):
    """Student emails can be vetted against Neon before submitting a log"""
    mocker.patch.object(
        instructor.instructor_log,
        "lookup_student",
        return_value={"email": "s@example.com", "found": True, "name": "Student"},
    )
    response = inst_client.get("/instructor/log_form/student?email=s@example.com")
    assert response.status_code == 200
    assert response.json["name"] == "Student"
    assert inst_client.get("/instructor/log_form/student").status_code == 400


def test_submit_instructor_log(mocker, inst_client):
    """Submissions resolve the Neon event ID server-side and forward to Google"""
    mocker.patch.object(
        instructor.airtable,
        "get_scheduled_class",
        return_value=_log_form_class(mocker, schedule_id="rec1", event_id="EVT1"),
    )
    submit = mocker.patch.object(
        instructor.instructor_log,
        "submit_log",
        return_value={"success": True, "warnings": []},
    )
    response = inst_client.post(
        "/instructor/log_form",
        json={
            "schedule_id": "rec1",
            "class_name": "Woodworking Basics",
            "date": "2025-01-05",
            "hours": 3,
        },
    )
    assert response.status_code == 200
    assert response.json == {"success": True, "warnings": []}
    args = submit.call_args.args
    assert args[0]["class_name"] == "Woodworking Basics"
    assert args[1] == "First Last"
    assert args[2] == "foo@bar.com"
    assert args[3] == "EVT1"


def test_instructor_log_attendees(mocker, inst_client):
    """Attendees are looked up by schedule ID with Neon vetting, no event ID needed"""
    mocker.patch.object(
        instructor.airtable,
        "get_scheduled_class",
        return_value=_log_form_class(mocker, schedule_id="rec1", event_id="EVT1"),
    )
    attendee = mocker.MagicMock(
        email="s@example.com",
        user_id=1,
        fname="Stu",
        valid=True,
        registration_status="SUCCEEDED",
        registration_date="2025-01-01",
    )
    attendee.name = "Stu Dent"
    mocker.patch.object(instructor.eauto, "fetch_attendees", return_value=[attendee])
    mocker.patch.object(
        instructor.neon,
        "cached_get",
        return_value={
            "1": mocker.MagicMock(account_current_membership_status="Active")
        },
    )
    response = inst_client.get("/instructor/log_form/attendees?schedule_id=rec1")
    assert response.status_code == 200
    (rep,) = response.json
    assert rep["email"] == "s@example.com"
    assert rep["name"] == "Stu Dent"
    assert rep["membership_status"] == "active"

    # Unposted classes have no attendees to fetch
    mocker.patch.object(
        instructor.airtable,
        "get_scheduled_class",
        return_value=_log_form_class(mocker, event_id=None),
    )
    assert inst_client.get("/instructor/log_form/attendees?schedule_id=rec1").json == []

    assert inst_client.get("/instructor/log_form/attendees").status_code == 400


def test_instructor_log_attendees_other_class(mocker, inst_client):
    """Instructors can't read attendees of someone else's class"""
    mocker.patch.object(
        instructor.airtable,
        "get_scheduled_class",
        return_value=_log_form_class(mocker, email="other@bar.com"),
    )
    response = inst_client.get("/instructor/log_form/attendees?schedule_id=rec1")
    assert response.status_code == 403


def test_submit_instructor_log_without_class(mocker, inst_client):
    """Private instruction / ad-hoc logs have no scheduled class or event ID"""
    submit = mocker.patch.object(
        instructor.instructor_log,
        "submit_log",
        return_value={"success": True, "warnings": []},
    )
    response = inst_client.post(
        "/instructor/log_form",
        json={"class_name": "Private Instruction", "date": "2025-01-05", "hours": 1},
    )
    assert response.status_code == 200
    assert submit.call_args.args[3] is None


def test_submit_instructor_log_other_class(mocker, inst_client):
    """Instructors can't log hours against someone else's class"""
    mocker.patch.object(
        instructor.airtable,
        "get_scheduled_class",
        return_value=_log_form_class(mocker, email="other@bar.com"),
    )
    response = inst_client.post("/instructor/log_form", json={"schedule_id": "rec1"})
    assert response.status_code == 403


def test_submit_instructor_log_missing_class(mocker, inst_client):
    """Unknown schedule IDs are rejected"""
    mocker.patch.object(
        instructor.airtable, "get_scheduled_class", side_effect=RuntimeError("nope")
    )
    response = inst_client.post("/instructor/log_form", json={"schedule_id": "rec1"})
    assert response.status_code == 404


def test_submit_instructor_log_invalid(mocker, inst_client):
    """Validation errors and Google Form failures are reported to the UI"""
    mocker.patch.object(
        instructor.instructor_log,
        "submit_log",
        side_effect=instructor.instructor_log.InvalidSubmission(
            "Class name is required"
        ),
    )
    response = inst_client.post("/instructor/log_form", json={})
    assert response.status_code == 400
    assert "Class name is required" in response.data.decode("utf8")

    mocker.patch.object(
        instructor.instructor_log, "submit_log", side_effect=RuntimeError("google down")
    )
    response = inst_client.post("/instructor/log_form", json={})
    assert response.status_code == 500
    assert "google down" in response.data.decode("utf8")
