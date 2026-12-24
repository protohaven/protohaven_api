"""Tests for the instructor log Google Form wrapper"""

# pylint: disable=unused-argument

from types import SimpleNamespace

import pytest

from protohaven_api.automation.classes import instructor_log as il
from protohaven_api.integrations import airtable

FORM_VALUES = {
    "volunteer_yes": "Yes, please donate my time.",
    "single_session": "Nope, just a single session class",
    "multi_session_continue": "No, we're not done yet",
    "multi_session_wrapup": "Yes, this was the wrap-up session",
}


@pytest.fixture(name="cfg")
def fixture_cfg(mocker):
    """Patch config lookups used by the instructor_log module"""
    mocker.patch.object(
        il,
        "get_config",
        side_effect=lambda path, *a, **kw: {
            "forms/instructor_log/base_url": "https://forms.example/viewform",
            "forms/instructor_log/values": FORM_VALUES,
        }[path],
    )


TOOL_AREAS = [
    {
        "area": "General Wood",
        "options": [
            {
                "value": "General Wood - MTR: Miter Saw",
                "code": "MTR",
                "name": "Miter Saw",
            }
        ],
    },
    {
        "area": "Welding",
        "options": [
            {"value": "Welding - MWD: MIG Welder", "code": "MWD", "name": "MIG Welder"},
            {"value": "Welding - TWD: TIG Welder", "code": "TWD", "name": "TIG Welder"},
        ],
    },
]


def test_form_options(cfg, mocker):
    """Form options include hours, session types and feedback scales; tool
    clearances come from the Class Automation > Clearance Codes table via
    Airtable, not from a hardcoded list"""
    getter = mocker.patch.object(
        airtable, "get_instructor_log_tool_areas", return_value=TOOL_AREAS
    )
    got = il.form_options()
    assert getter.call_count == 1
    assert got["hours"] == list(il.HOURS)
    assert got["hours"][0] == "0"
    assert got["hours"][-1] == "8"
    assert "2.5" in got["hours"]
    assert got["session_types"] == [
        "Nope, just a single session class",
        "No, we're not done yet",
        "Yes, this was the wrap-up session",
    ]
    assert got["session_type_defaults"] == {
        "single": "Nope, just a single session class",
        "continue": "No, we're not done yet",
        "wrapup": "Yes, this was the wrap-up session",
    }
    assert [f["key"] for f in got["feedback"]] == ["confidence", "materials", "overall"]
    confidence = got["feedback"][0]
    assert confidence["prompt"] == (
        "At the end of the class, how confident do you think participants "
        "were with the tool(s) or techniques taught?"
    )
    assert confidence["options"] == ["1", "2", "3", "4", "5"]
    # Every rating is worded, so an instructor never has to guess what a
    # bare "3" means
    assert confidence["labels"]["1"] == "Not Confident"
    assert confidence["labels"]["3"] == "Neither confident nor unconfident"
    assert confidence["labels"]["5"] == "Very Confident"
    assert got["feedback"][2]["labels"]["5"] == "Excellent"
    assert got["tool_areas"] == TOOL_AREAS


def test_feedback_scales_word_every_rating():
    """Each scale words every rating the form offers, ends first

    The Google Form only names the ends of its scales, and the UI falls back
    to "3 of 5" when a rating has no wording, so keep the wording complete.
    """
    ends = {
        "confidence": ("Not Confident", "Very Confident"),
        "materials": ("Poor", "Excellent"),
        "overall": ("Poor", "Excellent"),
    }
    for key, spec in il.FEEDBACK_SCALES.items():
        assert list(spec["labels"]) == list(il.FEEDBACK_RATINGS), key
        assert (spec["labels"]["1"], spec["labels"]["5"]) == ends[key], key
        assert spec["labels"]["3"], key


def test_form_options_reports_table_errors(cfg, mocker):
    """Airtable failures propagate so the UI can fall back to the old form"""
    mocker.patch.object(
        airtable, "get_instructor_log_tool_areas", side_effect=RuntimeError("no db")
    )
    with pytest.raises(RuntimeError):
        il.form_options()


def test_lookup_student_found(mocker):
    """Student lookups report the Neon account name, status and roles"""
    mocker.patch.object(
        il.neon,
        "cached_get",
        return_value={
            "1": SimpleNamespace(
                name="Jane Doe",
                account_current_membership_status="Active",
                roles=[{"name": "Instructor"}],
            )
        },
    )
    got = il.lookup_student(" Jane.Doe@example.com ")
    assert got == {
        "query": "Jane.Doe@example.com",
        "is_email": True,
        "email": "jane.doe@example.com",
        "found": True,
        "name": "Jane Doe",
        "membership_status": "active",
        "roles": ["Instructor"],
    }


def test_lookup_student_not_found(mocker):
    """Unknown emails are reported as not found, not as an error"""
    mocker.patch.object(il.neon, "cached_get", return_value={})
    mocker.patch.object(il.neon, "cached_find_account_matches", return_value=[])
    got = il.lookup_student("nobody@example.com")
    assert got["found"] is False
    assert got["membership_status"] == "guest"
    assert got["suggestions"] == []


def test_lookup_student_suggestions(mocker):
    """Mistyped emails come back with close matches from the account cache"""
    mocker.patch.object(il.neon, "cached_get", return_value={})
    mocker.patch.object(
        il.neon,
        "cached_find_account_matches",
        return_value=[
            {"email": "jane.doe@example.com", "name": "Jane Doe", "score": 96}
        ],
    )
    got = il.lookup_student("jane.doe@exmple.com")
    assert got["found"] is False
    assert got["suggestions"] == [
        {"email": "jane.doe@example.com", "name": "Jane Doe", "score": 96}
    ]
    # pylint: disable-next=no-member
    il.neon.cached_find_account_matches.assert_called_with(
        "jane.doe@exmple.com", top_n=5
    )


def test_lookup_student_by_name(mocker):
    """Anything that isn't an email is searched against cached account names"""
    matches = [{"email": "jane.doe@example.com", "name": "Jane Doe", "score": 88}]
    finder = mocker.patch.object(
        il.neon, "cached_find_account_matches", return_value=matches
    )
    got = il.lookup_student("Jane D")
    assert got == {
        "query": "Jane D",
        "is_email": False,
        "email": None,
        "found": False,
        "name": None,
        "membership_status": None,
        "roles": [],
        "suggestions": matches,
    }
    finder.assert_called_with("Jane D", top_n=5)


def test_lookup_student_suggestion_failure(mocker):
    """Unavailable suggestions never break a student lookup"""
    mocker.patch.object(il.neon, "cached_get", return_value={})
    mocker.patch.object(
        il.neon, "cached_find_account_matches", side_effect=RuntimeError("cache down")
    )
    assert il.lookup_student("nobody@example.com")["suggestions"] == []
    assert il.lookup_student("Jane")["suggestions"] == []


def test_lookup_student_neon_failure(mocker):
    """Neon errors degrade to 'not found' rather than failing the lookup"""
    mocker.patch.object(il.neon, "cached_find_account_matches", return_value=[])
    mocker.patch.object(il.neon, "cached_get", side_effect=RuntimeError("boom"))
    got = il.lookup_student("foo@example.com")
    assert got["found"] is False
    assert got["membership_status"] == "guest"


def _data(**kwargs):
    data = {
        "class_name": "Woodworking Basics",
        "date": "2025-01-05",
        "hours": 3,
        "session_type": "Nope, just a single session class",
        "pass_emails": ["student@example.com"],
        "fail_emails": [],
        "all_passed_confirmed": True,
    }
    data.update(kwargs)
    return data


def test_build_form_data(cfg, mocker):
    """A complete submission is mapped onto the Google Form's fields"""
    mocker.patch.object(
        airtable, "get_instructor_log_tool_areas", return_value=TOOL_AREAS
    )
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    got, warnings = il.build_form_data(
        _data(
            volunteer=True,
            fail_emails=["bob@example.com"],
            tools=["Welding - TWD: TIG Welder", "Not a real tool"],
            feedback={
                "confidence": 4,
                "materials": "5",
                "overall": None,
                "comments": " Fun ",
            },
        ),
        "Jane Doe",
        "jane@example.com",
        "EVENT1",
    )
    assert not warnings
    assert got == {
        "email": "jane@example.com",
        "instructor": "Jane Doe",
        "date_year": "2025",
        "date_month": "1",
        "date_day": "5",
        "hours": "3",
        "class_name": "Woodworking Basics",
        "session_type": "Nope, just a single session class",
        "pass_emails": "student@example.com",
        "fail_emails": "bob@example.com",
        "event_id": "EVENT1",
        "tool_codes": ["Welding - TWD: TIG Welder"],
        "volunteer": "Yes, please donate my time.",
        "confidence": "4",
        "materials": "5",
        "feedback_comments": "Fun",
    }


def test_build_form_data_defaults(cfg, mocker):
    """Empty student lists submit N/A and the event ID defaults when the class
    isn't a scheduled one"""
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    got, _ = il.build_form_data(
        _data(pass_emails=[], hours=2.5, session_type=""),
        "Jane Doe",
        "jane@example.com",
    )
    assert got["pass_emails"] == "N/A"
    assert got["fail_emails"] == "N/A"
    assert got["hours"] == "2.5"
    assert got["session_type"] == "Nope, just a single session class"
    assert got["event_id"] == "UNKNOWN"
    assert "volunteer" not in got
    assert got["tool_codes"] is None


@pytest.mark.parametrize(
    "kwargs,match",
    [
        ({"class_name": ""}, "Class name is required"),
        ({"date": "01/05/2025"}, "YYYY-MM-DD"),
        ({"date": "2025-13-40"}, "not a real date"),
        ({"hours": "three"}, "must be a number"),
        ({"hours": 2.7}, "must be in half-hour steps"),
        ({"hours": 9}, "must be in half-hour steps"),
        ({"session_type": "bogus"}, "Unknown session type"),
        ({"pass_emails": ["not-an-email"]}, "invalid email address"),
        (
            {"pass_emails": ["a@b.com"], "fail_emails": ["a@b.com"]},
            "both pass and fail",
        ),
        ({"feedback": {"confidence": 9}}, "Invalid feedback rating"),
        (
            {"all_passed_confirmed": False},
            "confirm that all students passed",
        ),
        (
            {"all_passed_confirmed": None},
            "confirm that all students passed",
        ),
    ],
)
def test_build_form_data_validation(cfg, mocker, kwargs, match):
    """Malformed submissions are rejected with a useful message"""
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    with pytest.raises(il.InvalidSubmission, match=match):
        il.build_form_data(_data(**kwargs), "Jane Doe", "jane@example.com")


def test_build_form_data_all_passed_confirmation_only_when_all_pass(cfg, mocker):
    """'Everyone passed' needs confirmation, but a failed student or no
    students at all doesn't"""
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    # Someone did not pass - no confirmation needed
    got, _ = il.build_form_data(
        _data(all_passed_confirmed=False, fail_emails=["bob@example.com"]),
        "Jane Doe",
        "jane@example.com",
    )
    assert got["fail_emails"] == "bob@example.com"
    # No students listed at all - nothing to confirm
    got, _ = il.build_form_data(
        _data(all_passed_confirmed=False, pass_emails=[], fail_emails=[]),
        "Jane Doe",
        "jane@example.com",
    )
    assert got["pass_emails"] == "N/A"


def test_build_form_data_names_known_students(cfg, mocker):
    """Students with a Neon account are listed by name, not just by email"""
    mocker.patch.object(
        il,
        "lookup_student",
        side_effect=lambda email: (
            {"found": True, "name": "Eve Johnson"}
            if email == "htzw5d3d@sample.com"
            else {"found": False}
        ),
    )
    got, warnings = il.build_form_data(
        _data(
            pass_emails=["a@b.com", "htzw5d3d@sample.com"],
            fail_emails=["nope@example.com"],
        ),
        "Jane Doe",
        "jane@example.com",
    )
    assert got["pass_emails"] == "a@b.com, Eve Johnson (htzw5d3d@sample.com)"
    assert got["fail_emails"] == "nope@example.com"
    # Students with no Neon account are still warned about
    assert len(warnings) == 2
    assert "a@b.com" in warnings[0]
    assert "nope@example.com" in warnings[1]


def test_build_form_data_email_string_and_warnings(cfg, mocker):
    """Comma-separated emails are parsed and unknown students raise warnings"""
    mocker.patch.object(
        il,
        "lookup_student",
        side_effect=lambda e: {"found": e != "ghost@example.com"},
    )
    got, warnings = il.build_form_data(
        _data(
            pass_emails="A@Example.com, a@example.com, n/a",
            fail_emails="ghost@example.com",
        ),
        "Jane Doe",
        "jane@example.com",
    )
    assert got["pass_emails"] == "a@example.com"
    assert warnings == [
        "No Neon account found for ghost@example.com; clearances won't be applied "
        "to them unless they create a Neon account later"
    ]


def test_submit_log(cfg, mocker):
    """Submissions include page history and are checked for HTTP errors"""
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    submit = mocker.patch.object(
        il.forms, "submit_google_form", return_value=mocker.MagicMock(status_code=200)
    )
    got = il.submit_log(_data(), "Jane Doe", "jane@example.com", "EVENT1")
    assert got == {"success": True, "warnings": []}
    args, kwargs = submit.call_args
    assert args[0] == "instructor_log"
    assert args[1]["event_id"] == "EVENT1"
    assert kwargs["extra_params"] == {"pageHistory": "0,1"}


def test_submit_log_error(cfg, mocker):
    """A failed Google Forms submission surfaces as an exception"""
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    mocker.patch.object(
        il.forms, "submit_google_form", return_value=mocker.MagicMock(status_code=500)
    )
    with pytest.raises(RuntimeError, match="HTTP 500"):
        il.submit_log(_data(), "Jane Doe", "jane@example.com")


def test_submit_log_error_reports_google_message(cfg, mocker):
    """Google's own explanation of a rejected submission is surfaced"""
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    rep = mocker.MagicMock(
        status_code=400, text="<html>\n  Your response couldn't be saved.\n</html>"
    )
    mocker.patch.object(il.forms, "submit_google_form", return_value=rep)
    with pytest.raises(RuntimeError, match="HTTP 400.*Your response couldn't be saved"):
        il.submit_log(_data(), "Jane Doe", "jane@example.com")


def test_submit_log_dev_connector(cfg, mocker):
    """The dev connector returns no response object; submissions still succeed"""
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    mocker.patch.object(il.forms, "submit_google_form", return_value=None)
    assert il.submit_log(_data(), "Jane Doe", "jane@example.com")["success"] is True
