"""Discord, email, and potentially other communications

Required, IMAP enabled in gmail, also less secure access turned on
see https://myaccount.google.com/u/3/lesssecureapps
"""

import logging
import re
import time
import traceback
from dataclasses import dataclass, field
from functools import lru_cache
from os import getenv
from typing import Any, List, Tuple

from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape

from protohaven_api.config import get_config, tznow
from protohaven_api.integrations.cronicle import exec_details_footer
from protohaven_api.integrations.data.connector import get as get_connector

log = logging.getLogger("integrations.comms")


@lru_cache(maxsize=1)
def _env():
    loader = PackageLoader("protohaven_api.integrations")
    return (
        Environment(
            loader=loader,
            autoescape=select_autoescape(),
            trim_blocks=True,
            lstrip_blocks=True,
            undefined=StrictUndefined,
        ),
        loader,
    )


def get_all_templates() -> List[str]:
    """Returns a list of all templates callable by `render()`"""
    return [e.replace(".jinja2", "") for e in _env()[0].list_templates()]


def render(template_name: str, **kwargs: Any) -> Tuple[str, str, bool]:
    """Returns a rendered template in two parts - subject and body.
    Template must be of the form:

    {% if subject %}Subject goes here!{% else %}Body begins{% endif %}

    HTML template is optionally indicated with {# html #} at the
    very start of the template.
    """
    fname = f"{template_name}.jinja2"
    e, l = _env()
    src, _, _ = l.get_source(e, fname)
    is_html = src.strip().startswith("{# html #}")
    tmpl = e.get_template(fname)
    return (
        tmpl.render(**kwargs, subject=True).strip(),
        tmpl.render(**kwargs, subject=False).strip(),
        is_html,
    )


@dataclass
class Msg:  # pylint: disable=too-many-instance-attributes
    """Msg handles rendering messaging information to a yaml file, for later
    processing with `protohaven_api.cli.send_comms`"""

    target: str
    subject: str
    body: str
    id: str = ""
    intents: list = field(default_factory=list)
    recerts: list = field(default_factory=list)
    side_effect: dict = field(default_factory=dict)
    html: bool = False

    # These field saren't necessary for template rendering, but will be
    # assigned
    EXTRA_FIELDS = ("target", "id", "side_effect", "intents", "recerts")

    @classmethod
    def tmpl(cls, tmpl, **kwargs):
        """Construct a `Msg` object via a template."""
        if "footer" not in kwargs:
            kwargs["footer"] = exec_details_footer()
        subject, body, is_html = render(tmpl, **kwargs)
        self_args = {k: v for k, v in kwargs.items() if k in cls.EXTRA_FIELDS}
        return cls(**self_args, subject=subject, body=body, html=is_html)

    def __iter__(self):
        """Calls of dict(msg) use this function"""
        return iter(
            [
                (k, v)
                for k, v in {
                    "target": self.target,
                    "subject": self.subject,
                    "body": self.body,
                    "id": self.id,
                    "side_effect": self.side_effect,
                    "intents": self.intents,
                    "recerts": self.recerts,
                    "html": self.html,
                }.items()
                if v
            ]
        )


def send_email(subject, body, recipients, html):
    """Sends an email via GMail API.

    Honors the ``EMAIL_OVERRIDE`` environment variable used by QA to redirect
    all email to a safe internal address.
    """
    email_ovr = getenv("EMAIL_OVERRIDE")
    if email_ovr:
        recipients = [email_ovr]
    return get_connector().email(subject, body, recipients, html)


# Actual character limit is 2000, but we add some headroom here
DISCORD_CHAR_LIMIT = 1950


DISCORD_RETRYABLE_STATUSES = (429, 500, 502, 503, 504)
DISCORD_MAX_ATTEMPTS = 3


def _masked_link_spans(content: str) -> List[Tuple[int, int]]:
    """Return spans for Discord masked links, tolerating parentheses in URLs."""
    spans: List[Tuple[int, int]] = []
    start = 0
    while start < len(content):
        open_bracket = content.find("[", start)
        if open_bracket == -1:
            break
        url_open = content.find("](", open_bracket + 1)
        if url_open == -1 or "\n" in content[open_bracket + 1 : url_open]:
            start = open_bracket + 1
            continue
        url_start = url_open + 2
        depth = 1
        end = None
        for pos in range(url_start, len(content)):
            char = content[pos]
            if char == "\n":
                break
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    end = pos + 1
                    break
        if end is None:
            start = open_bracket + 1
        else:
            spans.append((open_bracket, end))
            start = end
    return spans


def _discord_protected_spans(content: str) -> List[Tuple[int, int]]:
    """Return character spans that Discord markdown needs to keep intact.

    Split positions inside these spans are unsafe because they would break
    the associated formatting (bold, italics, masked links, quotes, etc.).
    """
    spans = _masked_link_spans(content)
    patterns = (
        (r"```.*?```", re.DOTALL),
        (r"(?<!`)`[^`\n]+`(?!`)", 0),
        (r"<[^<>\n]+>", 0),
        (r"\*\*\*.+?\*\*\*", re.DOTALL),
        (r"\*\*.+?\*\*", re.DOTALL),
        (r"__[^_\n]+__", 0),
        (r"~~[^~\n]+~~", 0),
        (r"\|\|[^|\n]+\|\|", 0),
        (r"(?<!\*)\*[^*\n]+\*(?!\*)", 0),
        (r"(?<!_)_[^_\n]+_(?!_)", 0),
        (r"(?m)^[ \t]*>+[ \t]?[^\n]*", 0),
    )
    for pattern, flags in patterns:
        spans.extend(m.span() for m in re.finditer(pattern, content, flags))
    return spans


def _merge_spans(spans: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    """Merge overlapping spans into disjoint ranges for fast containment checks."""
    if not spans:
        return []
    ordered = sorted(spans)
    merged: List[List[int]] = [list(ordered[0])]
    for start, end in ordered[1:]:
        if start < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(span[0], span[1]) for span in merged]


def _span_at(pos: int, spans: List[Tuple[int, int]]) -> Tuple[int, int] | None:
    """Return the merged span containing ``pos``, if any."""
    lo, hi = 0, len(spans)
    while lo < hi:
        mid = (lo + hi) // 2
        start, end = spans[mid]
        if pos <= start:
            hi = mid
        elif pos >= end:
            lo = mid + 1
        else:
            return start, end
    return None


def split_discord_message(content: str, limit: int = DISCORD_CHAR_LIMIT) -> List[str]:
    """Split a Discord message at ``limit`` while preserving markdown syntax.

    When the hard split falls inside a markdown span (bold, italics, link
    masking, quote line, code block, etc.), the split is moved back to the
    start of that span if the span can fit in a single message. When it cannot,
    we fall back to the previous hard-split behavior.
    """
    if len(content) <= limit:
        return [content]

    spans = _merge_spans(_discord_protected_spans(content))
    chunks: List[str] = []
    start = 0
    while start < len(content):
        hard_end = min(start + limit, len(content))
        if hard_end == len(content):
            chunks.append(content[start:])
            break

        split_at = hard_end
        span = _span_at(hard_end, spans)
        if span is not None:
            span_start, span_end = span
            if span_end - span_start <= limit and span_start > start:
                split_at = span_start

        chunks.append(content[start:split_at])
        start = split_at
    return chunks


def _discord_webhook_with_retry(channel, content):
    """POST to a Discord webhook, retrying transient HTTP failures.

    Discord occasionally returns 429/5xx during QA and production runs.
    Returning the final response preserves the caller's raise_for_status
    behavior so permanent failures still propagate.
    """
    result = None
    for attempt in range(DISCORD_MAX_ATTEMPTS):
        result = get_connector().discord_webhook(channel, content)
        if result.status_code not in DISCORD_RETRYABLE_STATUSES:
            return result
        if attempt < DISCORD_MAX_ATTEMPTS - 1:
            delay = 2**attempt
            log.warning(
                f"Discord webhook returned {result.status_code}; "
                f"retrying in {delay}s (attempt {attempt + 1}/{DISCORD_MAX_ATTEMPTS})"
            )
            time.sleep(delay)
    return result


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
    # Imported here because `techs` depends on the Neon and Airtable
    # integrations, which are much heavier than this module.
    # pylint: disable=import-outside-toplevel
    from protohaven_api.automation.techs import techs as tech_forecast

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
    message still needs to go out even if this report can't be delivered.
    """
    try:
        send_discord_message(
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


def resolve_discord_target(channel=None) -> str:
    """Return the display target for a Discord message after applying overrides."""
    chan_ovr = getenv("CHAN_OVERRIDE")
    dm_ovr = getenv("DM_OVERRIDE")
    if channel is None:
        return "#techs-live"
    if channel.startswith("@"):  # Send to a user
        return dm_ovr or channel
    if channel.startswith("#"):  # Send to a channel
        return chan_ovr or channel
    raise RuntimeError(f"Unknown channel '{channel}' for discord message")


def send_discord_message(content, channel=None, blocking=True):
    """Sends a message to the techs-live channel"""
    cfg = get_config("comms")
    content = intercept_onduty_techs(content)
    target = resolve_discord_target(channel)
    if target.startswith("@"):
        result = None
        for chunk in split_discord_message(content):
            log.info(f"Sending msg ({len(chunk)}/{len(content)} chars)")
            result = get_connector().discord_bot_fn("send_dm", target[1:], chunk)
        log.info("Sent to Discord %s:", target)
        return result
    if target.startswith("#"):
        channel = cfg["webhooks"][target[1:]]
    else:
        raise RuntimeError(f"Unknown channel '{target}' for discord message")

    # For convenience, any recognizable @role mentions are converted
    # See https://discord.com/developers/docs/reference#message-formatting
    def sub_roles_and_users(m):
        try:
            s = m.group()
            name = m.group()[1:]

            # Skip if it looks like an email domain (e.g., @gmail.com, @yahoo.com)
            # Common email domain pattern: ends with .com, .org, .net, .edu, etc.
            # or contains a dot and looks domain-like
            if "." in name:
                # Check if it ends with a common TLD
                common_tlds = {
                    "com",
                    "org",
                    "net",
                    "edu",
                    "gov",
                    "io",
                    "co",
                    "uk",
                    "us",
                    "ca",
                    "au",
                    "de",
                }
                parts = name.lower().split(".")
                if len(parts) >= 2 and parts[-1] in common_tlds:
                    log.info(f"Skipping email-like mention: @{name}")
                    return s

                # Also skip if it has multiple dots (likely a domain)
                if name.count(".") >= 2:
                    log.info(
                        f"Skipping domain-like mention with multiple dots: @{name}"
                    )
                    return s

            log.info(f"Found potential role/user name in content: @{name}")
            role_id = cfg["discord_roles"].get(name, None)
            if role_id is not None:
                log.info(f"Replacing {s} with role id tag {role_id}")
                return f"<@&{role_id}>"

            user_id = get_connector().discord_bot_fn("resolve_user_id", name)
            if user_id is not None:
                log.info(f"Replacing {s} with user id tag {user_id}")
                return f"<@{user_id}>"
            log.info("No user or role match; leaving it alone")
            return s
        except Exception:  # pylint: disable=broad-exception-caught
            traceback.print_exc()  # We shouldn't let substitution failing prevent message sending
            log.info(
                "Ignoring discord role/user resolution failure; continuing anyways..."
            )
            return s

    # Usernames are alphanumeric and can contain periods and underscores
    # https://gamertweak.com/new-username-system-discord/
    # Improved regex: @ followed by 2+ chars of [a-zA-Z0-9._],
    # not matching if @ is preceded by word char
    # This avoids matching email addresses like user@gmail.com
    content = re.sub(
        r"(?<!\w)@[\w\._]{2,}", sub_roles_and_users, content, flags=re.MULTILINE
    )

    for chunk in split_discord_message(content):
        log.info(f"Sending msg ({len(chunk)}/{len(content)} chars)")
        result = _discord_webhook_with_retry(channel, chunk)
        if blocking:
            result.raise_for_status()
    log.info("Sent to Discord %s:", target)
    return result


def set_discord_nickname(name, nick):
    """Sets the nickname of a discord user"""
    return get_connector().discord_bot_fn("set_nickname", name, nick)


def set_discord_role(name, role):
    """Adds a role for a discord user, e.g. Members"""
    return get_connector().discord_bot_fn("grant_role", name, role)


def revoke_discord_role(name, role):
    """Removes a role for a discord user"""
    return get_connector().discord_bot_fn("revoke_role", name, role)


def get_all_members():
    """Gets all members and roles on Discord"""
    return get_connector().discord_bot_fn("get_all_members")


def get_member_details(discord_id):
    """Gets specific discord's member details"""
    return get_connector().discord_bot_fn("get_member_details", discord_id)


def get_member_channels():
    """Fetches a list of channels that members can view"""
    return get_connector().discord_bot_fn("get_member_channels")


def get_channel_history(channel_id, from_date, to_date, max_length=10000):
    """Get a list of messages from a channel between two dates"""
    yield from get_connector().discord_bot_genfn(
        "get_channel_history", channel_id, from_date, to_date, max_length
    )
