# pylint: skip-file
"""Fetch all Airtable tables and their fields for each configured base.

This script is intended to be run from a production venv against the real
Airtable API, e.g.:

    cd /protohaven_api
    ./venv/bin/python protohaven_api/scripts/fetch_airtable_schema.py

It uses the same configuration and connector plumbing as the rest of
protohaven_api, so Airtable tokens are read from the normal environment/config.
"""

import argparse
import json
import sys
from pathlib import Path

# Allow this script to be executed directly (rather than as a module) without
# requiring the repository root to already be on sys.path. This is what makes
# it runnable from a prod venv with `./venv/bin/python protohaven_api/scripts/...`.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from protohaven_api.config import get_config  # noqa: E402
from protohaven_api.integrations.airtable_base import get_airtable_schema  # noqa: E402


def fetch_schemas(bases=None):
    """Return Airtable schema metadata for the requested configured bases.

    Args:
        bases: Optional iterable of base names to limit the fetch to. When
            omitted, every base under `airtable/data` is fetched.

    Returns:
        Dict keyed by base name. Each value contains the base id and the
        Airtable metadata `tables` list (which includes each table's fields).
    """
    configured = get_config("airtable/data") or {}
    selected = bases or sorted(configured)

    unknown = [name for name in selected if name not in configured]
    if unknown:
        raise ValueError(f"Unknown Airtable base(s): {', '.join(sorted(unknown))}")

    result = {}
    for base in selected:
        result[base] = {
            "base_id": configured[base].get("base_id"),
            **get_airtable_schema(base),
        }
    return result


def build_parser():
    """Build the command line argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Fetch and print table/field metadata for every configured Airtable base"
        )
    )
    parser.add_argument(
        "--base",
        action="append",
        default=None,
        help=(
            "Limit output to the named configured base. May be specified more than "
            "once. Defaults to all bases under airtable/data."
        ),
    )
    parser.add_argument(
        "--indent",
        type=int,
        default=2,
        help="Indentation width for JSON output (default: 2).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write JSON to this file instead of stdout.",
    )
    return parser


def main(argv=None):
    """Run the schema fetch script."""
    args = build_parser().parse_args(argv)
    schemas = fetch_schemas(args.base)
    content = json.dumps(schemas, indent=args.indent, sort_keys=True)

    if args.output:
        args.output.write_text(content, encoding="utf-8")
    else:
        print(content)
    return 0


if __name__ == "__main__":
    sys.exit(main())
