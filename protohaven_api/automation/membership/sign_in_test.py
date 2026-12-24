"""Unit tests for sign-in automation flow"""

# pylint: skip-file

import datetime

import pytest

from protohaven_api.automation.membership import sign_in as s
from protohaven_api.config import tz, tznow
from protohaven_api.integrations.data.models import SignInEvent
from protohaven_api.testing import MatchStr, d, t


def test_activate_membership_ok(mocker):
    """Test activate_membership when activation is successful"""
    email = "a@b.com"
    m1 = mocker.patch.object(
        s.neon,
        "set_membership_date_range",
        return_value=mocker.MagicMock(status_code=200),
    )
    m2 = mocker.patch.object(s.neon, "update_account_automation_run_status")
    mocker.patch.object(
        s.comms.Msg,
        "tmpl",
        return_value=mocker.MagicMock(subject="Subject", body="Body", html=True),
    )
    m3 = mocker.patch.object(s.comms, "send_email")
    mocker.patch.object(s, "notify_async")

    mocker.patch.object(
        s.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(
            neon_id=12345,
            fname="John",
            email=email,
            latest_membership=lambda successful_only: mocker.MagicMock(neon_id=5678),
            account_automation_ran="deferred YYYY-MM-DD",
        ),
    )
    s.activate_membership(mocker.MagicMock(neon_id="123"))

    m1.assert_called_once_with(5678, mocker.ANY, mocker.ANY)
    m2.assert_called_once_with(12345, "activated")
    s.comms.Msg.tmpl.assert_called_once_with(
        "membership_activated", fname="John", target=email
    )
    m3.assert_called_once_with("Subject", "Body", [email], True)
    s.notify_async.assert_called_once_with(MatchStr("Activated deferred membership"))


def test_activate_membership_fail(mocker):
    """Test activate_membership when activation fails"""
    mocker.patch.object(
        s.neon, "set_membership_date_range", side_effect=RuntimeError("Error 500")
    )
    mocker.patch.object(s.neon, "update_account_automation_run_status")
    mocker.patch.object(s.comms, "send_email")
    mocker.patch.object(s, "notify_async")
    mocker.patch.object(
        s.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(
            neon_id=12345,
            fname="John",
            email="a@b.com",
            latest_membership=lambda successful_only: mocker.MagicMock(neon_id=5678),
            account_automation_ran="deferred YYYY-MM-DD",
        ),
    )
    s.activate_membership(mocker.MagicMock(neon_id=12345))

    s.notify_async.assert_called_once_with(MatchStr("Error 500"))
    s.comms.send_email.assert_not_called()
    s.neon.update_account_automation_run_status.assert_not_called()


def test_activate_membership_no_redo(mocker):
    """Activation must query neon for the user and verify the membership should be
    activated before sending emails; otherwise duplication may occur due to cached lookups.
    This test confirms when "deferred" isn't in Account Automation Ran then
    no activation is done."""
    m0 = mocker.patch.object(s, "notify_async", return_value=None)
    mocker.patch.object(
        s.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(account_automation_ran="activated"),
    )
    m2 = mocker.patch.object(s.neon, "set_membership_date_range")
    m3 = mocker.patch.object(s.neon, "update_account_automation_run_status")
    m4 = mocker.patch.object(s.comms, "send_email")
    s.activate_membership(
        mocker.MagicMock(
            neon_id=12345,
            fname="John",
            email="a@b.com",
            latest_membership=lambda successful_only: mocker.MagicMock(neon_id=5678),
            account_automation_ran="deferred YYYY-MM-DD",
        )
    )
    m0.assert_not_called()
    m2.assert_not_called()
    m3.assert_not_called()
    m4.assert_not_called()


def test_log_sign_in(mocker):
    """Test sign in form submission"""
    data = {
        "email": "a@b.com",
        "dependent_info": "none",
        "referrer": "friend",
        "person": "member",
    }
    result = {"waiver_signed": True, "member_agreement_accepted": False}
    send = mocker.Mock()

    mocker.patch.object(s.forms, "submit_google_form", return_value="google_response")
    mocker.patch.object(s.airtable, "insert_signin", return_value="airtable_response")
    m = mocker.patch.object(s, "_apply_async")

    s.log_sign_in(data, result, {})
    assert m.call_count == 2
    assert m.call_args_list[0].args[0] == s.submit_airtable_signin
    assert m.call_args_list[1].args[0] == s.submit_google_form
    assert m.call_args_list[0].kwargs["args"] == m.call_args_list[1].kwargs["args"]


def test_submit_airtable_signin_success(mocker):
    """Airtable insertion success does not send a failure notification"""
    evt = SignInEvent(
        email="a@b.com",
        dependent_info="none",
        waiver_ack=True,
        member_agreement_accepted=False,
        referrer=None,
        purpose="I'm a member, just signing in!",
        am_member=True,
        full_name="First Last",
        clearances=[],
        violations=[],
        status="Active",
    )
    insert = mocker.patch.object(s.airtable, "insert_signin", return_value=(200, "ok"))
    notify = mocker.patch.object(s, "notify_async")

    s.submit_airtable_signin(evt)

    insert.assert_called_once_with(evt.to_airtable())
    notify.assert_not_called()


def test_submit_airtable_signin_failure_notifies_and_raises(mocker):
    """Airtable insertion failure raises and notifies staff"""
    evt = SignInEvent(
        email="a@b.com",
        dependent_info="none",
        waiver_ack=True,
        member_agreement_accepted=False,
        referrer=None,
        purpose="I'm a member, just signing in!",
        am_member=True,
        full_name="First Last",
        clearances=[],
        violations=[],
        status="Active",
    )
    mocker.patch.object(s.airtable, "insert_signin", return_value=(500, "boom"))
    notify = mocker.patch.object(s, "notify_async")

    with pytest.raises(RuntimeError, match="status 500"):
        s.submit_airtable_signin(evt)

    notify.assert_called_once()


@pytest.mark.parametrize(
    "level,expected",
    [
        ("General Membership", "General Membership"),
        ("General Membership - AMP", "General Membership"),
        ("Weekend Membership", "Weekend Membership"),
        ("Weekday", "Weekday Membership"),
        ("Weeknight", "Weeknight Membership"),
        ("Weeknight Membership ", "Weeknight Membership"),
        ("Weeknight Membership - AMP", "Weeknight Membership"),
        ("Instructor", None),
        ("", None),
    ],
)
def test_get_membership_window(level, expected):
    window = s.get_membership_window(level)
    if expected is None:
        assert window is None
    else:
        assert window["description"] == s.MEMBERSHIP_WINDOWS[expected]["description"]


def test_get_membership_window_non_string():
    assert s.get_membership_window(None) is None
    assert s.get_membership_window(123) is None
    assert s.get_membership_window(object()) is None


@pytest.mark.parametrize(
    "level,when,expected",
    [
        ("General Membership", t(9, 0), True),
        ("General Membership", t(10, 0), False),
        ("General Membership", t(21, 0), False),
        ("General Membership", t(22, 0), True),
        ("General Membership", t(10, 6), False),
        ("Weekend Membership", t(11, 5), False),
        ("Weekend Membership", t(22, 5), True),
        ("Weekend Membership", t(11, 0), True),
        ("Weekday Membership", t(11, 0), False),
        ("Weekday Membership", t(15, 0), False),
        ("Weekday Membership", t(16, 0), True),
        ("Weekday Membership", t(11, 5), True),
        ("Weeknight Membership", t(16, 0), False),
        ("Weeknight Membership", t(21, 0), False),
        ("Weeknight Membership", t(22, 0), True),
        ("Weeknight Membership", t(15, 0), True),
        ("General Membership - AMP", t(9, 0), True),
        ("Instructor", t(9, 0), False),
    ],
)
def test_is_membership_time_mismatch(level, when, expected):
    assert s.is_membership_time_mismatch(level, when) is expected


def test_get_member_multiple_accounts(mocker):
    email = "a@b.com"
    member_email_cache = {
        email: {
            "1": mocker.MagicMock(neon_id="1", company_id="1"),
            "2": mocker.MagicMock(neon_id="2", company_id="3"),
            "3": mocker.MagicMock(neon_id="3", company_id="4"),
        }
    }
    mocker.patch.object(s.neon, "cache", member_email_cache)
    mock_notify_async = mocker.patch.object(s, "notify_async")

    result = s.get_member_and_activation_state(email)

    assert result[0] is not None
    mock_notify_async.assert_called_once()


def test_get_member_deferred_account(mocker):
    email = "a@b.com"
    mocker.patch.object(
        s.neon,
        "cache",
        {
            email: {
                "1": mocker.MagicMock(
                    neon_id="1",
                    account_automation_ran="deferred_do_something",
                    account_current_membership_status="Future",
                ),
            }
        },
    )

    member, is_deferred = s.get_member_and_activation_state(email)

    assert member is not None
    assert is_deferred


def test_get_member_deferred_by_membership_data(mocker):
    email = "a@b.com"
    mocker.patch.object(
        s.neon,
        "cache",
        {
            email: {
                "1": mocker.MagicMock(
                    neon_id="1",
                    account_automation_ran="oh noes improperly set value",
                    account_current_membership_status="Future",
                ),
            }
        },
    )
    mocker.patch.object(
        s.neon_base,
        "fetch_account",
        return_value=mocker.MagicMock(
            neon_id=12345,
            latest_membership=lambda successful_only: mocker.MagicMock(
                start_date=s.PLACEHOLDER_START_DATE
            ),
        ),
    )

    member, is_deferred = s.get_member_and_activation_state(email)
    assert member is not None
    assert is_deferred


def test_get_member_deferred_amp_verified(mocker):
    email = "a@b.com"
    mocker.patch.object(
        s.neon,
        "cache",
        {
            email: {
                # presence of income_based_rate indicates verification
                "1": mocker.MagicMock(
                    neon_id="1",
                    account_automation_ran="deferred_do_something",
                    account_current_membership_status="Future",
                    membership_level="General Membership - AMP",
                    income_based_rate="Low Income - 20%",
                ),
            }
        },
    )

    member, is_deferred = s.get_member_and_activation_state(email)

    assert member is not None
    assert is_deferred


def test_get_member_deferred_amp_unverified(mocker):
    email = "a@b.com"
    mock_notify_async = mocker.patch.object(s, "notify_async")
    mocker.patch.object(
        s.neon,
        "cache",
        {
            email: {
                # No Income Based Rate => unverified
                "1": mocker.MagicMock(
                    neon_id="1",
                    account_automation_ran="deferred_do_something",
                    account_current_membership_status="Future",
                    membership_level="General Membership - AMP",
                    income_based_rate=None,
                ),
            }
        },
    )

    member, is_deferred = s.get_member_and_activation_state(email)

    assert member is not None
    assert not is_deferred
    mock_notify_async.assert_called_with(MatchStr("@Staff: please meet"))


def test_get_member_active_membership(mocker):
    email = "a@b.com"
    mocker.patch.object(
        s.neon,
        "cache",
        {
            email: {
                "1": mocker.MagicMock(
                    neon_id="1",
                    account_current_membership_status="ACTIVE",
                    account_automation_ran=None,
                ),
            },
        },
    )

    member, is_deferred = s.get_member_and_activation_state(email)

    assert member is not None
    assert not is_deferred


def test_get_member_no_membership_data(mocker):
    email = "a@b.com"
    mocker.patch.object(
        s.neon,
        "cache",
        {
            email: {
                "1": mocker.MagicMock(
                    neon_id="1",
                    account_current_membership_status="INACTIVE",
                    membership_level=None,
                    account_automation_ran=None,
                ),
            },
        },
    )

    member, is_deferred = s.get_member_and_activation_state(email)

    assert member.account_current_membership_status == "INACTIVE"
    assert not is_deferred


def test_get_member_no_account_found(mocker):
    email = "a@b.com"
    mocker.patch.object(s.neon, "cache", {email: {}})

    member, is_deferred = s.get_member_and_activation_state(email)

    assert member is None
    assert not is_deferred


def test_handle_notify_board_and_staff(mocker):
    """Test notification when 'On Sign In' is in notify_str"""
    mock_notify_async = mocker.patch.object(s, "notify_async")

    s.handle_notify_board_and_staff(
        "On Sign In", "John", "john@example.com", "http://example.com"
    )
    mock_notify_async.assert_called_once_with(MatchStr("immediate followup"))


def test_handle_notify_inactive(mocker):
    """Test notification when member status is not active"""
    mock_notify_async = mocker.patch.object(s, "notify_async")

    s.handle_notify_inactive(
        "Inactive", "Jane", "jane@example.com", "http://example.com"
    )
    mock_notify_async.assert_called_once_with(MatchStr("non-Active membership"))


def test_handle_notify_violations(mocker):
    """Test notification when there are violations"""
    mock_notify_async = mocker.patch.object(s, "notify_async")

    s.handle_notify_violations(
        ["Overdue fees"], "Dana", "dana@example.com", "http://example.com"
    )
    mock_notify_async.assert_called_once_with(
        MatchStr("with 1 active policy violation")
    )


def test_format_violation_for_discord(mocker):
    """Violations render as readable markdown, not raw Airtable records"""
    violation = {
        "id": "recCnEcYSYH0JhLeV",
        "createdTime": "2026-11-16T22:30:27.000Z",
        "fields": {
            "Neon ID": 2252,
            "Tag Number": 8,
            "Accrued": 0,
            "Daily Fee": 10,
            "Relevant Sections": ["recdPZZG0EOeN8s81"],
            "Evidence": [
                {
                    "url": "https://example.com/evidence.jpeg",
                    "filename": "kWhUgB7.jpeg",
                }
            ],
            "Instance #": 137,
            "Calculation": "Tag #8 opened 2026-11-16T22:17:15.714Z (ID #137)",
            "Section (from Relevant Sections)": [
                "storage being used without paying for it"
            ],
        },
    }
    assert s._format_violation_for_discord(violation) == (
        "**storage being used without paying for it**\n"
        "- Details: Tag #8 opened 2026-11-16 17:17 ET (ID #137)\n"
        "- Fees: $10/day · $0 accrued\n"
        "- Evidence: [kWhUgB7.jpeg](https://example.com/evidence.jpeg)"
    )


def test_handle_announcements_recent_last_ack(mocker):
    """Test announcements handling with a recent last_ack"""
    mocker.patch.object(
        s.airtable.cache,
        "announcements_after",
        return_value=[
            {"Title": "a", "Message": "msg"},
        ],
    )
    assert s.handle_announcements(
        "2025-02-01T00:00:00Z", [], ["General"], False, False
    ) == [
        {"Title": "a", "Message": "msg"},
    ]


def test_handle_announcements_testing(mocker):
    """Test announcements handling with testing enabled"""
    mocker.patch.object(
        s.airtable.cache,
        "announcements_after",
        return_value=[
            {"Title": "Testing Announcement"},
        ],
    )
    result = s.handle_announcements(
        "2025-01-01T00:00:00Z", [], ["General"], False, True
    )
    s.airtable.cache.announcements_after.assert_called_with(
        mocker.ANY, ["Testing"], mocker.ANY
    )
    assert result == [{"Title": "Testing Announcement"}]


def test_handle_announcements_is_active(mocker):
    """Test announcements handling for active members"""
    mocker.patch.object(
        s.airtable.cache,
        "announcements_after",
        return_value=[
            {"Title": "Member Announcement"},
        ],
    )
    result = s.handle_announcements(
        "2025-01-01T00:00:00Z", [], ["General"], True, False
    )
    s.airtable.cache.announcements_after.assert_called_with(
        mocker.ANY, ["Member"], mocker.ANY
    )
    assert result == [{"Title": "Member Announcement"}]


TEST_USER = 1234
NOW = d(0)
OLD = NOW - datetime.timedelta(days=90)


@pytest.mark.parametrize(
    "ack,called",
    [
        (False, False),
        (True, True),
    ],
)
def test_handle_waiver_no_data(mocker, ack, called):
    """When given no existing waiver data for the user, only return
    true if the user has just acknowledged the waiver"""
    m = mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s, "get_config", side_effect=["2024-01-01", 30])
    assert s.handle_waiver(TEST_USER, None, None, ack) is ack
    if called:
        m.assert_called()
    else:
        m.assert_not_called()


@pytest.mark.parametrize(
    "ver,ack_date,ack,ok,called",
    [
        (OLD, NOW, False, False, False),
        (NOW, NOW, False, True, False),
        (OLD, NOW, True, True, True),
    ],
)
def test_handle_waiver_checks_version(mocker, ver, ack_date, ack, ok, called):
    """handle_waiver returns false if the most recent signed
    version of the waiver is not the current version hosted by the server"""
    m = mocker.patch.object(s, "_apply_async")
    assert (
        s.handle_waiver(
            TEST_USER,
            ver,
            ack_date,
            ack,
            current_version=NOW,
            expiration_days=30,
            now=NOW,
        )
        is ok
    )
    if called:
        m.assert_called()
    else:
        m.assert_not_called()


def test_handle_waiver_checks_expiration(mocker):
    """handle_waiver returns false if the most recent signed
    waiver data of the user is older than `expiration_days`"""
    m = mocker.patch.object(s, "_apply_async")
    args = [TEST_USER, "oldver", OLD, False]
    kwargs = {"now": NOW, "current_version": "oldver"}

    assert s.handle_waiver(*args, **kwargs, expiration_days=1000) is True
    assert s.handle_waiver(*args, **kwargs, expiration_days=30) is False
    m.assert_not_called()  # No mutation

    # Acknowledgement triggers update
    args[-1] = True
    assert s.handle_waiver(*args, **kwargs, expiration_days=30) is True
    m.assert_called_with(
        s.neon.set_waiver_status, (1234, "version oldver on 2025-01-01")
    )


def test_as_guest_no_referrer(mocker):
    """Guest data with no referrer is omitted from form submission"""
    m = mocker.patch.object(s, "_apply_async")
    cached_get = mocker.patch.object(s.neon, "cached_get", return_value={})
    got = s.as_guest({"person": "guest", "email": "a@b.com", "waiver_ack": True})
    assert got["waiver_signed"] == True
    cached_get.assert_called_once_with("a@b.com", fetch_if_missing=False)
    m.assert_not_called()


def test_as_guest_referrer(mocker):
    """Guest sign in with referrer data is submitted"""
    m = mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s.neon, "cached_get", return_value={})
    s.as_guest(
        {
            "person": "guest",
            "waiver_ack": True,
            "referrer": "TEST",
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        }
    )
    m.assert_called()


def test_as_guest_referrer_logs_cached_clearances(mocker):
    """Guest sign-in clearances from the accounts cache are recorded"""
    mocker.patch.object(
        s.neon,
        "cached_get",
        return_value={
            "123": mocker.MagicMock(
                neon_id="123", company_id="456", clearances=["Woodshop"]
            )
        },
    )
    log = mocker.patch.object(s, "log_sign_in")
    data = {
        "person": "guest",
        "waiver_ack": True,
        "referrer": "TEST",
        "email": "a@b.com",
        "dependent_info": "DEP_INFO",
    }
    s.as_guest(data)
    log.assert_called_once_with(data, mocker.ANY, {"clearances": ["Woodshop"]})


def test_guest_clearances_dedupes_and_skips_companies(mocker):
    """Guest clearances are collected from individual accounts only"""
    individual = mocker.MagicMock(
        neon_id="123", company_id="456", clearances=["Woodshop", "Woodshop", ""]
    )
    company = mocker.MagicMock(neon_id="789", company_id="789", clearances=["Laser"])
    mocker.patch.object(
        s.neon, "cached_get", return_value={"123": individual, "789": company}
    )
    assert s._guest_clearances("a@b.com") == ["Woodshop"]


def test_guest_clearances_cache_lookup_failure(mocker):
    """Guest clearances are optional and must not block sign-in"""
    mocker.patch.object(s.neon, "cached_get", side_effect=RuntimeError("boom"))
    assert s._guest_clearances("a@b.com") == []


def test_as_member_notfound(mocker):
    """Ensure form does not get called if member not found"""
    m = mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s.neon.cache, "get", return_value=None)
    got = s.as_member(
        {
            "person": "member",
            "waiver_ack": True,
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        },
        mocker.MagicMock(),
    )
    assert got == {
        "announcements": [],
        "firstname": "member",
        "member_agreement_accepted": False,
        "notfound": True,
        "status": "Unknown",
        "violations": [],
        "waiver_signed": False,
        "neon_id": "",
        "reservations": [],
        "recommendations": [],
        "nfc_token_ids": [],
        "wrong_time": False,
        "wrong_time_window": "",
        "inactive_reason": "",
    }
    m.assert_not_called()


def test_as_member_activate_deferred(mocker):
    """Ensure deferred membership activation is treated as Active membership"""
    m = mocker.patch.object(s, "_apply_async")
    l = mocker.patch.object(s, "log_sign_in")
    mocker.patch.object(s, "notify_async")

    mem = mocker.MagicMock(
        neon_id=12345,
        company_id=None,
        account_current_membership_status="Future",
        account_automation_ran="deferred FOO",
        fname="First",
        roles=[],
        clearances=[],
        waiver_accepted=(None, None),
        member_agreement_accepted=(None, None),
        announcements_acknowledged=None,
    )
    mocker.patch.object(
        s.neon,
        "cache",
        {
            "a@b.com": {
                12345: mem,
            },
        },
    )
    mocker.patch.object(s.airtable.cache, "announcements_after", return_value=[])
    mocker.patch.object(s.airtable.cache, "violations_for", return_value=[])
    mocker.patch.object(s, "tznow", return_value=d(0))
    rep = s.as_member(
        {
            "person": "member",
            "waiver_ack": True,
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        },
        mocker.MagicMock(),
    )
    assert rep["status"] == "Active"
    m.assert_has_calls([mocker.call(s.activate_membership, args=(mem,))])


def test_as_member_expired(mocker):
    """Ensure form submits and proper status returns on expired membership"""
    m = mocker.patch.object(s, "_apply_async")
    l = mocker.patch.object(s, "log_sign_in")
    mocker.patch.object(s, "notify_async")
    mocker.patch.object(
        s.neon,
        "cache",
        {
            "a@b.com": {
                12345: mocker.MagicMock(
                    neon_id=12345,
                    account_current_membership_status="Inactive",
                    roles=[],
                    fname="First",
                    clearances=[],
                    account_automation_ran="",
                    waiver_accepted=(None, None),
                    member_agreement_accepted=(None, None),
                    announcements_acknowledged=None,
                ),
            },
        },
    )
    mocker.patch.object(s.airtable.cache, "announcements_after", return_value=[])
    mocker.patch.object(s.airtable.cache, "violations_for", return_value=[])
    mocker.patch.object(s, "tznow", return_value=d(0))
    rep = s.as_member(
        {
            "person": "member",
            "waiver_ack": True,
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        },
        mocker.MagicMock(),
    )
    assert rep["status"] == "Inactive"
    l.assert_called()
    m.assert_called_with(
        s.neon.set_waiver_status, (12345, "version 2023-03-14 on 2025-01-01")
    )
    s.notify_async.assert_called_with(
        "[First (a@b.com)](https://protohaven.app.neoncrm.com/admin/accounts/12345) just signed in at the front desk but has a non-Active membership status in Neon: status is Inactive ([wiki](https://wiki.protohaven.org/books/it-maintenance/"
        "page/membership-validation))\n"
    )


def test_as_member_violations(mocker):
    """Test that form submission triggers and announcements are returned when OK member logs in"""
    m = mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s, "notify_async")
    mocker.patch.object(
        s.neon,
        "cache",
        {
            "a@b.com": {
                12345: mocker.MagicMock(
                    neon_id=12345,
                    account_current_membership_status="Active",
                    roles=[],
                    fname="First",
                    clearances=[],
                    account_automation_ran="",
                    waiver_accepted=(None, None),
                    member_agreement_accepted=(None, None),
                    announcements_acknowledged=None,
                ),
            }
        },
    )
    mocker.patch.object(s.airtable.cache, "announcements_after", return_value=[])
    mocker.patch.object(
        s.airtable.cache,
        "violations_for",
        return_value=[
            {"fields": {"Neon ID": "12345", "Notes": "This one is shown"}},
        ],
    )
    rep = s.as_member(
        {
            "person": "member",
            "waiver_ack": True,
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        },
        mocker.MagicMock(),
    )
    assert rep["violations"] == [
        {"fields": {"Neon ID": "12345", "Notes": "This one is shown"}}
    ]
    s.notify_async.assert_called_with(
        "[First (a@b.com)](https://protohaven.app.neoncrm.com/admin/accounts/12345) just signed in at the front desk with 1 active policy violation:\n"
        "**Policy violation**\n- Notes: This one is shown\n"
        "([wiki](https://wiki.protohaven.org/books/it-maintenance/"
        "page/membership-validation))\n"
    )


def test_as_member_wrong_time(mocker):
    """Active members outside their membership window get a dismissible warning field"""
    mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s, "notify_async")
    mocker.patch.object(s, "tznow", return_value=t(9, 0))
    mocker.patch.object(
        s.neon,
        "cache",
        {
            "a@b.com": {
                12345: mocker.MagicMock(
                    neon_id=12345,
                    account_current_membership_status="Active",
                    roles=[],
                    fname="First",
                    clearances=[],
                    account_automation_ran="",
                    membership_level="Weeknight Membership",
                    waiver_accepted=(None, None),
                    member_agreement_accepted=(None, None),
                    announcements_acknowledged=None,
                ),
            }
        },
    )
    mocker.patch.object(s.airtable.cache, "announcements_after", return_value=[])
    mocker.patch.object(s.airtable.cache, "violations_for", return_value=[])

    rep = s.as_member(
        {
            "person": "member",
            "waiver_ack": True,
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        },
        mocker.MagicMock(),
    )
    assert rep["status"] == "Active"
    assert rep["wrong_time"] is True
    assert rep["wrong_time_window"] == "4pm-10pm, Monday through Friday"


def test_as_member_duplicates(mocker):
    """Test that form submission triggers and a discord notification is sent if there's duplicate accounts"""
    m = mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s, "notify_async")
    mocker.patch.object(
        s.neon,
        "cache",
        {
            "a@b.com": {
                12346: mocker.MagicMock(
                    neon_id=12346,
                    account_current_membership_status="Inctive",
                    roles=[],
                    fname="First",
                    clearances=[],
                    account_automation_ran="",
                    waiver_accepted=(None, None),
                    member_agreement_accepted=(None, None),
                    announcements_acknowledged=None,
                ),
                12345: mocker.MagicMock(
                    neon_id=12345,
                    account_current_membership_status="Active",
                    roles=[{"name": "Shop Tech"}],
                    fname="First",
                    clearances=[],
                    account_automation_ran="",
                    waiver_accepted=(None, None),
                    member_agreement_accepted=(None, None),
                    announcements_acknowledged=None,
                ),
            }
        },
    )
    mocker.patch.object(s.airtable.cache, "announcements_after", return_value=[])
    mocker.patch.object(s.airtable.cache, "violations_for", return_value=[])
    rep = s.as_member(
        {
            "person": "member",
            "waiver_ack": True,
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        },
        mocker.MagicMock(),
    )
    assert rep["status"] == "Active"
    s.notify_async.mock_calls[0].args[0].startswith(
        "Sign-in with a@b.com returned multiple accounts in Neon with same email"
    )


def test_duplicate_account_selection_prefers_active_with_clearances(mocker):
    """When duplicate active accounts share an email, prefer the one with clearances"""
    mocker.patch.object(s, "notify_async")
    clear = mocker.MagicMock(
        neon_id="clear",
        company_id="other",
        account_current_membership_status="Active",
        clearances=["Clearance A"],
        account_automation_ran="",
    )
    no_clear = mocker.MagicMock(
        neon_id="no_clear",
        company_id="other",
        account_current_membership_status="Active",
        clearances=[],
        account_automation_ran="",
    )
    mocker.patch.object(
        s.neon, "cached_get", return_value={"clear": clear, "no_clear": no_clear}
    )

    got, deferred = s.get_member_and_activation_state("a@b.com")

    assert got == clear
    assert deferred is False


def test_duplicate_account_selection_prefers_active_over_inactive_with_clearances(
    mocker,
):
    """Active membership status is more important than clearances on an old account"""
    mocker.patch.object(s, "notify_async")
    active = mocker.MagicMock(
        neon_id="active",
        company_id="other",
        account_current_membership_status="Active",
        clearances=[],
        account_automation_ran="",
    )
    inactive = mocker.MagicMock(
        neon_id="inactive",
        company_id="other",
        account_current_membership_status="Inactive",
        clearances=["Clearance A"],
        account_automation_ran="",
    )
    mocker.patch.object(
        s.neon, "cached_get", return_value={"active": active, "inactive": inactive}
    )

    got, deferred = s.get_member_and_activation_state("a@b.com")

    assert got == active
    assert deferred is False


def test_as_member_announcements_ok(mocker):
    """Test that form submission triggers and announcements are returned when OK member logs in"""
    m = mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s, "notify_async")
    mocker.patch.object(s, "tznow", return_value=d(0))
    mocker.patch.object(
        s.neon,
        "cache",
        {
            "a@b.com": {
                12345: mocker.MagicMock(
                    neon_id=12345,
                    account_current_membership_status="Active",
                    roles=[{"name": "Shop Tech"}],
                    fname="First",
                    lname="Last",
                    clearances=["Clearance A", "Clearance B"],
                    account_automation_ran="",
                    waiver_accepted=(None, None),
                    member_agreement_accepted=(None, None),
                    announcements_acknowledged=None,
                ),
            }
        },
    )
    mocker.patch.object(
        s.airtable.cache,
        "announcements_after",
        return_value=[
            {
                "Published": d(0).isoformat(),
                "Roles": ["Shop Tech"],
                "Title": "test Announcement",
            },
        ],
    )
    mocker.patch.object(s.airtable.cache, "violations_for", return_value=[])
    rep = s.as_member(
        {
            "person": "member",
            "waiver_ack": True,
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        },
        mocker.MagicMock(),
    )
    assert rep["status"] == "Active"
    assert rep["announcements"] == [
        {
            "Published": d(0).isoformat(),
            "Roles": ["Shop Tech"],
            "Title": "test Announcement",
        }
    ]
    expected = SignInEvent(
        email="a@b.com",
        dependent_info="DEP_INFO",
        waiver_ack=True,
        member_agreement_accepted=False,
        referrer=None,
        purpose="I'm a member, just signing in!",
        am_member=True,
        full_name="First Last",
        clearances=["Clearance A", "Clearance B"],
        violations=[],
        status="Active",
    )
    m.assert_any_call(s.submit_google_form, args=(expected,))
    m.assert_any_call(s.submit_airtable_signin, args=(expected,))


def test_as_member_recommendations(mocker):
    """Recommendations are returned from the Eventbrite cache with member clearances."""
    apply_async = mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s, "notify_async")
    mocker.patch.object(s, "tznow", return_value=d(0))
    mocker.patch.object(
        s.neon,
        "cache",
        {
            "a@b.com": {
                12345: mocker.MagicMock(
                    neon_id=12345,
                    company_id=12346,
                    account_current_membership_status="Active",
                    roles=[],
                    fname="First",
                    lname="Last",
                    clearances=["SBL: Sandblaster"],
                    account_automation_ran="",
                    waiver_accepted=(None, None),
                    member_agreement_accepted=(None, None),
                    announcements_acknowledged=None,
                    event_discount_pct=mocker.MagicMock(return_value=20),
                ),
            }
        },
    )
    mocker.patch.object(s.airtable.cache, "announcements_after", return_value=[])
    mocker.patch.object(s.airtable.cache, "violations_for", return_value=[])
    mocker.patch.object(
        s,
        "handle_recommendations",
        return_value=[{"id": "1", "name": "Recommended"}],
    )
    mocker.patch.object(s.eauto, "build_recommendation_state", return_value="STATE")
    mocker.patch.object(s.neon, "set_sign_in_recommendations")
    cache_update = mocker.patch.object(s.neon, "cache_sign_in_recommendations")

    rep = s.as_member(
        {
            "person": "member",
            "waiver_ack": True,
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        },
        mocker.MagicMock(),
    )
    assert rep["recommendations"] == [{"id": "1", "name": "Recommended"}]
    s.handle_recommendations.assert_called_once_with(
        "a@b.com",
        ["SBL: Sandblaster"],
        discount_pct=20,
        now=d(0),
        recommendation_state=mocker.ANY,
    )
    s.eauto.build_recommendation_state.assert_called_once_with(
        rep["recommendations"], now=d(0)
    )
    apply_async.assert_any_call(s.neon.set_sign_in_recommendations, (12345, "STATE"))
    cache_update.assert_called_once_with("a@b.com", 12345, "STATE")


def test_as_guest_recommendations(mocker):
    """Guest recommendations use cached guest clearances when available."""
    mocker.patch.object(
        s.neon,
        "cached_get",
        return_value={
            "123": mocker.MagicMock(
                neon_id="123", company_id="456", clearances=["SBL: Sandblaster"]
            )
        },
    )
    mocker.patch.object(s, "tznow", return_value=d(0))
    mocker.patch.object(
        s,
        "handle_recommendations",
        return_value=[{"id": "9", "name": "Guest Class"}],
    )

    got = s.as_guest({"person": "guest", "email": "a@b.com", "waiver_ack": True})
    assert got["recommendations"] == [{"id": "9", "name": "Guest Class"}]
    s.handle_recommendations.assert_called_once_with(
        "a@b.com", ["SBL: Sandblaster"], now=d(0)
    )


def test_as_member_announcements_exception(mocker):
    """Test that form submission triggers and retains clearances even if
    announcement gathering raises an exception"""
    m = mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s, "notify_async")
    mocker.patch.object(s, "tznow", return_value=d(0))
    mocker.patch.object(
        s.neon,
        "cache",
        {
            "a@b.com": {
                12345: mocker.MagicMock(
                    neon_id=12345,
                    account_current_membership_status="Active",
                    roles=[{"name": "Shop Tech"}],
                    fname="First",
                    lname="Last",
                    clearances=["Clearance A"],
                    account_automation_ran="",
                    waiver_accepted=(None, None),
                    member_agreement_accepted=(None, None),
                    announcements_acknowledged=None,
                ),
            }
        },
    )
    mocker.patch.object(
        s.airtable.cache, "announcements_after", side_effect=RuntimeError("Boo!")
    )
    mocker.patch.object(s.airtable.cache, "violations_for", return_value=[])
    rep = s.as_member(
        {
            "person": "member",
            "waiver_ack": True,
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        },
        mocker.MagicMock(),
    )
    assert rep["status"] == "Active"
    assert rep["announcements"] == []
    expected = SignInEvent(
        email="a@b.com",
        dependent_info="DEP_INFO",
        waiver_ack=True,
        member_agreement_accepted=False,
        referrer=None,
        purpose="I'm a member, just signing in!",
        am_member=True,
        full_name="First Last",
        clearances=["Clearance A"],
        violations=[],
        status="Active",
    )
    m.assert_any_call(s.submit_google_form, args=(expected,))
    m.assert_any_call(s.submit_airtable_signin, args=(expected,))


def test_as_member_company_id(mocker):
    """Test that form submission triggers and a discord notification is sent if there's duplicate accounts"""
    mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s, "notify_async")

    # Create a proper mock for neon.cache
    mock_neon_cache = mocker.MagicMock()
    mock_neon_cache.get = mocker.MagicMock(
        return_value={
            12346: mocker.MagicMock(
                neon_id=12346,
                company_id=12346,  # Matches account ID, so ignored
                account_current_membership_status="Active",
                roles=[],
                clearances=[],
                account_automation_ran="",
                waiver_accepted=(None, None),
                member_agreement_accepted=(None, None),
                announcements_acknowledged=None,
            ),
            12345: mocker.MagicMock(
                neon_id=12345,
                company_id=12346,
                account_current_membership_status="Active",
                roles=[{"name": "Shop Tech"}],
                fname="First",
                clearances=[],
                account_automation_ran="",
                waiver_accepted=(None, None),
                member_agreement_accepted=(None, None),
                announcements_acknowledged=None,
            ),
        }
    )
    mock_neon_cache.booked_users = mocker.MagicMock(return_value={})
    mocker.patch.object(s.neon, "cache", mock_neon_cache)

    mocker.patch.object(s.airtable.cache, "announcements_after", return_value=[])
    mocker.patch.object(s.airtable.cache, "violations_for", return_value=[])
    mocker.patch.object(s.airtable, "get_tools", return_value=[])
    # Mock booked.cache properly
    mock_booked_cache = mocker.MagicMock()
    mock_booked_cache.__getitem__ = mocker.MagicMock(
        side_effect=lambda key: [] if key == "reservations" else None
    )
    mocker.patch.object(s.booked, "cache", mock_booked_cache)
    rep = s.as_member(
        {
            "person": "member",
            "waiver_ack": True,
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        },
        mocker.MagicMock(),
    )
    assert rep["status"] == "Active"
    s.notify_async.assert_not_called()


@pytest.mark.parametrize(
    "status",
    [
        "Active",
        "Inactive",
    ],
)
def test_as_member_notify_board_and_staff(mocker, status):
    """Test that a discord notification is sent if the account is flagged"""
    mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s, "notify_async")
    mocker.patch.object(
        s.neon,
        "cache",
        {
            "a@b.com": {
                12345: mocker.MagicMock(
                    neon_id=12345,
                    company_id=12346,
                    account_current_membership_status=status,
                    roles=[{"name": "Shop Tech"}],
                    fname="First",
                    clearances=[],
                    account_automation_ran="",
                    waiver_accepted=(None, None),
                    member_agreement_accepted=(None, None),
                    notify_board_and_staff=["On Sign In", "Other Unrelated Condition"],
                    announcements_acknowledged=None,
                ),
            }
        },
    )
    mocker.patch.object(s.airtable.cache, "announcements_after", return_value=[])
    mocker.patch.object(s.airtable.cache, "violations_for", return_value=[])
    rep = s.as_member(
        {
            "person": "member",
            "waiver_ack": True,
            "email": "a@b.com",
            "dependent_info": "DEP_INFO",
        },
        mocker.MagicMock(),
    )
    s.notify_async.assert_any_call(MatchStr("immediate followup with this member"))


def _mock_inactive_member(mocker, **kwargs):
    """Patch out the sign-in pipeline so only the member's status is exercised"""
    mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s, "notify_async")
    member = mocker.MagicMock(
        neon_id="123",
        company_id="other",
        fname="First",
        lname="Last",
        email="member@example.com",
        account_current_membership_status="Inactive",
        account_automation_ran="",
        roles=[],
        clearances=[],
        waiver_accepted=(None, None),
        member_agreement_accepted=(None, None),
        announcements_acknowledged=None,
        notify_board_and_staff="",
        nfc_token_ids=[],
        event_discount_pct=mocker.MagicMock(return_value=0),
    )
    for key, value in kwargs.items():
        setattr(member, key, value)
    mocker.patch.object(
        s, "get_member_and_activation_state", return_value=(member, False)
    )
    mocker.patch.object(s.airtable.cache, "announcements_after", return_value=[])
    mocker.patch.object(s.airtable.cache, "violations_for", return_value=[])
    mocker.patch.object(s.booked.cache, "get_next_24h_reservations", return_value=[])
    mocker.patch.object(s, "handle_recommendations", return_value=[])
    mocker.patch.object(s, "handle_waiver", return_value=True)
    mocker.patch.object(s, "handle_member_agreement", return_value=True)
    mocker.patch.object(s, "log_sign_in")
    return member


def test_as_member_expired_reason(mocker):
    """Expired members are told they can renew themselves"""
    _mock_inactive_member(mocker, membership_level="General Membership")
    rep = s.as_member(
        {"person": "member", "waiver_ack": True, "email": "member@example.com"},
        mocker.MagicMock(),
    )
    assert rep["status"] == "Inactive"
    assert rep["inactive_reason"] == s.INACTIVE_REASON_MEMBERSHIP_INACTIVE


def test_as_member_amp_unverified_reason(mocker):
    """Unverified AMP members are directed to the membership coordinator"""
    _mock_inactive_member(
        mocker,
        account_current_membership_status="Future",
        account_automation_ran="deferred",
        membership_level="General Membership - AMP",
        income_based_rate=None,
    )
    rep = s.as_member(
        {"person": "member", "waiver_ack": True, "email": "member@example.com"},
        mocker.MagicMock(),
    )
    assert rep["status"] == "Future"
    assert rep["inactive_reason"] == s.INACTIVE_REASON_AMP_UNVERIFIED


def test_as_member_active_has_no_inactive_reason(mocker):
    """Active members get no inactive reason"""
    _mock_inactive_member(
        mocker,
        account_current_membership_status="Active",
        membership_level="General Membership",
    )
    rep = s.as_member(
        {"person": "member", "waiver_ack": True, "email": "member@example.com"},
        mocker.MagicMock(),
    )
    assert rep["status"] == "Active"
    assert rep["inactive_reason"] == ""


def _amp_member(mocker, term, income_based_rate, level="General Membership - AMP"):
    """Build a mock AMP member account with the given membership term"""
    return mocker.MagicMock(
        neon_id=1,
        membership_level=level,
        income_based_rate=income_based_rate,
        membership_term=term,
        latest_membership=lambda successful_only: mocker.MagicMock(term=term),
    )


@pytest.mark.parametrize(
    "term,rate,verified",
    [
        ("ELI", None, False),
        ("ELI", "Extremely Low Income - 70%", True),
        # Verified income must meet or exceed the bracket the term grants
        ("ELI", "Very Low Income - 50%", False),
        ("ELI", "Low Income - 20%", False),
        ("VLI", "Very Low Income - 50%", True),
        ("VLI", "Extremely Low Income - 70%", True),
        ("VLI", "Low Income - 20%", False),
        ("LI", "Low Income - 20%", True),
        ("LI", "Very Low Income - 50%", True),
        # A term without a bracket can only be checked for a filled-in rate
        ("", "Low Income - 20%", True),
    ],
)
def test_amp_income_verified(mocker, term, rate, verified):
    """AMP income is only verified when it covers the membership's bracket"""
    assert s.amp_income_verified(_amp_member(mocker, term, rate)) is verified


def test_get_inactive_reason(mocker):
    """Inactive AMP accounts without a verified income are called out separately"""
    assert (
        s.get_inactive_reason(_amp_member(mocker, "ELI", None))
        == s.INACTIVE_REASON_AMP_UNVERIFIED
    )
    assert (
        s.get_inactive_reason(_amp_member(mocker, "ELI", "Very Low Income - 50%"))
        == s.INACTIVE_REASON_AMP_UNVERIFIED
    )
    assert (
        s.get_inactive_reason(_amp_member(mocker, "ELI", "Extremely Low Income - 70%"))
        == s.INACTIVE_REASON_MEMBERSHIP_INACTIVE
    )
    assert (
        s.get_inactive_reason(
            _amp_member(mocker, "ELI", None, level="General Membership")
        )
        == s.INACTIVE_REASON_MEMBERSHIP_INACTIVE
    )


def test_get_member_deferred_amp_rate_below_term(mocker):
    """A rate that doesn't cover the membership's bracket needs staff followup"""
    email = "a@b.com"
    mock_notify_async = mocker.patch.object(s, "notify_async")
    mocker.patch.object(
        s.neon,
        "cache",
        {
            email: {
                "1": mocker.MagicMock(
                    neon_id="1",
                    account_automation_ran="deferred_do_something",
                    account_current_membership_status="Future",
                    membership_level="General Membership - AMP",
                    membership_term="ELI",
                    income_based_rate="Very Low Income - 50%",
                    latest_membership=lambda successful_only: mocker.MagicMock(
                        term="ELI"
                    ),
                ),
            }
        },
    )

    member, is_deferred = s.get_member_and_activation_state(email)

    assert member is not None
    assert not is_deferred
    mock_notify_async.assert_called_with(MatchStr("@Staff: please meet"))
    mock_notify_async.assert_called_with(MatchStr("Very Low Income - 50%"))


def test_get_inactive_reason_membership_level_error(mocker):
    """An unreadable membership level falls back to the generic reason"""
    broken = mocker.MagicMock(neon_id=4)
    type(broken).membership_level = mocker.PropertyMock(side_effect=RuntimeError)
    assert s.get_inactive_reason(broken) == s.INACTIVE_REASON_MEMBERSHIP_INACTIVE


def test_get_member_and_activation_state_prefers_neon_id(mocker):
    """Neon ID sign-in resolves the member directly and skips email lookup."""
    member = mocker.MagicMock(
        neon_id="nid",
        company_id="other",
        membership_level="General Membership",
        income_based_rate=None,
        account_automation_ran="",
        account_current_membership_status="Active",
    )
    fetch = mocker.patch.object(s.neon, "cached_get_by_neon_id", return_value=member)
    mocker.patch.object(s, "is_membership_deferred", return_value=False)
    cached_get = mocker.patch.object(s.neon, "cached_get")

    got, deferred = s.get_member_and_activation_state("a@b.com", "nid")

    assert got == member
    assert deferred is False
    fetch.assert_called_once_with("nid")
    cached_get.assert_not_called()


def test_get_member_and_activation_state_falls_back_to_email(mocker):
    """If a Neon ID cannot be resolved, sign-in falls back to email lookup."""
    member = mocker.MagicMock(
        neon_id="from_email",
        company_id="other",
        membership_level="General Membership",
        income_based_rate=None,
        account_automation_ran="",
        account_current_membership_status="Active",
    )
    mocker.patch.object(s.neon, "cached_get_by_neon_id", return_value=None)
    cached_get = mocker.patch.object(
        s.neon, "cached_get", return_value={"from_email": member}
    )

    got, deferred = s.get_member_and_activation_state("a@b.com", "missing")

    assert got == member
    assert deferred is False
    cached_get.assert_called_once_with("a@b.com")


def test_as_member_neon_id_only_signin(mocker):
    """A Neon-ID-only sign-in request resolves the member and fills in email."""
    mocker.patch.object(s, "_apply_async")
    mocker.patch.object(s, "notify_async")
    member = mocker.MagicMock(
        neon_id="123",
        company_id="other",
        fname="First",
        lname="Last",
        email="member@example.com",
        account_current_membership_status="Active",
        account_automation_ran="",
        roles=[],
        clearances=[],
        waiver_accepted=(None, None),
        member_agreement_accepted=(None, None),
        announcements_acknowledged=None,
        notify_board_and_staff="",
        nfc_token_ids=[],
        event_discount_pct=mocker.MagicMock(return_value=0),
    )
    mocker.patch.object(
        s, "get_member_and_activation_state", return_value=(member, False)
    )
    mocker.patch.object(s.airtable.cache, "announcements_after", return_value=[])
    mocker.patch.object(s.airtable.cache, "violations_for", return_value=[])
    mocker.patch.object(s.booked.cache, "get_next_24h_reservations", return_value=[])
    mocker.patch.object(s, "handle_recommendations", return_value=[])
    mocker.patch.object(s, "handle_waiver", return_value=True)
    mocker.patch.object(s, "handle_member_agreement", return_value=True)
    mocker.patch.object(s, "log_sign_in")

    data = {"person": "member", "neon_id": "123", "waiver_ack": True}
    rep = s.as_member(data, mocker.MagicMock())

    assert rep["neon_id"] == "123"
    assert rep["firstname"] == "First"
    assert data["email"] == "member@example.com"
