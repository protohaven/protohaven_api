"""Commands for managing Protohaven's Headscale tailnet."""

import datetime
import json
import logging
from collections import defaultdict
from typing import Any

from protohaven_api.commands.decorator import arg, command, print_yaml
from protohaven_api.config import get_config, safe_parse_datetime, tznow
from protohaven_api.integrations import airtable, headscale, neon
from protohaven_api.integrations.comms import Msg
from protohaven_api.integrations.models import EMAIL_RE

log = logging.getLogger("cli.headscale")

ACTIVE_MEMBERSHIP_STATUSES = {"active", "future"}
# Notifications older than this are no longer relevant for dedupe decisions.
DEDUPE_LOOKBACK_DAYS = 90
# Keys that Headscale uses to hold a user's email address, in priority order.
# `loginName` is what Headscale shows for a user (the email, else the name,
# else the provider ID); `email` and `name` are the v0 user object fields.
USER_EMAIL_KEYS = ("email", "loginName", "login_name", "name", "displayName")
# Keys that identify a user for lookup in the users list.
USER_ID_KEYS = ("id", "name", "loginName", "login_name")
# Keys on a node that may reference its owner's user.
NODE_OWNER_KEYS = (
    "user",
    "createdBy",
    "created_by",
    "userId",
    "user_id",
    "userID",
    "createdByUserId",
    "created_by_user_id",
)
NODE_EMAIL_KEYS = ("userEmail", "userName", "email", "loginName", "login_name")


def _grace_days() -> int:
    """Return the configured removal grace period in days."""
    return int(get_config("headscale/removal_grace_days", 14))


def _looks_like_email(value: Any) -> bool:
    return isinstance(value, str) and EMAIL_RE.match(value.strip().lower()) is not None


def _short(value: Any, limit: int = 200) -> str:
    """Render a value for a log line, truncating anything unwieldy."""
    try:
        rendered = json.dumps(value, default=str)
    except (TypeError, ValueError):
        rendered = str(value)
    if len(rendered) > limit:
        return rendered[: limit - 3] + "..."
    return rendered


def _email_from_user(user: dict[str, Any]) -> str | None:
    """Extract an email address from a Headscale user object, if present."""
    for key in USER_EMAIL_KEYS:
        value = user.get(key)
        if _looks_like_email(value):
            return str(value).strip().lower()
    return None


def _ref_values(ref: dict[str, Any]) -> list[str]:
    """Return the identifiers a user reference can be matched against."""
    return [
        str(ref[key])
        for key in USER_ID_KEYS
        if ref.get(key) not in (None, "") and not _looks_like_email(ref.get(key))
    ]


def _email_or_identifiers(ref: Any) -> tuple[str | None, str, list[str]]:
    """Return ``(email, how, identifiers)`` for a Headscale user reference.

    ``email`` is set when the reference itself carries an email address.
    Otherwise ``identifiers`` holds the IDs/names to look up in the users list,
    and ``how`` explains why no email was found when there is nothing to look
    up.
    """
    if isinstance(ref, dict):
        email = _email_from_user(ref)
        if email:
            return email, "user object", []
        values = _ref_values(ref)
        return None, f"user object without an email or ID: {_short(ref)}", values
    if ref is None or str(ref).strip() == "":
        return None, "empty reference", []
    if isinstance(ref, str) and _looks_like_email(ref):
        return ref.strip().lower(), "email string", []
    return None, "", [str(ref)]


def _email_from_ref(ref: Any, users: list[dict[str, Any]]) -> tuple[str | None, str]:
    """Resolve a Headscale user reference to an email address.

    ``ref`` may be an email address, a user ID/name, or a user object with an
    email or an ID/name that appears in ``users``.

    Returns an ``(email, how)`` pair; ``how`` says which field (or users list
    entry) the email came from, or why resolution failed, so callers can log
    something actionable.
    """
    email, how, values = _email_or_identifiers(ref)
    if email or not values:
        return email, how

    notes: list[str] = []
    for user in users:
        matched = [
            key
            for key in USER_ID_KEYS
            if str(user.get(key)) in values and user.get(key) not in (None, "")
        ]
        if not matched:
            continue
        email = _email_from_user(user)
        if email:
            return email, f"users[] entry {user.get('id')} matched on {matched[0]}"
        notes.append(
            f"users[] entry {user.get('id')} (name={user.get('name')!r}, "
            f"loginName={user.get('loginName')!r}) matched on {matched[0]} but "
            "has no email"
        )
    if notes:
        return None, "; ".join(notes)
    return None, f"no users[] entry matches {values} ({len(users)} user(s) fetched)"


def _node_owner_refs(node: dict[str, Any]) -> list[tuple[str, Any]]:
    """Return ``(field, value)`` pairs on a node that may identify its owner.

    Headscale v0.30+ reports the owner as ``owner.user`` or ``owner.tags`` and
    adds ``createdBy`` (the user whose key or login last registered the node),
    which is the only way to attribute a tagged node to a person. Older
    versions report a ``user`` object or name and nothing else.
    """
    refs: list[tuple[str, Any]] = []
    owner = node.get("owner")
    if isinstance(owner, dict) and owner.get("user") is not None:
        refs.append(("owner.user", owner["user"]))
    for key in NODE_OWNER_KEYS:
        if node.get(key) not in (None, ""):
            refs.append((key, node[key]))
    for key in NODE_EMAIL_KEYS:
        if node.get(key) not in (None, ""):
            refs.append((key, node[key]))
    return refs


def resolve_node_email_detail(
    node: dict[str, Any], users: list[dict[str, Any]]
) -> tuple[str | None, str]:
    """Resolve a Headscale node to its owner's email address.

    Tailnet user names at Protohaven are email addresses, but newer Headscale
    versions expose the email on the user object a node references. Tagged
    nodes have no owning user (``owner.tags``) or are attributed to the shared
    ``tagged-devices`` user, which has no email; for those we fall back to
    ``createdBy``, which Headscale keeps pointing at the user (or key maker)
    that registered the node.

    Returns an ``(email, how)`` pair; ``how`` explains where the email came
    from or, when no email could be resolved, everything that was tried.
    """
    notes: list[str] = []
    for field, ref in _node_owner_refs(node):
        email, how = _email_from_ref(ref, users)
        if email:
            return email, f"{field}: {how}"
        notes.append(f"{field} -> {how}")

    if notes:
        return None, "; ".join(notes)
    owner = node.get("owner")
    if isinstance(owner, dict) and owner.get("tags"):
        return None, (
            f"node is owned by tags {_short(owner.get('tags'))} and reports no "
            "createdBy user"
        )
    return None, (
        "node has none of the expected owner fields "
        f"({', '.join(NODE_OWNER_KEYS + NODE_EMAIL_KEYS)}); "
        f"present keys: {_short(sorted(node.keys()))}"
    )


def resolve_node_email(node: dict[str, Any], users: list[dict[str, Any]]) -> str | None:
    """Resolve a Headscale node to its owner's email address, if possible."""
    email, _ = resolve_node_email_detail(node, users)
    return email


def _node_owner_summary(node: dict[str, Any]) -> str:
    """Dump the owner-related fields of a node for diagnostic logs."""
    keys = (
        ("id", "name", "givenName", "owner", "tags") + NODE_OWNER_KEYS + NODE_EMAIL_KEYS
    )
    return _short({key: node[key] for key in keys if key in node}, limit=1000)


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
        tags = str(row["fields"].get("Neon ID", "") or "").split(",")
        created_raw = row["fields"].get("Created")
        if not created_raw:
            continue
        created = safe_parse_datetime(created_raw)
        if created is None:
            continue
        for raw_tag in tags:
            tag = raw_tag.strip()
            if tag.startswith("tailnet_"):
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
    name = (
        node.get("givenName")
        or node.get("name")
        or node.get("hostname")
        or node.get("fqdn")
        or node.get("id")
        or "unknown"
    )
    ips = node.get("ipAddresses") or node.get("addresses") or []
    if ips:
        return f"{name} ({', '.join(str(ip) for ip in ips)})"
    return f"{name} (id {node.get('id')})"


def _first_name(state: dict[str, Any]) -> str | None:
    for account in state.get("accounts", []):
        if account.fname:
            return account.fname
    return None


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
    )
    def check_tailnet(self, args, _):
        """Generate tailnet cleanup emails and Discord summary.

        Nodes are matched to Neon accounts via their tailnet user's email.
        Users with no active Neon membership get warning emails on first
        detection, seven days later, and on the day before their nodes become
        eligible for deletion. Deletion emails carry a side effect that
        removes up to ``--max-deletions`` nodes per run after the email is
        sent successfully.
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
        log.debug(
            "Tailnet users: %s",
            _short(
                [
                    {
                        "id": user.get("id"),
                        "name": user.get("name"),
                        "loginName": user.get("loginName"),
                        "email": user.get("email"),
                    }
                    for user in users
                ],
                limit=4000,
            ),
        )

        # Resolve every node to an email, then group by email.
        by_email: dict[str, list[dict[str, Any]]] = defaultdict(list)
        unresolved = []
        for node in nodes:
            email, how = resolve_node_email_detail(node, users)
            if not email:
                unresolved.append(node)
                log.warning(
                    f"Could not resolve email for tailnet node "
                    f"{_node_label(node)}; skipping. {how}. "
                    f"Node owner fields: {_node_owner_summary(node)}. "
                    f"Fetched {len(users)} tailnet user(s)"
                )
                continue
            log.debug(f"Resolved tailnet node {_node_label(node)} to {email} via {how}")
            by_email[email].append(node)

        log.info(
            f"Resolved {len(nodes) - len(unresolved)}/{len(nodes)} tailnet "
            f"node(s) to {len(by_email)} email(s); {len(unresolved)} unresolved"
        )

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

        msgs: list[Msg] = []
        warning_summary: list[dict[str, Any]] = []
        for (email, stage), items in warned_by_key.items():
            stage_nodes = [item["node"] for item in items]
            deletion_date = max(item["deletion_date"] for item in items)
            first_name = next(
                (item["first_name"] for item in items if item["first_name"]), None
            )
            msgs.append(
                Msg.tmpl(
                    "tailnet_node_warning",
                    first_name=first_name,
                    nodes=[_node_label(n) for n in stage_nodes],
                    deletion_date=deletion_date.strftime("%A %b %-d, %Y"),
                    days_until_deletion=max(0, (deletion_date - now).days),
                    grace_days=grace_days,
                    stage=stage,
                    id=",".join(
                        _tag(str(item["node"].get("id")), item["stage"])
                        for item in items
                    ),
                    target=email,
                )
            )
            warning_summary.append(
                {
                    "email": email,
                    "nodes": [_node_label(item["node"]) for item in items],
                    "stage": stage,
                }
            )

        # Deletion is per-node and capped at --max-deletions.
        deletions_due.sort(
            key=lambda item: (
                item["deletion_date"],
                str(item["node"].get("givenName") or item["node"].get("name") or ""),
                str(item["node"].get("id")),
            )
        )

        planned_deletions = deletions_due[: args.max_deletions]
        planned_by_email: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in planned_deletions:
            planned_by_email[item["email"]].append(item)

        deletion_summary: list[dict[str, Any]] = []
        for email, items in planned_by_email.items():
            deleted_nodes = [item["node"] for item in items]
            first_name = next(
                (item["first_name"] for item in items if item["first_name"]), None
            )
            node_ids = [str(node.get("id")) for node in deleted_nodes]
            msgs.append(
                Msg.tmpl(
                    "tailnet_node_deleted",
                    first_name=first_name,
                    nodes=[_node_label(node) for node in deleted_nodes],
                    id=",".join(_tag(node_id, "deleted") for node_id in node_ids),
                    side_effect={"delete_headscale_node": node_ids},
                    target=email,
                )
            )
            deletion_summary.append(
                {
                    "email": email,
                    "nodes": [_node_label(node) for node in deleted_nodes],
                }
            )

        if msgs or errors or unresolved:
            msgs.append(
                Msg.tmpl(
                    "tailnet_automation_summary",
                    warnings=warning_summary,
                    deletions=deletion_summary,
                    dry_run_planned=[],
                    errors=errors,
                    unresolved=[_node_label(node) for node in unresolved],
                    target="#net-automation",
                )
            )

        print_yaml(msgs)
        log.info(
            f"Generated {len(msgs)} tailnet notification(s), "
            f"{len(planned_deletions)} deletion(s), "
            f"{len(errors)} error(s)"
        )
