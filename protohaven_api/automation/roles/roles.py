"""Commands related operations on Dicsord"""

import datetime
import logging
from collections import defaultdict
from dataclasses import asdict, dataclass, replace

import rapidfuzz

from protohaven_api.automation import comms
from protohaven_api.config import safe_parse_datetime, tznow
from protohaven_api.integrations import airtable, neon, neon_base
from protohaven_api.integrations.comms import Msg
from protohaven_api.integrations.models import Member, Role

log = logging.getLogger("role_automation.roles")


def discord_nick_change_dm(prev_nick, next_nick, discord_id):
    """Generate direct message notifying of nickname change"""
    return Msg.tmpl(
        "discord_nick_changed",
        prev_nick=prev_nick,
        next_nick=next_nick,
        target=f"@{discord_id}",
        id=f"{discord_id}_nick_change",
    )


def discord_role_change_dm(logs, discord_id, target=None, intents=None):
    """Generate direct message for summary of role changes"""
    not_associated = True in ["not associated with a Neon account" in l for l in logs]
    return Msg.tmpl(
        "discord_role_change_dm",
        logs=logs,
        n=len(logs),
        discord_id=discord_id,
        not_associated=not_associated,
        target=target,
        intents=intents,
    )


NOT_ASSOCIATED_TAG = "not_associated"


@dataclass
class DiscordNickIntent:
    """Represents an intent to change the display name of
    a Discord user"""

    discord_id: str = None
    discord_nick: str = None
    action: str = "NICK_CHANGE"


@dataclass
class DiscordIntent:  # pylint: disable=too-many-instance-attributes
    """Represents an intent to change a Discord role"""

    FIELD_MAP = {
        "neon_id": "Neon ID",
        "name": "Name",
        "email": "Email",
        "discord_id": "Discord ID",
        "discord_nick": "Discord Name",
        "action": "Action",
        "role": "Role",
        "state": "State",
        "last_notified": "Last Notified",
    }

    neon_id: str = None
    name: str = None
    email: str = None
    discord_id: str = None
    discord_nick: str = None
    action: str = None
    role: str = None
    rec: str = None
    state: str = None
    last_notified: str = None
    reason: str = None

    def as_key(self):
        """Provide a key for matching like intents based on role, action etc."""
        return f"{self.neon_id}|{self.discord_id}|{self.action}|{self.role}"

    @classmethod
    def from_record(cls, rec):
        """Convert an airtable record to a DiscordIntent"""
        assert rec["fields"]["Action"] in ("ADD", "REVOKE")
        return DiscordIntent(
            **{k: rec["fields"].get(v) for k, v in cls.FIELD_MAP.items()}, rec=rec["id"]
        )

    def to_record(self):
        """Convert an intent to an airtable record's dict data field"""
        data = {
            self.FIELD_MAP[k]: v for k, v in asdict(self).items() if k in self.FIELD_MAP
        }
        if data["Last Notified"]:
            data["Last Notified"] = data["Last Notified"].isoformat()
        return data


SYNC_ROLES = {
    "Staff": Role.STAFF["name"],
    "Instructors": Role.INSTRUCTOR["name"],
    "PrivateInstructors": Role.PRIVATE_INSTRUCTOR["name"],
    "Techs": Role.SHOP_TECH["name"],
    "Board": Role.BOARD_MEMBER["name"],
    "TechLeads": Role.SHOP_TECH_LEAD["name"],
    "EduLeads": Role.EDUCATION_LEAD["name"],
    "Members": None,
    "Strategic Planning Committee": Role.STRATEGIC_PLANNING["name"],
    "Membership and Programming Committee": Role.MEMBERSHIP_AND_PROGRAMMING["name"],
    "Finance Committee": Role.FINANCE["name"],
    "Executive Committee": Role.EXECUTIVE["name"],
    "Operations Committee": Role.OPERATIONS["name"],
    "SoftwareDev": Role.SOFTWARE_DEV["name"],
    "MaintenanceCrew": Role.MAINTENANCE_CREW["name"],
    "IT Maintenance": Role.IT_MAINTENANCE["name"],
    "DevOps": Role.DEVOPS["name"],
}


def singleton_role_sync(neon_member, neon_roles, discord_roles):
    """Given neon membership state and listed roles, compute ops to make discord role smatch"""
    # Remove generic roles not enforced
    discord_roles = discord_roles - {"@everyone"}
    if neon_member not in ("ACTIVE", "FUTURE"):
        # Revoke all roles of any users missing Neon information
        if len(discord_roles) == 0:
            return
        for role in discord_roles:
            if neon_member == "NOT_FOUND":
                yield "REVOKE", role, "not associated with a Neon account"
            elif role == "Members":
                # For now, we do not revoke `Members` role in the case of inactive
                # membership. Must wait for future agreement by members.
                # yield "REVOKE", role, "membership is inactive"
                pass
            elif role in neon_roles and role in (
                "Instructors",
                "PrivateInstructors",
                "Board",
            ):
                # Edge case of a role held by people who do not need an
                # active membership. Instructors may have no membership, and
                # Board members retain their Board role while membership is
                # inactive.
                pass
            elif role in neon_roles:
                yield "REVOKE", role, "inactive membership"
            else:
                yield "REVOKE", role, "not indicated by Neon CRM"
    else:
        neon_roles.add("Members")  # We're a member
        # Match remaining roles against Neon API server roles
        for to_remove in discord_roles - neon_roles:
            yield "REVOKE", to_remove, "not indicated by Neon CRM"

        for to_add in neon_roles - discord_roles:
            yield "ADD", to_add, "indicated by Neon CRM"


def recently_inactive(m: Member, grace_period_days=2):
    """Return True if the member only recently became inactive, false
    if active or "solidly" inactive.

    This is intended to prevent spurious messaging from Neon
    due to delays in renewing memberships. For a brief period,
    memberships are listed as inactive due to delays in credit
    card processing (presumably).

    Note that this requires a fetch of full membership details,
    which is slow and should be done sparingly.
    """
    acct = neon_base.fetch_account(m.neon_id, fetch_memberships=True)
    if not acct:
        return False
    latest = acct.latest_membership(successful_only=True)
    return latest.is_lapsed() and not latest.is_lapsed(
        tznow() - datetime.timedelta(days=grace_period_days)
    )


def _normalize_discord_user(value):
    """Normalize a Discord username for case-insensitive comparison."""
    return str(value or "").strip().lower()


def match_discord_user_key(value, keys):
    """Return the key in ``keys`` matching ``value``.

    Prefers an exact, case-sensitive match. If none exists and exactly one
    key matches case-insensitively, that key is returned. Returns ``None``
    when there is no match or the case-insensitive match is ambiguous.
    """
    value = str(value)
    if value in keys:
        return value

    target = _normalize_discord_user(value)
    matches = [k for k in keys if _normalize_discord_user(k) == target]
    if len(matches) == 1:
        return matches[0]
    return None


def discord_user_in(value, values):
    """Return True if ``value`` appears in ``values``.

    Prefers exact, case-sensitive membership then falls back to
    case-insensitive matching.
    """
    value = str(value)
    if value in values:
        return True

    target = _normalize_discord_user(value)
    return any(_normalize_discord_user(v) == target for v in values)


def _discord_user_match_score(member, discord_id, nickname):
    """Score how closely a Neon member matches a Discord member's name."""
    member_name = f"{member.fname or ''} {member.lname or ''}".strip()
    if not member_name:
        member_name = member.name or ""
    discord_name = f"{nickname or ''} {discord_id or ''}".strip()
    return rapidfuzz.fuzz.WRatio(
        rapidfuzz.utils.default_process(member_name),
        rapidfuzz.utils.default_process(discord_name),
    )


def _discord_account_label(member):
    """Return a short, Discord-safe label for a Neon member."""
    email = getattr(member, "email", None)
    return f"{member.name} ({email})" if email else member.name


def deduplicate_discord_users(  # pylint: disable=too-many-locals
    members, discord_members, apply=False
):
    """Resolve Neon accounts that reference the same Discord user.

    Returns ``(members, summary)``. The Neon account that best matches the
    Discord member's current name/nick keeps the association. When ``apply``
    is true, the Discord User custom field is cleared on the other Neon
    account(s) so they can no longer fight over the same Discord member.
    """
    discord_lookup = {str(d[0]): d for d in discord_members}

    # Discord usernames are case-insensitive. Group accounts whose stored
    # Discord User values differ only by case so duplicates are resolved even
    # when Neon and Discord disagree about capitalization.
    by_discord_user = defaultdict(list)
    for member in members:
        discord_user = member.discord_user
        if discord_user:
            by_discord_user[_normalize_discord_user(discord_user)].append(member)

    keep = set()
    summary = []
    for discord_user_key, group in by_discord_user.items():
        if len(group) == 1:
            keep.add(id(group[0]))
            continue

        existing = None
        for member in group:
            matched_key = match_discord_user_key(member.discord_user, discord_lookup)
            if matched_key is not None:
                existing = discord_lookup[matched_key]
                # Exact case matches are preferred over case-insensitive ones.
                if str(member.discord_user) == str(matched_key):
                    break

        if existing is None:
            preferred = group[0]
        else:

            def score(member, existing=existing):
                return _discord_user_match_score(member, existing[0], existing[1])

            preferred = max(group, key=score)
        keep.add(id(preferred))

        summary_user = preferred.discord_user or discord_user_key
        for member in group:
            if id(member) == id(preferred):
                continue
            action = "cleared" if apply else "would clear"
            summary.append(
                f"Duplicate Discord user '{summary_user}': kept "
                f"{_discord_account_label(preferred)}; {action} "
                f"{_discord_account_label(member)}"
            )
            if apply:
                neon.set_discord_user(member.neon_id, "")

    return [m for m in members if not m.discord_user or id(m) in keep], summary


def gen_role_intents(  # pylint: disable=too-many-statements,too-many-arguments
    user_filter,
    exclude_users,
    destructive,
    max_users_added,
    max_users_removed,
    *,
    apply_discord_users=False,
    dedup=None,
):  # pylint: disable=too-many-locals, too-many-branches
    """Generate all intents based on data from discord and neon"""
    log.info("Fetching all active members")
    rev_roles = {v: k for k, v in SYNC_ROLES.items()}
    members = list(
        neon.search_members_with_discord_association(
            [
                neon.CustomField.DISCORD_USER,
                neon.CustomField.API_SERVER_ROLE,
                "Account Current Membership Status",
                "Email 1",
                "First Name",
                "Last Name",
            ]
        )
    )
    log.info(f"Got {len(members)} total Neon members (with Discord association)")

    # Here we sort members by join date to have predictable behavior when constrained by
    # max_user_intents. New members joining the server will be affected last.
    # Note that in certain cases, joined_at can be None
    # (see https://discordpy.readthedocs.io/en/stable/api.html#discord.Member.joined_at)
    log.info("Fetch Discord members")
    discord_members = list(comms.get_all_members())
    log.info(f"Got {len(discord_members)}; example {discord_members[0]}")
    discord_members.sort(key=lambda m: m[2])

    if user_filter is not None:
        log.warning(f"Filtering to provided user list: {user_filter}")
        members = [m for m in members if discord_user_in(m.discord_user, user_filter)]
    if exclude_users is not None:
        log.warning(f"Ignoring excluded users: {exclude_users}")
        members = [
            m for m in members if not discord_user_in(m.discord_user, exclude_users)
        ]

    members, dedup_messages = deduplicate_discord_users(
        members, discord_members, apply=apply_discord_users
    )
    if dedup is not None:
        dedup.extend(dedup_messages)
    state = {m.discord_user: m for m in members}
    log.info(f"Got {len(state)} unique Neon members (with Discord association)")
    log.debug(f"Discord users: {', '.join(state.keys())}")
    additions: set[str] = set()  # for early cutoff on `max_users_added`
    revocations: set[str] = set()  # for early cutoff on `max_users_removed`

    for discord_id, nickname, _, assigned_roles in discord_members:
        if exclude_users and discord_user_in(discord_id, exclude_users):
            log.debug(f"Skipping {discord_id} (excluded)")
            continue  # Don't enforce ourselves
        if user_filter and not discord_user_in(discord_id, user_filter):
            log.debug(f"Skipping {discord_id} (not in filter)")
            continue
        intent = DiscordIntent(discord_id=discord_id, discord_nick=nickname)
        neon_roleset = set()
        neon_member = "NOT_FOUND"
        matched_key = match_discord_user_key(discord_id, state)
        m = state.get(matched_key) if matched_key is not None else None
        if m:
            intent.neon_id = m.neon_id
            intent.name = f"{m.fname} {m.lname}"
            intent.email = m.email
            neon_member = (m.account_current_membership_status or "NOT_FOUND").upper()
            neon_roleset = {
                rev_roles.get(r["name"])
                for r in (m.roles or [])
                if r["name"] in rev_roles
            }

        discord_roleset = {r for r, _ in assigned_roles if r in SYNC_ROLES}
        log.debug(
            f"Syncing roles for #{intent.neon_id} {intent.name} @{discord_id}: "
            f"membership={neon_member} neon_roles={neon_roleset} discord_roles={discord_roleset}"
        )
        for action, role, reason in singleton_role_sync(
            neon_member, neon_roleset, discord_roleset
        ):
            if action == "REVOKE":
                if not destructive:
                    log.debug(
                        f"Omitting destructive action {action} {role} ({reason}) for {intent}"
                    )
                    continue
                if m and neon_member == "INACTIVE" and recently_inactive(m):
                    log.debug(
                        f"Omitting destructive {action} {role}; Member only recently lost "
                        "membership; waiting a bit to allow for slow Neon autorenew"
                    )
                    continue
                if role == "Members":
                    log.debug(
                        "Omitting Members revocation until further agreement by members reached"
                    )
                    continue
                if len(revocations) >= max_users_removed:
                    log.debug(
                        f"Max users removed reached; skipping {action} {role} ({reason})"
                    )
                    continue
                revocations.add(discord_id)
            elif action == "ADD":
                if len(additions) >= max_users_added:
                    log.debug(
                        f"Max users added reached; skipping {action} {role} ({reason})"
                    )
                    continue
                additions.add(discord_id)

            yield replace(intent, action=action, role=role, reason=reason)


def handle_delayed_revocation(
    vi, va, now, user_log, apply_records, apply_discord
):  # pylint: disable=too-many-arguments
    """Update airtable and apply role revocations based on elapsed time after comms"""
    # Removals are given 14 days' notice, then again within at least 24 hours.
    # If we haven't sent a notification, make sure one gets sent out
    if va.last_notified is None:
        prefix = "IN 14 DAYS" if va.state == "first_warning" else "IN 24 HOURS"
        user_log[va.discord_id].append(
            (
                f"{prefix}: {va.action.lower()} Discord role {va.role} ({vi.reason})",
                va.rec,
            )
        )
        return None

    notified_days_ago = (now - safe_parse_datetime(va.last_notified)).days
    if va.state == "first_warning" and notified_days_ago > 13:
        user_log[vi.discord_id].append(
            (f"IN 24 HOURS - revoke Discord role {vi.role} ({vi.reason})", va.rec)
        )
        if apply_records:
            status, content = airtable.update_record(
                replace(va, state="final_warning", last_notified=None).to_record(),
                "people",
                "automation_intents",
                va.rec,
            )
            if status != 200:
                log.error(f"Error {status} updating record {va}: {content}")
    elif va.state == "final_warning" and notified_days_ago > 0:
        user_log[vi.discord_id].append(
            (f"Revoked Discord role {vi.role} ({vi.reason})", None)
        )
        if apply_discord:
            rep = comms.revoke_discord_role(vi.discord_id, vi.role)
            if rep is not True:
                log.error(f"Error removing role {vi.role} from {vi.discord_id}: {rep}")
            else:
                if apply_records:
                    status, content = airtable.delete_record(
                        "people", "automation_intents", va.rec
                    )
                    if status != 200:
                        log.error(f"Error {status} deleting record {va.rec}: {content}")
                return True
    return None


def handle_role_addition(v, user_log, apply_discord=True):
    """Fulfill the role addition"""
    assert v.action == "ADD"
    user_log[v.discord_id].append(
        (f"Discord role assigned: {v.role} ({v.reason})", None)
    )
    if not apply_discord:
        return True  # Fake it

    rep = comms.set_discord_role(v.discord_id, v.role)
    if rep is not True:
        log.error(f"Error adding role {v.role} to {v.discord_id}: {rep}")
    return rep


def sync_delayed_intents(intents, airtable_intents, user_log, apply_records):
    """Add and delete intents based on generated list"""
    for k in set(intents.keys()).union(set(airtable_intents.keys())):
        intent = intents.get(k, airtable_intents.get(k))
        status, content = 200, None
        prefix = None
        if (
            k not in airtable_intents
            and intent.rec is None
            and intent.action == "REVOKE"
        ):
            prefix = "IN 14 DAYS"
            if apply_records:
                status, content = airtable.insert_records(
                    [replace(intent, state="first_warning").to_record()],
                    "people",
                    "automation_intents",
                )
                if status != 200:
                    log.error(content)
                else:
                    intent.rec = content["records"][0]["id"]
            else:
                # Don't stage impending comms if we aren't inserting the record
                log.warning(
                    f"Skip record insertion: {intent.discord_id} {prefix} "
                    f"{intent.action.lower()} Discord role {intent.role} ({intent.reason})"
                )
                continue
        elif k not in intents and intent.rec is not None:
            prefix = "CANCELED"
            intent.reason = "Now present in Neon CRM"
            if apply_records:
                status, content = airtable.delete_record(
                    "people", "automation_intents", intent.rec
                )
            else:
                # Don't stage cancellation comms if we don't update the record
                log.warning(
                    f"Skip record deletion: {intent.discord_id} {prefix} "
                    f"{intent.action.lower()} Discord role {intent.role} ({intent.reason})"
                )
                continue

        if prefix:
            user_log[intent.discord_id].append(
                (
                    f"{prefix}: {intent.action.lower()} Discord role "
                    f"{intent.role} ({intent.reason})",
                    intent.rec,
                )
            )
            if status != 200:
                log.error(content)


def gen_role_comms(user_log, roles_assigned, roles_revoked, dedup=None):
    """Generates individual DMs and summary message based on actions taken"""
    dedup = dedup or []
    for discord_id, logs in user_log.items():
        lines, recs = zip(*logs)
        yield discord_role_change_dm(
            lines,
            discord_id,
            target=f"@{discord_id}",
            intents=[r for r in recs if r is not None],
        )

    if len(user_log) > 0 or len(dedup) > 0:
        yield Msg.tmpl(
            "discord_role_change_summary",
            users=list(user_log.keys()),
            n=len(user_log),
            roles_assigned=roles_assigned,
            roles_revoked=roles_revoked,
            dedup=dedup,
            target="#membership-automation",
        )


def setup_discord_user(discord_details):  # pylint: disable=too-many-locals
    """Given a user's discord ID and roles, carry out initial association
    and role assignment. While the periodic discord automation will
    handle this eventually, setup_user greatly
    shortens the lead time for a new member joining discord and seeing
    member channels.

    Note that we do blocking calls on async DiscordBot functions in `comms`,
    but this function may be called by the bot itself (causing deadlock).
    This is why we yield named function calls back to the caller to handle as
    needed.
    """
    discord_id, display_name, _, discord_roles = discord_details
    discord_roles = {dd[0] for dd in discord_roles}
    # Now we need to fetch the neon roles and membership state.
    # At this point we may bail out and ask them to associate.
    rev_roles = {v: k for k, v in SYNC_ROLES.items()}
    fields = [
        "Preferred Name",
        neon.CustomField.PRONOUNS,
        neon.CustomField.API_SERVER_ROLE,
        "Account Current Membership Status",
    ]
    log.info(f"Setting up discord user '{discord_id}'; checking for Neon assoc")
    mm = list(neon.search_members_with_discord_id(discord_id, fields))
    if len(mm) == 0:
        # Setup handles one Discord member at a time, so an explicit
        # case-insensitive fallback is safe here. Keep it out of the low-level
        # Neon search function, which could otherwise be called in a loop.
        target = str(discord_id or "").strip().lower()
        mm = [
            m
            for m in neon.search_members_with_discord_association(fields)
            if str(m.discord_user or "").strip().lower() == target
        ]
    if len(mm) == 0:
        log.info("Neon user not found; issuing association request")
        msg = Msg.tmpl("not_associated", target=f"@{discord_id}", discord_id=discord_id)
        yield "send_dm", discord_id, f"**{msg.subject}**\n\n{msg.body}"
        airtable.log_comms(NOT_ASSOCIATED_TAG, f"@{discord_id}", msg.subject, "Sent")
        return

    m = mm[0]
    neon_member = None
    neon_roles: set[str | None] = set()
    for m in mm:
        neon_roles = neon_roles.union(
            {rev_roles.get(r["name"]) for r in m.roles if r["name"] in rev_roles}
        )
        if neon_member != "ACTIVE":
            neon_member = m.account_current_membership_status.upper()
    log.info(f"Found matching Neon account {m.neon_id}, status {neon_member}")
    if m.name != display_name:
        log.info(f"{discord_id} display name: {display_name} -> {m.name}")
        yield "set_nickname", discord_id, m.name
        msg = discord_nick_change_dm(display_name, m.name, discord_id)
        yield "send_dm", discord_id, f"**{msg.subject}**\n\n{msg.body}"

    # Go through intents and apply any that are additive.
    log.info(f"singleton_role_sync({neon_member}, {neon_roles}, {discord_roles})")
    user_log = []
    for action, role, reason in singleton_role_sync(
        neon_member, neon_roles, discord_roles
    ):
        if action != "ADD":
            log.info(f"Deferring action {action} on role {role} (reason {reason})")
            continue
        yield "grant_role", discord_id, role
        user_log.append(f"Discord role assigned: {role} ({reason})")

    if len(user_log) > 0:
        msg = discord_role_change_dm(user_log, discord_id)
        yield "send_dm", discord_id, f"**{msg.subject}**\n\n{msg.body}"
    log.info("setup_discord_user done")


def setup_discord_user_sync(discord_id):
    """Synchronous version of `setup_discord_user`. Must be called outside of
    discord bot / coroutine flow to prevent deadlock"""
    details = comms.get_member_details(discord_id)
    if details is None:
        return False
    for a in setup_discord_user(details):
        if a[0] == "send_dm":
            comms.send_discord_message(a[2], f"@{a[1]}")
        elif a[0] == "set_nickname":
            comms.set_discord_nickname(a[1], a[2])
        elif a[0] == "grant_role":
            comms.set_discord_role(a[1], a[2])
        else:
            raise RuntimeError(f"Unhandled uesr sync action: {a}")
    return True
