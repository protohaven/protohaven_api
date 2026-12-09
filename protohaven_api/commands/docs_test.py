# pylint: skip-file
"""Tests for tool doc mapping and BookStack import commands"""
import pytest

from protohaven_api.commands import docs as d
from protohaven_api.testing import mkcli


@pytest.fixture(name="cli")
def fixture_cli(capsys):
    return mkcli(capsys, d)


def test_load_tool_doc_mapping(tmp_path):
    """Mapping YAML is loaded and normalized"""
    path = tmp_path / "tool_doc_mapping.yaml"
    path.write_text(
        """
clearance_pages:
  47:
    - 3D1
    - 3d2
    - 3D2
tutorial_pages:
  421:
    - 3D1
"""
    )
    clearance, tutorial = d.load_tool_doc_mapping(path)
    assert clearance == {47: ["3D1", "3D2"]}
    assert tutorial == {421: ["3D1"]}


def test_invert():
    """_invert maps tool codes back to page IDs"""
    assert d._invert({1: ["A", "B"], 2: ["A"]}) == {
        "A": {1, 2},
        "B": {1},
    }


def test_sync_tool_docs_no_changes(mocker, cli):
    """No BookStack writes occur when tags already match"""
    mocker.patch.object(d, "airtable")
    mocker.patch.object(d, "wiki")
    mocker.patch.object(
        d,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1"]},
            {421: ["3D1"]},
        ),
    )
    d.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
    ]
    d.airtable.get_clearance_codes.return_value = [{"code": "3D"}]
    d.wiki.get_page_tags.side_effect = lambda page_id: {
        47: [{"name": "tool_code", "value": "3D1"}],
        421: [{"name": "tool_code", "value": "3D1"}],
    }[page_id]

    got = cli("sync_tool_docs", ["--apply"])

    assert got[0]["changes"] == []
    assert got[0]["unknown_tool_codes"] == []
    assert got[0]["missing_tutorials"] == []
    assert got[0]["unmapped_tools"] == []
    d.wiki.update_page_tags.assert_not_called()


def test_sync_tool_docs_applies_changes(mocker, cli):
    """tool_code tags are replaced while preserving other tags"""
    mocker.patch.object(d, "airtable")
    mocker.patch.object(d, "wiki")
    mocker.patch.object(
        d,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1", "3D2"]},
            {421: ["3D1"]},
        ),
    )
    d.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
        {"fields": {"Tool Code": "3D2"}},
    ]
    d.airtable.get_clearance_codes.return_value = [{"code": "3D"}]
    d.wiki.get_page_tags.side_effect = lambda page_id: {
        47: [
            {"name": "tool_code", "value": "3D1"},
            {"name": "status", "value": "INCOMPLETE"},
        ],
        421: [{"name": "tool_code", "value": "3D1"}],
    }[page_id]

    got = cli("sync_tool_docs", ["--apply"])

    assert got[0]["changes"] == [
        {
            "kind": "clearance",
            "page_id": 47,
            "old_tool_codes": ["3D1"],
            "new_tool_codes": ["3D1", "3D2"],
        }
    ]
    d.wiki.update_page_tags.assert_called_once_with(
        47,
        [
            {"name": "status", "value": "INCOMPLETE"},
            {"name": "tool_code", "value": "3D1"},
            {"name": "tool_code", "value": "3D2"},
        ],
    )


def test_sync_tool_docs_filter_limits_updates(mocker, cli):
    """--filter only touches selected tool codes"""
    mocker.patch.object(d, "airtable")
    mocker.patch.object(d, "wiki")
    mocker.patch.object(
        d,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1", "3D2"]},
            {421: ["3D1", "3D2"]},
        ),
    )
    d.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
        {"fields": {"Tool Code": "3D2"}},
    ]
    d.airtable.get_clearance_codes.return_value = [{"code": "3D"}]
    d.wiki.get_page_tags.return_value = []

    got = cli("sync_tool_docs", ["--filter=3D2"])

    assert got[0]["changes"] == [
        {
            "kind": "clearance",
            "page_id": 47,
            "old_tool_codes": [],
            "new_tool_codes": ["3D2"],
        },
        {
            "kind": "tutorial",
            "page_id": 421,
            "old_tool_codes": [],
            "new_tool_codes": ["3D2"],
        },
    ]
    assert got[0]["missing_tutorials"] == []
    d.wiki.update_page_tags.assert_not_called()


def test_sync_tool_docs_reports_unknown_and_missing_tutorial(mocker, cli):
    """Unknown Airtable codes are skipped; clearance-only tools are reported"""
    mocker.patch.object(d, "airtable")
    mocker.patch.object(d, "wiki")
    mocker.patch.object(
        d,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1", "OLD"]},
            {421: ["3D1"]},
        ),
    )
    d.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
    ]
    d.airtable.get_clearance_codes.return_value = [{"code": "3D"}]
    d.wiki.get_page_tags.return_value = [
        {"name": "tool_code", "value": "3D1"},
    ]

    got = cli("sync_tool_docs", [])

    assert got[0]["unknown_tool_codes"] == [
        {"page_id": 47, "tool_code": "OLD"}
    ]
    assert got[0]["missing_tutorials"] == []
    assert got[0]["changes"] == []


def test_sync_tool_docs_missing_tutorial_reported(mocker, cli):
    """Tools with a clearance but no tutorial mapping are surfaced"""
    mocker.patch.object(d, "airtable")
    mocker.patch.object(d, "wiki")
    mocker.patch.object(
        d,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1", "MDP"]},
            {421: ["3D1"]},
        ),
    )
    d.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
        {"fields": {"Tool Code": "MDP"}},
    ]
    d.airtable.get_clearance_codes.return_value = [{"code": "3D"}, {"code": "MDP"}]
    d.wiki.get_page_tags.return_value = []

    got = cli("sync_tool_docs", [])

    assert got[0]["missing_tutorials"] == ["MDP"]


def test_sync_tool_docs_reports_unmapped_tool_with_clearance(mocker, cli):
    """Airtable tools with a clearance but no mapping entry are surfaced"""
    mocker.patch.object(d, "airtable")
    mocker.patch.object(d, "wiki")
    mocker.patch.object(
        d,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1"]},
            {421: ["3D1"]},
        ),
    )
    d.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
        {"fields": {"Tool Code": "MDP"}},
    ]
    d.airtable.get_clearance_codes.return_value = [{"code": "3D"}, {"code": "MDP"}]
    d.wiki.get_page_tags.return_value = []

    got = cli("sync_tool_docs", [])

    assert got[0]["unmapped_tools"] == [
        {"tool_code": "MDP", "clearance_code": "MDP"}
    ]
