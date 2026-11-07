"""Shared logging configuration for all Protohaven API entrypoints."""

import logging

from protohaven_api.config import get_config


def configure_logging() -> None:
    """Configure root logging and silence noisy third-party DEBUG output."""
    logging.basicConfig(level=get_config("general/log_level", "INFO").upper())
    logging.getLogger("wyze_sdk").setLevel(logging.INFO)
