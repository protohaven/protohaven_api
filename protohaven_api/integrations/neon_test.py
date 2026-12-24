"""Tests for Neon integration methods"""

# pylint: skip-file
import datetime
import json
import tarfile
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from protohaven_api.config import tznow
from protohaven_api.integrations import neon as n
from protohaven_api.integrations.models import Role
from protohaven_api.testing import d

TEST_USER = 1234


def test_patch_member_role(mocker):
    """Member role patch adds to existing roles"""
    mocker.patch.object(
        n.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(
            neon_id=1324, roles=[{"name": "TEST", "id": "1234"}]
        ),
    )
    m = mocker.patch.object(n.neon_base, "set_custom_fields")
    n.patch_member_role("1234", Role.INSTRUCTOR, enabled=True)
    m.assert_called_with(
        1324,
        (
            mocker.ANY,
            [
                {"name": "TEST", "id": "1234"},
                {"name": "Instructor", "id": "75"},
            ],
        ),
    )


def test_patch_member_role_empty(mocker):
    """Member role patch adds to existing roles"""
    mocker.patch.object(
        n.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(neon_id=1324, roles=None),
    )
    m = mocker.patch.object(n.neon_base, "set_custom_fields")
    n.patch_member_role("1234", Role.INSTRUCTOR, enabled=True)
    m.assert_called_with(
        1324,
        (
            mocker.ANY,
            [
                {"name": "Instructor", "id": "75"},
            ],
        ),
    )


def test_patch_member_role_rm(mocker):
    """Member role patch preserves remaining roles"""
    mocker.patch.object(
        n.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(
            neon_id=1324,
            roles=[
                {"name": "TEST", "id": "1234"},
                {"name": "Instructor", "id": "75"},
            ],
        ),
    )
    mocker.patch.object(n.neon_base, "get_connector")
    m = mocker.patch.object(n.neon_base, "set_custom_fields")
    n.patch_member_role("1234", Role.INSTRUCTOR, False)
    m.assert_called_with(1324, (mocker.ANY, [{"name": "TEST", "id": "1234"}]))


def test_set_tech_custom_fields(mocker):
    m = mocker.patch.object(n.neon_base, "set_custom_fields")
    n.set_tech_custom_fields(
        "13245", interest="doing things", shop_tech_shift=["Sunday", "PM"]
    )
    m.assert_called_with("13245", (152, "Sunday PM"), (148, "doing things"))


def test_set_sign_in_recommendations(mocker):
    """set_sign_in_recommendations writes the custom field through Neon."""
    mocker.patch.object(n.neon_base, "set_custom_fields", return_value={"status": "OK"})
    assert n.set_sign_in_recommendations("123", "opted out 2025-01-01") == {
        "status": "OK"
    }
    n.neon_base.set_custom_fields.assert_called_once_with(
        "123", (170, "opted out 2025-01-01")
    )


def test_cache_sign_in_recommendations_local(mocker):
    """Local cache updates happen in-place without a Neon lookup."""
    member = mocker.MagicMock()
    accounts = {"123": member}
    cache = mocker.MagicMock()
    cache.get.return_value = accounts
    mocker.patch.object(n, "get_config", return_value=False)
    mocker.patch.object(n, "cache", cache)

    n.cache_sign_in_recommendations("a@b.com", 123, "STATE")

    member.set_sign_in_recommendations.assert_called_once_with("STATE")
    cache.get.assert_called_once_with("a@b.com", {}, fetch_if_missing=False)
    cache.__setitem__.assert_called_once_with("a@b.com", accounts)


def test_cache_sign_in_recommendations_cache_server_async(mocker):
    """Cache server mode dispatches the update without blocking the caller."""
    mocker.patch.object(n, "get_config", return_value=True)
    thread = mocker.patch.object(n.threading, "Thread")

    n.cache_sign_in_recommendations("a@b.com", 123, "STATE")

    thread.assert_called_once_with(
        target=n._cache_server_set_sign_in_recommendations,
        daemon=True,
        args=("a@b.com", "123", "STATE"),
    )
    thread.return_value.start.assert_called_once()


def test_cache_server_set_sign_in_recommendations(mocker):
    """The async cache server helper sends the expected request."""
    connector = mocker.patch.object(n, "get_connector")
    connector.return_value.cache_server_request.return_value = {"status": "OK"}

    n._cache_server_set_sign_in_recommendations("a@b.com", 123, "STATE")

    connector.return_value.cache_server_request.assert_called_once_with(
        "/set_sign_in_recommendations",
        {"key": "a@b.com", "neon_id": "123", "value": "STATE"},
    )


def test_cache_server_set_sign_in_recommendations_best_effort(mocker):
    """Cache server failures do not escape the sign-in flow."""
    connector = mocker.patch.object(n, "get_connector")
    connector.return_value.cache_server_request.side_effect = RuntimeError("down")

    n._cache_server_set_sign_in_recommendations("a@b.com", 123, "STATE")


def test_account_cache_case_insensitive(mocker):
    """Confirm that lookups are case insensitive, and that non-string
    types are handled safely"""
    want1 = mocker.MagicMock(
        email="aSdF",
        fname="foo",
        lname="bar",
        neon_id=123,
        account_current_membership_status="Active",
    )
    mocker.patch.object(n, "search_all_members", return_value=[want1])
    mocker.patch.object(n, "search_members_by_email", return_value=[])
    c = n.AccountCache()
    c.refresh()
    want2 = {456: mocker.MagicMock(fname="bar")}
    c["gHjK"] = want2
    want3 = {789: mocker.MagicMock(fname="baz")}
    c[None] = want3
    assert c["AsDf"][123] == want1
    assert c["GhJk"] == want2
    assert c.get("GhJk") == want2
    assert c["nonE"] == want3


def test_find_best_match_without_cache(mocker):
    c = n.AccountCache()
    mocker.patch.object(
        n,
        "search_members_by_name",
        return_value=["A"],
    )
    # No manual fetch if no first+last name
    assert list(c.find_best_match("Albert", top_n=2)) == []
    assert list(c.find_best_match("Albert Bobson", top_n=2)) == ["A"]


def test_find_account_matches(mocker):
    """Typo'd emails and names are matched against cached accounts"""
    c = n.AccountCache()
    mocker.patch.object(
        n,
        "search_members_by_email",
        side_effect=AssertionError("Should never be called"),
    )
    for email, fname, lname, neon_id in [
        ("jane.doe@example.com", "Jane", "Doe", 1),
        ("bob@protohaven.org", "Bob", "Smith", 2),
        ("x@y.com", "X", "Y", 3),
    ]:
        m = mocker.MagicMock(
            email=email,
            fname=fname,
            lname=lname,
            neon_id=neon_id,
            booked_id=None,
            discord_user=None,
        )
        m.name = f"{fname} {lname}"
        c.update(m)

    got = c.find_account_matches("jane.doe@exmple.com")
    assert [(m["email"], m["score"]) for m in got] == [("jane.doe@example.com", 97)]

    # Partial emails are matched
    assert [m["email"] for m in c.find_account_matches("BOB@protohaven.com")] == [
        "bob@protohaven.org"
    ]
    # Names are matched too, so students can be found without their email
    assert [m["email"] for m in c.find_account_matches("Jane Doe")] == [
        "jane.doe@example.com"
    ]
    assert c.find_account_matches("jane doe")[0]["name"] == "Jane Doe"
    # Partial names match the whole account, e.g. while still typing
    assert [m["email"] for m in c.find_account_matches("Jane")] == [
        "jane.doe@example.com"
    ]
    assert [m["email"] for m in c.find_account_matches("Bob")] == ["bob@protohaven.org"]
    # Nothing similar enough, or an empty search
    assert c.find_account_matches("nobody@nowhere.net") == []
    assert c.find_account_matches("") == []


def test_find_best_match(mocker):
    """Test find_best_match returns the best matches based on fuzzy ratio."""
    c = n.AccountCache()
    mocker.patch.object(
        n,
        "search_members_by_email",
        side_effect=AssertionError("Should never be called"),
    )
    c.update(
        mocker.MagicMock(email="a@b.com", fname="Albert", lname="Einstein", neon_id=123)
    )
    c.update(
        mocker.MagicMock(
            email="b@b.com", fname="Albart", lname="Grovinson", neon_id=456
        )
    )
    c.update(
        mocker.MagicMock(email="b@a.com", fname="Dio", lname="Brando", neon_id=789)
    )

    got = [m.neon_id for m in c.find_best_match("Albert", top_n=2)]
    assert got == [123, 456]


def test_find_best_match_below_threshold(mocker):
    """Test that matches below the threshold aren't presented as true matches."""
    c = n.AccountCache()
    mocker.patch.object(
        n,
        "search_members_by_email",
        side_effect=AssertionError("Should never be called"),
    )
    c.update(
        mocker.MagicMock(email="john@protohaven.org", fname="J", lname="N", neon_id=123)
    )
    c.update(
        mocker.MagicMock(email="js@gmail.com", fname="john", lname="smith", neon_id=456)
    )

    got = [m.neon_id for m in c.find_best_match("J N", top_n=2)]
    assert got == [123]


def test_account_cache_miss_inactive(mocker):
    """Confirm that inactive memberships trigger a direct lookup to Neon"""
    mocker.patch.object(
        n,
        "search_members_by_email",
        return_value=[
            mocker.MagicMock(
                email="asdf",
                fname="foo",
                lname="bar",
                neon_id=123,
                account_current_membership_status="Active",
            )
        ],
    )
    c = n.AccountCache()
    c.update(
        mocker.MagicMock(
            email="asdf",
            fname="foo",
            lname="bar",
            neon_id=123,
            account_current_membership_status="Inactive",
        )
    )
    assert c.get("asdf")[123].account_current_membership_status == "Active"
    assert c["asdf"][123].account_current_membership_status == "Active"


@pytest.mark.parametrize(
    "email",
    [
        "hello+testmember@protohaven.org\\",
        'hello"testmember@protohaven.org',
        "hello testmember@protohaven.org",
        "hello,testmember@protohaven.org",
        "hello(testmember)@protohaven.org",
        "hello[testmember]@protohaven.org",
        "hello<testmember>@protohaven.org",
        "hello:testmember@protohaven.org",
    ],
)
def test_account_cache_get_forbidden_chars_skip_neon_search(mocker, email):
    """Invalid email characters cause Neon search 500s, so treat them as misses."""
    search = mocker.patch.object(
        n,
        "search_members_by_email",
        side_effect=AssertionError("Neon search should not be called"),
    )
    c = n.AccountCache()

    assert c.get(email, {}) == {}
    with pytest.raises(KeyError):
        c[email]
    search.assert_not_called()


@pytest.mark.parametrize(
    "email",
    [
        "foo_bar@example.com",
        "first.last+tag@example.com",
        "user@sub.example.com",
        "O'Brien@example.com",
        "foo!bar@example.com",
    ],
)
def test_account_cache_get_valid_email_search(mocker, email):
    """Valid email characters should still reach the Neon search fallback."""
    search = mocker.patch.object(n, "search_members_by_email", return_value=[])
    c = n.AccountCache()

    assert c.get(email, {}) == {}
    search.assert_called_once_with(email, fields=c.FIELDS, fetch_memberships=False)


def test_account_update_causes_cache_hit(mocker):
    """Confirm that a call to update() fills the cache and does not require
    a Neon lookup upon fetch"""
    want = mocker.MagicMock(
        email="asdf",
        fname="foo",
        lname="bar",
        neon_id=123,
        account_current_membership_status="Active",
    )

    mocker.patch.object(
        n,
        "search_members_by_email",
        side_effect=AssertionError("should never be called"),
    )
    c = n.AccountCache()
    c.update(want)
    assert c.get(want.email) == {123: want}
    assert c[want.email] == {123: want}


def test_account_cache_indexes_discord_user(mocker):
    """AccountCache.update should index accounts by Discord username."""
    want = mocker.MagicMock(
        email="asdf",
        fname="foo",
        lname="bar",
        neon_id=123,
        account_current_membership_status="Active",
        discord_user="Ada",
    )
    mocker.patch.object(
        n,
        "search_members_by_email",
        side_effect=AssertionError("should never be called"),
    )
    c = n.AccountCache()
    c.update(want)

    assert c.get_by_discord_user("Ada") == {123: want}
    assert c.get_by_discord_user("ada") == {123: want}
    assert c.get_by_discord_user("nobody") == {}


def test_account_cache_indexes_neon_id(mocker):
    """AccountCache.update should index accounts by Neon ID for cache-only lookup."""
    want = mocker.MagicMock(
        email="asdf",
        fname="foo",
        lname="bar",
        neon_id=123,
        account_current_membership_status="Active",
    )
    mocker.patch.object(
        n,
        "search_members_by_email",
        side_effect=AssertionError("should never be called"),
    )
    c = n.AccountCache()
    c.update(want)

    assert c.get_by_neon_id("123") == want
    assert c.get_by_neon_id(123) == want
    assert c.get_by_neon_id("nobody") is None


def test_cached_get_by_discord_user_local(mocker):
    """cached_get_by_discord_user uses local cache when cache server is disabled."""
    mocker.patch.object(n, "get_config", return_value=False)
    cache = mocker.patch.object(n, "cache")
    cache.get_by_discord_user.return_value = {"123": "member"}

    assert n.cached_get_by_discord_user("Ada") == {"123": "member"}
    cache.get_by_discord_user.assert_called_once_with("Ada")


def test_cached_get_by_discord_user_cache_server(mocker):
    """cached_get_by_discord_user uses the cache server when enabled."""
    mocker.patch.object(n, "get_config", return_value=True)
    connector = mocker.patch.object(n, "get_connector")
    connector.return_value.cache_server_request.return_value = {
        "123": {
            "neon_raw_data": {},
            "neon_search_data": {},
            "neon_membership_data": None,
            "airtable_bio_data": {},
        }
    }

    result = n.cached_get_by_discord_user("Ada")

    connector.return_value.cache_server_request.assert_called_once_with(
        "/get_by_discord_user", {"discord_user": "Ada"}
    )
    assert set(result) == {"123"}
    assert result["123"].neon_raw_data == {}


def test_cached_get_by_neon_id_local(mocker):
    """cached_get_by_neon_id uses the local cache when cache server is disabled."""
    mocker.patch.object(n, "get_config", return_value=False)
    cache = mocker.patch.object(n, "cache")
    cache.get_by_neon_id.return_value = "member"

    assert n.cached_get_by_neon_id("123") == "member"
    cache.get_by_neon_id.assert_called_once_with("123")


def test_cached_get_by_neon_id_cache_server(mocker):
    """cached_get_by_neon_id uses the cache server when enabled."""
    mocker.patch.object(n, "get_config", return_value=True)
    connector = mocker.patch.object(n, "get_connector")
    connector.return_value.cache_server_request.return_value = {
        "member": {
            "neon_raw_data": {},
            "neon_search_data": {"Account ID": "123"},
            "neon_membership_data": None,
            "airtable_bio_data": {},
        }
    }

    result = n.cached_get_by_neon_id("123")

    connector.return_value.cache_server_request.assert_called_once_with(
        "/get_by_neon_id", {"neon_id": "123"}
    )
    assert result.neon_id == "123"


def test_cached_get_by_neon_id_cache_server_miss(mocker):
    """cached_get_by_neon_id returns None when the cache server has no match."""
    mocker.patch.object(n, "get_config", return_value=True)
    connector = mocker.patch.object(n, "get_connector")
    connector.return_value.cache_server_request.return_value = {"member": None}

    assert n.cached_get_by_neon_id("missing") is None


def test_cached_get_fetch_if_missing_disabled(mocker):
    """cached_get with fetch_if_missing=False must not fall back to Neon"""
    mocker.patch.object(n, "get_config", return_value=False)
    cache = mocker.patch.object(n, "cache")
    cache.get.return_value = {}

    assert n.cached_get("a@b.com", fetch_if_missing=False) == {}
    cache.get.assert_called_once_with("a@b.com", {}, fetch_if_missing=False)


def test_cached_get_fetch_if_missing_enabled(mocker):
    """cached_get with fetch_if_missing=True uses the cache miss fallback"""
    mocker.patch.object(n, "get_config", return_value=False)
    cache = mocker.patch.object(n, "cache")
    cache.get.return_value = {"123": "member"}

    assert n.cached_get("a@b.com", fetch_if_missing=True) == {"123": "member"}
    cache.get.assert_called_once_with("a@b.com", {})


def test_cached_membership_and_roles_active(mocker):
    """Active accounts produce normalized status and deduped role names"""
    mocker.patch.object(
        n,
        "cached_get",
        return_value={
            "1": SimpleNamespace(
                name="Eve Johnson",
                account_current_membership_status="Active",
                roles=[{"name": "Instructor"}, {"name": "Shop Tech"}],
            ),
            "2": SimpleNamespace(
                name="Eve J",
                account_current_membership_status="Inactive",
                roles=[{"name": "Shop Tech"}],
            ),
        },
    )

    assert n.cached_membership_and_roles("a@b.com") == {
        "membership_status": "active",
        "roles": ["Instructor", "Shop Tech"],
    }
    # Household accounts share an email; the shortest name is the holder's
    assert n.cached_account_name("a@b.com") == "Eve J"


def test_cached_membership_and_roles_guest(mocker):
    """Missing accounts or email produce guest status and no roles"""
    mocker.patch.object(n, "cached_get", return_value={})

    assert n.cached_membership_and_roles("a@b.com") == {
        "membership_status": "guest",
        "roles": [],
    }
    assert n.cached_membership_and_roles("") == {
        "membership_status": "guest",
        "roles": [],
    }
    assert n.cached_account_name("a@b.com") == ""


def test_cached_membership_and_roles_no_membership_data_is_guest(mocker):
    """Accounts without a membership status are guests, not inactive"""
    mocker.patch.object(
        n,
        "cached_get",
        return_value={
            "1": SimpleNamespace(
                name="", account_current_membership_status=None, roles=[]
            ),
            "2": SimpleNamespace(
                name=None, account_current_membership_status="", roles=[]
            ),
        },
    )

    assert n.cached_membership_and_roles("a@b.com") == {
        "membership_status": "guest",
        "roles": [],
    }


def test_account_cache_miss_keyerror(mocker):
    """Confirm that __getitem__ exceptions are suppressed if direct lookup
    succeeds, are thrown if direct lookup also fails"""
    want = mocker.MagicMock(
        email="asdf",
        fname="foo",
        lname="bar",
        neon_id=123,
        account_current_membership_status="Inactive",
    )
    c = n.AccountCache()

    # Exception suppressed and value returned if direct lookup succeeds
    mocker.patch.object(n, "search_members_by_email", return_value=[want])
    assert c["asdf"] == {123: want}

    # Exception thrown if direct lookup also fails
    mocker.patch.object(n, "search_members_by_email", return_value=[])
    with pytest.raises(KeyError):
        c["asdf"]


def test_resolve_clearance_code_full(mocker):
    mocker.patch.object(
        n,
        "_clearance_code_map",
        return_value={
            "TOOL": "TOOL: Tool Name",
            "TOOL3": "TOOL3: Legacy Tool Code Not Used",
            "OTHR1": "OTHR1: Legacy Tool Code",
        },
    )

    assert not n.resolve_clearance_code_full("nonsense")
    assert n.resolve_clearance_code_full("TOOL") == "TOOL: Tool Name"
    assert n.resolve_clearance_code_full("TOOL3") == "TOOL: Tool Name"
    assert n.resolve_clearance_code_full("tool") == "TOOL: Tool Name"
    assert n.resolve_clearance_code_full("OTHR1") == "OTHR1: Legacy Tool Code"


def test_accounts_backup(mocker):
    mocker.patch.object(
        n,
        "search_all_members",
        return_value=[
            mocker.MagicMock(neon_raw_data={"a": "foo"}, neon_membership_data=None),
            mocker.MagicMock(neon_raw_data={"a": "bar"}, neon_membership_data="baz"),
        ],
    )
    with tempfile.TemporaryDirectory() as d:
        dest = Path(d) / "out.tar.gz"
        sz = n.accounts_backup(dest)
        assert sz > 0

        with tarfile.open(dest, "r:gz") as tar:
            got = tar.extractfile("accounts.json").read().decode("utf8")
            assert (
                got
                == '[{"a": "foo", "memberships": null}, {"a": "bar", "memberships": "baz"}]'
            )


def test_accounts_backup_limit(mocker):
    mocker.patch.object(
        n,
        "search_all_members",
        return_value=[
            mocker.MagicMock(neon_raw_data={"a": "foo"}, neon_membership_data=None),
            mocker.MagicMock(neon_raw_data={"a": "bar"}, neon_membership_data="baz"),
            mocker.MagicMock(neon_raw_data={"a": "qux"}, neon_membership_data=None),
        ],
    )
    with tempfile.TemporaryDirectory() as d:
        dest = Path(d) / "out.tar.gz"
        sz = n.accounts_backup(dest, limit=1)
        assert sz > 0

        with tarfile.open(dest, "r:gz") as tar:
            got = tar.extractfile("accounts.json").read().decode("utf8")
            assert got == '[{"a": "foo", "memberships": null}]'
