"""Verify wiki editor support API endpoints"""

# pylint: skip-file

from protohaven_api.handlers import wiki
from protohaven_api.testing import fixture_client  # noqa: F401


def test_wiki_tool_codes(client, mocker):
    """Tool codes are served from the Airtable helper for the wiki editor"""
    mocker.patch.object(
        wiki.airtable,
        "get_tool_code_options",
        return_value=[{"code": "LS1", "name": "Laser Saw", "area": "Shop"}],
    )
    response = client.get("/wiki/tool_codes")
    assert response.status_code == 200
    assert response.json == [{"code": "LS1", "name": "Laser Saw", "area": "Shop"}]


def test_wiki_maintenance_options(client, mocker):
    """Maintenance levels, Asana sections and book slugs are exposed for the wiki editor"""
    mocker.patch.object(
        wiki.tasks, "get_maintenance_levels", return_value=["tech_ready"]
    )
    mocker.patch.object(
        wiki.tasks, "get_maintenance_sections", return_value=["Woodshop"]
    )
    mocker.patch.object(
        wiki,
        "get_config",
        return_value=["maintenance-tech-ready", "it-maintenance"],
    )
    response = client.get("/wiki/maintenance_options")
    assert response.status_code == 200
    assert response.json == {
        "levels": ["tech_ready"],
        "sections": ["Woodshop"],
        "books": ["maintenance-tech-ready", "it-maintenance"],
    }
