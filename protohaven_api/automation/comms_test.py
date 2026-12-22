"""Tests for automation comms (on-duty tech mention substitution)."""

from protohaven_api.automation import comms as a
from protohaven_api.automation.techs import techs as tech_forecast
from protohaven_api.integrations import comms as c
from protohaven_api.integrations.models import Member
from protohaven_api.testing import t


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
    mocker.patch.object(a, "tznow", return_value=t(11))
    _patch_forecast(
        mocker,
        am=[_mk_tech("Alice", "alice"), _mk_tech("Bob", "bob")],
        pm=[_mk_tech("Carol", "carol")],
    )
    assert (
        a.intercept_onduty_techs("Ping @_TECHS_ONDUTY please")
        == "Ping @alice, @bob please"
    )


def test_intercept_onduty_techs_pm_shift(mocker):
    """After 4PM, the PM shift's techs are mentioned instead of the AM techs."""
    mocker.patch.object(a, "tznow", return_value=t(17))
    _patch_forecast(
        mocker,
        am=[_mk_tech("Alice", "alice")],
        pm=[_mk_tech("Carol", "carol")],
    )
    assert a.intercept_onduty_techs("@_TECHS_ONDUTY") == "@carol"


def test_intercept_onduty_techs_no_discord_user(mocker):
    """Techs without a Discord association are mentioned by name."""
    mocker.patch.object(a, "tznow", return_value=t(11))
    _patch_forecast(mocker, am=[_mk_tech("Alice"), _mk_tech("Bob", "bob")])
    assert a.intercept_onduty_techs("@_TECHS_ONDUTY") == "Alice, @bob"


def test_intercept_onduty_techs_no_techs_on_duty(mocker):
    """With nobody scheduled (e.g. a holiday), the Techs role is mentioned."""
    mocker.patch.object(a, "tznow", return_value=t(11))
    _patch_forecast(mocker)
    assert a.intercept_onduty_techs("@_TECHS_ONDUTY") == a.TECHS_FALLBACK_MENTION


def test_intercept_onduty_techs_error_falls_back_and_reports(mocker):
    """Lookup failures fall back to @Techs and are reported to #tech-automation."""
    mocker.patch.object(tech_forecast, "generate", side_effect=RuntimeError("boom"))
    send = mocker.patch.object(c, "send_discord_message")
    assert a.intercept_onduty_techs("hi @_TECHS_ONDUTY") == "hi @Techs"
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
    assert a.intercept_onduty_techs("hi @_TECHS_ONDUTY") == "hi @Techs"


def test_intercept_onduty_techs_noop_without_placeholder(mocker):
    """Forecasts are only fetched when the placeholder is present."""
    gen = _patch_forecast(mocker)
    assert a.intercept_onduty_techs("hi @Techs") == "hi @Techs"
    gen.assert_not_called()  # pylint: disable=no-member


def test_send_discord_message_intercepts_onduty_techs(mocker):
    """End to end: on-duty techs are mentioned by Discord user ID."""
    mocker.patch.object(a, "tznow", return_value=t(11))
    _patch_forecast(
        mocker,
        am=[_mk_tech("Alice", "alice"), _mk_tech("Bob", "bob")],
    )
    mocker.patch.object(c, "get_connector")
    c.get_connector().discord_bot_fn.side_effect = [  # pylint: disable=no-member
        "111",
        "222",
    ]
    a.send_discord_message("Ping @_TECHS_ONDUTY!", "#techs-live")
    c.get_connector().discord_webhook.assert_called_with(  # pylint: disable=no-member
        mocker.ANY, "Ping <@111>, <@222>!"
    )


def test_send_discord_message_dm_intercepts_onduty_techs(mocker):
    """The placeholder is also substituted for direct messages."""
    mocker.patch.object(a, "tznow", return_value=t(11))
    _patch_forecast(mocker, am=[_mk_tech("Alice", "alice")])
    mock_bot = mocker.patch.object(c, "get_connector").return_value.discord_bot_fn
    a.send_discord_message("Ping @_TECHS_ONDUTY!", "@tech_lead")
    mock_bot.assert_called_once_with("send_dm", "tech_lead", "Ping @alice!")


def test_send_discord_message_passthrough_without_placeholder(mocker):
    """Messages without the placeholder are sent unchanged."""
    gen = _patch_forecast(mocker)
    send = mocker.patch.object(c, "send_discord_message")
    a.send_discord_message("Ping @Techs!", "#techs-live", blocking=False)
    send.assert_called_once_with("Ping @Techs!", channel="#techs-live", blocking=False)
    gen.assert_not_called()  # pylint: disable=no-member
