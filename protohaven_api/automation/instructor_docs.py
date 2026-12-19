"""Report on wiki documentation state for an instructor's clearances.

Instructors provide clearances through the classes they teach and their
private instruction preferences. Each of those clearances should have a
clearance page and a tool tutorial on the wiki, each approved by the
configured number of approvers. This module resolves an instructor's
clearances and summarizes which of their documentation is missing,
duplicated, or still awaiting approval.
"""

import logging
import re

from protohaven_api.config import get_config
from protohaven_api.integrations import airtable, neon, wiki

log = logging.getLogger("automation.instructor_docs")

DEFAULT_WIKI_URL = "https://wiki.protohaven.org"
APPROVALS_PATH = "/approvals"

# Documentation categories in the BookStack tool docs report, paired with the
# label used when describing them to instructors.
DOC_KINDS = (
    ("clearance", "Clearance documentation"),
    ("tool_tutorial", "Tool tutorial"),
)

# Issue categories, in the order they're summarized to instructors.
MISSING = "missing"
DUPLICATE = "duplicate"
NEEDS_APPROVAL = "needs_approval"
ISSUE_CATEGORIES = (MISSING, DUPLICATE, NEEDS_APPROVAL)


def _csv_list(value) -> list[str]:
    """Return a list of trimmed values from a list or comma-separated string."""
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def _clearance_keys(value) -> set[str]:
    """Return normalized comparison keys for a clearance-like string.

    ``SBL: Sandblaster`` becomes ``{"sbl: sandblaster", "sbl", "sandblaster"}``
    so wiki tool codes, class clearance fields and clearance code tables all
    match regardless of which form they're stored in.
    """
    value = re.sub(r"\s+", " ", str(value or "")).strip().lower()
    if not value:
        return set()
    result = {value}
    if ":" in value:
        short, name = value.split(":", 1)
        result.add(short.strip())
        result.add(name.strip())
    return result


def clearance_code_lookup(clearance_codes: list[dict]) -> dict[str, str]:
    """Map normalized clearance names/codes to their canonical short codes."""
    lookup: dict[str, str] = {}
    for row in clearance_codes:
        code = str(row.get("code") or "").strip().upper()
        if not code:
            continue
        for key in _clearance_keys(row.get("name")) | _clearance_keys(code):
            lookup.setdefault(key, code)
    return lookup


def resolve_clearance(value, lookup: dict[str, str]) -> str | None:
    """Resolve a clearance name/code to its canonical short code."""
    return next((lookup[key] for key in _clearance_keys(value) if key in lookup), None)


def resolve_tool_clearance(
    tool_code: str, lookup: dict[str, str], code_set: set[str]
) -> str | None:
    """Map a wiki tool code (e.g. ``LS1``) to a known clearance code, or None.

    Clearance codes match the tool code minus its instance suffix, with the
    "full" clearance (``LS: Laser``) as a legacy fallback.
    """
    for candidate in (tool_code, str(tool_code or "").rstrip("1234567890")):
        code = resolve_clearance(candidate, lookup)
        if code:
            return code if code in code_set else None
    full_code = neon.resolve_clearance_code_full(tool_code)
    if full_code:
        code = full_code.split(":", 1)[0].strip().upper()
        if code in code_set:
            return code
    return None


def _merge_doc_states(docs: dict[str, list[dict]], report: dict) -> None:
    """Add doc page states from one wiki tool code report, collapsing dupes."""
    for kind, _ in DOC_KINDS:
        seen = {state.get("url") for state in docs[kind]}
        for state in report.get(kind) or []:
            url = state.get("url")
            if url is None or url not in seen:
                docs[kind].append(state)
                if url is not None:
                    seen.add(url)


def docs_by_clearance(
    clearance_codes: list[dict], docs_by_code: dict
) -> dict[str, dict[str, list[dict]]]:
    """Map clearance codes to the wiki pages documenting them.

    ``docs_by_code`` is the ``by_code`` section of the BookStack tool docs
    report, keyed by the tool codes tagged on each page. Several tool codes can
    cover the same clearance, so their pages are merged (and pages with the
    same URL counted once).
    """
    code_set = {
        str(c.get("code")).strip().upper() for c in clearance_codes if c.get("code")
    }
    lookup = clearance_code_lookup(clearance_codes)
    result: dict[str, dict[str, list[dict]]] = {}
    for tool_code, report in docs_by_code.items():
        code = resolve_tool_clearance(tool_code, lookup, code_set)
        if not code:
            continue
        docs = result.setdefault(code, {kind: [] for kind, _ in DOC_KINDS})
        _merge_doc_states(docs, report)
    return result


def _approvals_given(state: dict) -> int:
    """Count the approvals recorded for the page's latest revision."""
    latest = state.get("latest_revision")
    approvals = state.get("approvals") or {}
    if latest is None:
        return 0
    return len(approvals.get(str(latest)) or approvals.get(latest) or [])


def describe_doc_state(state: dict) -> tuple[str, str | None]:
    """Return the issue category and message for a wiki page's approval state.

    The category is None when the page needs no action from an instructor.
    """
    approved = state.get("approved_revision")
    latest = state.get("latest_revision")
    thresh = int(state.get("thresh") or 0)
    if approved == "all":
        return None, None
    if approved is not None and latest is not None and str(approved) == str(latest):
        return None, None
    if thresh <= 0:
        # Page isn't enrolled in approvals; nothing to approve.
        return None, None

    given = _approvals_given(state)
    needed = max(0, thresh - given)
    if approved is None:
        return (
            NEEDS_APPROVAL,
            f"not yet approved ({given} of {thresh} approvals given)",
        )
    return (
        NEEDS_APPROVAL,
        f"revision #{latest} needs {needed} more approval(s) "
        f"({given} of {thresh} given; revision #{approved} last approved)",
    )


def _doc_issues_for_clearance(
    code: str,
    name: str,
    docs: dict[str, list[dict]] | None,
    missing_urls: dict[str, str],
) -> list[dict]:
    """Describe the documentation issues for a single clearance."""
    issues = []
    for kind, label in DOC_KINDS:
        pages = (docs or {}).get(kind) or []
        if not pages:
            issues.append(
                {
                    "code": code,
                    "name": name,
                    "kind": kind,
                    "label": label,
                    "category": MISSING,
                    "message": f"no {label.lower()} found on the wiki",
                    "url": missing_urls.get(kind),
                }
            )
            continue
        if len(pages) > 1:
            issues.append(
                {
                    "code": code,
                    "name": name,
                    "kind": kind,
                    "label": label,
                    "category": DUPLICATE,
                    "message": f"expecting exactly 1 {label.lower()} page, "
                    f"found {len(pages)}",
                    "url": pages[0].get("url"),
                }
            )
            continue
        category, message = describe_doc_state(pages[0])
        if category is None:
            continue
        issues.append(
            {
                "code": code,
                "name": name,
                "kind": kind,
                "label": label,
                "category": category,
                "message": message,
                "url": pages[0].get("url"),
            }
        )
    return issues


def instructor_clearances(email: str, clearance_codes: list[dict]) -> set[str]:
    """Return the clearance codes provided by the instructor with the given email.

    Clearances come from the class templates listed on the instructor's
    Instructor Capabilities record as well as their private instruction
    preferences.
    """
    email = str(email or "").strip().lower()
    caps = next(
        (
            b
            for b in airtable.get_all_instructor_capabilities_formatted()
            if str(b.get("email") or "").strip().lower() == email
        ),
        None,
    )
    if caps is None:
        log.info(f"No instructor capabilities record found for {email}")
        return set()

    code_set = {
        str(c.get("code")).strip().upper() for c in clearance_codes if c.get("code")
    }
    lookup = clearance_code_lookup(clearance_codes)
    codes = set()
    class_ids = {str(cid) for cid in (caps.get("classes") or {}).keys()}
    if class_ids:
        for cls in airtable.get_all_class_templates(raw=False):
            if str(cls.class_id) not in class_ids:
                continue
            for raw in _csv_list(cls.clearances):
                code = resolve_tool_clearance(raw, lookup, code_set)
                if code:
                    codes.add(code)
    for field in ("private_instruction_codes", "private_instruction_names"):
        for raw in _csv_list(caps.get(field)):
            code = resolve_tool_clearance(raw, lookup, code_set)
            if code:
                codes.add(code)
    return codes


def _wiki_base_url() -> str:
    """Return the member-facing URL of the wiki, without a trailing slash."""
    url = str(get_config("bookstack/public_url") or "").strip()
    if not url.startswith("http"):
        # Unset (or unsubstituted) in this environment; fall back to the
        # public wiki rather than linking members at an internal address.
        return DEFAULT_WIKI_URL
    return url.rstrip("/")


def build_instructor_doc_state(email: str) -> dict:
    """Return the wiki documentation issues for an instructor's clearances."""
    clearance_codes = airtable.get_clearance_codes()
    clearance_meta = {
        str(c["code"]).strip().upper(): c for c in clearance_codes if c.get("code")
    }
    clearances = instructor_clearances(email, clearance_codes)
    report = wiki.get_tool_docs_summary() or {}
    docs = docs_by_clearance(clearance_codes, report.get("by_code") or {})
    missing_urls = {
        "clearance": report.get("clearance_not_found_url"),
        "tool_tutorial": report.get("tutorial_not_found_url"),
    }

    issues = []
    for code in sorted(clearances):
        name = str(clearance_meta.get(code, {}).get("name") or code)
        issues.extend(
            _doc_issues_for_clearance(code, name, docs.get(code), missing_urls)
        )

    counts = {category: 0 for category in ISSUE_CATEGORIES}
    for issue in issues:
        counts[issue["category"]] += 1

    base_url = _wiki_base_url()
    return {
        "email": str(email or "").strip().lower(),
        "clearances": sorted(clearances),
        "issues": issues,
        "counts": counts,
        "total_issues": len(issues),
        "approvals_url": f"{base_url}{APPROVALS_PATH}",
    }
