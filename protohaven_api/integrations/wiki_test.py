"""Tests for Bookstack integration helpers"""

from protohaven_api.integrations import wiki


def test_get_page_tags(mocker):
    """Page tags are extracted from the BookStack REST response"""
    connector = mocker.patch.object(wiki, "get_connector")
    connector.return_value.bookstack_request.return_value = {
        "tags": [{"name": "tool_code", "value": "3D1"}]
    }
    assert wiki.get_page_tags(47) == [{"name": "tool_code", "value": "3D1"}]
    connector.return_value.bookstack_request.assert_called_once_with(
        "GET", "/api/pages/47"
    )


def test_get_page_tags_missing(mocker):
    """A page without tags returns an empty list"""
    connector = mocker.patch.object(wiki, "get_connector")
    connector.return_value.bookstack_request.return_value = {}
    assert wiki.get_page_tags(47) == []


def test_update_page_tags(mocker):
    """Tag replacement is delegated to the BookStack REST API"""
    connector = mocker.patch.object(wiki, "get_connector")
    tags = [{"name": "tool_code", "value": "3D1"}]
    wiki.update_page_tags(47, tags)
    connector.return_value.bookstack_request.assert_called_once_with(
        "PUT", "/api/pages/47", json={"tags": tags}
    )


def test_get_users_paginates(mocker):
    """All pages of BookStack users are fetched via the REST API"""
    connector = mocker.patch.object(wiki, "get_connector")
    connector.return_value.bookstack_request.side_effect = [
        {"data": [{"id": 1, "email": "a@example.com"}], "total": 2},
        {"data": [{"id": 2, "email": "b@example.com"}], "total": 2},
    ]
    assert wiki.get_users() == [
        {"id": 1, "email": "a@example.com"},
        {"id": 2, "email": "b@example.com"},
    ]
    assert connector.return_value.bookstack_request.call_args_list == [
        mocker.call("GET", "/api/users?count=500&offset=0"),
        mocker.call("GET", "/api/users?count=500&offset=1"),
    ]


def test_get_users_empty(mocker):
    """An empty user list terminates after one request"""
    connector = mocker.patch.object(wiki, "get_connector")
    connector.return_value.bookstack_request.return_value = {"data": [], "total": 0}
    assert wiki.get_users() == []
    connector.return_value.bookstack_request.assert_called_once()
