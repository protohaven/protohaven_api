# pylint: skip-file
"""Tests for the Headscale integration."""

from protohaven_api.integrations import headscale as h


def test_list_from_response_handles_bare_list():
    assert h._list_from_response([{"id": 1}], "users") == [{"id": 1}]


def test_list_from_response_handles_wrapped_list():
    assert h._list_from_response({"nodes": [{"id": 2}]}, "nodes") == [{"id": 2}]


def test_list_from_response_handles_other_shapes():
    assert h._list_from_response({}, "nodes") == []
    assert h._list_from_response(None, "nodes") == []


def test_get_users(mocker):
    mock = mocker.patch.object(h, "get_connector")
    mock.return_value.headscale_request.return_value = {
        "users": [{"id": "u1", "email": "a@example.com"}]
    }
    assert h.get_users() == [{"id": "u1", "email": "a@example.com"}]
    mock.return_value.headscale_request.assert_called_once_with("GET", "/api/v1/user")


def test_get_nodes(mocker):
    mock = mocker.patch.object(h, "get_connector")
    mock.return_value.headscale_request.return_value = {
        "nodes": [{"id": "n1", "name": "node"}]
    }
    assert h.get_nodes() == [{"id": "n1", "name": "node"}]
    mock.return_value.headscale_request.assert_called_once_with("GET", "/api/v1/node")


def test_delete_node(mocker):
    mock = mocker.patch.object(h, "get_connector")
    h.delete_node("n1")
    mock.return_value.headscale_request.assert_called_once_with(
        "DELETE", "/api/v1/node/n1"
    )
