"""Commands for managing Protohaven's Headscale tailnet."""

import argparse
import datetime
import logging
import re
from collections import defaultdict
from typing import Any

from protohaven_api.commands.decorator import arg, command
from protohaven_api.config import get_config, safe_parse_datetime, tznow
from protohaven_api.integrations import airtable, comms, headscale, neon
from protohaven_api.integrations.comms import Msg

log = logging.getLogger("cli.headscale")

ACTIVE_MEMBERSHIP_STATUSES = {"active", "future"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Notifications older than this are no longer relevant for dedupe decisions.
DEDUPE_LOOKBACK_DAYS = 90


def _grace_days() -> int:
    """Return the configured removal grace period in days."""
    return int(get_config("headscale/removal_grace_days", 14))


def _looks_like_email(value: Any) -> bool:
    return isinstance(value, str) and EMAIL_RE.match(value.strip().lower()) is not None


def _email_from_user(user: dict[str, Any]) -> str | None:
    """Extract an email address from a Headscale user object, if present."""
    for key in ("email", "name", "displayName"):
        value = user.get(key)
        if _looks_like_email(value):
            return str(value).strip().lower()
    return None


def resolve_node_email(node: dict[str, Any], users: list[dict[str, Any]]) -> str | None:
    """Resolve a Headscale node to its owner's email address.

    Tailnet user names at Protohaven are email addresses, but newer Headscale
    versions can also store the email on the user object referenced by a node.
    """
    user_ref = node.get("user")
    if isinstance(user_ref, dict):
        email = _email_from_user(user_ref)
        if email:
            return email
        ref = str(user_ref.get("id") or user_ref.get("name") or "")
    else:
        ref = str(user_ref or "")
        if _looks_like_email(ref):
            return ref.strip().lower()

    for user in users:
        if str(user.get("id")) == ref or str(user.get("name")) == ref:
            email = _email_from_user(user)
            if email:
                return email

    # Be forgiving of API differences across Headscale versions.
    for key in ("userName", "userEmail", "email"):
        value = node.get(key)
        if _looks_like_email(value):
            return str(value).strip().lower()
    return None


def _account_is_active(account, now: datetime.datetime) -> bool:
    """Return True when a Neon account has an active or future membership."""
    status = (account.account_current_membership_status or "").strip().lower()
    if status in ACTIVE_MEMBERSHIP_STATUSES:
        return True
    try:
        expiration, _ = account.last_membership_expiration_date()
    except RuntimeError:
        expiration = None
    return expiration is not None and expiration >= now


def membership_state(
    email: str, now: datetime.datetime | None = None
) -> dict[str, Any]:
    """Fetch Neon accounts for an email and summarize their membership state.

    Returns ``active=True`` when any matching account has an active
    membership. Otherwise, returns the latest known membership expiration
    (or ``None`` when the user has no Neon account / no membership history).
    """
    now = now or tznow()
    accounts = list(
        neon.search_members_by_email(
            email,
            fields=neon.MEMBER_SEARCH_OUTPUT_FIELDS,
            fetch_memberships=True,
        )
    )

    expirations: list[datetime.datetime] = []
    for account in accounts:
        if _account_is_active(account, now):
            return {
                "active": True,
                "expiration": None,
                "accounts": accounts,
            }
        try:
            expiration, _ = account.last_membership_expiration_date()
        except RuntimeError:
            expiration = None
        if expiration is not None and expiration < datetime.datetime.max.replace(
            tzinfo=now.tzinfo
        ):
            expirations.append(expiration)

    return {
        "active": False,
        "expiration": max(expirations) if expirations else None,
        "accounts": accounts,
    }


def _notification_cache(
    since: datetime.datetime,
) -> dict[str, list[datetime.datetime]]:
    """Fetch recent tailnet notification tags in one Airtable request."""
    result: dict[str, list[datetime.datetime]] = defaultdict(list)
    for row in airtable.get_all_records_after("class_automation", "email_log", since):
        tag = str(row["fields"].get("Neon ID", "") or "").strip()
        if not tag.startswith("tailnet_"):
            continue
        created_raw = row["fields"].get("Created")
        if not created_raw:
            continue
        created = safe_parse_datetime(created_raw)
        if created is not None:
            result[tag].append(created)
    return result


def _notification_dates(
    tag: str, notifications: dict[str, list[datetime.datetime]]
) -> list[datetime.datetime]:
    """Return timestamps of prior notifications logged with the given tag."""
    return notifications.get(tag, [])


def _tag(node_id: str, stage: str) -> str:
    return f"tailnet_{stage}_{node_id}"


def _deletion_date(
    state: dict[str, Any],
    node_id: str,
    now: datetime.datetime,
    notifications: dict[str, list[datetime.datetime]],
) -> datetime.datetime:
    """Determine when a node is eligible for removal.

    When a membership expiration is known, removal is ``grace_days`` after
    that date. Otherwise the first warning starts the grace period.
    """
    if state.get("expiration") is not None:
        return state["expiration"] + datetime.timedelta(days=_grace_days())
    initial_dates = _notification_dates(_tag(node_id, "initial"), notifications)
    if initial_dates:
        return min(initial_dates) + datetime.timedelta(days=_grace_days())
    return now + datetime.timedelta(days=_grace_days())


def _due_warning_stage(
    node_id: str,
    now: datetime.datetime,
    deletion_date: datetime.datetime,
    notifications: dict[str, list[datetime.datetime]],
) -> str | None:
    """Return the next warning stage due for a node, if any."""
    if now >= deletion_date:
        return None

    day_before = _notification_dates(_tag(node_id, "day_before"), notifications)
    if now >= deletion_date - datetime.timedelta(days=1):
        return None if day_before else "day_before"

    initial = _notification_dates(_tag(node_id, "initial"), notifications)
    if not initial:
        return "initial"

    seven_days = _notification_dates(_tag(node_id, "seven_days"), notifications)
    if not seven_days and now >= min(initial) + datetime.timedelta(days=7):
        return "seven_days"
    return None


def _node_label(node: dict[str, Any]) -> str:
    name = node.get("givenName") or node.get("name") or node.get("id") or "unknown"
    ips = node.get("ipAddresses") or []
    if ips:
        return f"{name} ({', '.join(str(ip) for ip in ips)})"
    return f"{name} (id {node.get('id')})"


def _first_name(state: dict[str, Any]) -> str | None:
    for account in state.get("accounts", []):
        if account.fname:
            return account.fname
    return None


def _send_email(msg: Msg, apply: bool) -> bool:
    """Send an email. Returns True when sent."""
    if not apply:
        log.info(f"DRY RUN email to {msg.target}: {msg.subject}")
        return False
    if comms.send_email(msg.subject, msg.body, [msg.target], msg.html):
        log.info(f"Sent email to {msg.target}: {msg.subject}")
        return True
    log.error(f"Failed to send email to {msg.target}: {msg.subject}")
    return False


def _log_node_notification(node_id: str, stage: str, email: str, subject: str) -> None:
    airtable.log_comms(_tag(node_id, stage), email, subject, "Sent")


class Commands:  # pylint: disable=too-few-public-methods
    """Commands for managing the Headscale tailnet."""

    # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    @command(
        arg(
            "--max-deletions",
            help="Maximum number of nodes to delete per run",
            type=int,
            default=3,
        ),
        arg(
            "--apply",
            help="Actually send emails and delete tailnet nodes",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
    )
    def check_tailnet(self, args, _):
        """Remove tailnet nodes owned by lapsed Neon memberships.

        Nodes are matched to Neon accounts via their tailnet user's email.
        Users with no active Neon membership are warned immediately, again
        seven days later, and once more on the day before their nodes become
        eligible for deletion. Eligible nodes are deleted up to
        ``--max-deletions`` per run, affected users are emailed, and a
        summary is posted to #net-automation.
        """
        now = tznow()
        since = now - datetime.timedelta(days=DEDUPE_LOOKBACK_DAYS)
        grace_days = _grace_days()
        notifications = _notification_cache(since)

        if args.max_deletions < 0:
            raise RuntimeError("--max-deletions must be >= 0")

        users = headscale.get_users()
        nodes = headscale.get_nodes()
        log.info(f"Fetched {len(users)} tailnet user(s) and {len(nodes)} node(s)")

        # Resolve every node to an email, then group by email.
        by_email: dict[str, list[dict[str, Any]]] = defaultdict(list)
        unresolved = []
        for node in nodes:
            email = resolve_node_email(node, users)
            if not email:
                unresolved.append(node)
                log.warning(
                    f"Could not resolve email for tailnet node "
                    f"{_node_label(node)}; skipping"
                )
                continue
            by_email[email].append(node)

        warned: list[dict[str, Any]] = []
        deletions_due: list[dict[str, Any]] = []
        errors: list[str] = []

        for email, email_nodes in by_email.items():
            try:
                state = membership_state(email, now)
            except Exception as exc:  # pylint: disable=broad-exception-caught
                errors.append(f"{email}: Neon lookup failed: {exc}")
                log.exception("Neon lookup failed for %s", email)
                continue

            if state["active"]:
                log.debug(f"{email} has an active Neon membership; skipping")
                continue

            log.info(
                f"{email} has {len(email_nodes)} node(s) without an active "
                "Neon membership"
            )

            for node in email_nodes:
                node_id = str(node.get("id"))
                deletion_date = _deletion_date(state, node_id, now, notifications)
                stage = _due_warning_stage(node_id, now, deletion_date, notifications)
                if stage:
                    warned.append(
                        {
                            "email": email,
                            "node": node,
                            "stage": stage,
                            "deletion_date": deletion_date,
                            "first_name": _first_name(state),
                        }
                    )
                elif now >= deletion_date:
                    deletions_due.append(
                        {
                            "email": email,
                            "node": node,
                            "deletion_date": deletion_date,
                            "first_name": _first_name(state),
                        }
                    )

        # Group warning emails by (email, stage) so one user with several
        # nodes gets one email for each warning milestone.
        warned_by_key: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for item in warned:
            warned_by_key[(item["email"], item["stage"])].append(item)

        warnings_sent: list[dict[str, Any]] = []
        for (email, stage), items in warned_by_key.items():
            stage_nodes = [item["node"] for item in items]
            deletion_date = max(item["deletion_date"] for item in items)
            first_name = next(
                (item["first_name"] for item in items if item["first_name"]), None
            )
            msg = Msg.tmpl(
                "tailnet_node_warning",
                first_name=first_name,
                nodes=[_node_label(n) for n in stage_nodes],
                deletion_date=deletion_date.strftime("%A %b %-d, %Y"),
                days_until_deletion=max(0, (deletion_date - now).days),
                grace_days=grace_days,
                stage=stage,
                target=email,
            )
            if _send_email(msg, args.apply):
                subject = msg.subject
                for item in items:
                    _log_node_notification(
                        str(item["node"].get("id")), item["stage"], email, subject
                    )
                warnings_sent.append(
                    {
                        "email": email,
                        "nodes": [_node_label(item["node"]) for item in items],
                        "stage": stage,
                    }
                )
            elif args.apply:
                errors.append(f"{email}: failed to send {stage} warning email")

        # Deletion is per-node and capped at --max-deletions.
        deletions_due.sort(
            key=lambda item: (
                item["deletion_date"],
                str(item["node"].get("givenName") or item["node"].get("name") or ""),
                str(item["node"].get("id")),
            )
        )

        deleted_by_email: dict[str, list[dict[str, Any]]] = defaultdict(list)
        deletion_attempts = []
        for item in deletions_due[: args.max_deletions]:
            node = item["node"]
            node_id = str(node.get("id"))
            label = _node_label(node)
            deletion_attempts.append(item)
            if args.apply:
                try:
                    headscale.delete_node(node_id)
                    deleted_by_email[item["email"]].append(node)
                    log.info(f"Deleted tailnet node {label}")
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    errors.append(f"{label}: deletion failed: {exc}")
                    log.exception("Failed to delete tailnet node %s", label)
            else:
                log.info(f"DRY RUN delete tailnet node {label}")

        for email, deleted_nodes in deleted_by_email.items():
            first_name = next(
                (
                    item["first_name"]
                    for item in deletions_due
                    if item["email"] == email and item["first_name"]
                ),
                None,
            )
            msg = Msg.tmpl(
                "tailnet_node_deleted",
                first_name=first_name,
                nodes=[_node_label(n) for n in deleted_nodes],
                target=email,
            )
            if _send_email(msg, args.apply):
                subject = msg.subject
                for node in deleted_nodes:
                    _log_node_notification(
                        str(node.get("id")), "deleted", email, subject
                    )
            else:
                errors.append(f"{email}: failed to send deletion email")

        # Summarize actions in #net-automation. Only post when there is
        # something actionable, and only when we are actually applying.
        if args.apply and (warned or deletion_attempts or errors):
            summary = Msg.tmpl(
                "tailnet_automation_summary",
                warnings=warnings_sent,
                deletions=[
                    {
                        "email": email,
                        "nodes": [_node_label(node) for node in deleted_nodes],
                    }
                    for email, deleted_nodes in deleted_by_email.items()
                ],
                dry_run_planned=[],  # Only populated for --no-apply runs.
                errors=errors,
                unresolved=[_node_label(node) for node in unresolved],
                target="#net-automation",
            )
            comms.send_discord_message(summary.body, "#net-automation", blocking=True)

        log.info(
            f"Tailnet check complete: {len(warned)} warning(s), "
            f"{len(deletion_attempts)} deletion attempt(s), "
            f"{len(errors)} error(s)"
        )
