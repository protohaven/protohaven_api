"""Tests for Cronicle read-only QA jobs."""

# pylint: disable=missing-function-docstring

import pytest

from protohaven_api.qa.jobs import readonly


def test_check_tailnet_smoke(mocker):
    ctx = mocker.Mock()
    ctx.run.return_value = mocker.Mock(
        code=0,
        text=(
            "Fetched 3 tailnet user(s) and 4 node(s)\n"
            "Generated 1 tailnet notification(s), 0 deletion(s), 0 error(s)\n"
        ),
    )

    readonly.test_check_tailnet(ctx)

    ctx.run.assert_called_once_with("check_tailnet", "emy1w689ktd", send_comms=False)


def test_check_tailnet_smoke_fails_if_comms_sent(mocker):
    ctx = mocker.Mock()
    ctx.run.return_value = mocker.Mock(
        code=0,
        text=(
            "Fetched 3 tailnet user(s) and 4 node(s)\n"
            "Generated 1 tailnet notification(s), 0 deletion(s), 0 error(s)\n"
            "Sent msg to mailto:someone@example.com\n"
        ),
    )

    with pytest.raises(AssertionError):
        readonly.test_check_tailnet(ctx)
