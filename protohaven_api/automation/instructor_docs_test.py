"""Tests for instructor wiki documentation reminders"""

import pytest

from protohaven_api.automation import instructor_docs as docs

CLEARANCE_CODES = [
    {"id": "cc1", "code": "LS", "name": "LS: Laser"},
    {"id": "cc2", "code": "WOD", "name": "WOD: Woodshop"},
]


def _state(
    url="https://wiki.protohaven.org/books/clearances/page/laser",
    approved=None,
    latest=3,
    thresh=2,
    approvals=None,
):
    return {
        "url": url,
        "approved_revision": approved,
        "latest_revision": latest,
        "thresh": thresh,
        "approvals": approvals if approvals is not None else {},
    }


def test_clearance_code_lookup_matches_names_codes_and_short_forms():
    """Clearance names, codes and short forms all resolve to the same code"""
    lookup = docs.clearance_code_lookup(CLEARANCE_CODES)
    assert docs.resolve_clearance("LS: Laser", lookup) == "LS"
    assert docs.resolve_clearance("ls", lookup) == "LS"
    assert docs.resolve_clearance("Laser", lookup) == "LS"
    assert docs.resolve_clearance("WOD: woodshop", lookup) == "WOD"
    assert docs.resolve_clearance("Nope", lookup) is None


def test_resolve_tool_clearance_strips_tool_instance_suffix(mocker):
    """Wiki tool codes such as LS1 map back to the LS clearance code"""
    mocker.patch.object(
        docs.neon,
        "resolve_clearance_code_full",
        side_effect={"LEGACY7": "WOD: Woodshop"}.get,
    )
    lookup = docs.clearance_code_lookup(CLEARANCE_CODES)
    code_set = {"LS", "WOD"}
    assert docs.resolve_tool_clearance("LS1", lookup, code_set) == "LS"
    assert docs.resolve_tool_clearance("LEGACY7", lookup, code_set) == "WOD"
    assert docs.resolve_tool_clearance("NOPE1", lookup, code_set) is None


def test_docs_by_clearance_merges_tool_codes_and_dedupes_pages(mocker):
    """Pages for multiple tool codes covering a clearance are merged together"""
    mocker.patch.object(docs.neon, "resolve_clearance_code_full", return_value=None)
    laser = "https://wiki.protohaven.org/books/clearances/page/laser"
    by_code = {
        "LS1": {"clearance": [_state(url=laser)]},
        "LS2": {"clearance": [_state(url=laser)]},
        "WOD1": {"tool_tutorial": [_state(url="https://wiki/wood-1")]},
        "OTHER1": {"clearance": [_state(url="https://wiki/other")]},
    }
    result = docs.docs_by_clearance(CLEARANCE_CODES, by_code)
    assert set(result.keys()) == {"LS", "WOD"}
    assert [p["url"] for p in result["LS"]["clearance"]] == [laser]
    assert result["LS"]["tool_tutorial"] == []


@pytest.mark.parametrize(
    "state,expected",
    [
        (_state(approved="all"), (None, None)),
        (_state(approved=3), (None, None)),
        (_state(thresh=0), (None, None)),
        (
            _state(approved=None, approvals={"3": ["1"]}),
            (docs.NEEDS_APPROVAL, "not yet approved (1 of 2 approvals given)"),
        ),
        (
            _state(approved=2, approvals={"3": ["1"]}),
            (
                docs.NEEDS_APPROVAL,
                "revision #3 needs 1 more approval(s) "
                "(1 of 2 given; revision #2 last approved)",
            ),
        ),
    ],
)
def test_describe_doc_state(state, expected):
    """Approval state is summarized into an instructor-facing message"""
    assert docs.describe_doc_state(state) == expected


def test_doc_issues_missing_and_duplicate_and_needs_approval():
    """Missing, duplicated and unapproved docs all produce issues"""
    missing_urls = {
        "clearance": "https://wiki/missing-clearance-page",
        "tool_tutorial": "https://wiki/tool-guide-missing",
    }
    issues = docs._doc_issues_for_clearance(  # pylint: disable=protected-access
        "LS", "LS: Laser", None, missing_urls
    )
    assert [i["category"] for i in issues] == [docs.MISSING, docs.MISSING]
    assert issues[0]["url"] == "https://wiki/missing-clearance-page"
    assert issues[1]["label"] == "Tool tutorial"

    dup = {
        "clearance": [_state(url="a"), _state(url="b")],
        "tool_tutorial": [_state(url="c", approved=3)],
    }
    issues = docs._doc_issues_for_clearance(  # pylint: disable=protected-access
        "LS", "LS: Laser", dup, missing_urls
    )
    assert len(issues) == 1
    assert issues[0]["category"] == docs.DUPLICATE
    assert "found 2" in issues[0]["message"]

    pending = {
        "clearance": [_state(url="a", approvals={"3": ["1"]})],
        "tool_tutorial": [_state(url="c", approved="all")],
    }
    issues = docs._doc_issues_for_clearance(  # pylint: disable=protected-access
        "LS", "LS: Laser", pending, missing_urls
    )
    assert len(issues) == 1
    assert issues[0]["category"] == docs.NEEDS_APPROVAL
    assert issues[0]["url"] == "a"


def test_instructor_clearances_includes_classes_and_private_instruction(mocker):
    """Clearances come from both assigned classes and private instruction"""
    mocker.patch.object(docs.neon, "resolve_clearance_code_full", return_value=None)
    mocker.patch.object(
        docs.airtable,
        "get_all_instructor_capabilities_formatted",
        return_value=[
            {
                "email": "Inst@Example.com",
                "classes": {"cls1": "Laser 101"},
                "private_instruction_codes": ["WOD"],
                "private_instruction_names": ["WOD: Woodshop"],
            }
        ],
    )
    mocker.patch.object(
        docs.airtable,
        "get_all_class_templates",
        return_value=[
            mocker.MagicMock(class_id="cls1", clearances=["LS: Laser"]),
            mocker.MagicMock(class_id="cls2", clearances=["WOD: Woodshop"]),
        ],
    )
    assert docs.instructor_clearances("inst@example.com", CLEARANCE_CODES) == {
        "LS",
        "WOD",
    }


def test_instructor_clearances_unknown_email(mocker):
    """An instructor without a capabilities record has no clearances"""
    mocker.patch.object(
        docs.airtable, "get_all_instructor_capabilities_formatted", return_value=[]
    )
    assert docs.instructor_clearances("nobody@example.com", CLEARANCE_CODES) == set()


def test_wiki_base_url_uses_bookstack_base_url(mocker):
    """Member-facing wiki links come from the configured BookStack URL"""
    mocker.patch.object(docs, "get_config", return_value="https://wiki.protohaven.org/")
    assert (
        docs._wiki_base_url() == "https://wiki.protohaven.org"
    )  # pylint: disable=protected-access


def test_wiki_base_url_falls_back_when_unset(mocker):
    """An unset BookStack URL falls back to the public wiki"""
    mocker.patch.object(docs, "get_config", return_value="${PH_BOOKSTACK_URL}")
    assert (
        docs._wiki_base_url() == docs.DEFAULT_WIKI_URL
    )  # pylint: disable=protected-access


def test_build_instructor_doc_state(mocker):
    """The doc state summarizes counts and links out to wiki approvals"""
    mocker.patch.object(
        docs,
        "get_config",
        side_effect=lambda path, default=None: (
            "https://wiki.protohaven.org" if path == "bookstack/base_url" else default
        ),
    )
    mocker.patch.object(docs.neon, "resolve_clearance_code_full", return_value=None)
    mocker.patch.object(
        docs.airtable, "get_clearance_codes", return_value=CLEARANCE_CODES
    )
    mocker.patch.object(
        docs.airtable,
        "get_all_instructor_capabilities_formatted",
        return_value=[
            {
                "email": "inst@example.com",
                "classes": {"cls1": "Laser 101"},
                "private_instruction_codes": [],
                "private_instruction_names": [],
            }
        ],
    )
    mocker.patch.object(
        docs.airtable,
        "get_all_class_templates",
        return_value=[mocker.MagicMock(class_id="cls1", clearances=["LS: Laser"])],
    )
    mocker.patch.object(
        docs.wiki,
        "get_tool_docs_summary",
        return_value={
            "by_code": {
                "LS1": {
                    "clearance": [
                        _state(
                            url="https://wiki/clearance",
                            approvals={"3": ["1"]},
                        )
                    ],
                    "tool_tutorial": [],
                }
            },
            "clearance_not_found_url": "/missing-clearance",
            "tutorial_not_found_url": "/missing-tutorial",
        },
    )

    result = docs.build_instructor_doc_state("Inst@Example.com")
    assert result["clearances"] == ["LS"]
    assert result["counts"] == {
        docs.MISSING: 1,
        docs.DUPLICATE: 0,
        docs.NEEDS_APPROVAL: 1,
    }
    assert result["total_issues"] == 2
    assert result["approvals_url"] == "https://wiki.protohaven.org/approvals"
    assert result["issues"][0]["code"] == "LS"
    assert result["issues"][0]["name"] == "LS: Laser"
