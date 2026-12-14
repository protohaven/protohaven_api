"""Tests for shared logging configuration."""

import logging

from protohaven_api import logging_setup as ls


def test_configure_logging_sets_root_level_and_silences_wyze_debug(mocker):
    """Root level follows config and wyze_sdk is capped at INFO."""
    mocker.patch.object(ls, "get_config", return_value="debug")
    mocker.patch.object(ls.logging, "basicConfig")
    wyze_logger = logging.getLogger("wyze_sdk")
    original_level = wyze_logger.level

    try:
        ls.configure_logging()

        ls.logging.basicConfig.assert_called_once_with(  # pylint: disable=no-member
            level="DEBUG"
        )
        assert wyze_logger.level == logging.INFO
    finally:
        wyze_logger.setLevel(original_level)
