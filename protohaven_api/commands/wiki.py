"""Commands related to wiki documentation and approvals"""

import logging
from collections import defaultdict

from protohaven_api.automation.instructor_docs import (
    DOC_KINDS,
    build_docs_by_clearance,
    clearance_code_lookup,
    resolve_clearance,
    resolve_tool_clearance,
)
from protohaven_api.commands.decorator import arg, command, print_yaml
from protohaven_api.integrations import airtable, neon, wiki
from protohaven_api.integrations.comms import Msg

log = logging.getLogger("cli.wiki")

APPROVALS_URL = "https://wiki.protohaven.org/approvals"

# Maximum number of pages listed in the #docs-automation summary message
MAX_SUMMARY_PAGES = 10


def _parse_filter(value: str | None) -> set[str] | None:
    """Parse a CSV filter of instructor emails or Neon IDs."""
    if not value:
        return None
    return {f.strip().lower() for f in value.split(",") if f.strip()}


def _class_clearances_by_id(lookup: dict[str, str]) -> dict[str, set[str]]:
    """Map class template IDs to their canonical clearance codes."""
    result: dict[str, set[str]] = {}
    for cls in airtable.get_all_class_templates(raw=False):
        result[str(cls.class_id)] = {
            code
            for code in (
                resolve_clearance(c, lookup) for c in airtable.csv_list(cls.clearances)
            )
            if code
        }
    return result


def build_instructor_clearances(
    clearance_codes: list[dict],
) -> list[dict]:
    """Map active instructors to the clearance codes they provide.

    Clearances are collected from both the classes linked to the instructor's
    Instructor Capabilities record and the record's Private Instruction field.
    """
    lookup = clearance_code_lookup(clearance_codes)
    class_clearances = _class_clearances_by_id(lookup)

    by_email: dict[str, dict] = {}
    for bio in airtable.get_all_instructor_capabilities_formatted():
        if not bio.get("active"):
            log.info(
                f"Skipping inactive instructor {bio.get('name')} <{bio.get('email')}>"
            )
            continue
        email = str(bio.get("email") or "").strip().lower()
        if not email or "@" not in email:
            log.warning(
                f"Skipping instructor record {bio.get('id')} without a valid email"
            )
            continue

        codes: set[str] = set()
        for class_id in (bio.get("classes") or {}).keys():
            codes.update(class_clearances.get(str(class_id), set()))
        for field in ("private_instruction_codes", "private_instruction_names"):
            for raw in airtable.csv_list(bio.get(field)):
                code = resolve_clearance(raw, lookup)
                if code:
                    codes.add(code)

        entry = by_email.get(email)
        if entry is None:
            entry = {
                "name": str(bio.get("name") or email).strip(),
                "email": email,
                "neon_id": str(bio.get("neon_id") or "").strip() or None,
                "clearances": set(),
            }
            by_email[email] = entry
        elif not entry["neon_id"]:
            entry["neon_id"] = str(bio.get("neon_id") or "").strip() or None
        entry["clearances"].update(codes)

    return list(by_email.values())


def count_approvals_by_user(docs_by_code: dict) -> dict[str, int]:
    """Count the distinct wiki pages each approver has helped approve.

    The wiki report maps approval comment authors to their Neon IDs.
    """
    pages: dict[str, dict] = {}
    for report in docs_by_code.values():
        for kind, _ in DOC_KINDS:
            for state in report.get(kind) or []:
                url = state.get("url")
                if url is None:
                    continue
                pages.setdefault(url, state)

    counts: defaultdict[str, int] = defaultdict(int)
    for state in pages.values():
        approvers = {
            str(user_id)
            for user_ids in (state.get("approvals") or {}).values()
            for user_id in (user_ids or [])
        }
        for user_id in approvers:
            counts[user_id] += 1
    return dict(counts)


def describe_doc_state(state: dict) -> tuple[str, bool]:
    """Return a human-readable approval summary and whether action is needed."""
    approved = state.get("approved_revision")
    latest = state.get("latest_revision")
    thresh = int(state.get("thresh") or 0)
    approvals = state.get("approvals") or {}
    given = 0
    if latest is not None:
        given = len(approvals.get(str(latest)) or approvals.get(latest) or [])

    if approved == "all":
        return "approved (all revisions)", False
    if approved is not None and latest is not None and str(approved) == str(latest):
        return "approved", False
    if thresh <= 0:
        return "not enrolled in approvals", False
    needed = max(0, thresh - given)
    if approved is None:
        return (
            f"not yet approved (needs {needed} of {thresh} approvals)",
            True,
        )
    return (
        f"revision #{latest} needs {needed} more approval(s) "
        f"({given} of {thresh} given; revision #{approved} last approved)",
        True,
    )


def summarize_wiki_changes(changes: list[dict]) -> dict:
    """Build a high-level summary of wiki page changes over a time interval."""
    kind_labels = dict(DOC_KINDS)
    pages = []
    for change in changes:
        kind = change.get("kind")
        pages.append(
            {
                "name": str(change.get("name") or ""),
                "label": kind_labels.get(kind, str(kind or "Other")),
                "url": change.get("url") or "",
                "revisions": len(change.get("revisions") or []),
                "approvals": len(change.get("approvals") or []),
            }
        )
    pages.sort(key=lambda page: str(page["name"]).lower())
    return {
        "pages": pages[:MAX_SUMMARY_PAGES],
        "num_pages": len(pages),
        "limited": len(pages) > MAX_SUMMARY_PAGES,
        "num_omitted": max(0, len(pages) - MAX_SUMMARY_PAGES),
        "num_revisions": sum(page["revisions"] for page in pages),
        "num_approvals": sum(page["approvals"] for page in pages),
    }


def summarize_approval_levels(docs_by_code: dict) -> dict:
    """Summarize the overall approval state of all documented wiki pages."""
    pages: dict = {}
    for report in docs_by_code.values():
        for kind, _ in DOC_KINDS:
            for state in report.get(kind) or []:
                key = state.get("url")
                pages.setdefault(key if key is not None else id(state), state)

    approved = pending = not_enrolled = 0
    for state in pages.values():
        approved_rev = state.get("approved_revision")
        latest = state.get("latest_revision")
        if approved_rev == "all" or (
            approved_rev is not None
            and latest is not None
            and str(approved_rev) == str(latest)
        ):
            approved += 1
        elif int(state.get("thresh") or 0) <= 0:
            not_enrolled += 1
        else:
            pending += 1

    total = len(pages)
    return {
        "total": total,
        "approved": approved,
        "pending": pending,
        "not_enrolled": not_enrolled,
        "percent_approved": int(round(100 * approved / total)) if total else 0,
    }


def _build_clearance_payload(
    clearances: set[str],
    clearance_meta: dict[str, dict],
    docs_by_clearance: dict[str, dict],
) -> tuple[list[dict], bool]:
    """Build the per-clearance documentation summary used by the message template."""
    payload = []
    needs_action = False
    for code in sorted(clearances):
        docs = docs_by_clearance.get(code)
        if docs is None:
            continue  # Clearance has no tool/wiki doc association
        name = str(clearance_meta.get(code, {}).get("name") or code)
        doc_entries = []
        for kind, label in DOC_KINDS:
            states = docs.get(kind) or []
            if not states:
                doc_entries.append(
                    {"label": label, "status": "not found on wiki", "url": None}
                )
                needs_action = True
                continue
            for state in states:
                status, needed = describe_doc_state(state)
                needs_action = needs_action or needed
                doc_entries.append(
                    {"label": label, "status": status, "url": state.get("url")}
                )
        payload.append({"code": code, "name": name, "docs": doc_entries})
    return payload, needs_action


def build_change_digest(  # pylint: disable=too-many-locals
    changes: list[dict],
    clearances: set[str],
    clearance_meta: dict[str, dict],
    lookup: dict[str, str],
    code_set: set[str],
) -> list[dict]:
    """Group relevant wiki page changes by area, then by clearance/tool name."""
    areas: dict[str, dict[str, dict]] = {}
    kind_labels = dict(DOC_KINDS)
    for change in changes:
        kind = change.get("kind")
        if kind not in kind_labels:
            continue
        codes = {
            code
            for tool_code in change.get("tool_codes") or []
            if (code := resolve_tool_clearance(tool_code, lookup, code_set))
            in clearances
        }
        if not codes:
            continue
        events = []
        for rev in change.get("revisions") or []:
            events.append(
                f"New revision #{rev.get('revision')} "
                f"by {rev.get('author') or 'unknown'}"
            )
        for approval in change.get("approvals") or []:
            rev = approval.get("revision")
            target = (
                "all revisions"
                if str(rev).strip().lower() == "all"
                else f"revision #{rev}"
            )
            events.append(
                f"New approval of {target} "
                f"by {approval.get('approver') or 'unknown'}"
            )
        if not events:
            continue
        entry = {
            "kind": kind,
            "label": kind_labels[kind],
            "page_name": str(change.get("name") or ""),
            "url": change.get("url") or "",
            "events": events,
        }
        for code in codes:
            meta = clearance_meta.get(code) or {}
            area = str(meta.get("area") or "Uncategorized")
            name = str(meta.get("name") or code)
            tools = areas.setdefault(area, {})
            tool = tools.setdefault(code, {"name": name, "changes": []})
            if entry not in tool["changes"]:
                tool["changes"].append(entry)

    return [
        {
            "name": area,
            "tools": sorted(tools.values(), key=lambda tool: str(tool["name"]).lower()),
        }
        for area, tools in sorted(areas.items())
    ]


def _discord_users_by_neon_id() -> dict[str, str]:
    """Map Neon IDs to associated Discord usernames."""
    return {
        str(member.neon_id).strip(): str(member.discord_user).strip()
        for member in neon.search_members_with_discord_association(
            fields=[neon.CustomField.DISCORD_USER]
        )
        if member.neon_id and str(member.discord_user or "").strip()
    }


def _summary_message(  # pylint: disable=too-many-arguments
    summary: str,
    recipients: list[dict],
    num_messages: int,
    wiki_changes: dict | None = None,
    approval_levels: dict | None = None,
    approvals_url: str | None = None,
) -> Msg:
    """Build the #docs-automation summary listing staged instructor messages."""
    kwargs: dict = {}
    if wiki_changes is not None:
        kwargs["wiki_changes"] = wiki_changes
    if approval_levels is not None:
        kwargs["approval_levels"] = approval_levels
    if approvals_url is not None:
        kwargs["approvals_url"] = approvals_url
    return Msg.tmpl(
        "wiki_automation_summary",
        target="#docs-automation",
        summary=summary,
        recipients=recipients,
        n=num_messages,
        **kwargs,
    )


class Commands:  # pylint: disable=too-few-public-methods
    """Commands for managing wiki documentation approvals"""

    @command(
        arg(
            "--filter",
            help="CSV of instructor emails or Neon IDs to restrict to",
            type=str,
            default=None,
        ),
    )
    def gen_instructor_approval_reminder(  # pylint: disable=too-many-locals
        self, args, _
    ):
        """Stage emails and Discord DMs to instructors summarizing the approval
        state of clearance and tool tutorial documentation for the clearances
        they provide, and encouraging them to approve pages on the wiki."""
        filt = _parse_filter(args.filter)

        clearance_codes = airtable.get_clearance_codes()
        clearance_meta = {
            str(c["code"]).strip().upper(): c for c in clearance_codes if c.get("code")
        }
        instructors = build_instructor_clearances(clearance_codes)
        log.info(f"Loaded {len(instructors)} instructor(s) with clearances")

        docs_by_code = (wiki.get_tool_docs_summary() or {}).get("by_code") or {}
        docs_by_clearance = build_docs_by_clearance(clearance_codes, docs_by_code)
        approval_counts = count_approvals_by_user(docs_by_code)
        discord_users = _discord_users_by_neon_id()

        msgs = []
        summary_recipients = []
        num_instructors = 0
        for inst in instructors:
            email = inst["email"]
            neon_id = inst["neon_id"] or ""
            if filt and email not in filt and neon_id.lower() not in filt:
                continue

            clearances, needs_action = _build_clearance_payload(
                inst["clearances"], clearance_meta, docs_by_clearance
            )
            if not clearances:
                log.info(f"No documented clearances for {email}; skipping")
                continue
            if not needs_action:
                log.info(f"All documentation approved for {email}; skipping")
                continue

            name = inst["name"]
            tmpl_kwargs = {
                "name": name,
                "fname": name.split()[0] if name else "there",
                "clearances": clearances,
                "helped": approval_counts.get(neon_id, 0),
                "approvals_url": APPROVALS_URL,
            }
            num_instructors += 1
            targets = [email]
            msgs.append(
                Msg.tmpl(
                    "instructor_wiki_approvals_reminder",
                    target=email,
                    **tmpl_kwargs,
                )
            )
            discord_user = discord_users.get(neon_id)
            if discord_user:
                targets.append(f"@{discord_user}")
                msgs.append(
                    Msg.tmpl(
                        "instructor_wiki_approvals_reminder",
                        target=f"@{discord_user}",
                        **tmpl_kwargs,
                    )
                )
            summary_recipients.append({"name": name, "targets": targets})

        log.info(f"Staged {len(msgs)} message(s) for {num_instructors} instructor(s)")
        if msgs:
            msgs.append(
                _summary_message(
                    "clearance documentation approval reminders",
                    summary_recipients,
                    len(msgs),
                )
            )
        print_yaml(msgs)

    @command(
        arg(
            "--back-days",
            help="Number of days of wiki changes to include",
            type=int,
            default=7,
        ),
        arg(
            "--filter",
            help="CSV of instructor emails or Neon IDs to restrict to",
            type=str,
            default=None,
        ),
    )
    def gen_instructor_wiki_changes_digest(  # pylint: disable=too-many-locals
        self, args, _
    ):
        """Stage individual emails and Discord DMs summarizing recent wiki
        revisions and approvals for each instructor's clearances."""
        filt = _parse_filter(args.filter)
        back_days = max(1, int(args.back_days))
        clearance_codes = airtable.get_clearance_codes()
        clearance_meta = {
            str(c["code"]).strip().upper(): c for c in clearance_codes if c.get("code")
        }
        lookup = clearance_code_lookup(clearance_codes)
        code_set = set(clearance_meta)
        instructors = build_instructor_clearances(clearance_codes)
        changes = (wiki.get_tool_docs_changes(back_days) or {}).get("changes") or []
        discord_users = _discord_users_by_neon_id()

        msgs = []
        summary_recipients = []
        num_instructors = 0
        for inst in instructors:
            email = inst["email"]
            neon_id = inst["neon_id"] or ""
            if filt and email not in filt and neon_id.lower() not in filt:
                continue

            areas = build_change_digest(
                changes,
                inst["clearances"],
                clearance_meta,
                lookup,
                code_set,
            )
            if not areas:
                log.info(f"No relevant wiki changes for {email}; skipping")
                continue

            name = inst["name"]
            tmpl_kwargs = {
                "name": name,
                "fname": name.split()[0] if name else "there",
                "areas": areas,
                "back_days": back_days,
                "approvals_url": APPROVALS_URL,
            }
            num_instructors += 1
            targets = [email]
            msgs.append(
                Msg.tmpl(
                    "instructor_wiki_changes_digest",
                    target=email,
                    **tmpl_kwargs,
                )
            )
            discord_user = discord_users.get(neon_id)
            if discord_user:
                targets.append(f"@{discord_user}")
                msgs.append(
                    Msg.tmpl(
                        "instructor_wiki_changes_digest",
                        target=f"@{discord_user}",
                        **tmpl_kwargs,
                    )
                )
            summary_recipients.append({"name": name, "targets": targets})

        log.info(f"Staged {len(msgs)} message(s) for {num_instructors} instructor(s)")
        if msgs:
            docs_by_code = (wiki.get_tool_docs_summary() or {}).get("by_code") or {}
            wiki_changes = summarize_wiki_changes(changes)
            wiki_changes["back_days"] = back_days
            msgs.append(
                _summary_message(
                    f"wiki changes digest for the last {back_days} days",
                    summary_recipients,
                    len(msgs),
                    wiki_changes=wiki_changes,
                    approval_levels=summarize_approval_levels(docs_by_code),
                    approvals_url=APPROVALS_URL,
                )
            )
        print_yaml(msgs)
