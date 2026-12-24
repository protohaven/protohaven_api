"""Tests for wiki documentation approval commands"""

from types import SimpleNamespace

import pytest

from protohaven_api.commands import wiki as w
from protohaven_api.integrations.models import Member
from protohaven_api.testing import mkcli, wiki_doc_state


@pytest.fixture(name="cli")
def fixture_cli(capsys):
    """Create cli test fixture for wiki commands"""
    return mkcli(capsys, w)


CLEARANCE_CODES = [
    {"id": "cc1", "code": "LS1", "name": "LS1: Laser 1", "area": "Laser"},
    {
        "id": "cc2",
        "code": "3D1",
        "name": "3D1: Prusa MK2s (Chopper)",
        "area": "3D Printing",
    },
    {
        "id": "cc3",
        "code": "WEB",
        "name": "WEB: Website and Applications",
        "area": "Website",
    },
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


TOOL_DOCS_REPORT = {
    "by_code": {
        "LS1": {
            "clearance": [
                wiki_doc_state(
                    "https://wiki.protohaven.org/books/clearances/page/laser",
                    approved=2,
                    latest=2,
                    approvals={"2": [8, 9]},
                )
            ],
            "tool_tutorial": [
                wiki_doc_state(
                    "https://wiki.protohaven.org/books/tool-guides/page/laser",
                    approved=None,
                    latest=3,
                    approvals={"3": ["111"]},
                )
            ],
        },
        "3D1": {
            "clearance": [
                wiki_doc_state(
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


def _patch_common(mocker, instructors=None, report=None, changes=None):
    """Patch common wiki/Airtable/Neon dependencies; returns changes mock"""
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
    changes_mock = mocker.patch.object(
        w.wiki,
        "get_tool_docs_changes",
        return_value={"changes": changes if changes is not None else []},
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
    return changes_mock


def test_gen_instructor_approval_reminder(mocker, cli):
    """Instructors get email and DM summaries of their doc approval state"""
    _patch_common(mocker)

    got = cli("gen_instructor_approval_reminder", [])

    # Only Alice (active, clearances with pending docs) is messaged; Carol's
    # website clearance has no wiki docs and Bob is inactive.
    assert len(got) == 3
    assert got[0]["target"] == "alice@example.com"
    assert got[1]["target"] == "@alice_discord"
    assert all(
        "Help Wanted: Wiki documentation approvals for your classes" == m["subject"]
        for m in got[:2]
    )
    assert got[2]["target"] == "#docs-automation"
    assert got[2]["subject"] == "Wiki documentation automation summary"
    assert "Summary of 2 message(s)" in got[2]["body"]
    assert "Alice Anderson: alice@example.com, @alice_discord" in got[2]["body"]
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
                "clearance": [
                    wiki_doc_state("https://wiki/c", approved=None, latest=1)
                ],
                "tool_tutorial": [
                    wiki_doc_state("https://wiki/t", approved=None, latest=1)
                ],
            },
        }
    }
    _patch_common(mocker, report=report)

    got = cli("gen_instructor_approval_reminder", ["--filter=alice@example.com"])
    assert len(got) == 3
    assert "You've helped approve" not in got[0]["body"]


def test_gen_instructor_approval_reminder_filters(mocker, cli):
    """--filter restricts messages to the named instructor"""
    _patch_common(mocker)

    got = cli("gen_instructor_approval_reminder", ["--filter=bob@example.com"])
    assert got == []

    got = cli("gen_instructor_approval_reminder", ["--filter=111"])
    assert len(got) == 3
    assert got[0]["target"] == "alice@example.com"
    assert got[2]["target"] == "#docs-automation"


def test_gen_instructor_approval_reminder_skips_approved(mocker, cli):
    """Instructors with nothing needing action are not messaged"""
    report = {
        "by_code": {
            "LS1": {
                "clearance": [wiki_doc_state("https://wiki/c", approved=2, latest=2)],
                "tool_tutorial": [
                    wiki_doc_state("https://wiki/t", approved=2, latest=2)
                ],
            },
            "3D1": {
                "clearance": [wiki_doc_state("https://wiki/3d", approved=1, latest=1)],
                "tool_tutorial": [
                    wiki_doc_state("https://wiki/3dt", approved=1, latest=1)
                ],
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
                "clearance": [
                    wiki_doc_state("https://wiki/c", approved=None, latest=1)
                ],
                "tool_tutorial": [
                    wiki_doc_state("https://wiki/t", approved=None, latest=1)
                ],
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
    shared = wiki_doc_state("https://wiki/shared", approved=1, latest=1)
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
    shared = wiki_doc_state("https://wiki/shared", approvals={"1": [7, 8], "2": [7]})
    other = wiki_doc_state("https://wiki/other", approvals={"1": [7]})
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


CHANGES = [
    {
        "page_id": 1,
        "name": "Laser 1",
        "url": "https://wiki.protohaven.org/books/clearances/page/laser-1",
        "kind": "clearance",
        "tool_codes": ["LS1"],
        "revisions": [
            {
                "revision": 2,
                "author": "Alice Anderson",
                "author_neon_id": "111",
                "timestamp": 100,
            }
        ],
        "approvals": [
            {
                "revision": 2,
                "approver": "Bob Brown",
                "approver_neon_id": "222",
                "timestamp": 101,
            }
        ],
    },
    {
        "page_id": 2,
        "name": "3D Printer Tutorial",
        "url": "https://wiki.protohaven.org/books/tool-guides/page/3d-printer",
        "kind": "tool_tutorial",
        "tool_codes": ["3D1"],
        "revisions": [],
        "approvals": [
            {
                "revision": "all",
                "approver": "Carol Clark",
                "approver_neon_id": "333",
                "timestamp": 102,
            }
        ],
    },
]


def test_gen_instructor_wiki_changes_digest(mocker, cli):
    """Instructors get individual digests of changes for their clearances"""
    changes_mock = _patch_common(mocker, changes=CHANGES)

    got = cli("gen_instructor_wiki_changes_digest", ["--back-days", "14"])

    changes_mock.assert_called_once_with(14)
    assert len(got) == 3
    assert got[0]["target"] == "alice@example.com"
    assert got[1]["target"] == "@alice_discord"
    assert got[2]["target"] == "#docs-automation"
    assert got[2]["subject"] == "Wiki documentation automation summary"
    assert "Summary of 2 message(s)" in got[2]["body"]
    assert "wiki changes digest for the last 14 days" in got[2]["body"]
    assert "Alice Anderson: alice@example.com, @alice_discord" in got[2]["body"]
    summary_body = got[2]["body"]
    assert (
        "Wiki changes over the last 14 days: 2 page(s) changed, 1 revision(s), "
        "2 approval(s)" in summary_body
    )
    assert (
        "Tool tutorial: 3D Printer Tutorial - "
        "https://wiki.protohaven.org/books/tool-guides/page/3d-printer "
        "(0 revision(s), 1 approval(s))" in summary_body
    )
    assert (
        "Clearance documentation: Laser 1 - "
        "https://wiki.protohaven.org/books/clearances/page/laser-1 "
        "(1 revision(s), 1 approval(s))" in summary_body
    )
    assert (
        "Overall approval levels: 1 of 3 page(s) fully approved (33%); "
        "2 awaiting approval" in summary_body
    )
    assert "See https://wiki.protohaven.org/approvals for full details." in summary_body
    assert got[0]["subject"] == (
        "Wiki documentation changes for your classes (last 14 days)"
    )
    body = got[0]["body"]
    assert "Hi Alice," in body
    assert body.index("**3D Printing**") < body.index("**Laser**")
    assert "*3D1: Prusa MK2s (Chopper)*" in body
    assert "*LS1: Laser 1*" in body
    assert "Tool tutorial: 3D Printer Tutorial" in body
    assert "New approval of all revisions by Carol Clark" in body
    assert "Clearance documentation: Laser 1" in body
    assert "New revision #2 by Alice Anderson" in body
    assert "New approval of revision #2 by Bob Brown" in body
    assert "https://wiki.protohaven.org/approvals" in body
    assert got[0]["body"] == got[1]["body"]


def test_gen_instructor_wiki_changes_digest_filter(mocker, cli):
    """--filter restricts the digest to matching instructors"""
    _patch_common(mocker, changes=CHANGES)

    assert (
        cli(
            "gen_instructor_wiki_changes_digest",
            ["--back-days", "7", "--filter=carol@example.com"],
        )
        == []
    )
    got = cli(
        "gen_instructor_wiki_changes_digest",
        ["--back-days", "7", "--filter=111"],
    )
    assert len(got) == 3
    assert got[0]["target"] == "alice@example.com"
    assert got[2]["target"] == "#docs-automation"


def test_summarize_wiki_changes():
    """Wiki changes are summarized at a high level, sorted by page name"""
    got = w.summarize_wiki_changes(CHANGES)

    assert got["num_pages"] == 2
    assert got["num_revisions"] == 1
    assert got["num_approvals"] == 2
    assert [p["name"] for p in got["pages"]] == [
        "3D Printer Tutorial",
        "Laser 1",
    ]
    assert got["pages"][0]["label"] == "Tool tutorial"
    assert got["pages"][0]["url"].endswith("/3d-printer")
    assert got["pages"][1]["label"] == "Clearance documentation"
    assert got["pages"][1]["revisions"] == 1
    assert got["limited"] is False
    assert got["num_omitted"] == 0


def test_summarize_wiki_changes_limited_to_10_pages():
    """The summary lists at most 10 pages and indicates when it was limited"""
    changes = [
        {
            "name": f"Laser {i:02d}",
            "url": f"https://wiki/{i}",
            "kind": "clearance",
            "revisions": [{"revision": 1, "author": "Ada"}],
            "approvals": [],
        }
        for i in range(12)
    ]

    got = w.summarize_wiki_changes(changes)

    assert got["num_pages"] == 12
    assert got["num_revisions"] == 12
    assert got["limited"] is True
    assert got["num_omitted"] == 2
    assert len(got["pages"]) == 10


def test_gen_instructor_wiki_changes_digest_limited_summary(mocker, cli):
    """The #docs-automation summary notes when page listings are truncated"""
    changes = [
        {
            "page_id": i,
            "name": f"Laser {i:02d}",
            "url": f"https://wiki.protohaven.org/books/clearances/page/laser-{i}",
            "kind": "clearance",
            "tool_codes": ["LS1"],
            "revisions": [{"revision": 1, "author": "Alice Anderson"}],
            "approvals": [],
        }
        for i in range(12)
    ]
    _patch_common(mocker, changes=changes)

    got = cli("gen_instructor_wiki_changes_digest", ["--back-days", "7"])

    summary = got[-1]["body"]
    assert "... and 2 more page(s) (showing first 10 of 12)" in summary
    assert "See https://wiki.protohaven.org/approvals for full details." in summary


def test_summarize_approval_levels_dedupes_pages():
    """Overall approval levels count each page once, across tool codes/kinds"""
    shared = wiki_doc_state("https://wiki/shared", approved=1, latest=1)
    report = {
        "LS1": {
            "clearance": [shared],
            "tool_tutorial": [
                wiki_doc_state(
                    "https://wiki/pending",
                    approved=None,
                    latest=2,
                    approvals={"2": [1]},
                )
            ],
        },
        "LS2": {
            "clearance": [shared],
            "tool_tutorial": [
                wiki_doc_state("https://wiki/all", approved="all", latest=4),
                wiki_doc_state("https://wiki/unenrolled", approved=None, thresh=0),
            ],
        },
    }

    got = w.summarize_approval_levels(report)

    assert got == {
        "total": 4,
        "approved": 2,
        "pending": 1,
        "not_enrolled": 1,
        "percent_approved": 50,
    }


def test_summarize_approval_levels_empty():
    """An empty report yields zero counts without dividing by zero"""
    assert w.summarize_approval_levels({}) == {
        "total": 0,
        "approved": 0,
        "pending": 0,
        "not_enrolled": 0,
        "percent_approved": 0,
    }


def test_build_change_digest_groups_by_area_and_tool():
    """Change digest payload groups by area then tool and ignores unrelated pages"""
    clearance_codes = [
        {"id": "cc1", "code": "LS1", "name": "LS1: Laser 1", "area": "Laser"},
        {"id": "cc2", "code": "3D1", "name": "3D1: Chopper", "area": "3D Printing"},
        {"id": "cc3", "code": "WEB", "name": "WEB: Website", "area": "Website"},
    ]
    lookup = w.clearance_code_lookup(clearance_codes)
    meta = {c["code"]: c for c in clearance_codes}
    changes = [
        {
            "name": "Laser doc",
            "url": "https://wiki/laser",
            "kind": "clearance",
            "tool_codes": ["LS1"],
            "revisions": [{"revision": 3, "author": "Ada"}],
            "approvals": [],
        },
        {
            "name": "3D doc",
            "url": "https://wiki/3d",
            "kind": "tool_tutorial",
            "tool_codes": ["3D1", "LS1"],
            "revisions": [],
            "approvals": [{"revision": 1, "approver": "Grace"}],
        },
        {
            "name": "Website doc",
            "url": "https://wiki/web",
            "kind": "tool_tutorial",
            "tool_codes": ["WEB"],
            "revisions": [{"revision": 1, "author": "Someone"}],
            "approvals": [],
        },
        {
            "name": "Other doc",
            "url": "https://wiki/other",
            "kind": "other",
            "tool_codes": ["LS1"],
            "revisions": [{"revision": 1, "author": "Someone"}],
            "approvals": [],
        },
    ]

    areas = w.build_change_digest(
        changes,
        {"LS1", "3D1"},
        meta,
        lookup,
        set(meta),
    )

    assert [a["name"] for a in areas] == ["3D Printing", "Laser"]
    laser_tools = areas[1]["tools"]
    assert [t["name"] for t in laser_tools] == ["LS1: Laser 1"]
    laser_changes = laser_tools[0]["changes"]
    assert [c["page_name"] for c in laser_changes] == ["Laser doc", "3D doc"]
    assert laser_changes[0]["events"] == ["New revision #3 by Ada"]
    assert laser_changes[1]["label"] == "Tool tutorial"
    assert laser_changes[1]["events"] == ["New approval of revision #1 by Grace"]
