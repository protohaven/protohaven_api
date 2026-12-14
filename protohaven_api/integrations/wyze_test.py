"""Test of methods in wyze integration"""

# pylint: disable=protected-access

import pytest
import requests

from protohaven_api.integrations import wyze as w


@pytest.fixture(autouse=True)
def clear_wyze_cache():
    """Keep Wyze's module-level TTL cache isolated between tests."""
    w._wyze_cache.clear()
    yield
    w._wyze_cache.clear()


def test_get_door_states(mocker):
    """Test get_door_states for proper door state extraction"""
    m = mocker.Mock()
    m.nickname = "Front Door"
    m.mac = "00:11:22:33:44:55"
    m.is_online = True
    m.open_close_state = True

    mocker.patch.object(w, "get_connector")
    w.get_connector().wyze_client.return_value = mocker.MagicMock(
        entry_sensors=mocker.MagicMock(list=lambda: [m])
    )

    expected = [
        {
            "name": "Front Door",
            "mac": "00:11:22:33:44:55",
            "is_online": True,
            "open_close_state": True,
        }
    ]

    result = list(w.get_door_states())
    assert result == expected


def test_get_camera_states(mocker):
    """Test get_camera_states function"""
    m = mocker.Mock()
    m.nickname = "Camera 1"
    m.mac = "00:11:22:33:44:55"
    m.is_online = True

    mocker.patch.object(w, "get_connector")
    w.get_connector().wyze_client.return_value = mocker.MagicMock(
        cameras=mocker.MagicMock(list=lambda: [m])
    )

    expected_result = [
        {"name": "Camera 1", "mac": "00:11:22:33:44:55", "is_online": True}
    ]
    result = list(w.get_camera_states())
    assert result == expected_result


def test_get_door_states_caches_wyze_response(mocker):
    """Door states reuse the cached Wyze response until the TTL expires."""
    m = mocker.Mock()
    m.nickname = "Front Door"
    m.mac = "00:11:22:33:44:55"
    m.is_online = True
    m.open_close_state = True

    list_fn = mocker.Mock(return_value=[m])
    client = mocker.MagicMock(entry_sensors=mocker.MagicMock(list=list_fn))
    mocker.patch.object(w, "get_connector")
    w.get_connector().wyze_client.return_value = client

    expected = [
        {
            "name": "Front Door",
            "mac": "00:11:22:33:44:55",
            "is_online": True,
            "open_close_state": True,
        }
    ]

    assert list(w.get_door_states()) == expected
    assert list(w.get_door_states()) == expected
    list_fn.assert_called_once()


def test_get_door_states_retries_http_429_with_backoff(mocker):
    """Transient Wyze HTTP 429s are retried with randomized backoff."""
    m = mocker.Mock()
    m.nickname = "Front Door"
    m.mac = "00:11:22:33:44:55"
    m.is_online = True
    m.open_close_state = True

    http_error = requests.exceptions.HTTPError(response=mocker.Mock(status_code=429))
    list_fn = mocker.Mock(side_effect=[http_error, [m]])
    client = mocker.MagicMock(entry_sensors=mocker.MagicMock(list=list_fn))
    mocker.patch.object(w, "get_connector")
    w.get_connector().wyze_client.return_value = client
    sleep = mocker.patch.object(w.time, "sleep")
    uniform = mocker.patch.object(w.random, "uniform", return_value=1.25)

    expected = [
        {
            "name": "Front Door",
            "mac": "00:11:22:33:44:55",
            "is_online": True,
            "open_close_state": True,
        }
    ]

    assert list(w.get_door_states()) == expected
    assert list_fn.call_count == 2
    uniform.assert_called_once_with(0, 3.0)
    sleep.assert_called_once_with(1.25)


def test_get_door_states_retries_wyze_login_http_429(mocker):
    """Wyze login 429s are retried before fetching door states."""
    m = mocker.Mock()
    m.nickname = "Front Door"
    m.mac = "00:11:22:33:44:55"
    m.is_online = True
    m.open_close_state = True

    http_error = requests.exceptions.HTTPError(response=mocker.Mock(status_code=429))
    client = mocker.MagicMock(entry_sensors=mocker.MagicMock(list=lambda: [m]))
    connector = mocker.MagicMock()
    connector.wyze_client.side_effect = [http_error, client]
    mocker.patch.object(w, "get_connector", return_value=connector)
    sleep = mocker.patch.object(w.time, "sleep")
    uniform = mocker.patch.object(w.random, "uniform", return_value=1.5)

    expected = [
        {
            "name": "Front Door",
            "mac": "00:11:22:33:44:55",
            "is_online": True,
            "open_close_state": True,
        }
    ]

    assert list(w.get_door_states()) == expected
    assert connector.wyze_client.call_count == 2
    uniform.assert_called_once_with(0, 3.0)
    sleep.assert_called_once_with(1.5)


def test_get_door_states_does_not_retry_non_transient_http_error(mocker):
    """Non-transient Wyze HTTP errors propagate immediately."""
    http_error = requests.exceptions.HTTPError(response=mocker.Mock(status_code=401))
    list_fn = mocker.Mock(side_effect=http_error)
    client = mocker.MagicMock(entry_sensors=mocker.MagicMock(list=list_fn))
    mocker.patch.object(w, "get_connector")
    w.get_connector().wyze_client.return_value = client
    sleep = mocker.patch.object(w.time, "sleep")

    with pytest.raises(requests.exceptions.HTTPError):
        list(w.get_door_states())

    list_fn.assert_called_once()
    sleep.assert_not_called()
