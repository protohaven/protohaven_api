"""Commands for keeping BookStack tool docs associated with Airtable tools"""

import argparse
import logging
from pathlib import Path

import yaml

from protohaven_api.commands.decorator import arg, command, print_yaml
from protohaven_api.integrations import airtable, wiki

log = logging.getLogger("cli.docs")

MAPPING_PATH = Path(__file__).resolve().parent.parent / "data" / "tool_doc_mapping.yaml"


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


class Commands:
    """Commands for importing Protohaven wiki docs into BookStack"""

    @command(
        arg(
            "--apply",
            help="If false, don't perform changes",
            action=argparse.BooleanOptionalAction,
            default=False,
        ),
        arg(
            "--filter",
            help="CSV of Airtable tool codes to constrain the import to",
            default=None,
        ),
    )
    def sync_tool_docs(self, args, pct):
        """Apply tool_code tags from the curated tool-doc mapping to BookStack.

        The mapping lives in ``protohaven_api/data/tool_doc_mapping.yaml`` and
        assigns one clearance page and (where available) one tool tutorial
        page to every tool that has an associated clearance in Airtable.

        Without ``--apply`` the command performs a dry run and prints the tag
        changes that would be made, plus any tools that are missing a tutorial.
        """
        pct.set_stages(3)
        clearance_pages, tutorial_pages = load_tool_doc_mapping()

        if not args.apply:
            log.warning("==== --apply NOT SET, NO CHANGES WILL BE MADE ====")

        filter_codes = None
        if args.filter is not None:
            filter_codes = {c.strip().upper() for c in args.filter.split(",") if c.strip()}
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

        pct[0] = 1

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
                if args.apply:
                    preserved_tags = [
                        tag for tag in old_tags if tag.get("name") != "tool_code"
                    ]
                    tool_tags = [
                        {"name": "tool_code", "value": code} for code in new_codes
                    ]
                    wiki.update_page_tags(page_id, preserved_tags + tool_tags)
                    log.info(
                        "Updated %s page #%s: tool_code %s -> %s",
                        kind,
                        page_id,
                        old_codes,
                        new_codes,
                    )

        pct[1] = 0.5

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

        pct[2] = 1
        log.info(
            "Found %d tag changes, %d unknown mapping entries, "
            "%d tools missing tutorials, %d tools with clearance missing docs mapping",
            len(changes),
            len(unknown),
            len(missing_tutorials),
            len(unmapped_tools),
        )
        print_yaml(
            [
                {
                    "changes": changes,
                    "unknown_tool_codes": unknown,
                    "missing_tutorials": missing_tutorials,
                    "unmapped_tools": unmapped_tools,
                }
            ]
        )
