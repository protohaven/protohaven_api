"""Tests for wiki documentation approval commands"""

from types import SimpleNamespace

import pytest

from protohaven_api.commands import wiki as w
from protohaven_api.integrations.models import Member
from protohaven_api.testing import mkcli


@pytest.fixture(name="cli")
def fixture_cli(capsys):
    """Create cli test fixture for wiki commands"""
    return mkcli(capsys, w)


CLEARANCE_CODES = [
    {"id": "cc1", "code": "LS1", "name": "LS1: Laser 1"},
    {"id": "cc2", "code": "3D1", "name": "3D1: Prusa MK2s (Chopper)"},
    {"id": "cc3", "code": "WEB", "name": "WEB: Website and Applications"},
]

CLASSES = [
    SimpleNamespace(class_id="cls1", name="Laser 101", clearances=["LS1: Laser 1"]),
    SimpleNamespace(
        class_id="cls2",
        name="Website 101",
        clearances=["WEB: Website and Applications"],
    ),
]

INSTRUCTORS = [
    {
        "id": "cap1",
        "name": "Alice Anderson",
        "email": "alice@example.com",
        "neon_id": "111",
        "active": True,
        "classes": {"cls1": "Laser 101"},
        "private_instruction_codes": ["3D1"],
        "private_instruction_names": [],
    },
    {
        "id": "cap2",
        "name": "Bob Brown",
        "email": "bob@example.com",
        "neon_id": "222",
        "active": False,
        "classes": {},
        "private_instruction_codes": ["LS1"],
        "private_instruction_names": [],
    },
    {
        "id": "cap3",
        "name": "Carol Clark",
        "email": "carol@example.com",
        "neon_id": "333",
        "active": True,
        "classes": {"cls2": "Website 101"},
        "private_instruction_codes": [],
        "private_instruction_names": [],
    },
]


def _state(url, approved=None, latest=2, thresh=2, approvals=None):
    return {
        "url": url,
        "approved_revision": approved,
        "latest_revision": latest,
        "thresh": thresh,
        "approvals": approvals or {},
    }


TOOL_DOCS_REPORT = {
    "by_code": {
        "LS1": {
            "clearance": [
                _state(
                    "https://wiki.protohaven.org/books/clearances/page/laser",
                    approved=2,
                    latest=2,
                    approvals={"2": [8, 9]},
                )
            ],
            "tool_tutorial": [
                _state(
                    "https://wiki.protohaven.org/books/tool-guides/page/laser",
                    approved=None,
                    latest=3,
                    approvals={"3": ["111"]},
                )
            ],
        },
        "3D1": {
            "clearance": [
                _state(
                    "https://wiki.protohaven.org/books/clearances/page/3d",
                    approved=None,
                    latest=1,
                    approvals={"1": ["111"]},
                )
            ],
            "tool_tutorial": [],
        },
    }
}


def _patch_common(mocker, instructors=None, report=None):
    mocker.patch.object(w.airtable, "get_clearance_codes", return_value=CLEARANCE_CODES)
    mocker.patch.object(w.airtable, "get_all_class_templates", return_value=CLASSES)
    mocker.patch.object(
        w.airtable,
        "get_all_instructor_capabilities_formatted",
        return_value=instructors if instructors is not None else INSTRUCTORS,
    )
    mocker.patch.object(
        w.wiki,
        "get_tool_docs_summary",
        return_value=report if report is not None else TOOL_DOCS_REPORT,
    )
    mocker.patch.object(
        w.neon,
        "resolve_clearance_code_full",
        side_effect=lambda code: {
            "LS1": "LS1: Laser 1",
            "3D1": "3D1: Prusa MK2s (Chopper)",
        }.get(str(code).upper()),
    )
    mocker.patch.object(
        w.neon,
        "search_members_with_discord_association",
        return_value=[
            Member.from_neon_search(
                {
                    "Account ID": "111",
                    "Discord User": "alice_discord",
                }
            )
        ],
    )


def test_gen_instructor_approval_reminder(mocker, cli):
    """Instructors get email and DM summaries of their doc approval state"""
    _patch_common(mocker)

    got = cli("gen_instructor_approval_reminder", [])

    # Only Alice (active, clearances with pending docs) is messaged; Carol's
    # website clearance has no wiki docs and Bob is inactive.
    assert len(got) == 2
    assert got[0]["target"] == "alice@example.com"
    assert got[1]["target"] == "@alice_discord"
    assert all(
        "Help Wanted: Wiki documentation approvals for your classes" == m["subject"]
        for m in got
    )
    body = got[0]["body"]
    assert "Hi Alice," in body
    assert "**LS1: Laser 1**" in body
    assert "**3D1: Prusa MK2s (Chopper)**" in body
    assert "Clearance documentation: approved - https://wiki.protohaven.org/" in body
    assert "Tool tutorial: not yet approved (needs 1 of 2 approvals)" in body
    assert "Tool tutorial: not found on wiki" in body
    assert "You've helped approve 2 wiki pages so far" in body
    assert "We need your help to review and approve documentation" in body
    assert "https://wiki.protohaven.org/approvals" in body
    assert got[0]["body"] == got[1]["body"]


def test_gen_instructor_approval_reminder_no_helped(mocker, cli):
    """The recognition line is omitted when the instructor hasn't helped yet"""
    report = {
        "by_code": {
            "LS1": {
                "clearance": [_state("https://wiki/c", approved=None, latest=1)],
                "tool_tutorial": [_state("https://wiki/t", approved=None, latest=1)],
            },
        }
    }
    _patch_common(mocker, report=report)

    got = cli("gen_instructor_approval_reminder", ["--filter=alice@example.com"])
    assert len(got) == 2
    assert "You've helped approve" not in got[0]["body"]


def test_gen_instructor_approval_reminder_filters(mocker, cli):
    """--filter restricts messages to the named instructor"""
    _patch_common(mocker)

    got = cli("gen_instructor_approval_reminder", ["--filter=bob@example.com"])
    assert got == []

    got = cli("gen_instructor_approval_reminder", ["--filter=111"])
    assert len(got) == 2
    assert got[0]["target"] == "alice@example.com"


def test_gen_instructor_approval_reminder_skips_approved(mocker, cli):
    """Instructors with nothing needing action are not messaged"""
    report = {
        "by_code": {
            "LS1": {
                "clearance": [_state("https://wiki/c", approved=2, latest=2)],
                "tool_tutorial": [_state("https://wiki/t", approved=2, latest=2)],
            },
            "3D1": {
                "clearance": [_state("https://wiki/3d", approved=1, latest=1)],
                "tool_tutorial": [_state("https://wiki/3dt", approved=1, latest=1)],
            },
        }
    }
    _patch_common(mocker, report=report)

    assert cli("gen_instructor_approval_reminder", []) == []


def test_gen_instructor_approval_reminder_skips_inactive(mocker, cli):
    """Inactive instructors are never messaged, even with pending docs"""
    instructors = [
        {
            **INSTRUCTORS[1],
            "active": False,
            "private_instruction_codes": ["LS1"],
        }
    ]
    report = {
        "by_code": {
            "LS1": {
                "clearance": [_state("https://wiki/c", approved=None, latest=1)],
                "tool_tutorial": [_state("https://wiki/t", approved=None, latest=1)],
            }
        }
    }
    _patch_common(mocker, instructors=instructors, report=report)

    assert cli("gen_instructor_approval_reminder", []) == []


def test_build_docs_by_clearance_maps_tools_and_dedupes(mocker):
    """Tool codes resolve to clearance codes and duplicate pages are collapsed"""
    mocker.patch.object(
        w.neon,
        "resolve_clearance_code_full",
        side_effect=lambda code: {
            "3D1": "3D1: Chopper",
            "3D2": "3D2: Artoo",
            "FRG3": "FRG: Forge",
        }.get(str(code).upper()),
    )
    clearance_codes = [
        {"id": "cc1", "code": "3D1", "name": "3D1: Chopper"},
        {"id": "cc2", "code": "3D2", "name": "3D2: Artoo"},
        {"id": "cc3", "code": "FRG", "name": "FRG: Forge"},
        {"id": "cc4", "code": "WEB", "name": "WEB: Website"},
    ]
    shared = _state("https://wiki/shared", approved=1, latest=1)
    report = {
        "3D1": {"clearance": [shared], "tool_tutorial": []},
        "3D2": {"clearance": [shared], "tool_tutorial": []},
        "FRG3": {"clearance": [], "tool_tutorial": [shared]},
    }

    docs = w.build_docs_by_clearance(clearance_codes, report)

    assert set(docs.keys()) == {"3D1", "3D2", "FRG"}
    assert len(docs["3D1"]["clearance"]) == 1
    assert docs["3D2"]["clearance"] == docs["3D1"]["clearance"]
    assert docs["FRG"]["clearance"] == []
    assert docs["FRG"]["tool_tutorial"] == [shared]


def test_count_approvals_by_user_dedupes_pages():
    """An approver is only counted once per page, even across categories"""
    shared = _state("https://wiki/shared", approvals={"1": [7, 8], "2": [7]})
    other = _state("https://wiki/other", approvals={"1": [7]})
    report = {
        "A": {"clearance": [shared], "tool_tutorial": []},
        "B": {"clearance": [shared, other], "tool_tutorial": []},
    }
    assert w.count_approvals_by_user(report) == {"7": 2, "8": 1}


@pytest.mark.parametrize(
    "state, expected_status, expected_action",
    [
        (
            {"approved_revision": "all", "latest_revision": 4},
            "approved (all revisions)",
            False,
        ),
        (
            {"approved_revision": 2, "latest_revision": 2, "thresh": 2},
            "approved",
            False,
        ),
        (
            {
                "approved_revision": None,
                "latest_revision": 2,
                "thresh": 2,
                "approvals": {},
            },
            "not yet approved (needs 2 of 2 approvals)",
            True,
        ),
        (
            {
                "approved_revision": None,
                "latest_revision": 2,
                "thresh": 2,
                "approvals": {"2": [1]},
            },
            "not yet approved (needs 1 of 2 approvals)",
            True,
        ),
        (
            {
                "approved_revision": 1,
                "latest_revision": 2,
                "thresh": 2,
                "approvals": {"2": [1]},
            },
            "revision #2 needs 1 more approval(s) (1 of 2 given; revision #1 last approved)",
            True,
        ),
    ],
)
def test_describe_doc_state(state, expected_status, expected_action):
    """Doc approval states are summarized clearly"""
    assert w.describe_doc_state(state) == (expected_status, expected_action)
