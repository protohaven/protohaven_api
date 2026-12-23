"""Neon CRM integration methods"""  # pylint: disable=too-many-lines

import datetime
import itertools
import json
import logging
import re
import tarfile
import tempfile
import threading
from dataclasses import dataclass
from functools import lru_cache
from os.path import getsize
from pathlib import Path
from typing import Any, Iterable

import rapidfuzz

from protohaven_api.config import get_config, tznow
from protohaven_api.integrations import neon_base
from protohaven_api.integrations.data.connector import (
    get as get_connector,  # pylint: disable=import-outside-toplevel
)
from protohaven_api.integrations.data.neon import CustomField
from protohaven_api.integrations.data.warm_cache import WarmDict
from protohaven_api.integrations.models import (
    ClearanceCodeFull,
    ClearanceCodeShort,
    Member,
    NeonID,
    ToolCode,
)

log = logging.getLogger("integrations.neon")

# Characters that are valid in an email address per
# https://ladedu.com/valid-characters-for-email-addresses-the-complete-list/
# Neon's email search returns a 500 when forbidden characters are included,
# so reject those lookups before making a request.
_EMAIL_FORBIDDEN_CHAR_RE = re.compile(r"[^A-Za-z0-9.!#$%&'*+/=?^_`{|}~@-]")


def resolve_clearance_code_full(
    t: ToolCode | ClearanceCodeShort,
) -> ClearanceCodeFull | None:
    """Resolves a tool or clearance code to the full clearance code,
    or None if the tool has no clearance code.

    Clearance codes always match the code for the tool,
    minus the integer suffix that indicates the instance of the tool.

    e.g.:

        "FRG2" -> "FRG: Forge"
        "WGR" -> "WGR: Tungsten Grinder"

    Note that there is a "legacy" fallback if e.g. a clearance
    exists such as "FRG2: Forge 2".
    """
    canonical = t.rstrip("1234567890").upper()
    legacy = t.upper()
    return (
        _clearance_code_map().get(canonical)
        or _clearance_code_map().get(legacy)
        or None
    )


@lru_cache(maxsize=1)
def _clearance_code_map() -> dict[ClearanceCodeShort, ClearanceCodeFull]:
    return {c.short: c.full for c in fetch_clearance_codes()}


@dataclass
class ClearanceCodeData:
    """Data from Neon custom field fetch"""

    id: int
    short: ClearanceCodeShort
    full: ClearanceCodeFull


@lru_cache(maxsize=1)
def fetch_clearance_codes() -> list[ClearanceCodeData]:
    """Fetch all the possible clearance codes that can be used in Neon"""
    rep = neon_base.get("api_key1", f"/customFields/{CustomField.CLEARANCES}")
    result = []
    for c in rep["optionValues"]:
        code, _ = c["name"].split(":")
        result.append(
            ClearanceCodeData(id=c["id"], full=c["name"], short=code.strip().upper())
        )
    return result


def create_zero_cost_membership(account_id, start, end, level=None, term=None):
    """Creates a $0 membership attached to a neon account"""
    return neon_base.post(
        "api_key2",
        "/memberships",
        {
            "accountId": account_id,
            "membershipLevel": level or {"id": 1, "name": "General Membership"},
            "membershipTerm": term or {"id": 1, "name": "General - $115/mo (Join)"},
            "termStartDate": start.strftime("%Y-%m-%d"),
            "termEndDate": end.strftime("%Y-%m-%d"),
            "termUnit": "MONTH",
            "transactionDate": tznow().strftime("%Y-%m-%d"),
            "autoRenewal": False,
            "enrollType": "JOIN",
            "fee": 0,
            "totalCharge": 0,  # Zero fees are normally not auto-deferred on prod; allows us to test
            "status": "SUCCEEDED",
        },
    )


def set_membership_date_range(membership_id, start, end):
    """Sets the termStartDate of the membership with id `membership_id`."""
    return neon_base.patch(
        "api_key2",
        f"/memberships/{membership_id}",
        {
            "termStartDate": start.strftime("%Y-%m-%d"),
            "termEndDate": end.strftime("%Y-%m-%d"),
        },
    )


def set_interest(account_id, interest: str):
    """Assign interest to user custom field"""
    return neon_base.set_custom_fields(account_id, (CustomField.INTEREST, interest))


def set_discord_user(account_id, discord_user: str):
    """Sets the discord user used by this user"""
    return neon_base.set_custom_fields(
        account_id, (CustomField.DISCORD_USER, discord_user)
    )


def set_booked_user_id(account_id, booked_id: str):
    """Sets the Booked Scheduler ID for this user"""
    return neon_base.set_custom_fields(
        account_id, (CustomField.BOOKED_USER_ID, booked_id)
    )


def set_sign_in_recommendations(account_id, value):
    """Sets the Sign In Recommendations custom field for an account."""
    return neon_base.set_custom_fields(
        account_id, (CustomField.SIGN_IN_RECOMMENDATIONS, value)
    )


def _cache_server_set_sign_in_recommendations(email, neon_id, value):
    """Best-effort cache server update for sign-in recommendation state."""
    try:
        get_connector().cache_server_request(
            "/set_sign_in_recommendations",
            {"key": email, "neon_id": str(neon_id), "value": value},
        )
    except Exception as exc:  # pylint: disable=broad-exception-caught
        log.warning(
            "Failed to update cache server sign-in recommendation state: %s", exc
        )


def cache_sign_in_recommendations(email, neon_id, value):
    """Update the locally cached Sign In Recommendations field.

    This keeps sign-in recommendation suppression fast even when the Neon
    cache server is disabled (single-process dev/QA). When the cache server
    is enabled, the update is sent there asynchronously and best-effort so
    subsequent ``cached_get`` calls see the new value without waiting for a
    full cache refresh or blocking the sign-in flow.
    """
    if not get_config("cache_server/enabled", False, as_bool=True):
        accounts = cache.get(email, {}, fetch_if_missing=False) or {}
        member = accounts.get(str(neon_id))
        if member is None:
            for key, candidate in accounts.items():
                if str(key) == str(neon_id):
                    member = candidate
                    break
        if member is None:
            return
        member.set_sign_in_recommendations(value)
        cache[email] = accounts
        return

    threading.Thread(
        target=_cache_server_set_sign_in_recommendations,
        daemon=True,
        args=(email, str(neon_id), value),
    ).start()


def set_clearances(account_id, code_ids, is_company=None):
    """Sets all clearances for a specific user - company or individual"""
    return neon_base.set_custom_fields(
        account_id,
        (CustomField.CLEARANCES, [{"id": i} for i in code_ids]),
        is_company=is_company,
    )


def fetch_search_fields():
    """Fetches possible search fields for member search"""
    content = neon_base.get("api_key2", "/accounts/search/searchFields")
    assert isinstance(content, list)
    return content


def fetch_output_fields():
    """Fetches possible output fields for member search"""
    content = neon_base.get("api_key2", "/accounts/search/outputFields")
    assert isinstance(content, dict)
    return content


def search_active_members(
    fields: list[str | int],
    fetch_memberships=False,
    also_fetch=False,
) -> Iterable[Member]:
    """Lookup all accounts with active memberships"""
    yield from _search_members_internal(
        [
            ("Account Current Membership Status", "EQUAL", "Active"),
        ],
        fields,
        fetch_memberships=fetch_memberships,
        also_fetch=also_fetch,
    )


def search_all_members(
    fields: list[str | int], fetch_memberships=False, also_fetch=False
) -> Iterable[Member]:
    """Lookup all accounts"""
    yield from _search_members_internal(
        [
            ("Account ID", "NOT_EQUAL", 1),  # There is no account #1
        ],
        fields,
        fetch_memberships=fetch_memberships,
        also_fetch=also_fetch,
    )


def make_tarfile(output_filename: str, source_dir: str):
    """https://stackoverflow.com/a/17081026"""
    with tarfile.open(output_filename, "w:gz") as tar:
        tar.add(source_dir, arcname="")


def accounts_backup(
    output_filename: str,
    limit: int | None = None,
) -> int:
    """Iterate through account information on Neon CRM and write it
    into a gzipped tar file. Returns number of bytes of the archive.

    Args:
        output_filename: Destination archive path.
        limit: Optional maximum number of accounts to include. This is
            useful for QA runs so we do not back up the full production
            Neon account list.
    """
    members = search_all_members(fields=[], also_fetch=True, fetch_memberships=True)
    if limit is not None:
        members = itertools.islice(members, limit)

    with tempfile.TemporaryDirectory() as d:
        results = []
        for m in members:
            results.append({**m.neon_raw_data, "memberships": m.neon_membership_data})
        with open(Path(d) / "accounts.json", "w", encoding="utf8") as f:
            f.write(json.dumps(results))
        make_tarfile(output_filename, str(d))
    return getsize(output_filename)


MEMBER_SEARCH_OUTPUT_FIELDS: list[str | int] = [
    "Household ID",
    "Company ID",
    "First Name",
    "Preferred Name",
    "Last Name",
    "Account Current Membership Status",
    "Membership Level",
    "Membership Term",
    CustomField.PRONOUNS,
    CustomField.CLEARANCES,
    CustomField.DISCORD_USER,
    CustomField.WAIVER_ACCEPTED,
    CustomField.MEMBER_AGREEMENT_ACCEPTED,
    CustomField.ANNOUNCEMENTS_ACKNOWLEDGED,
    CustomField.API_SERVER_ROLE,
    CustomField.NOTIFY_BOARD_AND_STAFF,
    CustomField.NFC_TOKEN_IDS,
    CustomField.SIGN_IN_RECOMMENDATIONS,
]


def _search_members_internal(
    params: list,
    fields=None,
    also_fetch=False,
    fetch_memberships=False,
    merge_bios=None,
) -> Iterable[Member]:
    """Lookup a user by their email; note that emails aren't unique so we may
    return multiple results."""

    if merge_bios:
        merge_bios = {
            row["fields"]["Email"].strip().lower(): row
            for row in merge_bios
            if "Email" in row["fields"]
        }

    for acct in neon_base.paginated_search(
        params,
        [
            "Account ID",
            *(fields if fields is not None else MEMBER_SEARCH_OUTPUT_FIELDS),
        ],
    ):
        m = Member.from_neon_search(acct)
        if (callable(also_fetch) and also_fetch(m)) or (
            isinstance(also_fetch, bool) and also_fetch
        ):
            m.neon_raw_data = neon_base.fetch_account(m.neon_id, raw=True)

        if (callable(fetch_memberships) and fetch_memberships(m)) or (
            isinstance(fetch_memberships, bool) and fetch_memberships
        ):
            m.set_membership_data(
                neon_base.fetch_memberships_internal_do_not_call_directly(m.neon_id)
            )
        if merge_bios:
            m.set_bio_data(merge_bios.get(m.email))
        yield m


def search_members_by_email(
    email, operator="EQUAL", fields=None, also_fetch=False, fetch_memberships=False
) -> Iterable[Member]:
    """Lookup a user by their email; note that emails aren't unique so we may
    return multiple results."""
    assert isinstance(operator, str)
    yield from _search_members_internal(
        [("Email", operator, email)],
        fields,
        fetch_memberships=fetch_memberships,
        also_fetch=also_fetch,
    )


def search_member_by_neon_id(neon_id, fields=None) -> Member:
    """Lookup a user by their neon ID; returns a single entry.
    Use this for fetching search fields that would otherwise be expensive, e.g.
    membership term"""
    result = list(
        _search_members_internal(
            [("Account ID", "EQUAL", neon_id)],
            fields,
            fetch_memberships=False,
            also_fetch=False,
        )
    )
    return None if not result else result[0]


def search_members_by_name(  # pylint: disable=too-many-arguments
    fname,
    lname,
    operator="EQUAL",
    fields=None,
    fetch_memberships=False,
    also_fetch=False,
) -> Iterable[Member]:
    """Lookup a user by their email; note that emails aren't unique so we may
    return multiple results."""
    yield from _search_members_internal(
        [("First Name", operator, fname), ("Last Name", operator, lname)],
        fields,
        fetch_memberships=fetch_memberships,
        also_fetch=also_fetch,
    )


def search_members_with_role(
    role,
    fields=None,
    fetch_memberships=False,
    merge_bios=None,
    also_fetch=False,
) -> Iterable[Member]:
    """Fetch all members with a specific assigned role (e.g. all shop techs)"""
    yield from _search_members_internal(
        [(str(CustomField.API_SERVER_ROLE), "CONTAIN", role["id"])],
        fields,
        fetch_memberships=fetch_memberships,
        merge_bios=merge_bios,
        also_fetch=also_fetch,
    )


def search_new_members_needing_setup(
    max_days_ago, fields=None, fetch_memberships=False, also_fetch=False
) -> Iterable[Member]:
    """Fetch all members in need of automated setup; this includes
    all paying members past the start of the Onboarding V2 plan
    that haven't yet had automation applied to them."""
    enroll_date = (tznow() - datetime.timedelta(days=max_days_ago)).strftime("%Y-%m-%d")
    yield from _search_members_internal(
        [
            (str(CustomField.ACCOUNT_AUTOMATION_RAN), "BLANK", None),
            ("First Membership Enrollment Date", "GREATER_THAN", enroll_date),
            ("Membership Cost", "GREATER_THAN", 10),
        ],
        fields,
        fetch_memberships=fetch_memberships,
        also_fetch=also_fetch,
    )


def search_members_with_discord_association(
    fields=None, fetch_memberships=False
) -> Iterable[Member]:
    """Lookup all accounts with discord users associated"""
    yield from _search_members_internal(
        [(str(CustomField.DISCORD_USER), "NOT_BLANK", None)], fields, fetch_memberships
    )


def search_members_with_discord_id(
    discord_id, fields=None, fetch_memberships=False
) -> Iterable[Member]:
    """Fetch all members with a specific Discord ID"""
    yield from _search_members_internal(
        [(str(CustomField.DISCORD_USER), "EQUAL", discord_id)],
        fields,
        fetch_memberships,
    )


def create_member(name: str, email: str, last_name: str | None = None) -> NeonID:
    """Create a new member in Neon with the given name and email.

    If `last_name` is supplied, `name` is used verbatim as the first name.
    Otherwise the final whitespace-separated token in `name` becomes the last name.
    """
    if not name or not email:
        raise RuntimeError("Name and email are required")

    # Check if member already exists
    existing = list(search_members_by_email(email))
    if existing:
        return existing[0].neon_id

    if last_name is not None:
        first_name = name.strip()
    else:
        # Parse name into first and last
        name_parts = name.strip().split()
        if len(name_parts) < 2:
            first_name = name
            last_name = ""
        else:
            first_name = " ".join(name_parts[:-1])
            last_name = name_parts[-1]

    # Create the account
    account_data = {
        "individualAccount": {
            "primaryContact": {
                "firstName": first_name,
                "lastName": last_name,
                "email1": email,
            }
        }
    }

    try:
        result = neon_base.post("api_key2", "/accounts", account_data)
        # The API returns the created account data
        # We need to fetch it to get the full Member object
        account_id = result.get("id")
        if not account_id:
            raise RuntimeError(f"Failed to create account: {result}")
        return account_id
    except Exception as e:
        log.error(f"Failed to create member {name} ({email}): {e}")
        raise


def delete_account_unsafe(account_id):
    """Delete a Neon account.

    This is intended for QA-created mock accounts. Neon may not support
    account deletion for all account types; failures must be escalated for
    manual cleanup.
    """
    return neon_base.delete("api_key2", f"/accounts/{account_id}")


def patch_member_role(neon_id: NeonID, role, enabled: bool):
    """Enables or disables a specific role for a user with the given `email`"""
    mem = neon_base.fetch_account(neon_id)
    roles = {v["id"]: v["name"] for v in (mem.roles or [])}
    if enabled:
        roles[role["id"]] = role["name"]
    elif role["id"] in roles:
        del roles[role["id"]]
    return neon_base.set_custom_fields(
        mem.neon_id,
        (CustomField.API_SERVER_ROLE, [{"id": k, "name": v} for k, v in roles.items()]),
    )


def set_tech_custom_fields(  # pylint: disable=too-many-arguments
    account_id: NeonID,
    shop_tech_shift: list | str = None,
    shop_tech_first_day: str = None,
    shop_tech_last_day: str = None,
    area_lead: str = None,
    interest: str = None,
    expertise: str = None,
):
    """Sets custom fields on a shop tech Neon account"""
    if isinstance(shop_tech_shift, list):
        shop_tech_shift = " ".join(shop_tech_shift)

    cf = [
        (CustomField.SHOP_TECH_SHIFT, shop_tech_shift),
        (CustomField.SHOP_TECH_FIRST_DAY, shop_tech_first_day),
        (CustomField.SHOP_TECH_LAST_DAY, shop_tech_last_day),
        (CustomField.AREA_LEAD, area_lead),
        (CustomField.INTEREST, interest),
        (CustomField.EXPERTISE, expertise),
    ]
    return neon_base.set_custom_fields(account_id, *[v for v in cf if v[1] is not None])


def set_waiver_status(account_id, new_status):
    """Overwrites existing waiver status information on an account"""
    return neon_base.set_custom_fields(
        account_id, (CustomField.WAIVER_ACCEPTED, new_status)
    )


def set_member_agreement_status(account_id, new_status):
    """Overwrites existing member agreement status information on an account"""
    return neon_base.set_custom_fields(
        account_id, (CustomField.MEMBER_AGREEMENT_ACCEPTED, new_status)
    )


def update_announcement_status(account_id, now=None):
    """Updates announcement acknowledgement"""
    if now is None:
        now = tznow()
    return neon_base.set_custom_fields(
        account_id, (CustomField.ANNOUNCEMENTS_ACKNOWLEDGED, now.strftime("%Y-%m-%d"))
    )


def update_account_automation_run_status(account_id, status: str, now=None):
    """Updates automation ran timestamp"""
    return neon_base.set_custom_fields(
        account_id,
        (
            CustomField.ACCOUNT_AUTOMATION_RAN,
            status + " " + (now or tznow()).strftime("%Y-%m-%d"),
        ),
    )


# Sign-ins need to be speedy; if it takes more than half a second, folks will
# disengage.
class AccountCache(WarmDict):
    """Prefetches account information for faster lookup.
    Lookups are case-insensitive (to match email spec)"""

    NAME = "neon_accounts"
    REFRESH_PD_SEC = datetime.timedelta(hours=24).total_seconds()
    RETRY_PD_SEC = datetime.timedelta(minutes=5).total_seconds()
    FIELDS = [
        *MEMBER_SEARCH_OUTPUT_FIELDS,
        "Email 1",
        "Membership Level",
        CustomField.ACCOUNT_AUTOMATION_RAN,
        CustomField.BOOKED_USER_ID,
        CustomField.INCOME_BASED_RATE,
    ]

    def __init__(self):
        super().__init__()
        self.by_booked_id = {}  # 1:1 mapping of user IDs in booked to users in Neon
        self.by_discord_user = {}  # Discord username -> dict of Neon accounts
        self.by_neon_id = {}  # Neon ID -> Member, cache-only lookup
        self.fuzzy = {}

    def _value_has_active_membership(self, v):
        for a in v.values():
            if a.account_current_membership_status == "Active":
                return True
        return False

    def _handle_inactive_or_notfound(self, k, v):
        if not v or not self._value_has_active_membership(v):
            if _EMAIL_FORBIDDEN_CHAR_RE.search(str(k)):
                # Neon's email search returns a 500 when the search value
                # contains characters that are invalid in email addresses.
                # Treat it as a cache miss instead of making a request that
                # is guaranteed to fail.
                log.warning(
                    "Skipping Neon search for invalid email key: %r",
                    k,
                )
                return v
            aa = list(
                search_members_by_email(k, fields=self.FIELDS, fetch_memberships=False)
            )
            if len(aa) > 0:
                log.info(f"cache miss on '{k}' returned results: {aa}")
                return {a.neon_id: a for a in aa}
        return v

    def get(self, k, default=None, fetch_if_missing=True):
        """Attempt to lookup from cache, but verify directly with Neon if
        the returned account is inactive or missing"""
        if fetch_if_missing:
            return self._handle_inactive_or_notfound(
                str(k), super().get(str(k).lower().strip(), default)
            )
        return super().get(str(k).lower().strip(), default)

    def __setitem__(self, k, v):
        return super().__setitem__(str(k).lower(), v)

    def __getitem__(self, k):
        """__getitem__ is patched to call out to Neon in the event of a cache
        miss which would normally raise a KeyError"""
        k = str(k)
        try:
            return self._handle_inactive_or_notfound(
                k, super().__getitem__(str(k).lower())
            )
        except KeyError as err:
            v = self._handle_inactive_or_notfound(k, None)
            if not v:
                raise KeyError("Cache miss failover returned no result") from err
            return v

    def update(self, a: Member):
        """Updates cache based on an account dictionary object"""
        d = super().get(a.email, {})  # Don't trigger cache miss
        d[a.neon_id] = a
        self[a.email] = d
        self.fuzzy[a.email] = rapidfuzz.utils.default_process(
            f"{a.fname} {a.lname} {a.email}"
        )
        self.by_neon_id[str(a.neon_id)] = a
        if a.booked_id:
            self.by_booked_id[a.booked_id] = a

        discord_user = getattr(a, "discord_user", None)
        if isinstance(discord_user, str) and discord_user.strip():
            key = discord_user.strip().lower()
            discord_accounts = self.by_discord_user.get(key, {})
            discord_accounts[a.neon_id] = a
            self.by_discord_user[key] = discord_accounts

    def refresh(self):
        """Refresh values; called every REFRESH_PD"""
        self.log.info("Beginning AccountCache refresh")
        n = 0
        for a in search_all_members(self.FIELDS, fetch_memberships=False):
            self.update(a)
            n += 1
            if n % 100 == 0:
                self.log.info(n)

        self.log.info(
            f"Fetched {n} total accounts / {len(self.by_booked_id.keys())} total mapped "
            f"booked IDs; next refresh in {self.REFRESH_PD_SEC} seconds"
        )

    def neon_id_from_booked_id(self, booked_id: int) -> str:
        """Fetches the Neon ID associated with a Booked user ID"""
        return self.by_booked_id[booked_id].neon_id

    def get_by_neon_id(self, neon_id: str) -> Member | None:
        """Return a cached member by Neon ID, or None on cache miss.

        This is intentionally cache-only: it does not fall back to the Neon
        API. Callers that need API fallback should use the email cache path.
        """
        with self.mu:
            return self.by_neon_id.get(str(neon_id))

    def get_by_discord_user(self, discord_user: str) -> dict[str, Member]:
        """Fetches Neon accounts associated with a Discord username"""
        with self.mu:
            return self.by_discord_user.get(str(discord_user).strip().lower(), {})

    def _find_best_match_internal(self, search_string, top_n, score_cutoff):
        """Find and return the top_n best matches to the key in `self` based on a search string."""
        # Could probably use a priority queue / heap here for faster lookups, but we only have
        # ~1000 or so records to sort through anyways.
        # Not worth the optimization.

        for m in rapidfuzz.process.extract(
            rapidfuzz.utils.default_process(search_string),
            self.fuzzy,
            scorer=rapidfuzz.fuzz.WRatio,
            score_cutoff=score_cutoff,
            limit=top_n,
        ):
            yield m[2]

    def _match_candidates(self):
        """Index cached accounts by the text they can be searched on.

        Returns `(candidates, names)`: `candidates` holds an
        `(email, processed_text, is_email)` triple per searchable field, so an
        account with both a name and an email appears twice; `names` maps email
        to name.
        """
        with self.mu:
            emails = list(self.fuzzy.keys())
        names: dict[str, str | None] = {}
        candidates: list[tuple[str, str, bool]] = []
        for email in emails:
            name = account_display_name(super().get(email) or {}) or None
            names[email] = name
            for text, is_email in ((email, True), (name, False)):
                processed = rapidfuzz.utils.default_process(text or "")
                if processed:
                    candidates.append((email, processed, is_email))
        return candidates, names

    def find_account_matches(
        self, search_string: str, top_n: int = 5, score_cutoff: int = 80
    ) -> list[dict[str, Any]]:
        """Fuzzy-match a search string against cached account names and emails.

        Used to vet (and correct) the student emails/names entered in the
        instructor log form. Returns dicts of `{"email", "name", "score"}`,
        best match first.
        """
        needle = rapidfuzz.utils.default_process(search_string or "")
        if not needle:
            return []
        candidates, names = self._match_candidates()
        best: dict[str, float] = {}
        for email, text, is_email in candidates:
            # Emails are compared as whole strings so that a typo is corrected
            # but unrelated addresses aren't suggested; names are scored with
            # WRatio so part of a name ("Eve") finds the whole account
            # ("Eve Johnson") while the instructor is still typing.
            score = (
                rapidfuzz.fuzz.ratio(needle, text)
                if is_email
                else rapidfuzz.fuzz.WRatio(needle, text)
            )
            if score >= score_cutoff and score > best.get(email, -1):
                best[email] = score
        return [
            {"email": email, "name": names.get(email), "score": round(score)}
            for email, score in sorted(best.items(), key=lambda kv: -kv[1])[:top_n]
        ]

    def find_best_match(self, search_string, top_n=10, score_cutoff=65):
        """Deduplicates find_best_match_internal"""
        result = set()
        search_string = re.sub(
            " +", " ", search_string
        )  # Fix multiple whitespace to prevent splitting issues
        if len(self.fuzzy) == 0:
            sp = search_string.split(" ")
            if len(sp) >= 2 and sp[0] and sp[1]:
                yield from search_members_by_name(sp[0], sp[1], fields=self.FIELDS)
        for m in self._find_best_match_internal(search_string, 2 * top_n, score_cutoff):
            if m in result:  # prevent duplicates
                continue
            result.add(m)
            # Avoid cache misses on lookup
            yield from (super().get(m) or {}).values()
            if len(result) >= top_n:
                break


cache = AccountCache()


def cached_find_best_match(
    search_string: str, top_n: int = 10, score_cutoff: int = 65
) -> list[Member]:
    """Query the cache server for best member matches by name/email.

    Falls back to local neon.cache if cache_server is not enabled in config.

    Args:
        search_string: The search string to fuzzy-match against member names/emails
        top_n: Maximum number of results to return
        score_cutoff: Minimum fuzzy match score (0-100)

    Returns:
        List of Member objects matching the search
    """
    if not get_config("cache_server/enabled", False, as_bool=True):
        return list(cache.find_best_match(search_string, top_n, score_cutoff))

    data = get_connector().cache_server_request(
        "/find_best_match",
        {
            "search": search_string,
            "top_n": top_n,
            "score_cutoff": score_cutoff,
        },
    )
    return [Member(**m) for m in data]


def cached_find_account_matches(
    search_string: str, top_n: int = 5, score_cutoff: int = 80
) -> list[dict[str, Any]]:
    """Suggest cached Neon accounts matching a name or (mistyped) email.

    Falls back to local neon.cache if cache_server is not enabled in config.
    """
    if not get_config("cache_server/enabled", False, as_bool=True):
        return cache.find_account_matches(
            search_string, top_n=top_n, score_cutoff=score_cutoff
        )

    data = get_connector().cache_server_request(
        "/find_account_matches",
        {
            "search": search_string,
            "top_n": top_n,
            "score_cutoff": score_cutoff,
        },
    )
    return list(data or [])


def cached_neon_id_from_booked_id(booked_id: int) -> str:
    """Query the cache server for the Neon ID associated with a Booked user ID.

    Falls back to local neon.cache if cache_server is not enabled in config.

    Args:
        booked_id: The Booked scheduler user ID

    Returns:
        The corresponding Neon account ID string
    """
    if not get_config("cache_server/enabled", False, as_bool=True):
        return cache.neon_id_from_booked_id(booked_id)

    data: dict = get_connector().cache_server_request(
        "/neon_id_from_booked_id",
        {"booked_id": booked_id},
    )
    return str(data["neon_id"])


def cached_get_by_neon_id(neon_id: str) -> Member | None:
    """Return a cached member by Neon ID, or None on cache miss.

    Unlike other cached getters, this is intentionally cache-only: it never
    calls through to the Neon API. NFC sign-in falls back to email when this
    returns None.
    """
    if not get_config("cache_server/enabled", False, as_bool=True):
        return cache.get_by_neon_id(neon_id)

    try:
        data = get_connector().cache_server_request(
            "/get_by_neon_id", {"neon_id": str(neon_id)}
        )
    except Exception:  # pylint: disable=broad-exception-caught
        log.warning("Failed to fetch Neon ID %s from cache server", neon_id)
        return None

    member_data = data.get("member")
    if not member_data:
        return None
    return Member(**member_data)


def cached_get_by_discord_user(discord_user: str) -> dict[str, Member]:
    """Query the cache server for members by Discord username.

    Falls back to local neon.cache if cache_server is not enabled in config.

    Args:
        discord_user: The Discord username associated with a Neon account

    Returns:
        Dict mapping Neon IDs to Member objects, or empty dict if not found
    """
    if not get_config("cache_server/enabled", False, as_bool=True):
        return cache.get_by_discord_user(discord_user)

    data = get_connector().cache_server_request(
        "/get_by_discord_user", {"discord_user": discord_user}
    )
    return {neon_id: Member(**m) for neon_id, m in data.items()}


def cached_get(email: str, fetch_if_missing: bool = True) -> dict[str, Member]:
    """Query the cache server for members by email.

    Falls back to local neon.cache if cache_server is not enabled in config.

    Args:
        email: The email address to look up
        fetch_if_missing: Whether to fall back to Neon API on cache miss

    Returns:
        Dict mapping Neon IDs to Member objects, or empty dict if not found
    """
    if not get_config("cache_server/enabled", False, as_bool=True):
        # Use positional args compatible with both dict.get and AccountCache.get
        if fetch_if_missing:
            return cache.get(email, {})
        return cache.get(email, {}, fetch_if_missing=False) or {}

    params: dict = {"key": email}
    if not fetch_if_missing:
        params["fetch_if_missing"] = "0"

    data = get_connector().cache_server_request("/get", params)
    return {neon_id: Member(**m) for neon_id, m in data.items()}


def account_display_name(accounts: dict[str, Member]) -> str:
    """The name to show for the Neon accounts behind one email address.

    Accounts sharing an email can carry different names (a household member and
    the account holder), so the shortest name wins: it's the person the address
    belongs to.
    """
    names = sorted(
        (m.name for m in (accounts or {}).values() if getattr(m, "name", None)),
        key=len,
    )
    return names[0] if names else ""


def account_summary(accounts: dict[str, Member]) -> dict[str, Any]:
    """Summarize the Neon accounts behind a single email address.

    Returns the display name, normalized membership status (guest, active or
    inactive) and sorted, deduplicated role names.
    """
    accounts = accounts or {}
    statuses = [
        (m.account_current_membership_status or "").lower()
        for m in accounts.values()
        if (m.account_current_membership_status or "").strip()
    ]
    status = "guest"
    if any(s in ("active", "future") for s in statuses):
        status = "active"
    elif statuses:
        status = "inactive"
    return {
        "name": account_display_name(accounts) or None,
        "membership_status": status,
        "roles": sorted(
            {
                r["name"]
                for m in accounts.values()
                if isinstance(m.roles, list)
                for r in m.roles
                if isinstance(r, dict) and r.get("name")
            }
        ),
    }


def cached_accounts(email: str) -> dict[str, Member]:
    """Best-effort fetch of the cached Neon accounts behind an email address.

    Account lookups are best-effort: an unreachable Neon or cache server must
    not break the caller (attendee lists, student vetting), so failures are
    logged and reported as "no accounts".
    """
    if not email:
        return {}
    try:
        return cached_get(email) or {}
    except Exception:  # pylint: disable=broad-exception-caught
        log.warning("Failed to fetch Neon accounts for %s", email)
        return {}


def cached_account_name(email: str) -> str:
    """Best-effort display name of the Neon account behind an email address"""
    return account_display_name(cached_accounts(email))


def cached_membership_and_roles(email: str) -> dict[str, Any]:
    """Best-effort Neon membership status and role names for an email.

    Returns normalized status (guest, active, or inactive) and sorted,
    deduplicated role names across all accounts matching the email.
    """
    summary = account_summary(cached_accounts(email))
    return {
        "membership_status": summary["membership_status"],
        "roles": summary["roles"],
    }
