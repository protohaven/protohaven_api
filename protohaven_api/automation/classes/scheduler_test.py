"""Test operation of linear solver for class scheduling"""

# pylint: skip-file

import datetime

from protohaven_api.automation.classes import scheduler as s
from protohaven_api.config import safe_parse_datetime, tz, tznow
from protohaven_api.testing import MatchStr, d, t


def test_push_class_to_schedule(mocker):
    mocker.patch.object(
        s.airtable, "append_classes_to_schedule", return_value=(200, None)
    )
    mock_account = mocker.MagicMock()
    mock_account.name = "Test Instructor"
    mock_account.email = "a@b.com"
    mocker.patch.object(
        s.neon_base,
        "fetch_account",
        return_value=mock_account,
    )
    now = tznow()
    mocker.patch.object(s, "tznow", return_value=now)
    s.push_class_to_schedule("1234", "20", [(d(0, 15), d(0, 18)), (d(1, 15), d(1, 18))])
    s.airtable.append_classes_to_schedule.assert_called_with(
        [
            {
                "Instructor": "Test Instructor",
                "Instructor ID": "1234",
                "Email": "a@b.com",
                "Sessions": f"{d(0,15).isoformat()},{d(1,15).isoformat()}",
                s.airtable.CLASS_TEMPLATE_REF_KEY: ["20"],
                "Confirmed": now.isoformat(),
            }
        ]
    )


def test_gen_class_and_area_stats_exclusions(mocker):
    """Verify that exclusions account for the time before and after a run of a class
    that should be avoided when schedling new classes"""
    mocker.patch.object(s, "get_config", return_value=7)  # Exclusion range in days
    mocker.patch.object(
        s.airtable,
        "get_class_automation_schedule",
        return_value=[
            mocker.MagicMock(
                sessions=[(d(60, 18), d(60, 21))],
                class_id="r1",
                clearances=["C1"],
                hours=3,
                period=datetime.timedelta(days=30),
                name="Class1",
                areas=["Area1"],
                instructor_name="Foo",
            ),
            mocker.MagicMock(
                sessions=[(d(30, 18), d(30, 21))],
                class_id="r1",
                clearances=["C1"],
                hours=3,
                period=datetime.timedelta(days=30),
                name="Class1",
                areas=["Area1"],
                instructor_name="Foo",
            ),
        ],
    )
    mocker.patch.object(
        s,
        "get_reserved_area_occupancy",
        return_value={
            "Area1": [(d(4), d(6), d(5), "member reserved")],
        },
    )
    env = s.gen_class_and_area_stats(d(20), d(70))
    assert [
        tuple([d.strftime("%Y-%m-%dT%H") for d in (dd.start, dd.end, dd.main_date)])
        for dd in env.exclusions["r1"]
    ] == [
        ("2025-02-01T06", "2025-04-01T06", "2025-03-02T18"),
        ("2025-01-02T06", "2025-03-02T06", "2025-01-31T18"),
    ]
    assert [
        tuple([d.strftime("%Y-%m-%dT%H") for d in (dd.start, dd.end, dd.main_date)])
        for dd in env.clearance_exclusions["C1"]
    ] == [
        ("2025-02-24T06", "2025-03-09T06", "2025-03-02T18"),
        ("2025-01-25T06", "2025-02-07T06", "2025-01-31T18"),
    ]


def test_gen_class_and_area_stats_excludes_schedule_id(mocker):
    """A class being edited is not counted against itself during validation."""
    mocker.patch.object(s, "get_config", return_value=7)
    kept = mocker.MagicMock(
        schedule_id="kept",
        sessions=[(d(60, 18), d(60, 21))],
        class_id="r1",
        clearances=["C1"],
        hours=3,
        period=datetime.timedelta(days=30),
        name="Class1",
        areas=["Area1"],
        instructor_name="Foo",
    )
    skipped = mocker.MagicMock(
        schedule_id="skip",
        sessions=[(d(30, 18), d(30, 21))],
        class_id="r1",
        clearances=["C1"],
        hours=3,
        period=datetime.timedelta(days=30),
        name="Class1",
        areas=["Area1"],
        instructor_name="Foo",
    )
    mocker.patch.object(
        s.airtable,
        "get_class_automation_schedule",
        return_value=[kept, skipped],
    )
    mocker.patch.object(s, "get_reserved_area_occupancy", return_value={})

    env = s.gen_class_and_area_stats(d(20), d(70), exclude_schedule_id="skip")
    assert [dd.main_date for dd in env.exclusions["r1"]] == [d(60, 18)]


def test_validate_custom_event_skips_template_and_teachability_checks(mocker):
    """Custom events reuse the normal session validation without Class Templates."""
    from protohaven_api.automation.classes import validation as val

    inst_id = "abc"
    c = mocker.MagicMock()
    c.approved = False
    c.schedulable = False
    c.days = 1
    c.approved_instructors = []
    c.hours = [3]
    c.areas = []
    c.class_id = "custom:Demo"

    mocker.patch.object(
        s, "gen_class_and_area_stats", return_value=val.ClassAreaEnv.with_defaults()
    )
    mocker.patch.object(val, "tznow", return_value=d(0, 12))

    errors = s.validate_custom_event(inst_id, c, [(d(5, 10), d(5, 13))])

    assert errors == []


def test_get_reserved_area_occupancy(mocker):
    """Test that reservations are correctly grouped by area"""
    mock_records = [
        {"fields": {"BookedResourceId": "123", "Name (from Shop Area)": ["Laser"]}},
        {"fields": {"BookedResourceId": "456", "Name (from Shop Area)": ["Wood"]}},
    ]
    mock_reservations = {
        "reservations": [
            {
                "resourceId": "123",
                "bufferedStartDate": d(0, 16).isoformat(),
                "bufferedEndDate": d(0, 19).isoformat(),
                "resourceName": "Laser Cutter",
                "firstName": "Test",
                "lastName": "User",
                "referenceNumber": 789,
            }
        ]
    }

    mocker.patch.object(s, "get_all_records", return_value=mock_records)
    mocker.patch.object(s.booked, "get_reservations", return_value=mock_reservations)

    got = s.get_reserved_area_occupancy(d(0), d(1))

    assert "Laser" in got
    assert len(got["Laser"]) == 1
    assert got["Laser"][0][2] == (
        "Laser Cutter reservation by Test User, "
        "https://reserve.protohaven.org/Web/reservation/?rn=789"
    )
    assert "Wood" not in got


def test_validate_sessions_more_than_10_days_apart(mocker):
    """Sessions spaced more than 10 days apart fail scheduling validation."""
    from protohaven_api.automation.classes import validation as val

    inst_id = "abc"
    cls_id = "20"
    c = mocker.MagicMock()
    c.approved = True
    c.schedulable = True
    c.days = 2
    c.approved_instructors = [inst_id]
    c.hours = [3, 3]
    c.areas = []
    c.class_id = cls_id

    mocker.patch.object(s.airtable, "get_class_template", return_value=c)
    mocker.patch.object(
        s, "gen_class_and_area_stats", return_value=val.ClassAreaEnv.with_defaults()
    )
    mocker.patch.object(val, "tznow", return_value=d(0, 12))

    sessions = [(d(5, 10), d(5, 13)), (d(16, 10), d(16, 13))]
    errors = s.validate(inst_id, cls_id, sessions)

    assert len(errors) == 1
    assert "More than 10 days between sessions" in errors[0]


def test_validate_skips_teachability_checks_for_admins(mocker):
    """Admin validation can schedule class templates regardless of instructor
    schedulability flags."""
    from protohaven_api.automation.classes import validation as val

    inst_id = "admin-selected-instructor"
    cls_id = "20"
    c = mocker.MagicMock()
    c.approved = False
    c.schedulable = False
    c.days = 1
    c.approved_instructors = []
    c.hours = [3]
    c.areas = []
    c.class_id = cls_id

    mocker.patch.object(s.airtable, "get_class_template", return_value=c)
    mocker.patch.object(
        s, "gen_class_and_area_stats", return_value=val.ClassAreaEnv.with_defaults()
    )
    mocker.patch.object(val, "tznow", return_value=d(0, 12))

    errors = s.validate(
        inst_id, cls_id, [(d(5, 10), d(5, 13))], require_teachable=False
    )

    assert errors == []
