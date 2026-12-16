# pylint: skip-file
"""Tests for role_automation functions"""
from collections import Counter, namedtuple
from dataclasses import replace

import pytest

from protohaven_api.automation.roles import roles as r
from protohaven_api.testing import d, idfn

Tc = namedtuple("tc", "desc,neon_member,neon_roles,discord_roles,want")


@pytest.mark.parametrize(
    "tc",
    [
        Tc(
            "Active, no roles",
            "ACTIVE",
            [],
            [],
            [("ADD", "Members", "indicated by Neon CRM")],
        ),
        Tc(
            "Future, no roles",
            "FUTURE",
            [],
            [],
            [("ADD", "Members", "indicated by Neon CRM")],
        ),
        Tc(
            "Active, missing role",
            "ACTIVE",
            ["A"],
            ["Members"],
            [("ADD", "A", "indicated by Neon CRM")],
        ),
        Tc(
            "Active, extra role",
            "ACTIVE",
            [],
            ["Members", "A"],
            [("REVOKE", "A", "not indicated by Neon CRM")],
        ),
        Tc("Active and member, no roles", "ACTIVE", [], ["Members"], []),
        Tc("Active and member, all roles OK", "ACTIVE", ["A"], ["Members", "A"], []),
        Tc(
            "Nonactive but member",
            "INACTIVE",
            [],
            ["Members"],
            # [("REVOKE", "Members", "membership is inactive")],
            [],  # We don't revoke member roles currently
        ),
        Tc(
            "Nonactive with non-matching roles",
            "INACTIVE",
            [],
            ["Members", "Techs", "Instructors", "PrivateInstructors"],
            # [("REVOKE", "Members", "membership is inactive")],
            [
                # We don't revoke member roles currently - all others fair game
                ("REVOKE", "Instructors", "not indicated by Neon CRM"),
                ("REVOKE", "Techs", "not indicated by Neon CRM"),
                ("REVOKE", "PrivateInstructors", "not indicated by Neon CRM"),
            ],
        ),
        Tc(
            "Nonactive but matching roles",
            "INACTIVE",
            ["B"],
            ["B"],
            [("REVOKE", "B", "inactive membership")],
        ),
        Tc(
            "Nonactive instructor",
            "INACTIVE",
            ["Instructors", "PrivateInstructors"],
            ["Instructors", "PrivateInstructors"],
            [],  # Instructors do not have to be members
        ),
        Tc(
            "Nonactive board member",
            "INACTIVE",
            ["Board"],
            ["Board"],
            [],  # Board members retain their Board role when membership is inactive
        ),
        Tc(
            "Not associated",
            "NOT_FOUND",
            [],
            ["A"],
            [("REVOKE", "A", "not associated with a Neon account")],
        ),
        Tc(
            "@everyone role is ignored",
            "INACTIVE",
            [],
            ["@everyone"],
            [],
        ),
    ],
    ids=idfn,
)
def test_singleton_role_sync(tc):
    """Tests various outcomes based on neon membership, roles, and discord roles"""
    assert set(tc.want) == set(
        r.singleton_role_sync(tc.neon_member, set(tc.neon_roles), set(tc.discord_roles))
    )


def test_deduplicate_discord_users_clears_other(mocker):
    """Duplicate Discord User fields keep the best name match and clear others."""
    mocker.patch.object(r.neon, "set_discord_user")

    preferred = mocker.MagicMock()
    preferred.discord_user = "usr1"
    preferred.neon_id = "n1"
    preferred.name = "A X"
    preferred.fname = "A"
    preferred.lname = "X"
    preferred.email = "a@x.com"

    other = mocker.MagicMock()
    other.discord_user = "usr1"
    other.neon_id = "n2"
    other.name = "B Y"
    other.fname = "B"
    other.lname = "Y"
    other.email = "b@x.com"

    got, summary = r.deduplicate_discord_users(
        [preferred, other], [("usr1", "A X", d(0), [])], apply=True
    )

    assert got == [preferred]
    r.neon.set_discord_user.assert_called_once_with("n2", "")
    assert "Duplicate Discord user 'usr1'" in summary[0]


def test_deduplicate_discord_users_matches_case_insensitive(mocker):
    """Discord User fields that differ only by case are deduplicated."""
    mocker.patch.object(r.neon, "set_discord_user")

    preferred = mocker.MagicMock()
    preferred.discord_user = "Usr1"
    preferred.neon_id = "n1"
    preferred.name = "A X"
    preferred.fname = "A"
    preferred.lname = "X"
    preferred.email = "a@x.com"

    other = mocker.MagicMock()
    other.discord_user = "usr1"
    other.neon_id = "n2"
    other.name = "B Y"
    other.fname = "B"
    other.lname = "Y"
    other.email = "b@x.com"

    got, summary = r.deduplicate_discord_users(
        [preferred, other], [("usr1", "A X", d(0), [])], apply=True
    )

    assert got == [preferred]
    r.neon.set_discord_user.assert_called_once_with("n2", "")
    assert "Duplicate Discord user 'Usr1'" in summary[0]


def test_deduplicate_discord_users_dry_run_does_not_clear(mocker):
    """Duplicate Discord User fields are only planned when apply is false."""
    mocker.patch.object(r.neon, "set_discord_user")

    preferred = mocker.MagicMock()
    preferred.discord_user = "usr1"
    preferred.neon_id = "n1"
    preferred.name = "A X"
    preferred.fname = "A"
    preferred.lname = "X"
    preferred.email = "a@x.com"

    other = mocker.MagicMock()
    other.discord_user = "usr1"
    other.neon_id = "n2"
    other.name = "B Y"
    other.fname = "B"
    other.lname = "Y"
    other.email = "b@x.com"

    got, summary = r.deduplicate_discord_users(
        [preferred, other], [("usr1", "A X", d(0), [])], apply=False
    )

    assert got == [preferred]
    r.neon.set_discord_user.assert_not_called()
    assert "would clear" in summary[0]


def test_gen_role_intents_limited_and_sorted(mocker):
    """Cuts off role assignment additions if beyond the max"""
    mocker.patch.object(
        r.neon, "search_members_with_discord_association", return_value=[]
    )

    # Discord values are fetched from newest to oldest (descending date).
    # Return lots of unique users that incorrectly have the Shop Tech role.
    usrs = [(f"id{i}", f"nick{i}", d(-i), [("Techs", 1234567890)]) for i in range(100)]
    assert usrs[0][0] == "id0"  # Youngest user first
    mocker.patch.object(r.comms, "get_all_members", return_value=usrs)
    got = list(r.gen_role_intents(None, None, True, 20, 20))
    assert len(got) == 20  # Cutoff at the passed max
    assert got[0].discord_id == "id99"  # Oldest user is acted upon first


def test_gen_role_intents_departing_member(mocker):
    """Test role intent change when prior member is no longer active"""

    def mock_fetcher(_):
        return [
            mocker.MagicMock(
                neon_id=123,
                fname="A",
                lname="B",
                email="a@b.com",
                account_current_membership_status="Inactive",
                discord_user="discord_id",
                roles=[],
            )
        ]

    latest = mocker.MagicMock()
    latest.is_lapsed.side_effect = [True, True]  # Lapsed, but not recently
    mocker.patch.object(
        r.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(latest_membership=lambda successful_only: latest),
    )
    mocker.patch.object(
        r.neon, "search_members_with_discord_association", side_effect=mock_fetcher
    )
    mocker.patch.object(
        r.comms,
        "get_all_members",
        return_value=[
            (
                "discord_id",
                "nickname",
                d(0),
                [("Members", "memid"), ("Techs", "techid")],
            ),
        ],
    )
    assert list(r.gen_role_intents(None, None, True, 10, 10)) == [
        r.DiscordIntent(
            neon_id=123,
            name="A B",
            email="a@b.com",
            discord_id="discord_id",
            discord_nick="nickname",
            action="REVOKE",
            role="Techs",
            reason="not indicated by Neon CRM",
        )
    ]


def test_gen_role_intents_match(mocker):
    """Test role intent change when lacking member and instructor roles, but extra shop tech"""

    def mock_fetcher(_):
        return [
            mocker.MagicMock(
                neon_id=123,
                fname="A",
                lname="B",
                name="A B",
                email="a@b.com",
                account_current_membership_status="Active",
                discord_user="discord_id",
                roles=[{"name": "Instructor"}],
            )
        ]

    mocker.patch.object(
        r.neon, "search_members_with_discord_association", side_effect=mock_fetcher
    )
    mocker.patch.object(
        r.comms,
        "get_all_members",
        return_value=[
            ("discord_id", "nickname", d(0), [("Techs", "techid")]),
        ],
    )
    got = list(r.gen_role_intents(None, None, True, 10, 10))
    want_base = r.DiscordIntent(
        neon_id=123,
        name="A B",
        email="a@b.com",
        discord_id="discord_id",
        discord_nick="nickname",
    )
    want = [
        replace(
            want_base, action="REVOKE", role="Techs", reason="not indicated by Neon CRM"
        ),
        replace(
            want_base, action="ADD", role="Instructors", reason="indicated by Neon CRM"
        ),
        replace(
            want_base, action="ADD", role="Members", reason="indicated by Neon CRM"
        ),
    ]

    got.sort(key=lambda g: g.role)
    want.sort(key=lambda w: w.role)
    assert got == want


def test_gen_role_intents_matches_case_insensitive(mocker):
    """Neon Discord User values match Discord IDs case-insensitively."""

    def mock_fetcher(_):
        return [
            mocker.MagicMock(
                neon_id=123,
                fname="A",
                lname="B",
                name="A B",
                email="a@b.com",
                account_current_membership_status="Active",
                discord_user="Discord_ID",
                roles=[{"name": "Instructor"}],
            )
        ]

    mocker.patch.object(
        r.neon, "search_members_with_discord_association", side_effect=mock_fetcher
    )
    mocker.patch.object(
        r.comms,
        "get_all_members",
        return_value=[
            ("discord_id", "nickname", d(0), [("Techs", "techid")]),
        ],
    )
    got = list(r.gen_role_intents(None, None, True, 10, 10))
    want_base = r.DiscordIntent(
        neon_id=123,
        name="A B",
        email="a@b.com",
        discord_id="discord_id",
        discord_nick="nickname",
    )
    want = [
        replace(
            want_base, action="REVOKE", role="Techs", reason="not indicated by Neon CRM"
        ),
        replace(
            want_base, action="ADD", role="Instructors", reason="indicated by Neon CRM"
        ),
        replace(
            want_base, action="ADD", role="Members", reason="indicated by Neon CRM"
        ),
    ]

    got.sort(key=lambda g: g.role)
    want.sort(key=lambda w: w.role)
    assert got == want


def test_gen_role_intents_no_neon(mocker):
    """Test intent when discord member has no neon account"""
    mocker.patch.object(
        r.neon, "search_members_with_discord_association", return_value=[]
    )
    mocker.patch.object(
        r.comms,
        "get_all_members",
        return_value=[
            ("discord_id", "nickname", d(0), [("Techs", "techid")]),
        ],
    )
    got = list(r.gen_role_intents(None, None, True, 10, 10))
    assert got == [
        r.DiscordIntent(
            discord_id="discord_id",
            discord_nick="nickname",
            action="REVOKE",
            role="Techs",
            reason="not associated with a Neon account",
        ),
    ]


def test_sync_delayed_intents_toggling_apply(mocker):
    """Setting apply_records to False prevents comms and does not
    call airtable; setting to True does"""
    mocker.patch.object(r.airtable, "delete_record", return_value=(200, None))
    mocker.patch.object(
        r.airtable, "insert_records", return_value=(200, {"records": [{"id": "456"}]})
    )

    i1 = r.DiscordIntent(
        discord_id="foo",
        rec="123",
        action="REVOKE",
    )
    i2 = r.DiscordIntent(
        discord_id="foo",
        action="REVOKE",
    )
    got = {"foo": []}

    # Behavior without applying records
    r.sync_delayed_intents(
        intents={i2.rec: i2},
        airtable_intents={i1.rec: i1},
        user_log=got,
        apply_records=False,
    )
    r.airtable.insert_records.assert_not_called()
    r.airtable.delete_record.assert_not_called()
    assert not got["foo"]

    # Behavior with applying records
    r.sync_delayed_intents(
        intents={i2.rec: i2},
        airtable_intents={i1.rec: i1},
        user_log=got,
        apply_records=True,
    )
    r.airtable.insert_records.assert_called()
    r.airtable.delete_record.assert_called()
    got["foo"].sort(key=lambda i: i[0])
    assert got["foo"] == [
        ("CANCELED: revoke Discord role None (Now present in Neon CRM)", "123"),
        ("IN 14 DAYS: revoke Discord role None (None)", "456"),
    ]


def test_setup_discord_user_not_associated(mocker):
    """If user isn't associated with neon, return association request"""
    mocker.patch.object(r.neon, "search_members_with_discord_id", return_value=[])
    mocker.patch.object(
        r.neon, "search_members_with_discord_association", return_value=[]
    )
    mocker.patch.object(r.airtable, "log_comms")
    got = list(r.setup_discord_user(("a", "a", None, [])))
    assert len(got) == 1
    assert got[0][0] == "send_dm"
    assert got[0][1] == "a"
    content = got[0][2]
    assert "**Action Requested - Associate Your Discord User:**" in content
    assert "https://api.protohaven.org/member?discord_id=a" in content
    r.airtable.log_comms.assert_called()


def test_setup_discord_user_matches_case_insensitive(mocker):
    """A case-insensitive Discord ID match is accepted during setup."""
    m = mocker.MagicMock(
        neon_id="123",
        account_current_membership_status="Active",
        roles=[],
        discord_user="Usr1",
    )
    m.name = "a"
    mocker.patch.object(r.neon, "search_members_with_discord_id", return_value=[])
    mocker.patch.object(
        r.neon,
        "search_members_with_discord_association",
        return_value=[m],
    )
    mocker.patch.object(r.airtable, "log_comms")

    got = list(r.setup_discord_user(("usr1", "a", None, [])))

    assert ("grant_role", "usr1", "Members") in got


def test_setup_discord_nonmember_nodiffs(mocker):
    """Non-member with zero diffs gets zero response"""
    m = mocker.MagicMock(
        neon_id=1,
        account_current_membership_status="Inactive",
    )

    m.name = "a"  # Name is a special attr
    mocker.patch.object(
        r.neon,
        "search_members_with_discord_id",
        return_value=[m],
    )
    got = list(r.setup_discord_user(("a", "a", None, [])))
    assert not got


def test_setup_discord_user_no_diffs(mocker):
    """If the user is set up properly and there's no action to take, no
    message is returned."""
    m = mocker.MagicMock(
        neon_id=1,
        account_current_membership_status="Active",
        roles=[{"name": "Instructor"}, {"name": "Shop Tech"}],
    )

    m.name = "a"  # Name is a special attr
    mocker.patch.object(
        r.neon,
        "search_members_with_discord_id",
        return_value=[m],
    )
    got = list(
        r.setup_discord_user(
            ("a", "a", None, [("Instructors", 123), ("Techs", 456), ("Members", 789)])
        )
    )
    assert not got


def test_setup_discord_user_nickname_change(mocker):
    """Nickname change is passed to discord bot"""
    m = mocker.MagicMock(
        neon_id=1,
        account_current_membership_status="Active",
    )

    m.name = "b"  # Name is a special attr
    mocker.patch.object(
        r.neon,
        "search_members_with_discord_id",
        return_value=[m],
    )
    got = list(r.setup_discord_user(("a", "a", None, [("Members", 123)])))
    assert len(got) == 2
    assert got[0] == ("set_nickname", "a", "b")


def test_setup_discord_user_nickname_and_roles_notifications(mocker):
    """A registered user with a bad nickname and missing roles gets both fixes"""
    m = mocker.MagicMock(
        neon_id=1,
        account_current_membership_status="Active",
        roles=[{"name": "Instructor"}, {"name": "Shop Tech"}],
    )
    m.name = "Correct Name"
    mocker.patch.object(
        r.neon,
        "search_members_with_discord_id",
        return_value=[m],
    )

    got = list(r.setup_discord_user(("a", "Wrong Name", None, [("Members", 123)])))

    action_counts = Counter(action[0] for action in got)
    assert action_counts["set_nickname"] == 1
    assert action_counts["send_dm"] == 2
    assert action_counts["grant_role"] == 2
    assert ("set_nickname", "a", "Correct Name") in got
    assert {action[2] for action in got if action[0] == "grant_role"} == {
        "Instructors",
        "Techs",
    }


def test_setup_discord_user_multiple_accounts(mocker):
    """Multiple accounts with active user is handled OK"""
    m0 = mocker.MagicMock(
        neon_id=1,
        account_current_membership_status="Inactive",
        roles=[{"name": "Instructor"}],
    )

    m0.name = "a"  # Name is a special attr
    m1 = mocker.MagicMock(
        neon_id=1,
        account_current_membership_status="Active",
        roles=[],
    )

    m1.name = "a"  # Name is a special attr

    mocker.patch.object(
        r.neon,
        "search_members_with_discord_id",
        return_value=[m0, m1],
    )
    got = list(r.setup_discord_user(("a", "a", None, [])))
    assert len(got) == 3
    assert ("grant_role", "a", "Instructors") in got
    assert ("grant_role", "a", "Members") in got


@pytest.mark.parametrize(
    "lapsed_now,lapsed_prev,want",
    [
        (True, True, False),  # Long inactive
        (True, False, True),  # Recently inactive
        (False, False, False),  # Consistently active
        (False, True, False),  # Renewed membership
    ],
)
def test_recently_inactive(mocker, lapsed_now, lapsed_prev, want):
    latest = mocker.MagicMock()
    latest.is_lapsed.side_effect = [lapsed_now, lapsed_prev]
    mocker.patch.object(
        r.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(latest_membership=lambda successful_only: latest),
    )
    assert r.recently_inactive(mocker.MagicMock()) == want
