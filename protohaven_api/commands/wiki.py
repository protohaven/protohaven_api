"""Commands related to wiki documentation and approvals"""

import argparse
import logging
from collections import defaultdict

from protohaven_api.commands.decorator import arg, command, print_yaml
from protohaven_api.config import get_config
from protohaven_api.integrations import airtable, neon, wiki
from protohaven_api.integrations.comms import Msg

log = logging.getLogger("cli.wiki")

DEFAULT_APPROVALS_URL = "https://wiki.protohaven.org/approvals"

DOC_KINDS = (
    ("clearance", "Clearance documentation"),
    ("tool_tutorial", "Tool tutorial"),
)


def _norm(value) -> str:
    """Normalize a clearance or tool code for comparison."""
    return str(value or "").strip().upper()


def _as_list(value) -> list[str]:
    """Return a list of non-empty strings from a list or CSV string."""
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value).strip()]


def _clearance_resolver(clearance_codes: list[dict]) -> dict[str, str]:
    """Build a lookup mapping clearance names/codes to canonical clearance codes."""
    by_key: dict[str, str] = {}
    for row in clearance_codes:
        code = _norm(row.get("code"))
        if not code:
            continue
        by_key[code] = code
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        by_key[name.upper()] = code
        if ":" in name:
            prefix, suffix = name.split(":", 1)
            by_key[prefix.strip().upper()] = code
            by_key[suffix.strip().upper()] = code
    return by_key


def resolve_clearance_code(value, resolver: dict[str, str]) -> str | None:
    """Resolve a class/instructor clearance value to its canonical code."""
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.upper() in resolver:
        return resolver[raw.upper()]
    if ":" in raw:
        return resolver.get(raw.split(":", 1)[0].strip().upper())
    return None


def _clearance_for_tool_code(tool_code, clearance_codes: set[str]) -> str | None:
    """Return the clearance code a tool code provides, if any.

    Tool codes usually match a clearance code directly, but some tools add an
    instance suffix (e.g. tool code `3D1` for clearance code `3D`).
    """
    code = _norm(tool_code)
    if not code:
        return None
    if code in clearance_codes:
        return code
    canonical = code.rstrip("0123456789")
    if canonical in clearance_codes:
        return canonical
    return None


def build_instructor_clearances(  # pylint: disable=too-many-locals
    clearance_codes: list[dict], require_active: bool = True
) -> list[dict]:
    """Map instructors to the clearance codes they provide.

    Clearances are collected from both the classes linked to the instructor's
    Instructor Capabilities record and the record's Private Instruction field.
    """
    code_set = {_norm(c.get("code")) for c in clearance_codes if c.get("code")}
    code_by_id = {
        str(c["id"]): _norm(c.get("code"))
        for c in clearance_codes
        if c.get("code") and c.get("id") is not None
    }
    resolver = _clearance_resolver(clearance_codes)

    class_clearances: dict[str, set[str]] = {}
    for cls in airtable.get_all_class_templates(raw=False):
        resolved = {
            resolve_clearance_code(c, resolver) for c in _as_list(cls.clearances)
        }
        class_clearances[str(cls.class_id)] = {c for c in resolved if c}

    by_email: dict[str, dict] = {}
    for bio in airtable.get_all_instructor_capabilities_formatted():
        if require_active and not bio.get("active"):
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
        for cc_id in bio.get("private_instruction") or []:
            code = code_by_id.get(str(cc_id))
            if code:
                codes.add(code)
        for raw in _as_list(bio.get("private_instruction_codes")):
            code = resolve_clearance_code(raw, resolver)
            if code:
                codes.add(code)
        codes &= code_set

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


def _tool_codes_by_clearance(
    clearance_codes: set[str],
) -> dict[str, set[str]]:
    """Map each clearance code to the Airtable tool codes it covers."""
    tool_codes: defaultdict[str, set[str]] = defaultdict(set)
    for row in airtable.get_tools():
        fields = row.get("fields", {})
        raw_code = fields.get("Tool Code") or fields.get("Tool_Code")
        code = _clearance_for_tool_code(raw_code, clearance_codes)
        if code:
            tool_codes[code].add(_norm(raw_code))
    return dict(tool_codes)


def _merge_doc_states(
    docs: dict[str, list[dict]], lookup_codes: set[str], docs_by_code: dict
) -> None:
    """Add doc page states for tool codes, collapsing duplicate pages."""
    seen = set()
    for lookup_code in sorted(lookup_codes):
        report = docs_by_code.get(lookup_code) or {}
        for kind, _ in DOC_KINDS:
            for state in report.get(kind) or []:
                url = state.get("url")
                if url is not None:
                    key = (kind, url)
                    if key in seen:
                        continue
                    seen.add(key)
                docs[kind].append(state)


def build_docs_by_clearance(
    clearance_codes: list[dict], docs_by_code: dict
) -> dict[str, dict[str, list[dict]]]:
    """Map clearance codes to the wiki clearance/tutorial pages covering them.

    Only clearances that map to at least one Airtable tool (or that appear
    directly in the wiki report) are included.
    """
    code_set = {_norm(c.get("code")) for c in clearance_codes if c.get("code")}
    tool_codes = _tool_codes_by_clearance(code_set)

    result: dict[str, dict[str, list[dict]]] = {}
    for code in sorted(code_set):
        lookup_codes = set(tool_codes.get(code, ()))
        if code in docs_by_code:
            lookup_codes.add(code)
        if not lookup_codes:
            continue
        docs: dict[str, list[dict]] = {kind: [] for kind, _ in DOC_KINDS}
        _merge_doc_states(docs, lookup_codes, docs_by_code)
        result[code] = docs
    return result


def count_approvals_by_user(docs_by_code: dict) -> dict[str, int]:
    """Count the distinct wiki pages each BookStack user id has helped approve."""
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


def _bookstack_user_ids_by_email() -> dict[str, str]:
    """Map lower-cased BookStack user emails to their user IDs."""
    return {
        str(u.get("email") or "").strip().lower(): str(u.get("id"))
        for u in wiki.get_users() or []
        if u.get("email") and u.get("id") is not None
    }


def _discord_users() -> tuple[dict[str, str], dict[str, str]]:
    """Map Neon IDs and emails to associated Discord usernames."""
    by_neon_id: dict[str, str] = {}
    by_email: dict[str, str] = {}
    for member in neon.search_members_with_discord_association(
        fields=[neon.CustomField.DISCORD_USER, "Email 1"]
    ):
        discord_user = str(member.discord_user or "").strip()
        if not discord_user:
            continue
        neon_id = str(member.neon_id or "").strip()
        if neon_id:
            by_neon_id[neon_id] = discord_user
        email = str(member.email or "").strip().lower()
        if email:
            by_email[email] = discord_user
    return by_neon_id, by_email


def _first_name(name: str) -> str:
    parts = str(name or "").strip().split()
    return parts[0] if parts else "there"


def _approvals_url() -> str:
    base = get_config("bookstack/base_url", "https://wiki.protohaven.org")
    if not base or "${" in str(base):
        return DEFAULT_APPROVALS_URL
    return f"{str(base).rstrip('/')}/approvals"


class Commands:  # pylint: disable=too-few-public-methods
    """Commands for managing wiki documentation approvals"""

    @command(
        arg(
            "--filter",
            help="CSV of instructor emails or Neon IDs to restrict to",
            type=str,
            default=None,
        ),
        arg(
            "--only_pending",
            help="Only message instructors whose documentation needs approval or "
            "is missing",
            action=argparse.BooleanOptionalAction,
            default=False,
        ),
        arg(
            "--require_active",
            help="Only message active instructors (checkbox in Airtable)",
            action=argparse.BooleanOptionalAction,
            default=True,
        ),
    )
    def gen_instructor_approval_reminder(  # pylint: disable=too-many-locals
        self, args, _
    ):
        """Stage emails and Discord DMs to instructors summarizing the approval
        state of clearance and tool tutorial documentation for the clearances
        they provide, and encouraging them to approve pages on the wiki."""
        filt = (
            {f.strip().lower() for f in args.filter.split(",") if f.strip()}
            if args.filter
            else None
        )

        clearance_codes = airtable.get_clearance_codes()
        clearance_meta = {
            _norm(c.get("code")): c for c in clearance_codes if c.get("code")
        }
        instructors = build_instructor_clearances(
            clearance_codes, require_active=args.require_active
        )
        log.info(f"Loaded {len(instructors)} instructor(s) with clearances")

        docs_by_code = (wiki.get_tool_docs_summary() or {}).get("by_code") or {}
        docs_by_clearance = build_docs_by_clearance(clearance_codes, docs_by_code)
        approval_counts = count_approvals_by_user(docs_by_code)
        bookstack_ids = _bookstack_user_ids_by_email()
        discord_by_neon_id, discord_by_email = _discord_users()
        approvals_url = _approvals_url()

        msgs = []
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
            if args.only_pending and not needs_action:
                log.info(f"All documentation approved for {email}; skipping")
                continue

            bookstack_id = bookstack_ids.get(email)
            helped = approval_counts.get(bookstack_id, 0) if bookstack_id else 0
            tmpl_kwargs = {
                "name": inst["name"],
                "fname": _first_name(inst["name"]),
                "clearances": clearances,
                "helped": helped,
                "approvals_url": approvals_url,
            }
            num_instructors += 1
            msgs.append(
                Msg.tmpl(
                    "instructor_wiki_approvals_reminder",
                    target=email,
                    **tmpl_kwargs,
                )
            )
            discord_user = discord_by_neon_id.get(neon_id) or discord_by_email.get(
                email
            )
            if discord_user:
                msgs.append(
                    Msg.tmpl(
                        "instructor_wiki_approvals_reminder",
                        target=f"@{discord_user}",
                        **tmpl_kwargs,
                    )
                )

        log.info(f"Staged {len(msgs)} message(s) for {num_instructors} instructor(s)")
        print_yaml(msgs)
