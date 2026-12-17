"""Test methods for comms-oriented CLI commands"""

# pylint: skip-file
import logging
import os
from collections import namedtuple
from unittest.mock import call

import pytest

from protohaven_api.commands import comms as c
from protohaven_api.testing import idfn, mkcli

Tc = namedtuple(
    "Tc",
    "desc,data,args,email,log,discord,intents_notified,scheduled_state,asana_complete",
    defaults=[None for _ in range(8)],
)


@pytest.fixture(name="cli")
def fixture_cli(capsys):
    """Create CLI fixture"""
    return mkcli(capsys, c)


def test_handle_discord_forbidden_logs_resolved_channel(mocker, caplog):
    mocker.patch.dict(os.environ, {"CHAN_OVERRIDE": "#qa-automation"}, clear=False)
    mocker.patch.object(
        c.comms,
        "send_discord_message",
        side_effect=c.ForbiddenError(mocker.Mock(), "forbidden"),
    )
    cmd = c.Commands()
    with caplog.at_level(logging.WARNING, logger="cli.comms"):
        got = cmd._handle_discord(
            {"target": "#class-automation", "subject": "subj", "body": "body"},
            True,
        )
    assert got == ["#class-automation"]
    assert "Failed to send to #qa-automation (forbidden)" in caplog.text


@pytest.mark.parametrize(
    "tc",
    [
        Tc("None data", None, []),
        Tc("Empty data", [], []),
        Tc(
            "No ID",
            {
                "target": "a@a.com",
                "subject": "Test Subject",
                "body": "Test Body",
            },
            [],
            email=call("Test Subject", "Test Body", ["a@a.com"], False),
            log=call("", "a@a.com", "Test Subject", "Sent"),
        ),
        Tc(
            "With ID",
            {
                "target": "a@a.com",
                "subject": "Test Subject",
                "body": "Test Body",
                "id": "123",
            },
            [],
            email=call("Test Subject", "Test Body", ["a@a.com"], False),
            log=call("123", "a@a.com", "Test Subject", "Sent"),
        ),
        Tc(
            "Discord DM",
            {
                "target": "@discorduser",
                "subject": "Test Subject",
                "body": "Test Body",
                "id": "123",
            },
            [],
            log=call("123", "@discorduser", "Test Subject", "Sent"),
            discord=call("Test Subject\n\nTest Body", "@discorduser"),
        ),
        Tc(
            "Discord Channel",
            {
                "target": "#channel",
                "subject": "Test Subject",
                "body": "Test Body",
                "id": "123",
            },
            [],
            log=call("123", "#channel", "Test Subject", "Sent"),
            discord=call("Test Subject\n\nTest Body", "#channel"),
        ),
        Tc(
            "Side effect cancel",
            {
                "target": "@testuser",
                "subject": "Test Subject",
                "body": "Test Body",
                "side_effect": {"cancel": 12345},
            },
            [],
            log=call("", "@testuser", "Test Subject", "Sent"),
            discord=call("Test Subject\n\nTest Body", "@testuser"),
            scheduled_state=call("12345", scheduled=False),
        ),
        Tc(
            "Intent",
            {
                "target": "#channel",
                "subject": "Test Subject",
                "body": "Test Body",
                "intents": ["a", "b"],
            },
            [],
            intents_notified=call(["a", "b"]),
            log=call("", "#channel", "Test Subject", "Sent"),
            discord=call("Test Subject\n\nTest Body", "#channel"),
        ),
        Tc(
            "No Apply",
            [
                {
                    "target": "#channel",
                    "subject": "Test Subject",
                    "body": "Test Body",
                    "intents": ["a", "b"],
                    "id": "123",
                },
                {
                    "target": "a@b.com",
                    "subject": "Test Subject",
                    "body": "Test Body",
                    "intents": ["a", "b"],
                    "id": "123",
                    "side_effect": {"cancel": 12345},
                },
            ],
            ["--no-apply"],
        ),
        Tc(
            "Side effect complete_asana_task",
            {
                "target": "@testuser",
                "subject": "Test Subject",
                "body": "Test Body",
                "side_effect": {"complete_asana_task": "999"},
            },
            [],
            log=call("", "@testuser", "Test Subject", "Sent"),
            discord=call("Test Subject\n\nTest Body", "@testuser"),
            asana_complete=call("999"),
        ),
    ],
    ids=idfn,
)
def test_send_comms(mocker, tc, cli):
    """Tes comms sent without an id (most basic)"""
    mocker.patch.object(c.comms, "send_discord_message")
    mocker.patch.object(c.comms, "send_email")
    mocker.patch.object(c.airtable, "log_intents_notified")
    mocker.patch.object(c.airtable, "log_comms")
    mocker.patch.object(c.eauto, "set_event_scheduled_state")
    mocker.patch.object(c.tasks, "complete")
    mocker.patch.object(
        c.Commands,
        "_load_comms_data",
        return_value=(
            tc.data if isinstance(tc.data, list) or tc.data is None else [tc.data]
        ),
    )
    cli("send_comms", ["--path", "/asdf/ghsdf", "--confirm", *tc.args])
    for fn, tcall in [
        (c.comms.send_email, tc.email),
        (c.airtable.log_comms, tc.log),
        (c.comms.send_discord_message, tc.discord),
        (c.airtable.log_intents_notified, tc.intents_notified),
        (c.eauto.set_event_scheduled_state, tc.scheduled_state),
        (c.tasks.complete, tc.asana_complete),
    ]:
        if tcall:
            fn.assert_has_calls([tcall])
        else:
            fn.assert_not_called()


def test_handle_comms_event_delete_headscale_node(mocker):
    """Headscale node deletions run as side effects after email delivery."""
    mocker.patch.object(c.comms, "send_email", return_value={"id": "email-1"})
    mocker.patch.object(c.airtable, "log_comms")
    mocker.patch.object(c.headscale, "delete_node")

    c.Commands()._handle_comms_event(
        {
            "target": "a@a.com",
            "subject": "Subject",
            "body": "Body",
            "id": "tailnet_deleted_n1,tailnet_deleted_n2",
            "side_effect": {"delete_headscale_node": ["n1", "n2"]},
        },
        True,
    )

    c.headscale.delete_node.assert_has_calls([call("n1"), call("n2")])


def test_handle_comms_event_delete_headscale_node_dry_run(mocker):
    """Headscale deletions are not executed when send_comms is not applying."""
    mocker.patch.object(c.comms, "send_email")
    mocker.patch.object(c.airtable, "log_comms")
    mocker.patch.object(c.headscale, "delete_node")

    c.Commands()._handle_comms_event(
        {
            "target": "a@a.com",
            "subject": "Subject",
            "body": "Body",
            "side_effect": {"delete_headscale_node": ["n1"]},
        },
        False,
    )

    c.headscale.delete_node.assert_not_called()
