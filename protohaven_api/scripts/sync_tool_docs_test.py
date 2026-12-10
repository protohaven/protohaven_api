# pylint: skip-file
"""Tests for the BookStack tool doc sync script"""

from protohaven_api.scripts import sync_tool_docs as s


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
    clearance, tutorial = s.load_tool_doc_mapping(path)
    assert clearance == {47: ["3D1", "3D2"]}
    assert tutorial == {421: ["3D1"]}


def test_invert():
    """_invert maps tool codes back to page IDs"""
    assert s._invert({1: ["A", "B"], 2: ["A"]}) == {
        "A": {1, 2},
        "B": {1},
    }


def test_run_no_changes(mocker):
    """No BookStack writes occur when tags already match"""
    mocker.patch.object(s, "airtable")
    mocker.patch.object(s, "wiki")
    mocker.patch.object(
        s,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1"]},
            {421: ["3D1"]},
        ),
    )
    s.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
    ]
    s.airtable.get_clearance_codes.return_value = [{"code": "3D"}]
    s.wiki.get_page_tags.side_effect = lambda page_id: {
        47: [{"name": "tool_code", "value": "3D1"}],
        421: [{"name": "tool_code", "value": "3D1"}],
    }[page_id]

    got = s.run(apply=True)

    assert got["changes"] == []
    assert got["unknown_tool_codes"] == []
    assert got["missing_tutorials"] == []
    assert got["unmapped_tools"] == []
    s.wiki.update_page_tags.assert_not_called()


def test_run_applies_changes(mocker):
    """tool_code tags are replaced while preserving other tags"""
    mocker.patch.object(s, "airtable")
    mocker.patch.object(s, "wiki")
    mocker.patch.object(
        s,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1", "3D2"]},
            {421: ["3D1"]},
        ),
    )
    s.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
        {"fields": {"Tool Code": "3D2"}},
    ]
    s.airtable.get_clearance_codes.return_value = [{"code": "3D"}]
    s.wiki.get_page_tags.side_effect = lambda page_id: {
        47: [
            {"name": "tool_code", "value": "3D1"},
            {"name": "status", "value": "INCOMPLETE"},
        ],
        421: [{"name": "tool_code", "value": "3D1"}],
    }[page_id]

    got = s.run(apply=True)

    assert got["changes"] == [
        {
            "kind": "clearance",
            "page_id": 47,
            "old_tool_codes": ["3D1"],
            "new_tool_codes": ["3D1", "3D2"],
        }
    ]
    s.wiki.update_page_tags.assert_called_once_with(
        47,
        [
            {"name": "status", "value": "INCOMPLETE"},
            {"name": "tool_code", "value": "3D1"},
            {"name": "tool_code", "value": "3D2"},
        ],
    )


def test_run_filter_limits_updates(mocker):
    """filter_codes only touches selected tool codes"""
    mocker.patch.object(s, "airtable")
    mocker.patch.object(s, "wiki")
    mocker.patch.object(
        s,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1", "3D2"]},
            {421: ["3D1", "3D2"]},
        ),
    )
    s.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
        {"fields": {"Tool Code": "3D2"}},
    ]
    s.airtable.get_clearance_codes.return_value = [{"code": "3D"}]
    s.wiki.get_page_tags.return_value = []

    got = s.run(filter_codes={"3D2"})

    assert got["changes"] == [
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
    assert got["missing_tutorials"] == []
    s.wiki.update_page_tags.assert_not_called()


def test_run_reports_unknown_and_missing_tutorial(mocker):
    """Unknown Airtable codes are skipped; clearance-only tools are reported"""
    mocker.patch.object(s, "airtable")
    mocker.patch.object(s, "wiki")
    mocker.patch.object(
        s,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1", "OLD"]},
            {421: ["3D1"]},
        ),
    )
    s.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
    ]
    s.airtable.get_clearance_codes.return_value = [{"code": "3D"}]
    s.wiki.get_page_tags.return_value = [
        {"name": "tool_code", "value": "3D1"},
    ]

    got = s.run()

    assert got["unknown_tool_codes"] == [{"page_id": 47, "tool_code": "OLD"}]
    assert got["missing_tutorials"] == []
    assert got["changes"] == []


def test_run_missing_tutorial_reported(mocker):
    """Tools with a clearance but no tutorial mapping are surfaced"""
    mocker.patch.object(s, "airtable")
    mocker.patch.object(s, "wiki")
    mocker.patch.object(
        s,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1", "MDP"]},
            {421: ["3D1"]},
        ),
    )
    s.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
        {"fields": {"Tool Code": "MDP"}},
    ]
    s.airtable.get_clearance_codes.return_value = [{"code": "3D"}, {"code": "MDP"}]
    s.wiki.get_page_tags.return_value = []

    got = s.run()

    assert got["missing_tutorials"] == ["MDP"]


def test_run_reports_unmapped_tool_with_clearance(mocker):
    """Airtable tools with a clearance but no mapping entry are surfaced"""
    mocker.patch.object(s, "airtable")
    mocker.patch.object(s, "wiki")
    mocker.patch.object(
        s,
        "load_tool_doc_mapping",
        return_value=(
            {47: ["3D1"]},
            {421: ["3D1"]},
        ),
    )
    s.airtable.get_tools.return_value = [
        {"fields": {"Tool Code": "3D1"}},
        {"fields": {"Tool Code": "MDP"}},
    ]
    s.airtable.get_clearance_codes.return_value = [{"code": "3D"}, {"code": "MDP"}]
    s.wiki.get_page_tags.return_value = []

    got = s.run()

    assert got["unmapped_tools"] == [{"tool_code": "MDP", "clearance_code": "MDP"}]


def test_init_connector_for_environment_prod(mocker):
    """Prod server mode initializes the production connector"""
    mocker.patch.object(s, "get_config", return_value="PROD")
    mocker.patch.object(s, "init_connector")

    s.init_connector_for_environment()

    s.init_connector.assert_called_once_with(s.Connector)


def test_init_connector_for_environment_dev(mocker):
    """Non-prod server mode initializes the dev connector"""
    mocker.patch.object(s, "get_config", return_value="dev")
    mocker.patch.object(s, "init_connector")

    s.init_connector_for_environment()

    s.init_connector.assert_called_once_with(s.DevConnector)


def test_main(capsys, mocker):
    """main initializes the connector, parses filter args, and prints YAML"""
    mocker.patch.object(s, "get_config", return_value="INFO")
    mocker.patch.object(s, "init_connector_for_environment")
    mocker.patch.object(
        s,
        "run",
        return_value={
            "changes": [],
            "unknown_tool_codes": [],
            "missing_tutorials": [],
            "unmapped_tools": [],
        },
    )

    assert s.main(["--filter=3D1,3D2"]) == 0
    s.init_connector_for_environment.assert_called_once_with()
    s.run.assert_called_once_with(apply=False, filter_codes={"3D1", "3D2"})
    assert "- changes: []" in capsys.readouterr().out
