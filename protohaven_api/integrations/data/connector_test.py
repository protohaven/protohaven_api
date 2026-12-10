"""Tests for data connector"""

import json

import pytest

from protohaven_api.integrations.data import connector as con
from protohaven_api.integrations.data import dev_connector as devcon


@pytest.fixture(name="c")
def fixture_connector(mocker):
    """Provide connector fixture"""
    mocker.patch.object(con.requests, "request")
    mocker.patch.object(con, "asana")
    mocker.patch.object(con, "SquareClient")
    mocker.patch.object(con, "discord_bot")
    mocker.patch.object(con.time, "sleep")
    return con.Connector()


def test_airtable_read_retry(mocker, c):
    """ReadTimeout triggers a retry on get requests to Airtable"""
    con.requests.request.side_effect = [
        con.requests.exceptions.ReadTimeout("Whoopsie"),
        mocker.MagicMock(status_code=200, content=json.dumps(True)),
    ]
    status, content = c.db_request("GET", "tools_and_equipment", "tools")
    assert status == 200
    assert content is True
    con.time.sleep.assert_called()


def test_airtable_read_retries_invalid_json(mocker, c):
    """A transient non-JSON DB response retries and recovers on GET"""
    con.requests.request.side_effect = [
        mocker.MagicMock(status_code=502, content=b"<html>Bad Gateway</html>"),
        mocker.MagicMock(status_code=200, content=json.dumps({"records": []})),
    ]
    status, content = c.db_request("GET", "tools_and_equipment", "tools")
    assert status == 200
    assert content == {"records": []}
    con.time.sleep.assert_called()


def test_airtable_read_returns_raw_content_on_invalid_json(mocker, c):
    """After retries, invalid non-JSON is returned for a clearer caller error"""
    con.requests.request.side_effect = [
        mocker.MagicMock(status_code=502, content=b"<html>Bad Gateway</html>")
    ] * 3
    status, content = c.db_request("GET", "tools_and_equipment", "tools")
    assert status == 502
    assert content == b"<html>Bad Gateway</html>"


def test_airtable_read_max_retries(c):
    """Too many retries eventually causes a failure"""
    con.requests.request.side_effect = [
        con.requests.exceptions.ReadTimeout("Whoopsie"),
        con.requests.exceptions.ReadTimeout("Whoopsie again"),
        con.requests.exceptions.ReadTimeout("Last Fail"),
    ]
    with pytest.raises(con.requests.exceptions.ReadTimeout):
        c.db_request("GET", "tools_and_equipment", "tools")


def test_airtable_write_read_timeout_retries_when_requested(mocker, c):
    """Write requests retry read timeouts only when explicitly requested"""
    con.requests.request.side_effect = [
        con.requests.exceptions.ReadTimeout("Whoopsie"),
        mocker.MagicMock(status_code=200, content=json.dumps({"id": "rec1"})),
    ]
    status, content = c.db_request(
        "POST",
        "people",
        "sign_ins",
        data={"records": []},
        retry_timeouts=True,
    )
    assert status == 200
    assert content == {"id": "rec1"}
    con.time.sleep.assert_called_once()


def test_airtable_write_read_timeout_raises_by_default(c):
    """Write requests do not retry read timeouts without an explicit opt-in"""
    con.requests.request.side_effect = [con.requests.exceptions.ReadTimeout("Whoopsie")]
    with pytest.raises(con.requests.exceptions.ReadTimeout):
        c.db_request("POST", "people", "sign_ins", data={"records": []})
    assert con.requests.request.call_count == 1  # pylint: disable=no-member
    con.time.sleep.assert_not_called()


def test_airtable_meta_request(mocker, c):
    """Airtable schema metadata is fetched from the meta endpoint"""
    mocker.patch.object(
        con,
        "get_config",
        return_value={
            "requests": {"url": "https://api.airtable.com/v0/"},
            "data": {
                "class_automation": {
                    "token": "tok",  # pragma: allowlist secret
                    "base_id": "app123",
                }
            },
        },
    )
    con.requests.request.return_value = mocker.Mock(
        status_code=200, content=b'{"tables": []}'
    )

    assert c.airtable_meta_request("class_automation") == (200, {"tables": []})
    assert con.requests.request.call_args.args[1].endswith(  # pylint: disable=no-member
        "/meta/bases/app123/tables"
    )


def test_neon_request_ok(mocker, c):
    """A successful Neon request is returned directly"""
    con.requests.request.return_value = mocker.Mock(
        status_code=200, json=lambda: {"key": "value"}
    )
    mock_cs = mocker.patch.object(c, "cache_server_request")
    assert c.neon_request("api_key", "/accounts/1") == {"key": "value"}
    con.requests.request.assert_called_once()  # pylint: disable=no-member
    mock_cs.assert_not_called()


def test_neon_request_retry_limit(mocker, c):
    """Test endpoint returning a non-ok response"""
    con.requests.request.return_value = mocker.Mock(
        status_code=404, content=b"Not Found"
    )
    with pytest.raises(RuntimeError, match="neon_request"):
        c.neon_request("api_key", "/other_endpoint")


def test_neon_request_retry_success(mocker, c):
    """Test endpoint returning a non-ok response"""
    con.requests.request.side_effect = [
        mocker.Mock(status_code=404, content=b"Not Found"),
        mocker.Mock(status_code=200, json=lambda: "ok"),
    ]
    assert c.neon_request("api_key", "/other_endpoint") == "ok"
    con.time.sleep.assert_called()


def test_neon_request_retry_success_after_read_timeout(mocker, c):
    """ReadTimeout on a Neon request is retried."""
    con.requests.request.side_effect = [
        con.requests.exceptions.ReadTimeout("Whoopsie"),
        mocker.Mock(status_code=200, json=lambda: "ok"),
    ]
    assert c.neon_request("api_key", "/other_endpoint") == "ok"
    con.time.sleep.assert_called_once()


def test_neon_request_read_timeout_limit(c):
    """ReadTimeout is retried until the configured attempt limit is reached."""
    con.requests.request.side_effect = [
        con.requests.exceptions.ReadTimeout("Whoopsie"),
        con.requests.exceptions.ReadTimeout("Whoopsie again"),
        con.requests.exceptions.ReadTimeout("Last fail"),
    ]
    with pytest.raises(con.requests.exceptions.ReadTimeout):
        c.neon_request("api_key", "/other_endpoint")
    assert con.requests.request.call_count == 3  # pylint: disable=no-member
    assert con.time.sleep.call_count == 2


def test_bookstack_download(mocker, tmp_path, c):
    """Tests the bookstack_download method under happy path"""
    mocker.patch.object(
        con,
        "get_config",
        side_effect=lambda key: "mock_key" if "api_key" in key else "mock_url",
    )

    mock_response = mocker.MagicMock()
    mock_response.raw.stream.return_value = [b"test data"]
    mock_response.raise_for_status = mocker.Mock()
    mocker.patch.object(con.requests, "get", return_value=mock_response)

    dest = tmp_path / "testfile"
    file_size = c.bookstack_download("api_suffix", dest)

    assert file_size == len(b"test data")
    with open(dest, "rb") as f:
        assert f.read() == b"test data"
    mock_response.raise_for_status.assert_called_once()


def test_bookstack_download_zero_bytes(mocker, tmp_path, c):
    """Ensures exception thrown on zero-byte download"""
    mocker.patch.object(
        con,
        "get_config",
        side_effect=lambda key: "mock_key" if "api_key" in key else "mock_url",
    )

    mock_response = mocker.MagicMock()
    mock_response.raw.stream.return_value = [b""]
    mock_response.raise_for_status = mocker.Mock()
    mocker.patch.object(con.requests, "get", return_value=mock_response)

    dest = tmp_path / "testfile"

    with pytest.raises(ValueError):
        c.bookstack_download("api_suffix", dest)

    mock_response.raise_for_status.assert_called_once()


def test_bookstack_request_success(mocker):
    """Test bookstack_request with a successful JSON response"""
    mocker.patch.object(
        con,
        "get_config",
        side_effect=lambda v, default=None: {  # pylint: disable=unnecessary-lambda
            "bookstack/base_url": "http://example.com",
            "bookstack/api_key": "test-api-key",  # pragma: allowlist secret
            "connector/timeout": 5.0,
        }.get(v, default),
    )
    mock_request = mocker.patch.object(
        con.requests,
        "request",
        return_value=mocker.Mock(status_code=200, json=lambda: {"key": "value"}),
    )

    c = con.Connector()
    response = c.bookstack_request("GET", "/api/data")

    mock_request.assert_called_once_with(
        "GET",
        "http://example.com/api/data",
        headers={"X-Protohaven-Bookstack-API-Key": "test-api-key"},
        timeout=5.0,
    )
    assert response == {"key": "value"}


def test_bookstack_request_failure(mocker):
    """Test bookstack_request with a non-200 response"""
    mocker.patch.object(
        con,
        "get_config",
        side_effect=lambda v, default=None: {  # pylint: disable=unnecessary-lambda
            "bookstack/base_url": "http://example.com",
            "bookstack/api_key": "test-api-key",  # pragma: allowlist secret
            "connector/timeout": 5.0,
        }.get(v, default),
    )
    mocker.patch.object(
        con.requests,
        "request",
        return_value=mocker.Mock(status_code=404, content="Not Found"),
    )

    c = con.Connector()

    with pytest.raises(RuntimeError) as exc_info:
        c.bookstack_request("GET", "/api/data")

    assert "404: Not Found" in str(exc_info.value)


def test_bookstack_api_request_success(mocker):
    """BookStack REST requests use the standard Token authorization header"""
    mocker.patch.object(
        con,
        "get_config",
        side_effect=lambda v, default=None: {  # pylint: disable=unnecessary-lambda
            "bookstack/base_url": "http://example.com",
            "bookstack/api_key": "id:secret",  # pragma: allowlist secret
            "connector/timeout": 5.0,
        }.get(v, default),
    )
    mocker.patch.object(con.os, "getenv", return_value=None)
    mock_request = mocker.patch.object(
        con.requests,
        "request",
        return_value=mocker.Mock(status_code=200, json=lambda: {"tags": []}),
    )

    c = con.Connector()
    response = c.bookstack_api_request("PUT", "/api/pages/47", json={"tags": []})

    mock_request.assert_called_once_with(
        "PUT",
        "http://example.com/api/pages/47",
        headers={"Authorization": "Token id:secret"},
        timeout=5.0,
        json={"tags": []},
    )
    assert response == {"tags": []}


def test_bookstack_api_request_separate_token_id_and_secret(mocker):
    """BookStack REST auth can be built from separate token id and secret"""
    mocker.patch.object(
        con,
        "get_config",
        side_effect=lambda v, default=None: {  # pylint: disable=unnecessary-lambda
            "bookstack/base_url": "http://example.com",
            "bookstack/api_key": "legacy",  # pragma: allowlist secret
            "connector/timeout": 5.0,
        }.get(v, default),
    )
    mocker.patch.object(
        con.os,
        "getenv",
        side_effect=lambda key, default=None: {
            "PH_BOOKSTACK_API_TOKEN": None,
            "PH_BOOKSTACK_API_TOKEN_ID": "id",
            "PH_BOOKSTACK_API_TOKEN_SECRET": "secret",  # pragma: allowlist secret
        }.get(key, default),
    )
    mock_request = mocker.patch.object(
        con.requests,
        "request",
        return_value=mocker.Mock(status_code=200, json=lambda: {"tags": []}),
    )

    c = con.Connector()
    c.bookstack_api_request("GET", "/api/pages/47")

    mock_request.assert_called_once_with(
        "GET",
        "http://example.com/api/pages/47",
        headers={"Authorization": "Token id:secret"},
        timeout=5.0,
    )


def test_bookstack_api_request_rejects_missing_token_pair(mocker, c):
    """BookStack REST requests fail clearly when no token pair is configured"""
    mocker.patch.object(
        con,
        "get_config",
        side_effect=lambda v, default=None: {  # pylint: disable=unnecessary-lambda
            "bookstack/base_url": "http://example.com",
            "bookstack/api_key": "not-a-token-pair",  # pragma: allowlist secret
            "connector/timeout": 5.0,
        }.get(v, default),
    )
    mocker.patch.object(con.os, "getenv", return_value=None)

    with pytest.raises(RuntimeError, match="not configured correctly"):
        c.bookstack_api_request("GET", "/api/pages/47")
    con.requests.request.assert_not_called()


def test_bookstack_api_request_failure(mocker):
    """BookStack REST requests raise on non-success responses"""
    mocker.patch.object(
        con,
        "get_config",
        side_effect=lambda v, default=None: {  # pylint: disable=unnecessary-lambda
            "bookstack/base_url": "http://example.com",
            "bookstack/api_key": "id:secret",  # pragma: allowlist secret
            "connector/timeout": 5.0,
        }.get(v, default),
    )
    mocker.patch.object(con.os, "getenv", return_value=None)
    mocker.patch.object(
        con.requests,
        "request",
        return_value=mocker.Mock(status_code=404, content="Not Found"),
    )

    c = con.Connector()

    with pytest.raises(RuntimeError) as exc_info:
        c.bookstack_api_request("PUT", "/api/pages/47", json={})

    assert "404: Not Found" in str(exc_info.value)


@pytest.mark.parametrize(
    "response_content,json_error,expected_result,expected_error",
    [
        (
            {"success": True},
            None,
            {"success": True},
            None,
        ),
        (
            b"Server Error",
            None,
            None,
            "returned 500",
        ),
        (
            b"Non-JSON response",
            con.requests.exceptions.JSONDecodeError("Error", "doc", 0),
            b"Non-JSON response",
            None,
        ),
    ],
)
def test_eventbrite_request(
    mocker, response_content, json_error, expected_result, expected_error
):
    """Test Eventbrite request with various scenarios"""
    mock_response = mocker.Mock()
    mock_response.status_code = 200 if expected_result else 500
    mock_response.json.return_value = response_content
    mock_response.content = response_content
    if json_error:
        mock_response.json.side_effect = json_error

    mocker.patch.object(con.requests, "request", return_value=mock_response)
    mocker.patch.object(
        con,
        "get_config",
        side_effect={
            "connector/timeout": 5.0,
            "eventbrite/base_url": "https://api.eventbrite.com/",
            "eventbrite/token": "test_token",
        }.get,
    )

    connector = con.Connector()
    if expected_error:
        with pytest.raises(RuntimeError) as excinfo:
            connector.eventbrite_request("GET", "/test")
        assert expected_error in str(excinfo.value)
    else:
        result = connector.eventbrite_request("GET", "/test")
        assert result == expected_result


def test_cache_server_request(mocker):
    """cache_server_request makes GET to cache server and returns JSON."""
    mock_response = mocker.MagicMock(status_code=200)
    mock_response.json.return_value = [{"a": 1}]
    mocker.patch.object(con.requests, "request", return_value=mock_response)
    mocker.patch.object(
        con,
        "get_config",
        side_effect={
            "cache_server/base_url": "http://localhost:5001",
            "connector/timeout": 5.0,
            "connector/num_attempts": 3,
            "connector/max_retry_delay_sec": 1,
        }.get,
    )

    connector = con.Connector()
    result = connector.cache_server_request("/find_best_match", {"search": "Alice"})
    assert result == [{"a": 1}]
    con.requests.request.assert_called_with(  # pylint: disable=no-member
        "GET",
        "http://localhost:5001/find_best_match",
        params={"search": "Alice"},
        timeout=5.0,
    )


def test_cache_server_request_http_error(mocker):
    """cache_server_request raises RuntimeError on non-200 response."""
    mock_response = mocker.MagicMock(status_code=500, content=b"Server Error")
    mocker.patch.object(con.requests, "request", return_value=mock_response)
    mocker.patch.object(
        con,
        "get_config",
        side_effect={
            "cache_server/base_url": "http://localhost:5001",
            "connector/timeout": 5.0,
            "connector/num_attempts": 3,
            "connector/max_retry_delay_sec": 1,
        }.get,
    )

    connector = con.Connector()
    with pytest.raises(RuntimeError, match="returned 500"):
        connector.cache_server_request("/get", {"key": "foo"})


def test_parse_nocodb_tables():
    """connector/nocodb_tables is parsed as a whitespace-tolerant CSV set."""
    # pylint: disable=protected-access
    assert con.Connector._parse_nocodb_tables(None) == set()
    assert con.Connector._parse_nocodb_tables("") == set()
    assert con.Connector._parse_nocodb_tables("sign_ins, tools") == {
        "sign_ins",
        "tools",
    }
    assert con.Connector._parse_nocodb_tables("people/sign_ins, sign_ins") == {
        "people/sign_ins",
        "sign_ins",
    }


def test_connector_db_format_routes_configured_tables(mocker):
    """Connector routes configured table names to NocoDB, defaulting to Airtable."""
    mocker.patch.object(
        con,
        "get_config",
        side_effect={
            "connector/timeout": 5.0,
            "connector/backup_timeout": 300.0,
            "connector/num_attempts": 3,
            "connector/max_retry_delay_sec": 1.0,
            "connector/nocodb_tables": "sign_ins, people/recertification",
        }.get,
    )

    c = con.Connector()
    assert c.db_format("people", "sign_ins") == "nocodb"
    assert c.db_format("people", "recertification") == "nocodb"
    assert c.db_format("people", "storage_agreements") == "airtable"
    assert c.db_format() == "airtable"


def test_connector_db_format_uses_db_mode_for_unlisted_tables(mocker):
    """Unlisted tables follow general/db_mode instead of a hard-coded format."""
    mocker.patch.object(
        con,
        "get_config",
        side_effect={
            "connector/timeout": 5.0,
            "connector/backup_timeout": 300.0,
            "connector/num_attempts": 3,
            "connector/max_retry_delay_sec": 1.0,
            "connector/nocodb_tables": "sign_ins",
            "general/db_mode": "nocodb",
        }.get,
    )

    c = con.Connector()
    assert c.db_format("people", "sign_ins") == "nocodb"
    assert c.db_format("people", "storage_agreements") == "nocodb"


def test_dev_connector_db_format_ignores_nocodb_tables(mocker):
    """DevConnector keeps the global db_mode behavior, ignoring per-table routing."""
    mocker.patch.object(
        con,
        "get_config",
        side_effect={
            "connector/timeout": 5.0,
            "connector/backup_timeout": 300.0,
            "connector/num_attempts": 3,
            "connector/max_retry_delay_sec": 1.0,
            "connector/nocodb_tables": "sign_ins",
        }.get,
    )
    mocker.patch.object(
        devcon,
        "get_config",
        side_effect={"general/db_mode": "airtable"}.get,
    )

    c = devcon.DevConnector()
    assert c.db_format("people", "sign_ins") == "airtable"
