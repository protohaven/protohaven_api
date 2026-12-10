#!/usr/bin/env python3
# pylint: skip-file
"""Resolve BookStack user emails to Neon account IDs via the API cache server.

This is step 2 of the BookStack OIDC migration. It does not call Neon directly;
it queries the standalone account cache server's /get endpoint.

Expected input is the TSV exported from the BookStack `users` table:

    id<TAB>email<TAB>existing_external_auth_id

For each row, the script prints a TSV row with the resolved Neon ID and status:

    id<TAB>email<TAB>neon_id<TAB>OK|MULTIPLE|MISSING|NO_EMAIL|ALREADY_SET

Use --sql to emit UPDATE statements for the rows that resolved to exactly one
Neon account instead of TSV.
"""

import argparse
import csv
import os
import sys

import requests


def _cache_url(value: str) -> str:
    """Return the cache server base URL without a trailing slash."""
    return value.rstrip("/")


def resolve_email(
    cache_url: str, email: str, cache_only: bool, timeout: float
) -> list[str]:
    """Return the Neon account IDs cached for an email address."""
    params = {"key": email}
    if cache_only:
        params["fetch_if_missing"] = "0"

    response = requests.get(
        f"{cache_url}/get",
        params=params,
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise RuntimeError(f"Unexpected cache server response: {data!r}")
    return sorted(str(neon_id) for neon_id in data)


def _sql_update(user_id: str, neon_id: str) -> str:
    """Return a guarded SQL UPDATE statement for one BookStack user."""
    return (
        f"UPDATE users SET external_auth_id = '{neon_id}' "
        f"WHERE id = {int(user_id)} "
        f"AND (external_auth_id IS NULL OR external_auth_id = '');"
    )


def main() -> int:
    """Run the resolver."""
    parser = argparse.ArgumentParser(
        description="Resolve BookStack user emails to Neon IDs via the cache server"
    )
    parser.add_argument(
        "input",
        help="TSV file exported from BookStack: id, email, existing_external_auth_id",
    )
    parser.add_argument(
        "--cache-url",
        default=os.environ.get("CACHE_SERVER_URL", "http://localhost:5001"),
        help="Base URL of the Protohaven account cache server",
    )
    parser.add_argument(
        "--cache-only",
        action="store_true",
        help="Disable cache-miss fetches to Neon on the cache server",
    )
    parser.add_argument(
        "--sql",
        action="store_true",
        help="Emit guarded UPDATE statements instead of TSV",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="HTTP timeout for cache server requests",
    )
    args = parser.parse_args()

    cache_url = _cache_url(args.cache_url)

    with open(args.input, newline="", encoding="utf8") as handle:
        reader = csv.reader(handle, delimiter="\t")
        for row in reader:
            if not row:
                continue

            user_id = row[0].strip()
            email = row[1].strip() if len(row) > 1 else ""
            existing = row[2].strip() if len(row) > 2 else ""

            if existing:
                if args.sql:
                    continue
                print(f"{user_id}\t{email}\t{existing}\tALREADY_SET")
                continue

            if not email:
                if args.sql:
                    continue
                print(f"{user_id}\t\t\tNO_EMAIL")
                continue

            try:
                neon_ids = resolve_email(
                    cache_url,
                    email,
                    cache_only=args.cache_only,
                    timeout=args.timeout,
                )
            except requests.RequestException as exc:
                print(f"ERROR resolving {email}: {exc}", file=sys.stderr)
                return 1

            if len(neon_ids) == 1:
                neon_id = neon_ids[0]
                if args.sql:
                    print(_sql_update(user_id, neon_id))
                else:
                    print(f"{user_id}\t{email}\t{neon_id}\tOK")
            elif len(neon_ids) > 1:
                if args.sql:
                    print(
                        f"-- MULTIPLE Neon IDs for user {user_id} ({email}): "
                        f"{', '.join(neon_ids)}",
                        file=sys.stderr,
                    )
                else:
                    print(f"{user_id}\t{email}\t{','.join(neon_ids)}\tMULTIPLE")
            else:
                if args.sql:
                    print(
                        f"-- MISSING Neon ID for user {user_id} ({email})",
                        file=sys.stderr,
                    )
                else:
                    print(f"{user_id}\t{email}\t\tMISSING")

    return 0


if __name__ == "__main__":
    sys.exit(main())
