"""Backfill Instructor Capabilities Private Instruction from instructor logs.

This script scrapes the instructor log sheet and builds a mapping from
instructor email address to the clearances they have logged. By default the
mapping is written to a JSON file; pass ``--write`` to also apply it to the
Private Instruction field on each instructor's Airtable Capabilities record.
"""

import argparse
import datetime
import json
import logging
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from dateutil.parser import ParserError
from dateutil.relativedelta import relativedelta

# Allow this script to be executed directly (rather than as a module) without
# requiring the repository root to already be on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# pylint: disable=wrong-import-position
from protohaven_api.config import get_config, safe_parse_datetime, tznow  # noqa: E402
from protohaven_api.integrations import airtable, sheets  # noqa: E402
from protohaven_api.integrations.data.connector import (
    Connector,
)
from protohaven_api.integrations.data.connector import (  # noqa: E402
    init as init_connector,
)
from protohaven_api.integrations.data.dev_connector import DevConnector  # noqa: E402

log = logging.getLogger("scripts.backfill_private_instruction")

DEFAULT_OUTPUT = "private_instruction_backfill.json"
INSTRUCTOR_EMAIL_HDR = "Email Address"
NA_VALUES = {"", "n/a", "na"}


def _norm(value: Any) -> str:
    """Normalize strings for comparison."""
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _split_logged_values(value: Any) -> list[str]:
    """Split a Google Forms checkbox-style value into individual entries."""
    if value is None:
        return []
    if isinstance(value, list):
        raw_values = [str(v) for v in value]
    else:
        raw_values = re.split(r"[,;\n]", str(value))

    result = []
    for raw in raw_values:
        cleaned = raw.strip()
        if cleaned.lower() not in NA_VALUES:
            result.append(cleaned)
    return result


def _clearance_key_index(
    clearance_codes: Iterable[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Build a normalized-key index for looking up clearance code records."""
    index: dict[str, dict[str, Any]] = {}
    for clearance in clearance_codes:
        code = _norm(clearance.get("code"))
        name = _norm(clearance.get("name"))
        keys = {code, name}
        if ":" in name:
            short, label = name.split(":", 1)
            keys.add(short.strip())
            keys.add(label.strip())
            keys.add(f"{short.strip()}: {label.strip()}")
        for key in keys:
            if key and key not in index:
                index[key] = clearance
    return index


def _clearance_code_index(
    clearance_codes: Iterable[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Build an index of clearance codes by normalized short code."""
    result = {}
    for clearance in clearance_codes:
        code = _norm(clearance.get("code"))
        if code:
            result[code] = clearance
    return result


def _resolve_clearance(
    value: str,
    clearance_keys: dict[str, dict[str, Any]],
    clearance_codes: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Resolve a logged clearance value to a clearance code record, if possible."""
    normalized = _norm(value)
    if not normalized:
        return None

    if normalized in clearance_keys:
        return clearance_keys[normalized]

    result = None
    short = normalized
    if ":" in normalized:
        prefix, label = normalized.split(":", 1)
        # Tool log values look like "Tech Clearance - MAB: Maintenance (Basics)".
        short = re.split(r"[\s-]+", prefix.strip())[-1]
        if short in clearance_keys:
            result = clearance_keys[short]
        elif label.strip() in clearance_keys:
            result = clearance_keys[label.strip()]

    # Airtable tool codes sometimes carry a numeric suffix (e.g. SBL1 vs SBL).
    short = re.sub(r"\d+$", "", short).strip()
    if result is None and short in clearance_keys:
        result = clearance_keys[short]

    # Fall back to finding a known clearance code inside the logged value.
    if result is None:
        for code, clearance in clearance_codes.items():
            if re.search(rf"(?<![a-z0-9]){re.escape(code)}(?![a-z0-9])", normalized):
                result = clearance
                break

    return result


def _submission_timestamp(submission: dict[str, Any]) -> datetime.datetime | None:
    """Return the parsed submission timestamp, if present."""
    timestamp = submission.get("Timestamp")
    if isinstance(timestamp, datetime.datetime):
        return timestamp
    if not timestamp:
        return None
    try:
        return safe_parse_datetime(timestamp)
    except (ValueError, TypeError, OverflowError, ParserError):
        log.warning("Unable to parse instructor log timestamp: %s", timestamp)
        return None


def collect_instructor_clearances(
    cutoff: datetime.datetime,
    from_row: int,
    clearance_codes: Iterable[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Collect logged clearances for each instructor after ``cutoff``.

    Returns a mapping of normalized instructor email to a dict containing the
    matched clearance code IDs and any unmatched log values, plus a list of
    human-readable warnings.
    """
    clearance_keys = _clearance_key_index(clearance_codes)
    clearance_codes_by_code = _clearance_code_index(clearance_codes)
    instructors: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "clearance_ids": set(),
            "clearance_codes": set(),
            "unmatched": set(),
            "last_logged": None,
        }
    )
    warnings: list[str] = []

    for submission in sheets.get_instructor_submissions_raw(from_row):
        timestamp = _submission_timestamp(submission)
        if timestamp is None or timestamp < cutoff:
            continue

        email = _norm(submission.get(INSTRUCTOR_EMAIL_HDR))
        if not email:
            warnings.append(
                f"Skipping instructor log submission at {timestamp.isoformat()}; "
                "missing instructor email"
            )
            continue

        values = _split_logged_values(
            submission.get(sheets.CLEARANCE_HDR)
        ) + _split_logged_values(submission.get(sheets.TOOLS_HDR))
        if not values:
            continue

        instructor = instructors[email]
        for value in values:
            clearance = _resolve_clearance(
                value, clearance_keys, clearance_codes_by_code
            )
            if clearance:
                instructor["clearance_ids"].add(str(clearance["id"]))
                instructor["clearance_codes"].add(
                    str(clearance.get("code") or clearance.get("name") or value)
                )
            else:
                instructor["unmatched"].add(value)

        last_logged = instructor["last_logged"]
        if last_logged is None or timestamp > last_logged:
            instructor["last_logged"] = timestamp

    return dict(instructors), warnings


def _capabilities_by_email(
    capability_rows: Iterable[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Index Instructor Capabilities rows by normalized email address."""
    by_email: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    for row in capability_rows:
        fields = row.get("fields") or {}
        email = _norm(fields.get("Email"))
        if not email or email == "unknown":
            continue

        capability = {
            "id": str(row["id"]),
            "name": fields.get("Instructor"),
            "neon_id": fields.get("Neon ID"),
        }
        if email in by_email:
            warnings.append(
                f"Multiple Instructor Capabilities records for {email}; "
                f"using record {by_email[email]['id']}"
            )
            continue
        by_email[email] = capability
    return by_email, warnings


def build_mapping(
    cutoff: datetime.datetime,
    months: int,
    from_row: int,
    clearance_codes: Iterable[dict[str, Any]],
    capability_rows: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Build the instructor-to-clearance mapping and enrich it for writing."""
    instructors, warnings = collect_instructor_clearances(
        cutoff, from_row, clearance_codes
    )
    capabilities, capability_warnings = _capabilities_by_email(capability_rows)

    enriched: dict[str, dict[str, Any]] = {}
    errors: list[dict[str, str]] = []
    for email, logged in sorted(instructors.items()):
        capability = capabilities.get(email)
        enriched[email] = {
            "name": capability.get("name") if capability else None,
            "neon_id": capability.get("neon_id") if capability else None,
            "capabilities_record_id": capability.get("id") if capability else None,
            "clearances": sorted(logged["clearance_codes"]),
            "clearance_code_ids": sorted(logged["clearance_ids"]),
            "unmatched": sorted(logged["unmatched"]),
            "last_logged": (
                logged["last_logged"].isoformat() if logged["last_logged"] else None
            ),
        }
        if capability is None:
            errors.append(
                {
                    "instructor": email,
                    "error": "No Instructor Capabilities record found",
                }
            )

    return {
        "generated_at": tznow().isoformat(),
        "months": months,
        "instructors": enriched,
        "warnings": warnings + capability_warnings,
        "errors": errors,
    }


def apply_mapping(mapping: dict[str, Any]) -> tuple[int, int]:
    """Write the computed Private Instruction links to Airtable."""
    written = 0
    skipped = 0
    for email, instructor in mapping.get("instructors", {}).items():
        record_id = instructor.get("capabilities_record_id")
        clearance_ids = instructor.get("clearance_code_ids") or []
        if not record_id:
            log.warning("No capabilities record for %s; skipping", email)
            skipped += 1
            continue
        if not clearance_ids:
            log.warning("No matched clearances for %s; skipping", email)
            skipped += 1
            continue

        log.info(
            "Setting Private Instruction for %s (%s) to %s",
            email,
            record_id,
            clearance_ids,
        )
        airtable.set_instructor_private_instruction(record_id, clearance_ids)
        written += 1
    return written, skipped


def _init_connector() -> None:
    """Initialize the production or development DB connector."""
    server_mode = get_config("general/server_mode").lower()
    init_connector(Connector if server_mode == "prod" else DevConnector)


def build_parser() -> argparse.ArgumentParser:
    """Build the command line argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Scrape the instructor log sheet and build a mapping from instructor "
            "to logged clearances for the Private Instruction field"
        )
    )
    parser.add_argument(
        "--months",
        type=int,
        default=12,
        help="Number of months of instructor log history to scrape (default: 12).",
    )
    parser.add_argument(
        "--from-row",
        type=int,
        default=2,
        help="First instructor log sheet row to fetch (default: 2).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(DEFAULT_OUTPUT),
        help=f"File to write the mapping to (default: {DEFAULT_OUTPUT}).",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Apply the mapping to the Private Instruction field in Airtable.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the backfill script."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=get_config("general/log_level").upper())
    _init_connector()

    now = tznow()
    cutoff = now - relativedelta(months=args.months)
    log.info(
        "Scraping instructor log sheet since %s starting at row %s",
        cutoff,
        args.from_row,
    )

    clearance_codes = airtable.get_clearance_codes()
    capability_rows = airtable.get_all_records("class_automation", "capabilities")
    mapping = build_mapping(
        cutoff, args.months, args.from_row, clearance_codes, capability_rows
    )

    args.output.write_text(
        json.dumps(mapping, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    log.info("Wrote mapping to %s", args.output)

    if args.write:
        written, skipped = apply_mapping(mapping)
        log.info("Updated %d instructors; skipped %d", written, skipped)
    else:
        log.warning("--write not set; Airtable was not updated")

    return 0


if __name__ == "__main__":
    sys.exit(main())
