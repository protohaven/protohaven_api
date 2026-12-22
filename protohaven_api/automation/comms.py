"""Comms used by automation, with on-duty tech mentions resolved.

Wraps :mod:`protohaven_api.integrations.comms` (re-exported below) so that the
`@_TECHS_ONDUTY` placeholder in Discord messages can be replaced with the shop
techs on duty from :mod:`protohaven_api.automation.techs`. Integration modules
must not import automation, so the substitution lives at this layer.
"""

import logging
import re
import traceback

from protohaven_api.automation.techs import techs as tech_forecast
from protohaven_api.config import tznow
from protohaven_api.integrations import comms as _comms

# Re-exported for callers of this module; only `send_discord_message` is
# overridden below.
from protohaven_api.integrations.comms import (  # pylint: disable=unused-import
    DISCORD_CHAR_LIMIT,
    Msg,
    get_all_members,
    get_all_templates,
    get_channel_history,
    get_member_channels,
    get_member_details,
    render,
    resolve_discord_target,
    revoke_discord_role,
    send_email,
    set_discord_nickname,
    set_discord_role,
    split_discord_message,
)

log = logging.getLogger("automation.comms")

# Placeholder that can be embedded in Discord message content. It's replaced
# with @mentions of the shop techs currently on duty (see
# `intercept_onduty_techs`).
TECHS_ONDUTY_PLACEHOLDER = "@_TECHS_ONDUTY"

# Mention used instead of `TECHS_ONDUTY_PLACEHOLDER` when no techs are on duty
# (e.g. holidays without an override), so the message still reaches a human.
TECHS_FALLBACK_MENTION = "@Techs"


def _tech_shift_at(now) -> str:
    """Return the shop tech shift ("AM" or "PM") in effect at ``now``.

    Shop tech shifts run 10AM-4PM (AM) and 4PM-10PM (PM). Outside those hours
    (e.g. early-morning automation runs) the upcoming AM shift is assumed to be
    the relevant one.
    """
    return "AM" if now.hour < 16 else "PM"


def onduty_tech_mentions(now=None) -> str:
    """Return a comma-separated list of Discord mentions for techs on duty now.

    Techs with a Discord username associated with their Neon account are
    mentioned as `@username`, which is later resolved to a Discord user ID
    tag. Techs without an association fall back to their plain name. Returns an
    empty string if nobody is scheduled (e.g. a holiday with no override).
    """
    now = now or tznow()
    calendar_view = tech_forecast.generate(now, 1, include_pii=True).get(
        "calendar_view"
    )
    if not calendar_view:
        return ""

    people = calendar_view[0][_tech_shift_at(now)]["people"]
    mentions = []
    for t in people:
        if t.discord_user:
            mentions.append(f"@{t.discord_user}")
        else:
            log.warning(
                f"No Discord user associated with on-duty tech {t.name}; "
                "mentioning by name instead"
            )
            mentions.append(t.name)
    if not mentions:
        return ""
    log.info(f"On-duty tech mentions at {now}: {mentions}")
    return ", ".join(mentions)


def _report_onduty_lookup_error() -> None:
    """Notify #tech-automation that on-duty tech mentions couldn't be resolved.

    Sent with `blocking=False` and swallowed on failure, as the original
    message still needs to go out even if this report can't be delivered. Sent
    via the integration directly so the placeholder in the report isn't itself
    substituted.
    """
    try:
        _comms.send_discord_message(
            f"Error looking up on-duty techs for `{TECHS_ONDUTY_PLACEHOLDER}` "
            "mentions; falling back to "
            f"`{TECHS_FALLBACK_MENTION}`:\n"
            + traceback.format_exc()
            + "\nCheck Cronicle logs for details",
            "#tech-automation",
            blocking=False,
        )
    except Exception:  # pylint: disable=broad-exception-caught
        traceback.print_exc()
        log.info("Failed to report on-duty tech mention failure; continuing...")


def intercept_onduty_techs(content: str) -> str:
    """Replace `TECHS_ONDUTY_PLACEHOLDER` with @mentions of on-duty techs.

    Resolution failures fall back to `TECHS_FALLBACK_MENTION` and are reported
    to #tech-automation, as we don't want to prevent a Discord message from
    being sent.
    """
    if TECHS_ONDUTY_PLACEHOLDER not in content:
        return content
    try:
        mentions = onduty_tech_mentions()
    except Exception:  # pylint: disable=broad-exception-caught
        traceback.print_exc()
        log.info(
            f"Ignoring failure to resolve {TECHS_ONDUTY_PLACEHOLDER} mentions; "
            f"falling back to {TECHS_FALLBACK_MENTION}..."
        )
        _report_onduty_lookup_error()
        mentions = TECHS_FALLBACK_MENTION

    if not mentions:
        log.info(
            f"No techs on duty; substituting {TECHS_ONDUTY_PLACEHOLDER} with "
            f"{TECHS_FALLBACK_MENTION}"
        )
        mentions = TECHS_FALLBACK_MENTION
    log.info(f"Replacing {TECHS_ONDUTY_PLACEHOLDER} with {mentions}")
    return re.sub(re.escape(TECHS_ONDUTY_PLACEHOLDER), lambda _: mentions, content)


def send_discord_message(content, channel=None, blocking=True):
    """Send a Discord message after resolving on-duty tech mentions."""
    return _comms.send_discord_message(
        intercept_onduty_techs(content), channel=channel, blocking=blocking
    )
