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


def test_resolve_node_email_falls_back_to_created_by_id():
    node = {"user": {"id": "u0", "name": "tagged-devices"}, "createdBy": "u1"}
    users = [
        {"id": "u0", "name": "tagged-devices"},
        {"id": "u1", "name": "user", "email": "Maker@Example.com"},
    ]
    assert C.resolve_node_email(node, users) == "maker@example.com"


def test_resolve_node_email_falls_back_to_created_by_object():
    node = {
        "user": "tagged-devices",
        "createdBy": {"id": "u1", "name": "user"},
    }
    users = [{"id": "u1", "name": "user", "email": "maker@example.com"}]
    assert C.resolve_node_email(node, users) == "maker@example.com"


def test_resolve_node_email_falls_back_to_created_by_email():
    node = {"user": "tagged-devices", "createdBy": {"email": "Maker@Example.com"}}
    assert C.resolve_node_email(node, []) == "maker@example.com"
    node = {"user": "tagged-devices", "createdBy": "Maker@Example.com"}
    assert C.resolve_node_email(node, []) == "maker@example.com"


def test_resolve_node_email_from_created_by_login_name():
    node = {
        "id": "123",
        "user": {"id": "0", "name": "tagged-devices"},
        "createdBy": {"id": "1", "loginName": "foo@bar.com"},
    }
    assert C.resolve_node_email(node, []) == "foo@bar.com"
    users = [
        {"id": "0", "name": "tagged-devices"},
        {"id": "1", "name": "foo@bar.com", "email": "foo@bar.com"},
    ]
    assert C.resolve_node_email(node, users) == "foo@bar.com"


def test_resolve_node_email_from_user_login_name():
    node = {"user": {"id": "1", "loginName": "User@Example.com"}}
    assert C.resolve_node_email(node, []) == "user@example.com"


def test_resolve_node_email_prefers_user_over_created_by():
    node = {"user": "User@Example.com", "createdBy": "maker@example.com"}
    assert C.resolve_node_email(node, []) == "user@example.com"


def test_resolve_node_email_ignores_none_created_by():
    node = {"user": "tagged-devices", "createdBy": None}
    assert C.resolve_node_email(node, []) is None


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
            {
                "fields": {
                    "Neon ID": "tailnet_initial_n2,tailnet_initial_n3",
                    "Created": d(-2).isoformat(),
                }
            },
            {"fields": {"Neon ID": "other_tag", "Created": d(-3).isoformat()}},
            {"fields": {"Neon ID": "tailnet_initial_n1"}},
        ],
    )
    assert C._notification_cache(d(-90)) == {
        "tailnet_initial_n1": [d(-1)],
        "tailnet_initial_n2": [d(-2)],
        "tailnet_initial_n3": [d(-2)],
    }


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

    assert cli("check_tailnet", []) == []


def test_check_tailnet_prints_initial_warning(mocker, cli):
    mocker.patch.object(C, "tznow", return_value=d(0))
    mocker.patch.object(C.headscale, "get_users", return_value=[])
    mocker.patch.object(C.headscale, "get_nodes", return_value=[_node("n1")])
    mocker.patch.object(
        C,
        "membership_state",
        return_value={"active": False, "expiration": d(-1), "accounts": []},
    )
    mocker.patch.object(C.airtable, "get_all_records_after", return_value=[])

    got = cli("check_tailnet", [])

    assert len(got) == 2
    assert got[0]["target"] == "user@example.com"
    assert got[0]["id"] == "tailnet_initial_n1"
    assert "node (100.64.0.1)" in got[0]["body"]
    assert got[1]["target"] == "#net-automation"
    assert "user@example.com" in got[1]["body"]


def test_check_tailnet_prints_deletion_side_effect(mocker, cli):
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

    got = cli("check_tailnet", [])

    assert len(got) == 2
    deletion_msg = got[0]
    assert deletion_msg["target"] == "user@example.com"
    assert deletion_msg["id"] == "tailnet_deleted_n1,tailnet_deleted_n2"
    assert deletion_msg["side_effect"] == {"delete_headscale_node": ["n1", "n2"]}
    assert got[1]["target"] == "#net-automation"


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

    got = cli("check_tailnet", ["--max-deletions", "2"])

    assert got[0]["side_effect"] == {"delete_headscale_node": ["n1", "n2"]}


def test_check_tailnet_skips_unresolved_nodes(mocker, cli):
    mocker.patch.object(C, "tznow", return_value=d(0))
    mocker.patch.object(C.headscale, "get_users", return_value=[])
    mocker.patch.object(
        C.headscale, "get_nodes", return_value=[_node("n1", user="not-an-email")]
    )
    mocker.patch.object(C.airtable, "get_all_records_after", return_value=[])

    got = cli("check_tailnet", [])

    assert len(got) == 1
    assert got[0]["target"] == "#net-automation"
    assert "node (100.64.0.1)" in got[0]["body"]


def test_check_tailnet_resolves_tagged_node_via_created_by(mocker, cli):
    mocker.patch.object(C, "tznow", return_value=d(0))
    mocker.patch.object(
        C.headscale,
        "get_users",
        return_value=[
            {"id": "u0", "name": "tagged-devices"},
            {"id": "u1", "name": "user", "email": "maker@example.com"},
        ],
    )
    node = _node("n1")
    node["user"] = {"id": "u0", "name": "tagged-devices"}
    node["createdBy"] = "u1"
    mocker.patch.object(C.headscale, "get_nodes", return_value=[node])
    mocker.patch.object(
        C,
        "membership_state",
        return_value={"active": False, "expiration": d(-1), "accounts": []},
    )
    mocker.patch.object(C.airtable, "get_all_records_after", return_value=[])

    got = cli("check_tailnet", [])

    assert len(got) == 2
    assert got[0]["target"] == "maker@example.com"
    assert got[0]["id"] == "tailnet_initial_n1"
    assert "maker@example.com" in got[1]["body"]
