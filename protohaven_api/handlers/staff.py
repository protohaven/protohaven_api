"""Pages for staff"""

import json
import logging
from dataclasses import asdict

import markdown
from flask import Blueprint, current_app
from flask_sock import Sock

from protohaven_api.automation.reporting import ops_report
from protohaven_api.config import safe_parse_datetime
from protohaven_api.integrations import comms, gpt, neon
from protohaven_api.integrations.models import Role
from protohaven_api.rbac import require_login_role

page = Blueprint("staff", __name__, template_folder="templates")

log = logging.getLogger("handlers.staff")


@page.route("/staff", methods=["GET"])
@require_login_role(Role.STAFF, Role.BOARD_MEMBER)
def staff_static():
    """Staff internal page"""
    return current_app.send_static_file("svelte/staff.html")


@page.route("/staff/_app/immutable/<typ>/<path>")
@require_login_role(Role.STAFF, Role.BOARD_MEMBER, redirect_to_login=False)
def staff_static_files(typ, path):
    """Return svelte compiled static pages for staff page"""
    return current_app.send_static_file(f"svelte/_app/immutable/{typ}/{path}")


@page.route("/staff/discord_member_channels", methods=["GET"])
@require_login_role(Role.STAFF, Role.BOARD_MEMBER, redirect_to_login=False)
def discord_channels():
    """Returns all member channels by name"""
    return [c[1] for c in comms.get_member_channels()]


def _neon_membership_status(discord_user):
    """Return Neon membership status for a Discord username from the cache.

    This is best-effort; the summarizer should still work when Neon is
    unavailable or a Discord user is not associated with a Neon account.
    """
    if not discord_user:
        return ""
    try:
        accounts = neon.cached_get_by_discord_user(discord_user) or {}
    except Exception:  # pylint: disable=broad-exception-caught
        log.warning("Failed to fetch Neon membership for Discord user %s", discord_user)
        return ""
    if not accounts:
        return ""

    for m in accounts.values():
        if (m.account_current_membership_status or "").upper() == "ACTIVE":
            return "Active"
    return (
        next(iter(accounts.values())).account_current_membership_status or ""
    ).strip()


def _membership_status(msg, neon_statuses):
    """Return a short membership label for a Discord message."""
    neon_status = neon_statuses.get(msg.get("author_name") or msg.get("author") or "")
    if neon_status:
        normalized = neon_status.upper()
        if normalized == "ACTIVE":
            return "Active member"
        if normalized == "FUTURE":
            return "Future member"
        return f"{normalized.title()} member"

    if "Members" in (msg.get("author_roles") or []):
        return "Member (status unknown)"
    if "author_roles" not in msg:
        return "Unknown"
    return "Non-member"


def _llm_message_line(msg, neon_statuses):
    """Format a Discord message for LLM summarization, including membership state."""
    return (
        f"{msg['created_at']} [{_membership_status(msg, neon_statuses)}] "
        f"{msg['author']}: {msg['content']}"
    )


def ops_summary_ws(ws):
    """Fetch data from many places and provide a summary of operational state"""
    log.info("Running ops report")
    for i in ops_report.run():
        log.info(f"OpsItem {i}")
        ws.send(json.dumps(asdict(i)))
    log.info("Done")
    ws.close()


def summarizer_ws(ws):
    """Fetch discord messages in a given interval of time and summarize them"""
    data = json.loads(ws.receive())
    start_date = safe_parse_datetime(data["start_date"])
    end_date = safe_parse_datetime(data["end_date"])
    channels = set(data["channels"])
    channels = {c for c in comms.get_member_channels() if c[1] in channels}
    neon_statuses = {}
    summaries = []
    for channel_id, channel_name in channels:
        msgs = []
        for msg in comms.get_channel_history(channel_id, start_date, end_date):
            msgs.append(msg)
            discord_user = msg.get("author_name") or msg.get("author") or ""
            if discord_user not in neon_statuses:
                neon_statuses[discord_user] = _neon_membership_status(discord_user)
            ws.send(
                json.dumps(
                    {
                        "type": "individual",
                        "ref": msg["ref"],
                        "channel": channel_name,
                        "created_at": msg["created_at"].isoformat(),
                        "images": msg["images"],
                        "videos": msg["videos"],
                        "content": msg["content"],
                        "author": msg["author"],
                        "membership_status": _membership_status(msg, neon_statuses),
                    }
                )
            )
        if len(msgs) < 5:
            summary = "Too few messages to summarize this channel (want 5+)"
        else:
            summary = gpt.summarize_message_history(
                [_llm_message_line(m, neon_statuses) for m in msgs]
            )
        ws.send(
            json.dumps(
                {
                    "type": "channel_summary",
                    "channel": channel_name,
                    "content": summary,
                }
            )
        )
        summaries.append((channel_name, summary))

    final_summary = gpt.summary_summarizer(
        [f"{name}:\n{summary}\n\n" for name, summary in summaries]
    )
    summary_html = markdown.markdown(final_summary)
    ws.send(json.dumps({"type": "final_summary", "content": summary_html}))
    log.info("Done")
    ws.close()


def setup_sock_routes(app):
    """Set up all websocket routes; called by main.py"""
    sock = Sock(app)
    sock.route("/staff/summarize_discord")(summarizer_ws)
    sock.route("/staff/ops_summary")(ops_summary_ws)
