"""Testing comms integration methods"""

# pylint: disable=too-many-lines

import hashlib
import logging
from unittest.mock import MagicMock

import pytest

from protohaven_api.automation.techs import techs as tech_forecast
from protohaven_api.integrations import comms as c
from protohaven_api.integrations.models import Member
from protohaven_api.testing import MatchStr, d, t


def test_send_discord_message_with_role_embed(mocker):
    """Ensure that @role mentions are properly converted to role IDs"""
    mocker.patch.object(c, "get_connector")
    c.send_discord_message("Hello @Techs!", "#techs-live")
    c.get_connector().discord_webhook.assert_called_with(  # pylint: disable=no-member
        mocker.ANY, MatchStr("Hello <@&.+?>!")
    )


def test_send_discord_message_with_user_embed(mocker):
    """Ensure that @user mentions are properly converted to user IDs"""
    mocker.patch.object(c, "get_connector")
    c.get_connector().discord_bot_fn.return_value = "userid"
    c.send_discord_message("Hello @displayname", "#techs-live")
    c.get_connector().discord_bot_fn.assert_called_with(
        "resolve_user_id", "displayname"
    )
    c.get_connector().discord_webhook.assert_called_with(  # pylint: disable=no-member
        mocker.ANY, "Hello <@userid>"
    )


def test_send_discord_message_with_user_embed_error(mocker):
    """Ensure that errors when resolving user IDs are ignored"""
    mocker.patch.object(c, "get_connector")
    c.get_connector().discord_bot_fn.side_effect = RuntimeError("test")
    c.send_discord_message("Hello @displayname", "#techs-live")
    c.get_connector().discord_webhook.assert_called_with(  # pylint: disable=no-member
        mocker.ANY, "Hello @displayname"
    )


def test_resolve_discord_target_applies_overrides(mocker):
    """Resolved targets reflect QA channel and DM overrides."""
    mocker.patch.dict(
        "os.environ",
        {
            "CHAN_OVERRIDE": "#qa-automation",
            "DM_OVERRIDE": "@qa_user",
        },
        clear=False,
    )
    assert c.resolve_discord_target("#class-automation") == "#qa-automation"
    assert c.resolve_discord_target("@workshop_protohaven") == "@qa_user"
    assert c.resolve_discord_target() == "#techs-live"


def test_send_discord_message_logs_resolved_target(mocker, caplog):
    """Discord sends log the resolved target after overrides."""
    mocker.patch.object(
        c,
        "get_config",
        return_value={"webhooks": {"qa-automation": "https://qa_webhook"}},
    )
    mocker.patch.dict(
        "os.environ",
        {"CHAN_OVERRIDE": "#qa-automation"},
        clear=False,
    )
    conn = mocker.patch.object(c, "get_connector").return_value
    conn.discord_webhook.return_value = mocker.Mock(status_code=204)

    with caplog.at_level(logging.INFO, logger="integrations.comms"):
        c.send_discord_message("Test content", "#class-automation")

    assert "Sent to Discord #qa-automation:" in caplog.text


def test_send_discord_message_channel_override(mocker):
    """#channel targets honor CHAN_OVERRIDE."""
    mocker.patch.object(
        c,
        "get_config",
        return_value={
            "webhooks": {
                "original": "https://original_webhook",
                "override": "https://override_webhook",
            }
        },
    )
    mocker.patch.dict(
        "os.environ",
        {"CHAN_OVERRIDE": "#override"},
        clear=False,
    )
    mocker.patch.object(c, "get_connector")
    c.send_discord_message("Test content", "#original")
    c.get_connector().discord_webhook.assert_called_with(  # pylint: disable=no-member
        "https://override_webhook", mocker.ANY
    )


def test_send_discord_message_retries_transient_webhook_errors(mocker):
    """Transient Discord 5xx/429 responses are retried."""
    mocker.patch.object(
        c,
        "get_config",
        return_value={"webhooks": {"test_channel": "https://test_webhook"}},
    )
    conn = mocker.patch.object(c, "get_connector").return_value
    conn.discord_webhook.side_effect = [
        mocker.Mock(status_code=503),
        mocker.Mock(status_code=204),
    ]
    c.send_discord_message("Test content", "#test_channel")
    assert conn.discord_webhook.call_count == 2


def test_send_discord_message_retry_returns_last_failure(mocker):
    """If all Discord webhook attempts fail, the last response is returned."""
    mocker.patch.object(
        c,
        "get_config",
        return_value={"webhooks": {"test_channel": "https://test_webhook"}},
    )
    conn = mocker.patch.object(c, "get_connector").return_value
    conn.discord_webhook.return_value = mocker.Mock(status_code=503)
    result = c.send_discord_message("Test content", "#test_channel")
    assert conn.discord_webhook.call_count == 3
    assert result.status_code == 503


def test_split_discord_message_short_message_unchanged():
    """Messages within the limit are returned as a single chunk."""
    assert c.split_discord_message("short", limit=10) == ["short"]


def test_split_discord_message_splits_unformatted_text():
    """Unformatted text falls back to the original hard-split behavior."""
    assert c.split_discord_message("abcdefghijklmnopqrstuvwxyz", limit=10) == [
        "abcdefghij",
        "klmnopqrst",
        "uvwxyz",
    ]


def test_split_discord_message_preserves_bold_span():
    """A split inside bold markdown is moved back before the span."""
    assert c.split_discord_message("1234**abcdef**", limit=10) == [
        "1234",
        "**abcdef**",
    ]


def test_split_discord_message_preserves_italic_span():
    """A split inside italic markdown is moved back before the span."""
    assert c.split_discord_message("1234*abcdef*", limit=10) == [
        "1234",
        "*abcdef*",
    ]


def test_split_discord_message_preserves_masked_link():
    """A split inside a masked link is moved back before the link."""
    assert c.split_discord_message("12345[x](y)", limit=10) == [
        "12345",
        "[x](y)",
    ]


def test_split_discord_message_preserves_link_with_parentheses():
    """Masked links with parentheses in the URL are still kept intact."""
    assert c.split_discord_message("12345[label](http://x/a_(b))", limit=25) == [
        "12345",
        "[label](http://x/a_(b))",
    ]


def test_split_discord_message_preserves_code_block():
    """A split inside a fenced code block is moved back before the block."""
    assert c.split_discord_message("12345```\nabc\n```", limit=12) == [
        "12345",
        "```\nabc\n```",
    ]


def test_split_discord_message_preserves_quote_line():
    """A split inside a quote line is moved back to the start of that line."""
    assert c.split_discord_message("123456789\n> abc", limit=11) == [
        "123456789\n",
        "> abc",
    ]


def test_split_discord_message_falls_back_when_span_too_long():
    """When a markdown span cannot fit in one chunk, use the hard split."""
    content = "**" + ("a" * 12) + "**"
    chunks = c.split_discord_message(content, limit=10)
    assert "".join(chunks) == content
    assert chunks == ["**aaaaaaaa", "aaaa**"]


def test_send_discord_message_splits_long_messages_preserving_markdown(mocker):
    """Long Discord messages are split into multiple webhook sends."""
    mocker.patch.object(
        c,
        "get_config",
        return_value={
            "webhooks": {"test_channel": "https://test_webhook"},
            "discord_roles": {},
        },
    )
    conn = mocker.patch.object(c, "get_connector").return_value
    conn.discord_webhook.return_value = mocker.Mock(status_code=204)

    content = ("a" * 1945) + ("**" + ("b" * 20) + "**")
    c.send_discord_message(content, "#test_channel")

    assert conn.discord_webhook.call_count == 2
    calls = conn.discord_webhook.call_args_list
    assert calls[0].args[1] == "a" * 1945
    assert calls[1].args[1] == "**" + ("b" * 20) + "**"


def test_send_email_honors_email_override(mocker):
    """Recipients are redirected when EMAIL_OVERRIDE is set."""
    mocker.patch.dict(
        "os.environ",
        {"EMAIL_OVERRIDE": "qa-testing@protohaven.org"},
        clear=False,
    )
    mock_email = mocker.patch.object(c, "get_connector").return_value.email
    c.send_email("subj", "body", ["member@example.com"], False)
    mock_email.assert_called_once_with(
        "subj", "body", ["qa-testing@protohaven.org"], False
    )


def test_send_discord_message_dm_honors_dm_override(mocker):
    """@user targets are redirected when DM_OVERRIDE is set."""
    mocker.patch.object(
        c,
        "get_config",
        return_value={
            "webhooks": {"test_channel": "https://test_channel_webhook"},
        },
    )
    mocker.patch.dict(
        "os.environ",
        {"DM_OVERRIDE": "@workshop_protohaven"},
        clear=False,
    )
    mock_bot = mocker.patch.object(c, "get_connector").return_value.discord_bot_fn
    c.send_discord_message("Test content", "@testuser")
    mock_bot.assert_called_once_with("send_dm", "workshop_protohaven", "Test content")


def test_send_discord_message_dm(mocker):
    """Ensure #user targets are sent via DM"""
    mocker.patch.object(
        c,
        "get_config",
        return_value={
            "comms": {
                "test_channel": "https://test_channel_webhook",
                "discord_roles": {"TestRole": "TEST_ROLE_ID"},
            }
        },
    )
    mocker.patch.object(c, "get_connector")
    c.send_discord_message("Test content", "@testuser")
    c.get_connector().discord_bot_fn.assert_called_with(  # pylint: disable=no-member
        "send_dm", "testuser", "Test content"
    )


def _mk_tech(name, discord_user=None):
    """Build a Member tech with (optionally) an associated Discord username."""
    return Member.from_neon_search({"First Name": name, "Discord User": discord_user})


def _patch_forecast(mocker, am=(), pm=()):
    """Mock the tech shift forecast for a single day's AM/PM shifts."""
    return mocker.patch.object(
        tech_forecast,
        "generate",
        return_value={
            "calendar_view": [
                {
                    "date": "2025-01-01",
                    "is_holiday": False,
                    "AM": {"people": list(am)},
                    "PM": {"people": list(pm)},
                }
            ]
        },
    )


def test_intercept_onduty_techs_am_shift(mocker):
    """The placeholder becomes @mentions of the techs on duty this shift."""
    mocker.patch.object(c, "tznow", return_value=t(11))
    _patch_forecast(
        mocker,
        am=[_mk_tech("Alice", "alice"), _mk_tech("Bob", "bob")],
        pm=[_mk_tech("Carol", "carol")],
    )
    assert (
        c.intercept_onduty_techs("Ping @_TECHS_ONDUTY please")
        == "Ping @alice, @bob please"
    )


def test_intercept_onduty_techs_pm_shift(mocker):
    """After 4PM, the PM shift's techs are mentioned instead of the AM techs."""
    mocker.patch.object(c, "tznow", return_value=t(17))
    _patch_forecast(
        mocker,
        am=[_mk_tech("Alice", "alice")],
        pm=[_mk_tech("Carol", "carol")],
    )
    assert c.intercept_onduty_techs("@_TECHS_ONDUTY") == "@carol"


def test_intercept_onduty_techs_no_discord_user(mocker):
    """Techs without a Discord association are mentioned by name."""
    mocker.patch.object(c, "tznow", return_value=t(11))
    _patch_forecast(mocker, am=[_mk_tech("Alice"), _mk_tech("Bob", "bob")])
    assert c.intercept_onduty_techs("@_TECHS_ONDUTY") == "Alice, @bob"


def test_intercept_onduty_techs_no_techs_on_duty(mocker):
    """With nobody scheduled (e.g. a holiday), the Techs role is mentioned."""
    mocker.patch.object(c, "tznow", return_value=t(11))
    _patch_forecast(mocker)
    assert c.intercept_onduty_techs("@_TECHS_ONDUTY") == c.TECHS_FALLBACK_MENTION


def test_intercept_onduty_techs_error_falls_back_and_reports(mocker):
    """Lookup failures fall back to @Techs and are reported to #tech-automation."""
    mocker.patch.object(tech_forecast, "generate", side_effect=RuntimeError("boom"))
    send = mocker.patch.object(c, "send_discord_message")
    assert c.intercept_onduty_techs("hi @_TECHS_ONDUTY") == "hi @Techs"
    send.assert_called_once()  # pylint: disable=no-member
    args, call_kwargs = send.call_args  # pylint: disable=no-member
    assert args[1] == "#tech-automation"
    assert call_kwargs == {"blocking": False}
    assert "boom" in args[0]
    assert "Error looking up on-duty techs" in args[0]


def test_intercept_onduty_techs_error_report_failure_ignored(mocker):
    """A failure to send the error report doesn't stop the original message."""
    mocker.patch.object(tech_forecast, "generate", side_effect=RuntimeError("boom"))
    mocker.patch.object(
        c, "send_discord_message", side_effect=RuntimeError("report failed")
    )
    assert c.intercept_onduty_techs("hi @_TECHS_ONDUTY") == "hi @Techs"


def test_intercept_onduty_techs_noop_without_placeholder(mocker):
    """Forecasts are only fetched when the placeholder is present."""
    gen = _patch_forecast(mocker)
    assert c.intercept_onduty_techs("hi @Techs") == "hi @Techs"
    gen.assert_not_called()  # pylint: disable=no-member


def test_send_discord_message_intercepts_onduty_techs(mocker):
    """End to end: on-duty techs are mentioned by Discord user ID."""
    mocker.patch.object(c, "tznow", return_value=t(11))
    _patch_forecast(
        mocker,
        am=[_mk_tech("Alice", "alice"), _mk_tech("Bob", "bob")],
    )
    mocker.patch.object(c, "get_connector")
    c.get_connector().discord_bot_fn.side_effect = [  # pylint: disable=no-member
        "111",
        "222",
    ]
    c.send_discord_message("Ping @_TECHS_ONDUTY!", "#techs-live")
    c.get_connector().discord_webhook.assert_called_with(  # pylint: disable=no-member
        mocker.ANY, "Ping <@111>, <@222>!"
    )


def test_send_discord_message_dm_intercepts_onduty_techs(mocker):
    """The placeholder is also substituted for direct messages."""
    mocker.patch.object(c, "tznow", return_value=t(11))
    _patch_forecast(mocker, am=[_mk_tech("Alice", "alice")])
    mock_bot = mocker.patch.object(c, "get_connector").return_value.discord_bot_fn
    c.send_discord_message("Ping @_TECHS_ONDUTY!", "@tech_lead")
    mock_bot.assert_called_once_with("send_dm", "tech_lead", "Ping @alice!")


def test_comms_render():
    """Test that comms templates are rendered"""
    assert c.render("test_template", val="test_body") == (
        "Test Subject",
        "test_body",
        False,
    )


def test_templates_html_detection():
    """Test that templates properly detect html header"""
    _, _, got = c.render("test_template", val="test_body")
    assert not got
    _, _, got = c.render("test_html_template", val="test_body")
    assert got


TEST_EVENT = {
    "event_id": "34567",
    "start_date": d(0),
    "name": "Test Event",
    "instructor_name": "TestInstName",
    "capacity": 6,
    "attendee_count": 3,
    "supply_cost": 0,
}
TEST_ATTENDEE = {
    "fname": "TestAttendeeName",
    "email": "test@attendee.com",
}

tech1 = MagicMock(emails=["a@a.com"], discord_user="foobar")
tech1.name = "Tech A"
tech2 = MagicMock(emails=["b@b.com"], discord_user=None)
tech2.name = "Tech B"

TESTED_TEMPLATES = [
    ("test_template", {"val": "test_body"}),
    ("test_html_template", {"val": "test_body"}),
    (
        "airtable_backup_summary",
        {
            "stats": [
                {"name": "airtable.tar.gz", "drive_id": "CDE", "size_kb": 123},
            ],
            "parent_id": "PAR",
        },
    ),
    (
        "nocodb_backup_summary",
        {
            "stats": [
                {"name": "nocodb.tar.gz", "drive_id": "CDE", "size_kb": 123},
            ],
            "parent_id": "PAR",
        },
    ),
    (
        "class_automation_summary",
        {
            "events": {
                "123": {
                    "action": ["FOO", "BAR"],
                    "name": "Test Action",
                    "targets": ["a", "b"],
                },
            }
        },
    ),
    ("booked_member_sync_summary", {"n": 5, "changes": [1, 2, 3]}),
    (
        "cronicle_backup_summary",
        {
            "stats": [
                {"name": "cronicle_backup.tar.gz", "drive_id": "CDE", "size_kb": 123},
            ],
            "parent_id": "PAR",
        },
    ),
    (
        "class_scheduled",
        {
            "inst": "InstName",
            "formatted": [
                {"start": "2020-01-01", "name": "Class1", "inst": "Foo"},
                {"start": "2020-01-02", "name": "Class2", "inst": "Bar"},
            ],
            "n": 2,
        },
    ),
    (
        "clearance_change_summary",
        {
            "n": 2,
            "changes": ["change 1", "change 2"],
            "errors": ["error 1", "error 2"],
        },
    ),
    (
        "daily_private_instruction",
        {"formatted": ["Req 1", "Req 2"]},
    ),
    (
        "discord_nick_change_summary",
        {"n": 2, "changes": ["Name1", "Name2"], "m": 1, "notified": ["testuser"]},
    ),
    (
        "discord_nick_changed",
        {"prev_nick": "foo", "next_nick": "bar"},
    ),
    (
        "discord_role_change_dm",
        {
            "logs": ["Entry 1", "Entry 2"],
            "n": 2,
            "not_associated": True,
            "discord_id": "testid",
        },
    ),
    (
        "discord_role_change_summary",
        {
            "n": 2,
            "users": ["UserA", "UserB"],
            "roles_assigned": 3,
            "roles_revoked": 3,
            "footer": "Test Footer",
        },
    ),
    (
        "discount_creation_summary",
        {
            "num": 3,
            "cur_qty": "30",
            "target_qty": "50",
            "use_by": "2001-01-01",
        },
    ),
    (
        "donation_requests",
        {
            "num": 2,
            "requests": ["Req A", "Req B"],
        },
    ),
    (
        "empty_shift_leads",
        {
            "shift": {"date": "2025-01-08", "shift": "AM", "days_away": 7},
        },
    ),
    (
        "empty_shift_techs",
        {
            "shift": {"date": "2025-01-01", "shift": "AM", "days_away": 0},
        },
    ),
    (
        "empty_shift_staff",
        {
            "shift": {"date": "2025-07-04", "shift": "AM", "days_away": 0},
        },
    ),
    (
        "door_sensor_warnings",
        {"warnings": ["warning1", "warning2"]},
    ),
    (
        "camera_check_warnings",
        {"warnings": ["warning1", "warning2"]},
    ),
    (
        "class_supply_requests",
        {
            "num": 1,
            "requests": [
                {
                    "days": 10,
                    "name": "Test Class",
                    "inst": "Test Instructor",
                    "date": "2000-01-01",
                }
            ],
        },
    ),
    (
        "enforcement_summary",
        {
            "vs": [{"onset": d(0), "fee": 5, "unpaid": 10, "notes": "Test violation"}],
            "ss": [{"start": d(0), "end": d(1)}],
        },
    ),
    (
        "init_membership",
        {
            "fname": "Fname",
            "coupon_code": "ASDF",
            "coupon_amount": 5,
            "sample_classes": [
                {
                    "date": d(0),
                    "name": "class1",
                    "remaining": 3,
                    "id": 1,
                    "url": "https://www.eventbrite.com/e/1/",
                },
                {
                    "date": d(1),
                    "name": "class2",
                    "remaining": 2,
                    "id": 2,
                    "url": "https://www.eventbrite.com/e/2/",
                },
            ],
        },
    ),
    (
        "instruction_requests",
        {"num": 3, "formatted": ["req 1", "req 2", "req 3"]},
    ),
    (
        "instructor_applications",
        {"num": 3, "footer": "Test Footer"},
    ),
    ("instructor_check_supplies", {"evt": TEST_EVENT}),
    ("instructor_class_canceled", {"evt": TEST_EVENT}),
    ("instructor_class_confirmed", {"evt": TEST_EVENT}),
    ("instructor_log_reminder", {"evt": TEST_EVENT}),
    ("instructor_low_attendance", {"evt": TEST_EVENT}),
    (
        "instructor_schedule_classes",
        {"firstname": "Firstname", "start": d(0), "end": d(30)},
    ),
    (
        "instructor_wiki_approvals_reminder",
        {
            "fname": "Firstname",
            "clearances": [
                {
                    "code": "LS1",
                    "name": "LS1: Laser 1",
                    "docs": [
                        {
                            "label": "Clearance documentation",
                            "status": "approved",
                            "url": "https://wiki.protohaven.org/books/clearances/page/laser-1",
                        },
                        {
                            "label": "Tool tutorial",
                            "status": "revision #2 needs 1 more approval(s) (1 of 2 given)",
                            "url": "https://wiki.protohaven.org/books/tool-guides/page/laser-1",
                        },
                    ],
                }
            ],
            "helped": 3,
            "approvals_url": "https://wiki.protohaven.org/approvals",
        },
    ),
    (
        "instructor_wiki_changes_digest",
        {
            "fname": "Firstname",
            "back_days": 7,
            "approvals_url": "https://wiki.protohaven.org/approvals",
            "areas": [
                {
                    "name": "Laser",
                    "tools": [
                        {
                            "name": "LS1: Laser 1",
                            "changes": [
                                {
                                    "kind": "clearance",
                                    "label": "Clearance documentation",
                                    "page_name": "Laser 1",
                                    "url": "https://wiki.protohaven.org/books/clearances/page/l1",
                                    "events": [
                                        "New revision #2 by Alice",
                                        "New approval of revision #2 by Bob",
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ],
        },
    ),
    (
        "wiki_automation_summary",
        {
            "summary": "clearance documentation approval reminders",
            "recipients": [
                {
                    "name": "Alice Anderson",
                    "targets": ["alice@example.com", "@alice_discord"],
                }
            ],
            "n": 2,
        },
    ),
    (
        "instructors_new_classes",
        {
            "classes": [
                {"start": "YYYY-MM-DD", "name": "Test Class", "inst": "Instructor"},
                {"start": "YYYY-MM-DD", "name": "Test class without instructor info"},
            ],
            "n": 3,
        },
    ),
    (
        "member_recert_update",
        {
            "fname": "Foo",
            "rm_clearance": [
                {"tool_name": "Laser 1", "last_earned": d(-20), "due_date": d(0)}
            ],
            "new_pending": [
                {"tool_name": "Table Saw 1", "last_earned": d(-10), "due_date": d(10)}
            ],
            "rm_pending": [
                {
                    "tool_name": "CNC Embroidery",
                    "last_earned": d(0),
                    "next_deadline": d(20),
                }
            ],
        },
    ),
    (
        "membership_activated",
        {"fname": "First"},
    ),
    (
        "membership_init_summary",
        {
            "summary": [
                {
                    "fname": "Fname",
                    "account_id": "123",
                    "email": "a@b.com",
                    "membership_id": "456",
                    "membership_name": "Test Membership",
                    "coupon_amount": 1000000,
                    "apply": "oh yeah",
                }
            ]
        },
    ),
    (
        "membership_validation_problems",
        {
            "problems": [
                {"name": "Test Name", "account_id": "123", "result": "Problem 1"}
            ]
        },
    ),
    (
        "eventbrite_backup_summary",
        {
            "stats": [
                {"name": "events.ext", "drive_id": "CDE", "size_kb": 123},
            ],
            "category": "events",
            "parent_id": "PAR",
        },
    ),
    (
        "neon_backup_summary",
        {
            "stats": [
                {"name": "db.ext", "drive_id": "CDE", "size_kb": 123},
                {"name": "files.ext", "drive_id": "ABC", "size_kb": 456},
            ],
            "category": "accounts",
            "parent_id": "PAR",
        },
    ),
    ("new_project_request", {"notes": "test_notes"}),
    ("not_associated", {"discord_id": "testid"}),
    (
        "phone_message",
        {"msg_header": "stuff and things", "notes": "This is a message", "date": d(0)},
    ),
    (
        "orphaned_reservations_cleanup",
        {
            "n": 2,
            "changes": ["reservation 1", "reservation 2"],
        },
    ),
    (
        "recertification_summary",
        {"changes": ["Change 1", "Change 2"]},
    ),
    (
        "registrant_class_canceled",
        {"evt": TEST_EVENT, "a": TEST_ATTENDEE},
    ),
    (
        "registrant_class_confirmed",
        {"evt": TEST_EVENT, "a": TEST_ATTENDEE, "now": d(-1)},
    ),
    (
        "registrant_post_class_survey",
        {"evt": TEST_EVENT, "a": TEST_ATTENDEE},
    ),
    (
        "schedule_push_notification",
        {"title": "TestTitle", "formatted": ["a", "b", "c"]},
    ),
    (
        "sheets_backup_summary",
        {
            "stats": [
                {"name": "db.ext", "drive_id": "CDE", "size_kb": 123},
                {"name": "files.ext", "drive_id": "ABC", "size_kb": 456},
            ],
            "category": "sheets",
            "parent_id": "PAR",
        },
    ),
    (
        "shift_no_techs",
        {
            "shift": "Monwednesaturday TM",
            "onduty": [tech1, tech2],
        },
    ),
    (
        "shop_tech_applications",
        {
            "num": 3,
            "footer": "Test Footer",
        },
    ),
    (
        "square_validation_action_needed",
        {
            "unpaid": ["a", "b"],
            "untaxed": ["c", "d"],
        },
    ),
    (
        "tech_daily_tasks",
        {
            "salutation": "Whattup!",
            "new_count": 1,
            "errs": [ValueError("value or something")],
            "new_tasks": [{"name": "Test Task", "gid": "123"}],
            "closing": "Stay tested!",
            "am_tech_discord": ["@foo", "@bar"],
            "pm_tech_discord": ["@fizz", "@buzz"],
        },
    ),
    ("tech_openings", {"n": 1, "events": [TEST_EVENT]}),
    ("tool_sync_summary", {"n": 1, "changes": ["change 1", "change 2"]}),
    (
        "tool_maintenance_reminder",
        {
            "tools": [
                {
                    "name": "SawStop (SAW)",
                    "status": "red",
                    "status_label": "Red (needs repair)",
                }
            ],
            "tools_page_url": "https://api.protohaven.org/techs#tools",
        },
    ),
    (
        "verify_income",
        {"fname": "First"},
    ),
    (
        "violation_ongoing",
        {
            "firstname": "Firstname",
            "start": d(0),
            "sections": ["Section A", "Section B"],
            "notes": "Detailed violation notes",
            "fee": 5,
            "accrued": 10,
        },
    ),
    (
        "violation_started",
        {
            "firstname": "Firstname",
            "start": d(0),
            "notes": "Detailed violation notes",
            "sections": ["Section A", "Section B"],
            "fee": 5,
        },
    ),
    (
        "volunteer_refresh_summary",
        {
            "n": 1,
            "summary": [
                {
                    "fname": "First",
                    "lname": "Last",
                    "end_date": "2020-01-01",
                    "account_id": 12345,
                    "membership_id": 6789,
                    "new_end": "2020-02-02",
                    "membership_type": "Test Membership",
                }
            ],
        },
    ),
    (
        "wiki_backup_summary",
        {
            "stats": [
                {"name": "db.ext", "drive_id": "CDE", "size_kb": 123},
                {"name": "files.ext", "drive_id": "ABC", "size_kb": 456},
            ],
            "parent_id": "PAR",
        },
    ),
    (
        "tailnet_node_warning",
        {
            "first_name": "First",
            "nodes": ["node1 (100.64.0.1)"],
            "deletion_date": "Monday Jan 13, 2025",
            "days_until_deletion": 13,
            "grace_days": 14,
            "stage": "initial",
        },
    ),
    (
        "tailnet_node_deleted",
        {
            "first_name": "First",
            "nodes": ["node1 (100.64.0.1)"],
        },
    ),
    (
        "tailnet_automation_summary",
        {
            "warnings": [{"email": "a@b.com", "stage": "initial", "nodes": ["node1"]}],
            "deletions": [{"email": "c@d.com", "nodes": ["node2"]}],
            "dry_run_planned": [],
            "errors": ["error 1"],
            "unresolved": ["node3"],
            "target": "#net-automation",
        },
    ),
]

HASHES = {
    "test_template": "b8a27190aa3ed922",  # pragma: allowlist secret
    "test_html_template": "77606b5538c73e78",  # pragma: allowlist secret
    "airtable_backup_summary": "db777ac0512e916a",  # pragma: allowlist secret
    "nocodb_backup_summary": "d029fdfa6538997b",  # pragma: allowlist secret
    "booked_member_sync_summary": "cc0dd6700111fd41",  # pragma: allowlist secret
    "cronicle_backup_summary": "51a003048c57c7c8",  # pragma: allowlist secret
    "class_automation_summary": "866427c2de1c186f",  # pragma: allowlist secret
    "class_scheduled": "b57307cca2f8262c",  # pragma: allowlist secret
    "clearance_change_summary": "98410280f08a0823",  # pragma: allowlist secret
    "daily_private_instruction": "ba81765c045917ee",  # pragma: allowlist secret
    "discord_nick_change_summary": "88493fe928a1f0d4",  # pragma: allowlist secret
    "discord_nick_changed": "8aeda50de8ef931c",  # pragma: allowlist secret
    "discord_role_change_dm": "e36c6c70681a8804",  # pragma: allowlist secret
    "discord_role_change_summary": "8a34d924f30d0625",  # pragma: allowlist secret
    "discount_creation_summary": "e3c5a08c4933b6b3",  # pragma: allowlist secret
    "donation_requests": "a7c0cc5126341eb4",  # pragma: allowlist secret
    "empty_shift_leads": "0a1a68b09e0b1f1e",  # pragma: allowlist secret
    "empty_shift_techs": "af9669dd35b9f4b5",  # pragma: allowlist secret
    "empty_shift_staff": "38e77d33ea640eb2",  # pragma: allowlist secret
    "door_sensor_warnings": "4203149c4b940078",  # pragma: allowlist secret
    "camera_check_warnings": "76c49eadc52a688d",  # pragma: allowlist secret
    "class_supply_requests": "3e12f3737ad31808",  # pragma: allowlist secret
    "enforcement_summary": "18d1792e7afc0c24",  # pragma: allowlist secret
    "init_membership": "b0f17b07b5d6dbf2",  # pragma: allowlist secret
    "instruction_requests": "64096a3f590a8f43",  # pragma: allowlist secret
    "instructor_applications": "500fced2472831c6",  # pragma: allowlist secret
    "instructor_check_supplies": "73815da04e9f47cc",  # pragma: allowlist secret
    "instructor_class_canceled": "57dc5ce8d4ec5317",  # pragma: allowlist secret
    "instructor_class_confirmed": "51392e2fb41f37f8",  # pragma: allowlist secret
    "instructor_log_reminder": "d00bf87676ad240e",  # pragma: allowlist secret
    "instructor_low_attendance": "e7b4548a7a3f7fc2",  # pragma: allowlist secret
    "instructor_schedule_classes": "0789d68e076c2770",  # pragma: allowlist secret
    "instructor_wiki_approvals_reminder": "78ab5eca38da4e85",  # pragma: allowlist secret
    "instructor_wiki_changes_digest": "7c0ed712b8c09adb",  # pragma: allowlist secret
    "wiki_automation_summary": "46c5b91853b9cc53",  # pragma: allowlist secret
    "instructors_new_classes": "43f58a36632acefb",  # pragma: allowlist secret
    "member_recert_update": "ca7964a8b68ee4be",  # pragma: allowlist secret
    "membership_activated": "8a27b2ff8900b48b",  # pragma: allowlist secret
    "membership_init_summary": "586bb53336cbac1f",  # pragma: allowlist secret
    "membership_validation_problems": "07e7e586afd0dd5e",  # pragma: allowlist secret
    "eventbrite_backup_summary": "3816e0a7060e8bec",  # pragma: allowlist secret
    "neon_backup_summary": "33e2ac11fce96ebd",  # pragma: allowlist secret
    "new_project_request": "4cffeae1816d93a2",  # pragma: allowlist secret
    "not_associated": "4368092931234979",  # pragma: allowlist secret
    "orphaned_reservations_cleanup": "0c1949b6eae33b9b",  # pragma: allowlist secret
    "phone_message": "c17d7359c5ddace4",  # pragma: allowlist secret
    "recertification_summary": "a360e54dcfdbe688",  # pragma: allowlist secret
    "registrant_class_canceled": "a3b36f01fde3ee4c",  # pragma: allowlist secret
    "registrant_class_confirmed": "d6c0ac936f4c44dd",  # pragma: allowlist secret
    "registrant_post_class_survey": "7f89d4a2a4211f67",  # pragma: allowlist secret
    "schedule_push_notification": "fdb8409ccac4ba4b",  # pragma: allowlist secret
    "sheets_backup_summary": "163779403ffea117",  # pragma: allowlist secret
    "shift_no_techs": "579a5d5dc0fd9f16",  # pragma: allowlist secret
    "shop_tech_applications": "42af2c0621f7a4c8",  # pragma: allowlist secret
    "square_validation_action_needed": "cacb88b37ad99e83",  # pragma: allowlist secret
    "tech_daily_tasks": "bf8354b0292e65ed",  # pragma: allowlist secret
    "tech_openings": "8fb3b06eea1093e5",  # pragma: allowlist secret
    "tool_sync_summary": "dcc01eae3a3b66a3",  # pragma: allowlist secret
    "tool_maintenance_reminder": "182ec231371a9f11",  # pragma: allowlist secret
    "verify_income": "4d24d1a819192eae",  # pragma: allowlist secret
    "violation_ongoing": "fcad4dda2bb81f53",  # pragma: allowlist secret
    "violation_started": "12527581a8fbdd2d",  # pragma: allowlist secret
    "volunteer_refresh_summary": "a2858fc78352ea01",  # pragma: allowlist secret
    "wiki_backup_summary": "453ee303bc5f3a02",  # pragma: allowlist secret
    "tailnet_node_warning": "90714f16f26cf0ef",  # pragma: allowlist secret
    "tailnet_node_deleted": "b4d12fc782bd0894",  # pragma: allowlist secret
    "tailnet_automation_summary": "2f55606ada700d15",  # pragma: allowlist secret
}


def _gethash(data):
    h = hashlib.sha256()
    h.update(bytes(f"{data}", encoding="utf8"))
    return h.hexdigest()[:16]


def test_tech_openings_includes_instructor_name_when_known():
    """Tech backfill announcements name the instructor when available."""
    _, body, _ = c.render("tech_openings", n=1, events=[TEST_EVENT])
    assert "Test Event with TestInstName" in body


def test_tech_openings_omits_instructor_name_when_unknown():
    """Tech backfill announcements skip the instructor name when unknown."""
    evt = dict(TEST_EVENT)
    del evt["instructor_name"]
    _, body, _ = c.render("tech_openings", n=1, events=[evt])
    assert "Test Event with" not in body


def test_wiki_backup_summary_alert_mentions_softwaredev():
    """Wiki backup summary alert mode pings @SoftwareDev."""
    _, body, _ = c.render(
        "wiki_backup_summary",
        stats=[
            {"name": "db.ext", "drive_id": "CDE", "size_kb": 1},
            {"name": "files.ext", "drive_id": "ABC", "size_kb": 2},
        ],
        parent_id="PAR",
        alert=True,
    )
    assert "@SoftwareDev" in body
    assert "db.ext" in body
    assert "files.ext" in body


@pytest.mark.parametrize("template_name, template_kwargs", TESTED_TEMPLATES)
def test_template_rendering(template_name, template_kwargs):
    """Test jinja templates with dummy arguments, ensuring they match
    the prior hash
    """
    got = c.render(template_name, **template_kwargs)
    gothash = _gethash(got)
    wanthash = HASHES[template_name]
    if gothash != wanthash:
        raise RuntimeError(
            f"Test output hash '{gothash}' does not match prior hash '{wanthash}':\n"
            f"Template: {template_name}\n"
            f"Subject: '{got[0]}'\n"
            f"Body: '{got[1]}'\n"
            f"HTML: {got[2]}\n"
            f"Update HASHES['{template_name}'] = '{gothash}'"
        )
    assert got[0] != got[1]  # Subject should never match body


@pytest.mark.parametrize("tmpl", c.get_all_templates())
def test_all_templates_tested(tmpl):
    """Ensure that we have at least one test for every template file"""
    tested_templates = {t[0] for t in TESTED_TEMPLATES}
    assert tmpl in tested_templates


if __name__ == "__main__":
    hashes = {}
    for i, ttt in enumerate(TESTED_TEMPLATES):
        tname, kwargs = ttt
        hashes[tname] = _gethash(c.render(tname, **kwargs))  # type: ignore[arg-type]
    print(hashes)
