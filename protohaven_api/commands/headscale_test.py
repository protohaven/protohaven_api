# pylint: skip-file
"""Tests for Headscale CLI commands."""

import pytest

from protohaven_api.commands import headscale as C
from protohaven_api.integrations.models import Member
from protohaven_api.testing import d, mkcli


@pytest.fixture(name="cli")
def fixture_cli(capsys):
    """Create a CLI test fixture."""
    return mkcli(capsys, C)


def _node(nid, name="node", user="user@example.com"):
    return {
        "id": nid,
        "givenName": name,
        "name": name,
        "user": user,
        "ipAddresses": ["100.64.0.1"],
    }


def _member(status, end_date=None, fname="First"):
    """Create a Neon Member search result with membership data loaded."""
    member = Member(
        neon_search_data={
            "Account Current Membership Status": status,
            "First Name": fname,
        }
    )
    if end_date is None:
        member.neon_membership_data = []
    else:
        member.neon_membership_data = [
            {
                "id": "membership-1",
                "termStartDate": d(-30).isoformat(),
                "termEndDate": end_date.isoformat(),
                "membershipLevel": {"name": "General Membership"},
                "membershipTerm": {"name": "Monthly"},
                "autoRenewal": False,
                "status": "SUCCEEDED",
                "fee": 100,
            }
        ]
    return member


def test_resolve_node_email_from_user_string():
    assert C.resolve_node_email({"user": "User@Example.com"}, []) == "user@example.com"


def test_resolve_node_email_from_user_object():
    node = {"user": {"id": "u1", "email": "User@Example.com"}}
    assert C.resolve_node_email(node, []) == "user@example.com"


def test_resolve_node_email_from_users_list():
    node = {"user": {"id": "u1"}}
    users = [{"id": "u1", "name": "user", "email": "User@Example.com"}]
    assert C.resolve_node_email(node, users) == "user@example.com"


def test_resolve_node_email_missing():
    assert C.resolve_node_email({"user": "not-an-email"}, []) is None


def test_membership_state_active(mocker):
    mocker.patch.object(
        C.neon,
        "search_members_by_email",
        return_value=[_member("Active", d(10))],
    )
    state = C.membership_state("user@example.com", d(0))
    assert state["active"] is True


def test_membership_state_inactive_with_expiration(mocker):
    mocker.patch.object(
        C.neon,
        "search_members_by_email",
        return_value=[_member("Inactive", d(-1))],
    )
    state = C.membership_state("user@example.com", d(0))
    assert state["active"] is False
    assert state["expiration"] == d(-1)


def test_membership_state_no_accounts(mocker):
    mocker.patch.object(C.neon, "search_members_by_email", return_value=[])
    state = C.membership_state("user@example.com", d(0))
    assert state == {"active": False, "expiration": None, "accounts": []}


def test_notification_cache(mocker):
    mocker.patch.object(
        C.airtable,
        "get_all_records_after",
        return_value=[
            {
                "fields": {
                    "Neon ID": "tailnet_initial_n1",
                    "Created": d(-1).isoformat(),
                }
            },
            {"fields": {"Neon ID": "other_tag", "Created": d(-2).isoformat()}},
            {"fields": {"Neon ID": "tailnet_initial_n1"}},
        ],
    )
    assert C._notification_cache(d(-90)) == {"tailnet_initial_n1": [d(-1)]}


def test_due_warning_stage_first_detection():
    assert C._due_warning_stage("n1", d(0), d(14), {}) == "initial"


def test_due_warning_stage_seven_days():
    notifications = {
        "tailnet_initial_n1": [d(-7)],
        "tailnet_seven_days_n1": [],
        "tailnet_day_before_n1": [],
    }
    assert C._due_warning_stage("n1", d(0), d(14), notifications) == "seven_days"


def test_due_warning_stage_day_before():
    notifications = {
        "tailnet_initial_n1": [d(-7)],
        "tailnet_seven_days_n1": [],
        "tailnet_day_before_n1": [],
    }
    assert C._due_warning_stage("n1", d(13), d(14), notifications) == "day_before"


def test_due_warning_stage_none_when_deletion_due():
    assert C._due_warning_stage("n1", d(14), d(14), {}) is None


def test_check_tailnet_active_membership_does_nothing(mocker, cli):
    mocker.patch.object(C, "tznow", return_value=d(0))
    mocker.patch.object(C.headscale, "get_users", return_value=[])
    mocker.patch.object(C.headscale, "get_nodes", return_value=[_node("n1")])
    mocker.patch.object(
        C,
        "membership_state",
        return_value={"active": True, "expiration": None, "accounts": []},
    )
    mocker.patch.object(C.airtable, "get_all_records_after", return_value=[])
    mocker.patch.object(C.comms, "send_email")
    mocker.patch.object(C.headscale, "delete_node")

    cli("check_tailnet", ["--apply"])

    C.comms.send_email.assert_not_called()
    C.headscale.delete_node.assert_not_called()


def test_check_tailnet_sends_initial_warning(mocker, cli):
    mocker.patch.object(C, "tznow", return_value=d(0))
    mocker.patch.object(C.headscale, "get_users", return_value=[])
    mocker.patch.object(C.headscale, "get_nodes", return_value=[_node("n1")])
    mocker.patch.object(
        C,
        "membership_state",
        return_value={"active": False, "expiration": d(-1), "accounts": []},
    )
    mocker.patch.object(C.airtable, "get_all_records_after", return_value=[])
    mocker.patch.object(C.comms, "send_email", return_value={"id": "email-1"})
    mocker.patch.object(C.airtable, "log_comms")
    mocker.patch.object(C.comms, "send_discord_message")

    cli("check_tailnet", ["--apply"])

    assert C.comms.send_email.call_count == 1
    C.airtable.log_comms.assert_called_once_with(
        "tailnet_initial_n1",
        "user@example.com",
        C.comms.send_email.call_args.args[0],
        "Sent",
    )
    C.comms.send_discord_message.assert_called_once()
    assert C.comms.send_discord_message.call_args.args[1] == "#net-automation"


def test_check_tailnet_deletes_lapsed_nodes(mocker, cli):
    mocker.patch.object(C, "tznow", return_value=d(0))
    mocker.patch.object(C.headscale, "get_users", return_value=[])
    mocker.patch.object(
        C.headscale, "get_nodes", return_value=[_node("n1"), _node("n2", "node2")]
    )
    mocker.patch.object(
        C,
        "membership_state",
        return_value={"active": False, "expiration": d(-14), "accounts": []},
    )
    mocker.patch.object(C.airtable, "get_all_records_after", return_value=[])
    mocker.patch.object(C.comms, "send_email", return_value={"id": "email-1"})
    mocker.patch.object(C.airtable, "log_comms")
    mocker.patch.object(C.comms, "send_discord_message")
    mocker.patch.object(C.headscale, "delete_node")

    cli("check_tailnet", ["--apply"])

    assert C.headscale.delete_node.call_count == 2
    assert C.comms.send_email.call_count == 1
    C.airtable.log_comms.assert_any_call(
        "tailnet_deleted_n1",
        "user@example.com",
        C.comms.send_email.call_args.args[0],
        "Sent",
    )
    C.airtable.log_comms.assert_any_call(
        "tailnet_deleted_n2",
        "user@example.com",
        C.comms.send_email.call_args.args[0],
        "Sent",
    )


def test_check_tailnet_respects_max_deletions(mocker, cli):
    mocker.patch.object(C, "tznow", return_value=d(0))
    mocker.patch.object(C.headscale, "get_users", return_value=[])
    nodes = [
        _node("n1", "a"),
        _node("n2", "b"),
        _node("n3", "c"),
        _node("n4", "d"),
    ]
    mocker.patch.object(C.headscale, "get_nodes", return_value=nodes)
    mocker.patch.object(
        C,
        "membership_state",
        return_value={"active": False, "expiration": d(-14), "accounts": []},
    )
    mocker.patch.object(C.airtable, "get_all_records_after", return_value=[])
    mocker.patch.object(C.comms, "send_email", return_value={"id": "email-1"})
    mocker.patch.object(C.airtable, "log_comms")
    mocker.patch.object(C.comms, "send_discord_message")
    mocker.patch.object(C.headscale, "delete_node")

    cli("check_tailnet", ["--apply", "--max-deletions", "2"])

    assert C.headscale.delete_node.call_count == 2


def test_check_tailnet_skips_unresolved_nodes(mocker, cli):
    mocker.patch.object(C, "tznow", return_value=d(0))
    mocker.patch.object(C.headscale, "get_users", return_value=[])
    mocker.patch.object(
        C.headscale, "get_nodes", return_value=[_node("n1", user="not-an-email")]
    )
    mocker.patch.object(C.airtable, "get_all_records_after", return_value=[])
    mocker.patch.object(C.comms, "send_email")
    mocker.patch.object(C.headscale, "delete_node")

    cli("check_tailnet", ["--apply"])

    C.comms.send_email.assert_not_called()
    C.headscale.delete_node.assert_not_called()
