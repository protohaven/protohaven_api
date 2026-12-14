"""Test functions for the admin pages"""

# pylint: disable=protected-access
import pytest

from protohaven_api import rbac
from protohaven_api.handlers import admin as a
from protohaven_api.testing import d, fixture_client  # pylint: disable=unused-import


def test_user_clearances_notifies_discord(mocker, client):
    """Test that changes to user clearances pushed to discord"""
    mocker.patch.object(
        rbac, "is_enabled", return_value=False
    )  # Disable to allow testing
    mocker.patch.object(a.mclearance, "update", return_value=[])
    mocker.patch.object(a.comms, "send_discord_message")
    mocker.patch.object(
        a.neon, "resolve_clearance_code_full", side_effect=lambda c: f"{c}: Resolved"
    )

    rep = client.patch(
        "/user/clearances",
        data={"emails": "test@example.com", "codes": "C1,C2"},
    )
    a.comms.send_discord_message.assert_called_once()  # pylint: disable=no-member
    msg = a.comms.send_discord_message.call_args.args[0]  # pylint: disable=no-member
    assert "**Member clearance updates:**" in msg
    assert "`test@example.com` `PATCH` ✅" in msg
    if rep.status_code != 200:
        raise RuntimeError(f"Wanted OK request, got {rep.status_code} {rep.text}")


def test_format_clearance_update_for_discord_success():
    """Test Discord formatting for a successful clearance update"""
    result = {
        "method": "PATCH",
        "delta": ["C1: Resolved", "C2: Resolved"],
        "result": ["C1: Resolved"],
        "status": 200,
        "message": "success",
    }
    got = a._format_clearance_update_for_discord("test@example.com", result)
    assert "- `test@example.com` `PATCH` ✅" in got
    assert "Requested: `C1: Resolved`, `C2: Resolved`" in got
    assert "Changed: `C1: Resolved`" in got
    assert "Status: `200`" not in got
    assert "Error:" not in got


def test_format_clearance_update_for_discord_error():
    """Test Discord formatting for a failed clearance update"""
    result = {
        "method": "PATCH",
        "delta": ["C1: Resolved"],
        "result": [],
        "status": 404,
        "message": "Could not fully resolve all codes",
    }
    got = a._format_clearance_update_for_discord("test@example.com", result)
    assert "- `test@example.com` `PATCH` ❌" in got
    assert "Error: Could not fully resolve all codes" in got
    assert "Status: `404`" in got
    assert "Changed:" not in got


def test_format_codes_for_discord_empty():
    """Test Discord code formatting with no codes"""
    assert a._format_codes_for_discord([]) == "`(none)`"


def test_user_clearances(mocker, client):
    """Test the user_clearances function"""
    mocker.patch.object(
        rbac, "is_enabled", return_value=False
    )  # Disable to allow testing
    mocker.patch.object(a.comms, "send_discord_message")
    mocker.patch.object(
        a.neon, "resolve_clearance_code_full", side_effect=lambda c: f"{c}: Resolved"
    )
    mocker.patch.object(a.mclearance, "update", return_value="Success")
    rep = client.patch(
        "/user/clearances",
        data={"emails": "test@example.com", "codes": "C1,C2"},
    )

    assert rep.status_code == 200
    a.mclearance.update.assert_called_with(  # pylint: disable=no-member
        "test@example.com", "PATCH", ["C1: Resolved", "C2: Resolved"]
    )


def test_user_clearances_resolve_failure(mocker, client):
    """Test the user_clearances function when not all clearances resolve"""
    mocker.patch.object(
        rbac, "is_enabled", return_value=False
    )  # Disable to allow testing
    mocker.patch.object(a.comms, "send_discord_message")
    mocker.patch.object(
        a.neon,
        "resolve_clearance_code_full",
        side_effect=["C1: Clearance 1", None, None],
    )
    m1 = mocker.patch.object(a.mclearance, "update")
    rep = client.patch(
        "/user/clearances",
        data={"emails": "test@example.com", "codes": "C1,C2"},
    )
    assert rep.status_code == 404
    assert "Could not fully resolve" in rep.text
    m1.assert_not_called()


NEW_MEMBERSHIP_WEBHOOK_DATA = {
    "data": {
        "membershipEnrollment": {
            "membershipId": 134,
            "accountId": 123958,
            "membershipTerm": {
                "termInfo": {"id": 505, "name": "320 individual group 1"},
                "isParentTerm": True,
            },
            "source": {"id": 51, "name": "Your Custom Selection"},
            "customFieldDataList": "",
            "membershipName": "320 individual group 1",
            "termDuration": "1YEAR",
            "fee": 360,
            "transactionDate": "2013-02-17T00:00:00.000-06:00",
            "termStartDate": "2023-09-01-05:00",
            "termEndDate": "2024-08-31-05:00",
            "enrollmentType": "JOIN",
            "status": "Succeed",
        },
        "transaction": {
            "transactionStatus": "SUCCEEDED",
        },
    },
    "customParameters": {
        "api_key": "TEST KEY",  # pragma: allowlist secret
    },
}


@pytest.mark.parametrize(
    "field_value,does_init",
    [
        (None, True),  # If not initialized, do so
        ("asdf", False),  # Bail if setup is already done
    ],
)
def test_neon_new_membership_callback(mocker, client, field_value, does_init):
    """Test the flow where the user is new with a single membership"""
    mocker.patch.object(
        a,
        "get_config",
        return_value={"neon": {"webhooks": {"new_membership": {"enabled": False}}}},
    )
    mocker.patch.object(
        a, "roles_from_api_key", return_value=[rbac.Role.AUTOMATION["name"]]
    )
    mocker.patch.object(
        a.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(
            email="a@b.com",
            fname="John",
            account_automation_ran=field_value,
            memberships=lambda: ({"membershipId": 1} for _ in range(1)),
        ),
    )
    mock_init_membership = mocker.patch.object(
        a.memauto,
        "init_membership",
        return_value=[mocker.Mock(subject="subj", body="body", html=True)],
    )
    mock_send_email = mocker.patch.object(a.comms, "send_email")
    mock_log_comms = mocker.patch.object(a.airtable, "log_comms")

    rep = client.post(
        "/admin/neon_membership_created_callback", json=NEW_MEMBERSHIP_WEBHOOK_DATA
    )
    if does_init:
        assert (rep.status_code, rep.text) == (200, "ok")
        mock_init_membership.assert_called_once_with(
            account_id=123958,
            membership_name="320 individual group 1",
            membership_id=134,
            email="a@b.com",
            fname="John",
        )
        mock_send_email.assert_called_once_with("subj", "body", ["a@b.com"], True)
        mock_log_comms.assert_called_once_with(
            "neon_new_member_webhook", "a@b.com", "subj", "Sent"
        )
    else:
        assert (rep.status_code, rep.text) != (200, mocker.ANY)
        mock_init_membership.assert_not_called()
        mock_send_email.assert_not_called()
        mock_log_comms.assert_not_called()


def test_tool_maintenance_submission(mocker, client):
    """Verify behavior of maintenance submissions"""
    data = {
        "reporter": "abc@def.com",
        "tools": ["IRN", "3D1"],
        "status": "GREEN",
        "summary": "Working Normally",
        "detail": "Nothing wrong here",
        "urgent": False,
        "images": ["https://url/image1.png"],
        "create_task": True,
    }

    mocker.patch.object(
        rbac, "is_enabled", return_value=False
    )  # Disable to allow testing
    mocker.patch.object(a.tasks, "add_tool_report_task")
    mocker.patch.object(a.comms, "send_discord_message")
    mocker.patch.object(a.mqtt, "notify_maintenance")

    response = client.post("/admin/maintenance", json=data)
    assert response.status_code == 200
    a.tasks.add_tool_report_task.assert_called_once_with(  # pylint: disable=no-member
        data["tools"],
        data["summary"],
        data["status"],
        data["images"],
        data["reporter"],
        data["urgent"],
    )
    a.comms.send_discord_message.assert_called_once()  # pylint: disable=no-member
    for tool in data["tools"]:
        a.mqtt.notify_maintenance.assert_any_call(  # pylint: disable=no-member
            tool, data["status"], data["summary"]
        )


def test_asana_webhook_verification(mocker, client):
    """Test Asana webhook verification handshake"""

    # Mock config to enable webhook
    def mock_get_config(
        key, default=None, as_bool=False  # pylint: disable=unused-argument
    ):
        config_map = {
            "asana/webhooks/purchase_requests/enabled": True,
            "asana/purchase_requests/gid": "1203839223519118",
        }
        if key in config_map:
            return config_map[key]
        return default

    mocker.patch.object(a, "get_config", side_effect=mock_get_config)

    # Test webhook verification (initial handshake)
    response = client.post(
        "/admin/asana_webhook",
        headers={
            "X-Hook-Secret": "test-verification-token-123"  # pragma: allowlist secret
        },
        json={},
    )

    assert response.status_code == 200
    assert (
        response.headers["X-Hook-Secret"]
        == "test-verification-token-123"  # pragma: allowlist secret
    )


def test_asana_webhook_purchase_request(mocker, client):
    """Test Asana webhook for new purchase request"""

    # Mock config
    def mock_get_config(
        key, default=None, as_bool=False  # pylint: disable=unused-argument
    ):
        config_map = {
            "asana/webhooks/purchase_requests/enabled": True,
            "asana/purchase_requests/gid": "1203839223519118",
        }
        if key in config_map:
            return config_map[key]
        return default

    mocker.patch.object(a, "get_config", side_effect=mock_get_config)

    # Mock Asana client and comms
    mock_task = {
        "gid": "123456",
        "notes": "We need more paper for the office printer.",
    }
    mocker.patch.object(a.tasks, "get_task", return_value=mock_task)
    m = mocker.patch.object(a.comms, "send_discord_message")

    # Simulate Asana webhook payload for new task in purchase_requests project
    webhook_payload = {
        "events": [
            {
                "user": {"gid": "12345", "name": "Greg Sanchez"},
                "resource": {
                    "gid": "123456",
                    "name": "Buy printer paper",
                    "resource_type": "task",
                },
                "action": "added",
                "parent": {
                    "gid": "1203839223519118",
                    "name": "Purchase Requests",
                    "resource_type": "project",
                },
                "created_at": "2023-01-01T12:00:00.000Z",
                "type": "task",
            }
        ]
    }

    response = client.post("/admin/asana_webhook", json=webhook_payload)

    assert response.status_code == 200
    m.assert_called_once()

    # Check that the message was sent to the correct channel
    call_args = m.call_args
    assert call_args[0][1] == "#supply-automation"  # channel
    assert "New Purchase Request" in call_args[0][0]  # message content


def test_asana_webhook_wrong_project(mocker, client):
    """Test Asana webhook for task in different project (should be ignored)"""

    # Mock config
    def mock_get_config(
        key, default=None, as_bool=False  # pylint: disable=unused-argument
    ):
        config_map = {
            "asana/webhooks/purchase_requests/enabled": True,
            "asana/purchase_requests/gid": "1203839223519118",
        }
        if key in config_map:
            return config_map[key]
        return default

    mocker.patch.object(a, "get_config", side_effect=mock_get_config)

    # Mock comms to ensure it's NOT called
    m = mocker.patch.object(a.comms, "send_discord_message")

    # Simulate Asana webhook payload for new task in DIFFERENT project
    webhook_payload = {
        "events": [
            {
                "user": {"gid": "12345", "name": "Greg Sanchez"},
                "resource": {
                    "gid": "123456",
                    "name": "Some other task",
                    "resource_type": "task",
                },
                "action": "added",
                "parent": {
                    "gid": "999999999999",
                    "name": "Different Project",
                    "resource_type": "project",
                },
                "created_at": "2023-01-01T12:00:00.000Z",
                "type": "task",
            }
        ]
    }

    response = client.post("/admin/asana_webhook", json=webhook_payload)

    assert response.status_code == 200
    m.assert_not_called()


def test_asana_webhook_disabled(mocker, client):
    """Test Asana webhook when disabled in config"""

    # Mock config to disable webhook
    def mock_get_config(
        key, default=None, as_bool=False  # pylint: disable=unused-argument
    ):
        config_map = {
            "asana/webhooks/purchase_requests/enabled": False,
            "asana/purchase_requests/gid": "1203839223519118",
        }
        if key in config_map:
            return config_map[key]
        return default

    mocker.patch.object(a, "get_config", side_effect=mock_get_config)

    response = client.post("/admin/asana_webhook", json={"events": []})

    assert response.status_code == 200
    assert "disabled" in response.text


def test_asana_webhook_not_json(mocker, client):
    """Test Asana webhook with non-JSON payload"""

    # Mock config
    def mock_get_config(
        key, default=None, as_bool=False  # pylint: disable=unused-argument
    ):
        config_map = {
            "asana/webhooks/purchase_requests/enabled": True,
            "asana/purchase_requests/gid": "1203839223519118",
        }
        if key in config_map:
            return config_map[key]
        return default

    mocker.patch.object(a, "get_config", side_effect=mock_get_config)

    response = client.post("/admin/asana_webhook", data="not json")

    assert response.status_code == 400
    assert "Expected JSON" in response.text
