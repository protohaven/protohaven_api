# pylint: skip-file
"""Sync tool_code tags on BookStack clearance and tutorial pages.

This script applies the curated mapping in
``protohaven_api/data/tool_doc_mapping.yaml`` to the production BookStack wiki.
Each clearance page and tool tutorial page receives ``tool_code`` tags for the
Airtable tools it covers; non-``tool_code`` tags on the page are preserved.

Run from the repository root:

    ./venv/bin/python protohaven_api/scripts/sync_tool_docs.py --apply

Without ``--apply`` the script is a dry run and prints the changes that would
be made, plus tools that are missing a tutorial or missing from the mapping.
"""

import argparse
import logging
import sys
from pathlib import Path

import yaml

# Allow this script to be executed directly (rather than as a module) without
# requiring the repository root to already be on sys.path. This matches the
# other scripts in this directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from protohaven_api.config import get_config  # noqa: E402
from protohaven_api.integrations import airtable, wiki  # noqa: E402
from protohaven_api.integrations.data.connector import Connector  # noqa: E402
from protohaven_api.integrations.data.connector import (  # noqa: E402
    init as init_connector,
)
from protohaven_api.integrations.data.dev_connector import DevConnector  # noqa: E402

log = logging.getLogger("scripts.sync_tool_docs")

MAPPING_PATH = Path(__file__).resolve().parents[1] / "data" / "tool_doc_mapping.yaml"


def load_tool_doc_mapping(path=MAPPING_PATH):
    """Load and normalize the page ID -> tool code mapping YAML.

    Returns ``(clearance_pages, tutorial_pages)`` where each item is a dict
    keyed by BookStack page ID and valued by a sorted list of upper-cased
    Airtable tool codes.
    """
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    def normalize(pages):
        return {
            int(page_id): sorted({str(code).strip().upper() for code in codes})
            for page_id, codes in (pages or {}).items()
        }

    return (
        normalize(data.get("clearance_pages")),
        normalize(data.get("tutorial_pages")),
    )


def _invert(pages: dict[int, list[str]]) -> dict[str, set[int]]:
    """Invert a page ID -> [tool codes] mapping to tool code -> {page IDs}."""
    result: dict[str, set[int]] = {}
    for page_id, codes in pages.items():
        for code in codes:
            result.setdefault(code, set()).add(page_id)
    return result


def init_connector_for_environment():
    """Initialize the data connector based on the configured server mode."""
    server_mode = get_config("general/server_mode").lower()
    init_connector(Connector if server_mode == "prod" else DevConnector)
    log.info(f"Mode is {server_mode}")


def run(apply=False, filter_codes=None):
    """Sync the BookStack tool_code tags and return a report dict.

    Args:
        apply: When true, update pages through the BookStack REST API.
        filter_codes: Optional set of Airtable tool codes to limit updates to.
    """
    clearance_pages, tutorial_pages = load_tool_doc_mapping()

    if not apply:
        log.warning("==== --apply NOT SET, NO CHANGES WILL BE MADE ====")
    if filter_codes is not None:
        log.warning(f"Filtering to tool codes: {filter_codes}")

    tool_codes = set()
    for row in airtable.get_tools():
        code = row["fields"].get("Tool Code")
        if code:
            tool_codes.add(str(code).strip().upper())
    log.info(f"Resolved {len(tool_codes)} tool codes from Airtable")

    clearance_codes = {
        str(row["code"]).strip().upper()
        for row in airtable.get_clearance_codes()
        if row.get("code")
    }

    def clearance_for_tool(code):
        canonical = code.rstrip("0123456789")
        if canonical in clearance_codes:
            return canonical
        return code if code in clearance_codes else None

    def desired_updates(pages):
        updates = {}
        unknown = []
        for page_id, codes in pages.items():
            selected = []
            for code in codes:
                if filter_codes is not None and code not in filter_codes:
                    continue
                if code not in tool_codes:
                    unknown.append({"page_id": page_id, "tool_code": code})
                    continue
                selected.append(code)
            if selected:
                updates[page_id] = sorted(set(selected))
        return updates, unknown

    clearance_updates, unknown_clearance = desired_updates(clearance_pages)
    tutorial_updates, unknown_tutorial = desired_updates(tutorial_pages)
    unknown = sorted(
        unknown_clearance + unknown_tutorial,
        key=lambda d: (d["page_id"], d["tool_code"]),
    )

    changes = []
    for kind, updates in (
        ("clearance", clearance_updates),
        ("tutorial", tutorial_updates),
    ):
        for page_id, new_codes in sorted(updates.items()):
            old_tags = wiki.get_page_tags(page_id)
            old_codes = sorted(
                {
                    str(tag["value"]).strip().upper()
                    for tag in old_tags
                    if tag.get("name") == "tool_code" and tag.get("value")
                }
            )
            if old_codes == new_codes:
                continue

            change = {
                "kind": kind,
                "page_id": page_id,
                "old_tool_codes": old_codes,
                "new_tool_codes": new_codes,
            }
            changes.append(change)
            if apply:
                preserved_tags = [
                    tag for tag in old_tags if tag.get("name") != "tool_code"
                ]
                tool_tags = [{"name": "tool_code", "value": code} for code in new_codes]
                wiki.update_page_tags(page_id, preserved_tags + tool_tags)
                log.info(
                    "Updated %s page #%s: tool_code %s -> %s",
                    kind,
                    page_id,
                    old_codes,
                    new_codes,
                )

    clearance_by_tool = _invert(clearance_pages)
    tutorial_by_tool = _invert(tutorial_pages)
    relevant_tools = set(clearance_by_tool)
    if filter_codes is not None:
        relevant_tools &= filter_codes
    missing_tutorials = sorted(
        code
        for code in relevant_tools
        if code in tool_codes and code not in tutorial_by_tool
    )
    eligible_tool_codes = set(tool_codes)
    if filter_codes is not None:
        eligible_tool_codes &= filter_codes
    unmapped_tools = [
        {
            "tool_code": code,
            "clearance_code": clearance_for_tool(code),
        }
        for code in sorted(eligible_tool_codes)
        if clearance_for_tool(code) is not None and code not in clearance_by_tool
    ]

    log.info(
        "Found %d tag changes, %d unknown mapping entries, "
        "%d tools missing tutorials, %d tools with clearance missing docs mapping",
        len(changes),
        len(unknown),
        len(missing_tutorials),
        len(unmapped_tools),
    )
    return {
        "changes": changes,
        "unknown_tool_codes": unknown,
        "missing_tutorials": missing_tutorials,
        "unmapped_tools": unmapped_tools,
    }


def build_parser():
    """Build the command line argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Apply tool_code tags from the curated tool-doc mapping to BookStack"
        )
    )
    parser.add_argument(
        "--apply",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Apply changes to BookStack. Defaults to a dry run.",
    )
    parser.add_argument(
        "--filter",
        default=None,
        help="CSV of Airtable tool codes to constrain the sync to.",
    )
    return parser


def main(argv=None):
    """Run the tool doc sync script."""
    logging.basicConfig(level=get_config("general/log_level").upper())
    init_connector_for_environment()
    args = build_parser().parse_args(argv)
    filter_codes = None
    if args.filter is not None:
        filter_codes = {c.strip().upper() for c in args.filter.split(",") if c.strip()}
    report = run(apply=args.apply, filter_codes=filter_codes)
    print(yaml.safe_dump([report], sort_keys=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
