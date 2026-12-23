"""Tests for the instructor log Google Form wrapper"""

# pylint: disable=unused-argument

import json
from types import SimpleNamespace

import pytest

from protohaven_api.automation.classes import instructor_log as il

FORM_KEYS = {
    "email": "emailAddress",
    "instructor": "entry.1",
    "date": "entry.2",
    "hours": "entry.3",
    "class_name": "entry.4",
    "volunteer": "entry.5",
    "session_type": "entry.6",
    "pass_emails": "entry.7",
    "fail_emails": "entry.8",
    "tool_codes": "entry.9",
    "event_id": "entry.10",
    "confidence": "entry.11",
    "materials": "entry.12",
    "overall": "entry.13",
    "feedback_comments": "entry.14",
}
FORM_VALUES = {
    "volunteer_yes": "Yes, please donate my time.",
    "single_session": "Nope, just a single session class",
    "multi_session_continue": "No, we're not done yet",
    "multi_session_wrapup": "Yes, this was the wrap-up session",
    "tool_usage_yes": "Yes",
    "tool_usage_no": "No",
}

HOURS = [
    "0",
    "0.5",
    "1",
    "1.5",
    "2",
    "2.5",
    "3",
    "3.5",
    "4",
    "4.5",
    "5",
    "5.5",
    "6",
    "6.5",
    "7",
    "7.5",
    "8",
]

TOOLS = [
    "Welding - TWD: TIG Welder",
    "Welding - MWD: MIG Welder",
    "Wood Lathe - WLH: Wood Lathe",
    "Tech Clearance - RTO: Tech Orientation",
]

RAW_ITEMS = [
    [
        1,
        "Instructor Name",
        None,
        0,
        [[1, None, 1]],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        2,
        "Class Date",
        None,
        9,
        [[2, None, 1]],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        3,
        "Scheduled Class Hours",
        None,
        3,
        [[3, [[h] for h in HOURS], 1]],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        4,
        "Do you wish to donate your time?",
        None,
        4,
        [[5, [["Yes, please donate my time."]], 0]],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        5,
        "Class Name",
        None,
        0,
        [[4, None, 1]],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        6,
        "Was this the last session?",
        None,
        2,
        [
            [
                6,
                [["Nope, just a single session class"], ["No, we're not done yet"]],
                1,
            ]
        ],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [7, "Passed", None, 0, [[7, None, 1]], None, None, None, None, None, None, None],
    [
        8,
        "Did not pass",
        None,
        0,
        [[8, None, 1]],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        9,
        "Which tools were cleared (if any?)",
        None,
        4,
        [[9, [[t] for t in TOOLS], 0]],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        10,
        "Neon Event ID (please ignore)",
        None,
        0,
        [[10, None, 0]],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        11,
        "Instructor Feedback",
        "Optional debrief",
        8,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        12,
        "How confident were participants?",
        None,
        5,
        [
            [
                11,
                [["1"], ["2"], ["3"], ["4"], ["5"]],
                0,
                ["Not Confident", "Very Confident"],
            ]
        ],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        13,
        "Rate the teaching materials",
        None,
        5,
        [[12, [["1"], ["2"], ["3"], ["4"], ["5"]], 0, ["Poor", "Excellent"]]],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        14,
        "Rate the class overall",
        None,
        5,
        [[13, [["1"], ["2"], ["3"], ["4"], ["5"]], 0, ["Poor", "Excellent"]]],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
    [
        15,
        "Any additional feedback?",
        None,
        1,
        [[14, None, 0]],
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ],
]


def form_html(items=None):
    """Render a minimal Google Form page embedding the given question items"""
    payload = [None, [[], items if items is not None else RAW_ITEMS]]
    return (
        "<html><script>var FB_PUBLIC_LOAD_DATA_ = "
        + json.dumps(payload)
        + ";</script></html>"
    )


@pytest.fixture(name="cfg")
def fixture_cfg(mocker):
    """Patch config lookups used by the instructor_log module"""
    mocker.patch.object(
        il,
        "get_config",
        side_effect=lambda path, *a, **kw: {
            "forms/instructor_log/base_url": "https://forms.example/viewform",
            "forms/instructor_log/keys": FORM_KEYS,
            "forms/instructor_log/values": FORM_VALUES,
        }[path],
    )
    il.clear_cache()
    yield
    il.clear_cache()


@pytest.fixture(name="form")
def fixture_form(mocker, cfg):
    """Patch out the network fetch of the public Google Form page"""
    mocker.patch.object(il, "_fetch_form_page", return_value=form_html())


def test_parse_form_definition(form):
    """Questions, options, required flags and scale labels are extracted"""
    got = {q.entry: q for q in il.parse_form_definition(form_html())}
    # Section headers are page breaks, not questions
    assert len(got) == len(RAW_ITEMS) - 1
    assert got["entry.1"].title == "Instructor Name"
    assert got["entry.1"].kind == "text"
    assert got["entry.1"].required is True
    assert got["entry.3"].options == HOURS
    assert got["entry.6"].kind == "radio"
    assert got["entry.11"].kind == "scale"
    assert got["entry.11"].scale_labels == ["Not Confident", "Very Confident"]
    assert got["entry.14"].kind == "paragraph"
    assert got["entry.14"].required is False


def test_parse_form_definition_bad_html():
    """Pages without a form definition raise rather than silently returning nothing"""
    with pytest.raises(RuntimeError, match="not found"):
        il.parse_form_definition("<html>nope</html>")


def test_count_form_pages():
    """Section headers count as page breaks"""
    assert il.count_form_pages(form_html()) == 2


def test_get_form_questions_uses_config_keys(mocker, cfg):
    """Questions are keyed by config.yaml names; unknown entries are skipped"""
    mocker.patch.object(il, "_fetch_form_page", return_value=form_html())
    got = il.get_form_questions()
    assert set(got) == set(FORM_KEYS) - {"email"}
    assert got["class_name"].entry == "entry.4"


def test_split_tool_label():
    """Tool labels are split into area, code and tool name"""
    assert il.split_tool_label("Welding - WGR: Tungsten Grinder") == (
        "Welding",
        "WGR",
        "Tungsten Grinder",
    )
    assert il.split_tool_label("3D Printing - 3D: 3D Printers") == (
        "3D Printing",
        "3D",
        "3D Printers",
    )
    assert il.split_tool_label("Misc") == ("Other", "", "Misc")
    assert il.split_tool_label("Scan - QR") == ("Scan", "", "QR")


def test_tool_areas_groups_and_sorts(form):
    """Tool options are grouped by area, sorted by area then tool name"""
    got = il.tool_areas()
    assert [g["area"] for g in got] == ["Tech Clearance", "Welding", "Wood Lathe"]
    welding = got[1]["options"]
    assert [o["code"] for o in welding] == ["MWD", "TWD"]
    assert welding[0] == {
        "value": "Welding - MWD: MIG Welder",
        "code": "MWD",
        "name": "MIG Welder",
    }


def test_form_options(form):
    """Form options include hours, session types and feedback scales"""
    got = il.form_options()
    assert got["hours"] == HOURS
    assert got["session_types"] == [
        "Nope, just a single session class",
        "No, we're not done yet",
    ]
    assert got["session_type_defaults"] == {
        "single": "Nope, just a single session class",
        "continue": "No, we're not done yet",
        "wrapup": "Yes, this was the wrap-up session",
    }
    assert [f["key"] for f in got["feedback"]] == ["confidence", "materials", "overall"]
    assert got["feedback"][0] == {
        "key": "confidence",
        "title": "How confident were participants?",
        "options": ["1", "2", "3", "4", "5"],
        "min": "1",
        "max": "5",
        "min_label": "Not Confident",
        "max_label": "Very Confident",
    }
    assert len(got["tool_areas"]) == 3


def test_form_pages(form):
    """Page breaks split the form into multiple pages"""
    assert il.form_pages() == 2


def test_lookup_student_found(mocker):
    """Student lookups report the Neon account name, status and roles"""
    mocker.patch.object(
        il.neon,
        "cached_get",
        return_value={"1": SimpleNamespace(name="Jane Doe")},
    )
    mocker.patch.object(
        il.neon,
        "cached_membership_and_roles",
        return_value={"membership_status": "active", "roles": ["Instructor"]},
    )
    got = il.lookup_student(" Jane@Example.com ")
    assert got == {
        "email": "jane@example.com",
        "found": True,
        "name": "Jane Doe",
        "membership_status": "active",
        "roles": ["Instructor"],
    }


def test_lookup_student_not_found(mocker):
    """Unknown emails are reported as not found, not as an error"""
    mocker.patch.object(il.neon, "cached_get", return_value={})
    mocker.patch.object(il.neon, "cached_find_email_matches", return_value=[])
    got = il.lookup_student("nobody@example.com")
    assert got["found"] is False
    assert got["membership_status"] == "guest"
    assert got["suggestions"] == []


def test_lookup_student_suggestions(mocker):
    """Mistyped emails come back with close matches from the account cache"""
    mocker.patch.object(il.neon, "cached_get", return_value={})
    mocker.patch.object(
        il.neon,
        "cached_find_email_matches",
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
    il.neon.cached_find_email_matches.assert_called_with("jane.doe@exmple.com", top_n=5)


def test_lookup_student_suggestion_failure(mocker):
    """Unavailable suggestions never break a student lookup"""
    mocker.patch.object(il.neon, "cached_get", return_value={})
    mocker.patch.object(
        il.neon, "cached_find_email_matches", side_effect=RuntimeError("cache down")
    )
    assert il.lookup_student("nobody@example.com")["suggestions"] == []


def test_lookup_student_invalid_and_failure(mocker):
    """Malformed emails are rejected, Neon errors degrade to 'not found'"""
    mocker.patch.object(il.neon, "cached_find_email_matches", return_value=[])
    got = il.lookup_student("not-an-email")
    assert got["error"] == "Not a valid email address"
    assert got["found"] is False
    mocker.patch.object(il.neon, "cached_get", side_effect=RuntimeError("boom"))
    got = il.lookup_student("foo@example.com")
    assert got["found"] is False


def _data(**kwargs):
    data = {
        "class_name": "Woodworking Basics",
        "date": "2025-01-05",
        "hours": 3,
        "session_type": "Nope, just a single session class",
        "pass_emails": ["student@example.com"],
        "fail_emails": [],
    }
    data.update(kwargs)
    return data


def test_build_form_data(form, mocker):
    """A complete submission is mapped onto the Google Form's fields"""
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
        "date": "2025-01-05",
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


def test_build_form_data_defaults(form, mocker):
    """Empty student lists submit N/A, hours round to form options and
    the event ID defaults when the class isn't a scheduled one"""
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    got, _ = il.build_form_data(
        _data(pass_emails=[], hours=2.7, session_type=""),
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
        ({"hours": "three"}, "must be a number"),
        ({"session_type": "bogus"}, "Unknown session type"),
        ({"pass_emails": ["not-an-email"]}, "invalid email address"),
        (
            {"pass_emails": ["a@b.com"], "fail_emails": ["a@b.com"]},
            "both pass and fail",
        ),
        ({"feedback": {"confidence": 9}}, "Invalid feedback rating"),
    ],
)
def test_build_form_data_validation(form, mocker, kwargs, match):
    """Malformed submissions are rejected with a useful message"""
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    with pytest.raises(il.InvalidSubmission, match=match):
        il.build_form_data(_data(**kwargs), "Jane Doe", "jane@example.com")


def test_build_form_data_email_string_and_warnings(form, mocker):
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


def test_submit_log(form, mocker):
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


def test_submit_log_error(form, mocker):
    """A failed Google Forms submission surfaces as an exception"""
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    mocker.patch.object(
        il.forms, "submit_google_form", return_value=mocker.MagicMock(status_code=500)
    )
    with pytest.raises(RuntimeError, match="status 500"):
        il.submit_log(_data(), "Jane Doe", "jane@example.com")


def test_submit_log_dev_connector(form, mocker):
    """The dev connector returns no response object; submissions still succeed"""
    mocker.patch.object(il, "lookup_student", return_value={"found": True})
    mocker.patch.object(il.forms, "submit_google_form", return_value=None)
    assert il.submit_log(_data(), "Jane Doe", "jane@example.com")["success"] is True
