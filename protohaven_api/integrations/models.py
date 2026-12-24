# pylint: disable=too-many-lines
"""Objects modeling particular entities that are commonly passed between systems"""

import datetime
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Generator, Optional
from urllib.parse import urljoin

from dateutil import parser as dateparser
from dateutil import tz as dtz

from protohaven_api.config import safe_parse_datetime, tz, tznow
from protohaven_api.integrations.data.neon import CustomField

log = logging.getLogger("integrations.models")

WAIVER_REGEX = r"version (.+?) on (.*)"

# An email address on its own: no whitespace or commas, and a dotted domain, so
# that "a@b" and comma-separated lists don't pass as a single address
EMAIL_RE = re.compile(r"^[^@\s,]+@[^@\s,]+\.[^@\s,]+$")

# AMP (Income Based Rate) brackets, ordered from the highest verified income
# (`LI`) to the lowest (`ELI`). A membership's term encodes the bracket the
# member is billed at (e.g. "ELI"), while the Neon `Income Based Rate` custom
# field records the bracket staff verified against the member's proof of income.
AMP_BRACKETS = ("LI", "VLI", "ELI")
_AMP_BRACKET_NAMES = {
    "LI": "Low Income",
    "VLI": "Very Low Income",
    "ELI": "Extremely Low Income",
}


def amp_bracket_for_term(term: str) -> str | None:
    """Return the AMP bracket code (LI, VLI or ELI) named in a membership term.

    Returns None when the term doesn't name a bracket (e.g. it's for a
    non-AMP membership, or membership data isn't loaded).
    """
    if not isinstance(term, str):
        return None
    match = re.search(r"\b(ELI|VLI|LI)\b", term)
    return match[1] if match else None


def amp_bracket_for_income_rate(income_based_rate: str) -> str | None:
    """Return the AMP bracket code for a Neon `Income Based Rate` field value.

    Longer bracket names are checked first, because "Extremely Low Income"
    and "Very Low Income" both contain "Low Income".
    """
    if not isinstance(income_based_rate, str):
        return None
    for code in reversed(AMP_BRACKETS):
        if _AMP_BRACKET_NAMES[code] in income_based_rate:
            return code
    return None


def amp_income_covers(income_based_rate: str, term: str) -> bool:
    """Return True when a verified income bracket covers the one a term grants.

    A member who verified a lower income than their membership requires (e.g.
    `ELI` income on an `LI` membership) is fine, since they're getting less
    help than they qualify for. A member billed at a deeper discount than
    they've proven (e.g. `VLI` income on an `ELI` membership) needs staff to
    re-verify their income. Returns False when either bracket is unknown.
    """
    granted = amp_bracket_for_term(term)
    verified = amp_bracket_for_income_rate(income_based_rate)
    if granted is None or verified is None:
        return False
    return AMP_BRACKETS.index(verified) >= AMP_BRACKETS.index(granted)


class NoAttendeeDataError(RuntimeError):
    """Raised when no attendee data is provided for an event to compute derived properties"""


Email = str
EventID = str  # Eventbrite event ID
NeonID = str
AreaID = str
ToolCode = str  # e.g. "FRG1". Comes from Tools & Equipment table
ClearanceCodeShort = str  # e.g. "FRG". Prefix of ClearanceCodeFull
ClearanceCodeFull = str  # e.g. "FRG: Forge". Comes from the Clearance Codes table


def strip_clearance_area(value) -> str:
    """Drop the ``<shop area> - `` prefix some clearance names carry.

    Clearance Codes rows are named after the checkbox they tick on the Google
    Form, so they read ``3D Printing - 3D: 3D Printers``: the leading shop area
    is only there to group the checkboxes. Everything that matches or displays
    a clearance code wants the rest of it (``3D: 3D Printers``).
    """
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        return ""
    _, sep, tail = text.rpartition(" - ")
    return tail.strip() if sep and tail else text


def clearance_keys(value) -> set[str]:
    """Return normalized comparison keys for a clearance-like string.

    ``SBL: Sandblaster`` becomes ``{"sbl: sandblaster", "sbl", "sandblaster"}``
    so class clearance fields, tool names, and Neon full clearance values can
    all be matched without knowing the source format ahead of time.
    """
    value = re.sub(r"\s+", " ", str(value or "")).strip().lower()
    if not value:
        return set()
    stripped = strip_clearance_area(value).lower()
    result = {value, stripped}
    for candidate in (value, stripped):
        if ":" in candidate:
            short, name = candidate.split(":", 1)
            result.add(short.strip())
            result.add(name.strip())
    return result


def clearance_short(value) -> str | None:
    """Return the canonical, uppercase short clearance code for a value.

    Neon clearance values look like ``SBL: Sandblaster``, while Airtable tool
    codes look like ``SBL1`` and class clearance fields look like ``SBL``.
    Normalizing all of these to their uppercased, non-numeric prefix allows
    comparisons across Neon, Airtable classes, and Airtable tools.

    Comparison keys for a clearance are built with `clearance_keys`; this is
    for the display/identity form of the clearance code itself.
    """
    value = strip_clearance_area(value)
    if not value:
        return None
    if ":" in value:
        value = value.split(":")[0]
    return re.sub(r"\d+$", "", value).strip().upper() or None


def tool_clearance_keys(code) -> set[str]:
    """Return clearance comparison keys for a tool code.

    Tool codes carry a per-tool suffix (``SBL1``, ``SBL2``) while the clearance
    they require is shared (``SBL``), so the suffix is stripped before the
    keys are built.
    """
    short = clearance_short(code)
    return clearance_keys(short) if short else set()


@dataclass
class BookedUser:
    """A canonical format for Booked user data"""

    id: int
    first_name: str
    last_name: str
    email: str
    raw_data: dict = field(default_factory=dict)

    @classmethod
    def from_booked_response(cls, data: dict) -> "BookedUser":
        """Creates a BookedUser from a Booked API response"""
        return cls(
            id=int(data["id"]),
            first_name=data.get("firstName", ""),
            last_name=data.get("lastName", ""),
            email=data.get("emailAddress", "").lower(),
            raw_data=data,
        )

    @property
    def full_name(self) -> str:
        """Returns the full name of the user"""
        return f"{self.first_name} {self.last_name}".strip()

    def __str__(self) -> str:
        return (
            f"BookedUser(id={self.id}, name='{self.full_name}', email='{self.email}')"
        )

    def __repr__(self) -> str:
        return str(self)


@dataclass
class Role:
    """Every Neon user has zero or more roles that can be checked for access."""

    INSTRUCTOR = {"name": "Instructor", "id": "75"}
    PRIVATE_INSTRUCTOR = {"name": "Private Instructor", "id": "246"}
    BOARD_MEMBER = {"name": "Board Member", "id": "244"}
    STAFF = {"name": "Staff", "id": "245"}
    SHOP_TECH = {"name": "Shop Tech", "id": "238"}
    SHOP_TECH_LEAD = {"name": "Shop Tech Lead", "id": "241"}
    EDUCATION_LEAD = {"name": "Education Lead", "id": "247"}
    ONBOARDING_DEPRECATED = {"name": "Onboarding", "id": "240"}  # DO NOT USE
    ADMIN = {"name": "Admin", "id": "239"}
    SOFTWARE_DEV = {"id": "258", "name": "Software Dev"}
    IT_MAINTENANCE = {"id": "274", "name": "IT Maintenance"}
    DEVOPS = {"id": "277", "name": "DevOps"}
    MAINTENANCE_CREW = {"id": "259", "name": "Maintenance Crew"}
    MEMBERSHIP_AND_PROGRAMMING = {
        "id": "260",
        "name": "Membership and Programming Committee",
    }
    STRATEGIC_PLANNING = {"id": "261", "name": "Strategic Planning Committee"}
    FINANCE = {"id": "262", "name": "Finance Committee"}
    EXECUTIVE = {"id": "263", "name": "Executive Committee"}
    OPERATIONS = {"id": "266", "name": "Operations Committee"}

    AUTOMATION = {"name": "Automation", "id": None}

    @classmethod
    def as_dict(cls) -> dict[str, dict[str, Optional[str]]]:
        """Return dictionary mapping name to the value of each field"""
        results = {}
        for f in dir(cls()):
            v = getattr(cls, f)
            if isinstance(v, dict) and v.get("id") is not None:
                results[v["name"]] = v
        return results


@dataclass
class Membership:
    """An object that facilitates proper and safe typed lookups of membership data from Neon"""

    neon_raw_data: dict = field(default_factory=dict)

    @classmethod
    def from_neon_fetch(cls, data):
        """Parses out all relevant info for a membership
        from the results of a Neon /account GET request"""
        if not data:
            return None
        m = cls()
        m.neon_raw_data = data
        return m

    def is_lapsed(self, now=None) -> bool:
        """Return true if the membership window is in the past, false otherwise"""
        now = (now or tznow()).replace(hour=0, minute=0, second=0, microsecond=0)
        return bool(self.end_date and self.end_date < now)

    @property
    def start_date(self) -> datetime.datetime:
        """Returns the start date of the membership, if any"""
        return (
            safe_parse_datetime(self.neon_raw_data.get("termStartDate"))
            if self.neon_raw_data.get("termStartDate")
            else None
        )

    @property
    def end_date(self) -> datetime.datetime:
        """Return end date, or the maximum possible date if not set"""
        return (
            safe_parse_datetime(self.neon_raw_data.get("termEndDate"))
            if self.neon_raw_data.get("termEndDate")
            else datetime.datetime.max.replace(tzinfo=tz)
        )

    @property
    def neon_id(self):
        """Returns neon ID of the membership"""
        return self.neon_raw_data["id"]

    @property
    def level(self) -> str:
        """Returns membership level"""
        return (self.neon_raw_data["membershipLevel"]["name"] or "").strip()

    @property
    def term(self) -> str:
        """Returns membership term"""
        return (self.neon_raw_data["membershipTerm"]["name"] or "").strip()

    def __getattr__(self, attr):
        """Possible attributes: fee, status, autoRenewal"""
        return self.neon_raw_data.get(attr)


@dataclass
class Member:  # pylint:disable=too-many-public-methods
    """A canonical format for all of a Protohaven member's data"""

    neon_raw_data: dict = field(default_factory=dict)
    neon_search_data: dict = field(default_factory=dict)
    neon_membership_data: list[dict] | None = None
    airtable_bio_data: dict = field(default_factory=dict)

    MEMBERSHIP_DISCOUNT_LEVELS = [
        "General Membership",
        "Primary Family Membership",
        "Additional Family Membership",
        "Company Membership",
        "Corporate Membership",
        "Weekday Membership",
        "Weekend Membership",
        "Weeknight Membership",
        "Non-profit Membership",
        "Nonprofit Membership Seat (independent)",
        "BikePGH Membership",
        "PSA Membership",
        "CWE Membership",
        "AAP Membership",
        "Shop Tech",
        "Staff",
    ]

    @classmethod
    def from_neon_fetch(cls, data):
        """Parses out all relevant info for a member
        from the results of a Neon /account GET request"""
        if not data:
            return None
        m = cls()
        m.neon_raw_data = data
        return m

    @classmethod
    def from_neon_search(cls, data):
        """Parses out all relevant info for a member from
        the results of a neon /account/search request"""
        if not data:
            return None
        m = cls()
        m.neon_search_data = data
        return m

    def set_membership_data(self, data):
        """Merges in membership information fetched from Neon"""
        self.neon_membership_data = data

    def set_bio_data(self, data):
        """Merges in Airtable profile pic and bio information"""
        self.airtable_bio_data = data

    @property
    def is_paying_member(self) -> bool:
        """Return true if member has an active, nonzero-cost membership"""
        for ms in self.memberships(active_only=True):
            if ms.fee > 0:
                return True

        return False

    def last_membership_expiration_date(
        self,
    ) -> tuple[datetime.datetime | None, bool | None]:
        """Returns a tuple of (expiration_date, autorenewal) based on
        membership data. Unspecified end date will be treated as "infinite".
        A value of (None, None) will be returned if the account has no memberships
        """
        result: tuple[datetime.datetime | None, bool | None] = (None, None)
        for m in self.memberships():
            if not result[0] or (m.end_date and result[0] < m.end_date):
                result = (m.end_date, m.autoRenewal or False)
        return result

    def latest_membership(
        self, active_only=False, successful_only=False
    ) -> Membership | None:
        """Gets the membership with start date furthest in the future"""
        latest = None
        for m in self.memberships(active_only, successful_only):
            if not latest or m.start_date > latest.start_date:
                latest = m
        return latest

    def memberships(self, active_only=False, successful_only=False):
        """Fetches Membership instances for all memberships loaded"""
        if self.neon_membership_data is None:
            raise RuntimeError(
                f"No membership data loaded for member instance {self.neon_id}"
            )
        for m in self.neon_membership_data:
            ms = Membership(m)
            if active_only and ms.is_lapsed():
                continue
            if successful_only and not (ms.status or "").upper() == "SUCCEEDED":
                continue
            yield ms

    def can_reserve_tools(self):
        """True if the member is allowed to reserve tools, false otherwise"""
        return not self.is_company() and self.account_current_membership_status in (
            "Active",
            "Future",
        )

    def is_company(self):
        """True if this is a Neon company account and not an individual account"""
        return self.neon_raw_data.get("companyAccount") or (
            self.company_id and self.company_id == self.neon_id
        )

    def _raw_account(self):
        return (
            self.neon_raw_data.get("individualAccount")
            or self.neon_raw_data.get("companyAccount")
            or {}
        )

    @property
    def legal_fname(self):
        """Excluding preferred name"""
        v = self.neon_search_data.get("First Name") or self._raw_account().get(
            "primaryContact", {}
        ).get("firstName")
        return v.strip() if v else None

    @property
    def fname(self):
        """Get the preferred first name of the member
        Please try to use self.name instead unless interacting
        with a third party service that stores first and last names.
        """
        v = (
            self.neon_search_data.get("Preferred Name")
            or self.neon_search_data.get("First Name")
            or self._raw_account().get("primaryContact", {}).get("firstName")
        )
        return v.strip() if v else None

    @property
    def lname(self):
        """Get the preferred last name of the member
        Please try to use self.name instead unless interacting
        with a third party service that stores first and last names.
        """
        v = self.neon_search_data.get("Last Name") or self._raw_account().get(
            "primaryContact", {}
        ).get("lastName")
        return v.strip() if v else None

    def _resolve_full_name(self, first, preferred, last, pronouns):
        """Convert neon values into a single string of Discord nickname for user"""
        first = first.strip() if first else ""
        preferred = preferred.strip() if preferred else ""
        last = last.strip() if last else ""
        pronouns = pronouns.strip() if pronouns else ""
        first = preferred if preferred != "" else first
        nick = f"{first} {last}".strip() if first != last else first
        if pronouns != "":
            nick += f" ({pronouns})"
        return nick

    @property
    def name(self):
        """Get the fully resolved name and pronouns of the member"""
        return self._resolve_full_name(
            self.neon_search_data.get("First Name")
            or self._raw_account().get("primaryContact", {}).get("firstName"),
            self.neon_search_data.get("Preferred Name"),
            self.neon_search_data.get("Last Name")
            or self._raw_account().get("primaryContact", {}).get("lastName"),
            self.neon_search_data.get("Pronouns")
            or self._get_custom_field("Pronouns", "value"),
        )

    @property
    def emails(self) -> list[str]:
        """Get all the emails for this user in preferential order, omitting empty
        results."""
        raw = [
            self.neon_search_data.get("Email 1"),
            self.neon_search_data.get("Email 2"),
            self.neon_search_data.get("Email 3"),
            self._raw_account().get("primaryContact", {}).get("email1"),
            self._raw_account().get("primaryContact", {}).get("email2"),
            self._raw_account().get("primaryContact", {}).get("email3"),
        ]
        return [e.strip().lower() for e in raw if e is not None and e.strip()]

    @property
    def email(self) -> str:
        """Fetches the first valid email address for the member"""
        return self.emails[0] if self.emails else None

    @property
    def phones(self) -> list[str]:
        """Get all the phone numbers for this user in preferential order, omitting empty
        results."""
        raw = [
            self.neon_search_data.get("Phone 1"),
            self.neon_search_data.get("Phone 2"),
            self.neon_search_data.get("Phone 3"),
            self._raw_account().get("primaryContact", {}).get("phone1"),
            self._raw_account().get("primaryContact", {}).get("phone2"),
            self._raw_account().get("primaryContact", {}).get("phone3"),
        ]
        return [p.strip() for p in raw if p is not None and p.strip()]

    @property
    def phone(self) -> str:
        """Fetches the first valid phone number for the member"""
        return self.phones[0] if self.phones else None

    def _get_custom_field(self, key_field, value_field):
        search_result = self.neon_search_data.get(key_field)
        if search_result is not None:
            return search_result
        for cf in self._raw_account().get("accountCustomFields", []):
            name = cf.get("name")
            if name and name == key_field:
                return cf.get(value_field)
        return None

    def _resolve(self, fetch_field, search_field):
        """Resolve a field from either neon_search_data or neon_raw_data"""
        return (
            self._raw_account().get(fetch_field)
            or self.neon_search_data.get(search_field)
            or None
        )

    @property
    def income_based_rate(self):
        """Return Income Based Rate custom neon field"""
        val = self._get_custom_field("Income Based Rate", "optionValues")
        if isinstance(val, list):
            val = val[0]
        if isinstance(val, dict):
            return val["name"]
        if isinstance(val, str):  # Such as from search results
            return val.strip()
        return None

    @property
    def membership_level(self):
        """Fetches membership level - note that this is only available via search result
        or with full membership information
        """
        log.info(str(self.neon_search_data))
        if "Membership Level" in self.neon_search_data:
            mem = self.neon_search_data.get("Membership Level")
            return mem
        mem = self.latest_membership(active_only=True, successful_only=True)
        if mem:
            return mem.level
        return ""

    def event_discount_pct(self) -> int:  # pylint: disable=too-many-return-statements
        """Compute the correct percentage discount for events.

        NOTE: Because we do our discounts outside of the eventbrite ticketing
        system, there is a hardcoded "20% off" discount applied to EB events
        on the class browser.

        You MUST update and deploy the protohaven-events wordpress plugin if
        you make updates to the default member discount here.

        Discount logic is at: protohaven-events/src/app.js
        """
        try:
            if self.account_current_membership_status != "Active":
                return 0
            ibr = self.income_based_rate
            level = self.membership_level
            if ibr == "Extremely Low Income - 70%":
                return 70
            if ibr == "Very Low Income - 50%":
                return 50
            if level == "Instructor":
                return 50
            if ibr == "Low Income - 20%":
                return 20  # WARNING: read this method's header
            if level in self.MEMBERSHIP_DISCOUNT_LEVELS:
                return 20  # WARNING: read this method's header
        except Exception:  # pylint: disable=broad-exception-caught
            # This is used in /whoami lookups and would be very bad
            # to fail (most sites unusable).
            # It's better to assume we have no discount than for this
            # to happen.
            pass
        return 0

    @property
    def household_id(self):
        """Fetches household ID - note that this is only available via search result"""
        return self.neon_search_data.get("Household ID") or ""

    @property
    def membership_term(self):
        """Fetches membership term - note that this is only available via search result
        or with full membership information
        """
        mem = self.neon_search_data.get("Membership Term")
        if mem:
            return mem
        mem = self.latest_membership(active_only=True, successful_only=True)
        if mem:
            return mem.term
        return ""

    @property
    def proof_of_income(self):
        """Return Proof of Income custom neon field"""
        return self._get_custom_field("Proof of Income", "value")

    @property
    def announcements_acknowledged(self) -> str:
        """Return announcements acknowledged custom neon field"""
        return self._get_custom_field("Announcements Acknowledged", "value") or ""

    @property
    def waiver_accepted(self) -> tuple[str | None, datetime.datetime | None]:
        """Return version and date of waiver acceptance via custom neon field"""
        v = self._get_custom_field("Waiver Accepted", "value") or ""
        match = re.match(WAIVER_REGEX, v)
        if match is not None:
            last_version = match[1]
            last_signed = safe_parse_datetime(match[2])
            return (last_version, last_signed)
        return (None, None)

    @property
    def member_agreement_accepted(self) -> tuple[str | None, datetime.datetime | None]:
        """Return version and date of member agreement acceptance via custom neon field"""
        v = self._get_custom_field("Member Agreement Accepted", "value") or ""
        match = re.match(WAIVER_REGEX, v)
        if match is not None:
            last_version = match[1]
            last_signed = safe_parse_datetime(match[2])
            return (last_version, last_signed)
        return (None, None)

    @property
    def notify_board_and_staff(self) -> str:
        """Return Notify Board & Staff custom neon field"""
        return self._get_custom_field("Notify Board & Staff", "value") or ""

    @property
    def company(self):
        """Fetches company information for neon individual account"""
        return self._raw_account().get("company", None)

    @property
    def clearances(self) -> list[ClearanceCodeFull]:
        """Fetches clearances for the account"""
        if self.neon_search_data and self.neon_search_data.get("Clearances"):
            return [v.strip() for v in self.neon_search_data["Clearances"].split("|")]
        return [
            v["name"]
            for v in (self._get_custom_field("Clearances", "optionValues") or [])
        ]

    @property
    def roles(self):
        """Fetches all roles associated with the neon account"""
        rdict = Role.as_dict()

        search_result = self.neon_search_data.get("API server role")
        if search_result:
            return [rdict.get(r) for r in search_result.split("|") if r in rdict]

        val = self._get_custom_field("API server role", "optionValues")
        if val:
            return [rdict.get(v["name"]) for v in val if v["name"] in rdict]

        return None

    def is_volunteer(self) -> bool:
        """Returns true if the member is a volunteer role, false otherwise"""
        for r in self.roles or []:
            if r in (
                Role.INSTRUCTOR,
                Role.BOARD_MEMBER,
                Role.SHOP_TECH,
                Role.SHOP_TECH_LEAD,
                Role.EDUCATION_LEAD,
                Role.SOFTWARE_DEV,
                Role.IT_MAINTENANCE,
                Role.DEVOPS,
                Role.MAINTENANCE_CREW,
            ):
                return True
        return False

    @property
    def volunteer_bio(self):
        """With bio data, get member bio string"""
        if not self.airtable_bio_data:
            return None
        return self.airtable_bio_data["fields"].get("Bio") or ""

    @property
    def volunteer_picture(self):
        """With bio data, get member's profile picture"""
        if not self.airtable_bio_data:
            return None
        pic = self.airtable_bio_data["fields"].get("Picture")
        if not pic:
            return None
        thumbs = pic[0]["thumbnails"]["large"]
        return thumbs.get("url") or urljoin(
            "http://localhost:8080",
            thumbs.get("signedPath"),
        )

    def __getattr__(self, attr):
        """Resolves simple calls to _get_custom_field and _resolve for account data.
        Only called when self.attr doesn't exist - instance attribute access only.
        """
        custom_fields = {
            "discord_user": ("Discord User", "value"),
            "interest": ("Interest", "value"),
            "expertise": ("Expertise", "value"),
            "account_automation_ran": ("Account Automation Ran", "value"),
            "sign_in_recommendations": ("Sign In Recommendations", "value"),
        }
        if attr in custom_fields:
            return self._get_custom_field(*custom_fields[attr])

        resolvable_fields = {
            "neon_id": ("accountId", "Account ID"),
            "company_id": ("companyId", "Company ID"),
            "account_current_membership_status": (
                "accountCurrentMembershipStatus",
                "Account Current Membership Status",
            ),
        }
        if attr in resolvable_fields:
            return self._resolve(*resolvable_fields[attr])

        day_custom_fields = {
            "zero_cost_ok_until": "Zero-Cost Membership OK Until Date",
            "shop_tech_first_day": "Shop Tech First Day",
            "shop_tech_last_day": "Shop Tech Last Day",
            "last_review": "Last Review",
        }
        if attr in day_custom_fields:
            val = self._get_custom_field(day_custom_fields[attr], "value")
            if val is None:
                return None
            try:
                return safe_parse_datetime(val).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
            except dateparser.ParserError as e:
                log.error(e)
                return None

        raise AttributeError(attr)

    @property
    def area_lead(self):
        """Return a list of areas this account is an area lead for"""
        v = self._get_custom_field("Area Lead", "value")
        return [] if not v else [a.strip() for a in v.split(",")]

    @property
    def shop_tech_shift(self):
        """Returns the tuple of ("weekday", AM|PM) indicating the
        member's shop tech shift"""
        v = self._get_custom_field("Shop Tech Shift", "value")
        if not isinstance(v, str) or " " not in v:
            return (None, None)
        v = [s.strip() for s in v.split(" ") if s.strip() != ""]
        if len(v) != 2:
            return (None, None)
        return v[0].title(), v[1].upper()

    @property
    def nfc_token_ids(self) -> list[tuple[str, str]]:
        """Return NFC Token IDs custom field as list of (timestamp, nfc_id) tuples"""
        v = self._get_custom_field("NFC Token IDs", "value")
        if not v:
            return []
        try:
            return json.loads(v)
        except (json.JSONDecodeError, TypeError):
            return []

    @property
    def booked_id(self):
        """Return Booked user ID custom field from Neon"""
        got = self._get_custom_field("Booked User ID", "value")
        return int(got) if got else None

    def set_sign_in_recommendations(self, value):
        """Update the Sign In Recommendations custom field on this member.

        This updates both the search-result representation (used by most
        accessors) and the raw account representation so callers can serialize
        the Member back into AccountCache without losing the update.
        """
        self.neon_search_data["Sign In Recommendations"] = value
        account = self._raw_account()
        if not account:
            return
        account_custom_fields = account.setdefault("accountCustomFields", [])
        for cf in account_custom_fields:
            if cf.get("name") == "Sign In Recommendations" or str(cf.get("id")) == str(
                CustomField.SIGN_IN_RECOMMENDATIONS
            ):
                cf["value"] = value
                return
        account_custom_fields.append(
            {
                "id": str(CustomField.SIGN_IN_RECOMMENDATIONS),
                "name": "Sign In Recommendations",
                "value": value,
            }
        )


@dataclass
class Attendee:
    """A canonical format for Eventbrite attendee data"""

    eventbrite_data: dict = field(default_factory=dict)

    @property
    def user_id(self):
        """ID of the attendee (Eventbrite attendee ID)"""
        return self.eventbrite_data.get("id")

    @property
    def email(self):
        """Email address of the attendee"""
        email = self.eventbrite_data.get("profile", {}).get("email")
        return email.strip().lower() if email else None

    @property
    def fname(self):
        """First name of the attendee"""
        return self.eventbrite_data.get("profile", {}).get("first_name")

    @property
    def name(self):
        """Full name of the attendee"""
        return (
            self.fname + " " + self.eventbrite_data.get("profile", {}).get("last_name")
        )

    @property
    def phone(self):
        """Phone number of the attendee, if present in the source data"""
        profile = self.eventbrite_data.get("profile", {})
        for key in ("home_phone", "cell_phone", "work_phone", "phone"):
            if profile.get(key):
                return profile[key]
        return None

    @property
    def valid(self):
        """Return true if the attendee has paid successfully and not cancelled"""
        return not self.eventbrite_data.get(
            "cancelled"
        ) and not self.eventbrite_data.get("refunded")

    @property
    def registration_status(self):
        """Returns the registration status of the attendee"""
        return self.eventbrite_data.get("status")

    @property
    def registration_date(self):
        """Returns when the attendee registered for the event"""
        return self.eventbrite_data.get("created")


@dataclass
class Event:  # pylint: disable=too-many-public-methods
    """A canonical format for Eventbrite event data"""

    eventbrite_data: dict = field(default_factory=dict)
    eventbrite_attendee_data: list | None = field(default=None)
    airtable_data: dict = field(default_factory=dict)

    @classmethod
    def from_eventbrite_search(cls, data):
        """Parses out all relevant info from eventbrite"""
        if not data:
            return None
        m = cls()
        m.eventbrite_data = data
        return m

    def set_attendee_data(self, data):
        """Adds attendee data to an existing Event instance"""
        if data:
            # We cast to list here as these may be a generator-
            # otherwise it may misreport the number of attendees
            # when called multiple times
            self.eventbrite_attendee_data = list(data)

    def set_airtable_data(self, data):
        """Adds airtable data to an existing Event instance"""
        if (
            data is not None
            and "Email" in data["fields"]
            and "Instructor" in data["fields"]
        ):
            self.airtable_data = data

    def _resolve(self, eventbrite_field):
        """Resolve a field from eventbrite data"""
        if self.eventbrite_data and eventbrite_field:
            v = self.eventbrite_data
            for f in eventbrite_field:
                v = v.get(f, {})
            return v if v else None
        return None

    def _resolve_date(self, eb):
        """Returns the start or end date of the event"""
        if self.eventbrite_data:
            return safe_parse_datetime(self.eventbrite_data.get(eb).get("utc"))
        return None

    @property
    def capacity(self) -> int:
        """Return capacity of the event"""
        cap = self.eventbrite_data.get("capacity")
        if cap is None:
            return None
        return int(cap)

    @property
    def published(self) -> bool:
        """Return True if published"""
        return self.eventbrite_data.get("listed") or False

    @property
    def archived(self) -> bool:
        """Return True if archived"""
        return False

    @property
    def registration(self) -> bool:
        """Return True if registration enabled"""
        return self.eventbrite_data.get("status") == "live" or False

    @property
    def start_date(self):
        """Get the start date of the event

        NOTE: Prefer `start_utc` to reduce DST bugs
        """
        return self._resolve_date("start")

    @property
    def end_date(self):
        """Get the end date of the event

        NOTE: Prefer `end_utc` to reduce DST bugs
        """
        return self._resolve_date("end")

    @property
    def start_utc(self):
        """Get the start date of the event in UTC"""
        return self.start_date.astimezone(dtz.UTC) if self.start_date else None

    @property
    def end_utc(self):
        """Get the end date of the event in UTC"""
        return self.end_date.astimezone(dtz.UTC) if self.end_date else None

    @property
    def attendees(self) -> Generator[Attendee, None, None]:
        """With attendee data, returns Attendee instances.
        Returns empty if data not loaded"""
        for a in self.eventbrite_attendee_data or []:
            yield Attendee(eventbrite_data=a)

    @property
    def _signups(self) -> set[int]:
        """With attendee data, compute set of unique registrants for the event"""
        if self.eventbrite_attendee_data is None:
            raise NoAttendeeDataError("Missing attendee data for call to signups()")

        return {at.user_id for at in self.attendees if at.valid}

    @property
    def attendee_count(self) -> int:
        """Return the number of attendees for the event"""
        if self.eventbrite_attendee_data is not None:
            return len(self._signups)
        n = 0
        for tc in self.eventbrite_data.get("ticket_classes") or []:
            n += tc["quantity_sold"]
        return n

    @property
    def occupancy(self):
        """With attendee data, compute occupancy of the event.
        Raises NoAttendeeDataError if insufficient data to compute occupancy
        """
        if not self.eventbrite_data and self.eventbrite_attendee_data is None:
            raise NoAttendeeDataError()
        return 0 if not self.capacity else self.attendee_count / self.capacity

    def in_blocklist(self):
        """Return True if this event is in a blocklist of not-useful events"""
        return False

    def has_open_seats_below_price(self, max_price):
        """Returns a count if the event has open seats within max_price"""
        if not self.eventbrite_data:
            raise RuntimeError(
                "Missing ticket data for call to has_open_seats_below_price"
            )
        for t in self.ticket_options:
            if t["price"] > 0 and t["price"] <= max_price and t["sold"] < t["total"]:
                return t["total"] - t["sold"]
        return 0

    @property
    def single_registration_ticket_id(self):
        """Get the ticket ID for a "single registration" style event ticket"""
        if not self.eventbrite_data:
            raise RuntimeError(
                "Missing ticket data for call to single_registration_ticket_id"
            )

        # Eventbrite only has one ticket class in our usage, named
        # "General Admission" by assign_pricing. Prefer a free ticket
        # for shop-tech backfill registrations.
        for t in self.ticket_options:
            if t["name"] in ("General", "General Admission") and t["price"] == 0:
                return t["id"]

        for t in self.ticket_options:
            if t["name"] in ("General", "General Admission"):
                return t["id"]
        return None

    @property
    def ticket_options(self):
        """Fetch the ticketing options for the event - requires ticket data loaded"""
        for tc in self.eventbrite_data.get("ticket_classes") or []:
            yield {
                "id": tc["id"],
                "name": tc["name"],
                "price": 0 if tc.get("free") else float(tc["cost"].get("major_value")),
                "total": tc["quantity_total"],
                "sold": tc["quantity_sold"],
            }

    @property
    def price(self) -> float | None:
        """Return the General Admission ticket price for this event, if known."""
        if not self.eventbrite_data:
            return None
        tickets = list(self.ticket_options)
        if not tickets:
            return None
        for t in tickets:
            if t["name"] in ("General", "General Admission"):
                return t["price"]
        return tickets[0]["price"]

    @property
    def image_url(self):
        """Extracts and returns the URL to the image for the class"""
        if self.eventbrite_data:
            return self.eventbrite_data.get("logo", {}).get("url")
        return None

    @property
    def areas(self) -> list[str]:
        """Returns the list of areas for this event from Airtable data"""
        if self.airtable_data:
            s = self.airtable_data.get("fields", {}).get("Name (from Area)")
            if isinstance(s, str):
                return [v.strip() for v in s.split(",") if v.strip()]
            return s or []
        return []

    @property
    def clearances(self) -> list[str]:
        """Returns clearances this event provides, from Airtable data"""
        if not self.airtable_data:
            return []
        s = self.airtable_data.get("fields", {}).get("Form Name (from Clearance)")
        if isinstance(s, str):
            return [v.strip() for v in s.split(",") if v.strip()]
        return [str(v).strip() for v in (s or []) if v and str(v).strip()]

    @property
    def display_category(self) -> str | None:
        """Returns text for display in a black label over the class,
        when exploring the class browser"""
        if self.airtable_data:
            return self.airtable_data.get("fields", {}).get("Category")
        return None

    @property
    def display_level(self) -> str | None:
        """Returns info on what level of class is being taught, e.g. "Beginner Skills"
        when exploring the class browser"""
        if self.airtable_data:
            return self.airtable_data.get("fields", {}).get("Level")
        return None

    @property
    def sessions(self) -> list[tuple[datetime.datetime, datetime.datetime]]:
        """Returns the list of sessions for this event from Airtable data"""
        if not self.airtable_data:
            return []

        fields = self.airtable_data.get("fields", {})
        sessions_str = fields.get("Sessions")
        if not sessions_str:
            return []

        # Parse session start times
        session_starts = []
        for session_time in sessions_str.split(","):
            try:
                session_dt = datetime.datetime.fromisoformat(session_time.strip())
                session_starts.append(session_dt)
            except (ValueError, AttributeError):
                continue

        if not session_starts:
            return []

        # Get hours from Airtable data
        hours_str = fields.get("Hours")
        days_str = fields.get("Days")

        # Use the same logic as Class.resolve_hours
        hours = []
        try:
            if not days_str:
                hours = [float(s) for s in str(hours_str).split(",") or []]
            else:
                hours = [float(hours_str)] * int(days_str)
        except (ValueError, TypeError):
            # If we can't parse hours, default to 3 hours per session
            hours = [3.0] * len(session_starts)

        # Ensure we have enough hours for all sessions. Some linked class
        # templates return Days=0 for single-session classes, which would
        # otherwise produce no hours and drop every session.
        if not hours:
            hours = [3.0] * len(session_starts)
        if len(hours) < len(session_starts):
            hours += [hours[0]] * (len(session_starts) - len(hours))

        # Create sessions with actual durations
        sessions = []
        for i, session_start in enumerate(session_starts):
            if i < len(hours):
                session_end = session_start + datetime.timedelta(hours=hours[i])
                sessions.append((session_start, session_end))

        return sessions

    @property
    def url(self):
        """Fetches the canonical URL for this event"""
        evt_id = self.event_id
        if evt_id:
            # Note: while eventbrite does have a "canonical URL" in its data,
            # we use this shortened form of the event so that other places can
            # parse out the event ID for further operation.
            # See for instance the route for /member/goto_class
            return f"https://www.eventbrite.com/e/{evt_id}/"
        return None

    @property
    def event_id(self) -> EventID:
        """Resolve the event's Eventbrite ID"""
        r = self._resolve(["id"])
        if not r:
            raise RuntimeError("Event ID not set")
        return str(r)

    def __getattr__(self, attr):
        """Resolves simple calls to _get_custom_field and _resolve for account data.
        Only called when self.attr doesn't exist - instance attribute access only.
        """
        resolvable_fields = {
            "name": (["name", "text"]),
            "description": (["summary"]),
        }
        if attr in resolvable_fields:
            return self._resolve(resolvable_fields[attr])

        airtable_fields = {
            "instructor_email": "Email",
            "instructor_name": "Instructor",
            "supply_cost": "Supply Cost",
            "volunteer": "Volunteer",
            "supply_state": "Supply State",
        }
        if attr in airtable_fields:
            if self.airtable_data:
                v = self.airtable_data["fields"].get(airtable_fields[attr])
                if isinstance(v, list):
                    v = v[0]
                if isinstance(v, str):
                    v = v.strip()
                return v
            return None

        raise AttributeError(attr)


@dataclass
class SignInEvent:
    """A sign-in event from the front desk."""

    airtable_data: dict = field(default_factory=dict)

    @classmethod
    def from_airtable(cls, data):
        """Creates a SignInEvent from a row in the people/sign_ins airtable"""
        if not data:
            return None
        m = cls()
        m.airtable_data = data
        return m

    @property
    def created(self):
        """Returns the date the sign in was recorded, in UTC"""
        c = self.airtable_data["fields"].get("Created")
        if not c:
            return None
        return safe_parse_datetime(c).astimezone(dtz.UTC)

    @property
    def clearances(self) -> list[ClearanceCodeFull]:
        """Returns list of clearances"""
        cc = self.airtable_data["fields"].get("Clearances")
        return [c.strip() for c in cc.split(",")] if cc else []

    @property
    def violations(self):
        """Returns listed violations"""
        vv = self.airtable_data["fields"].get("Violations")
        return [v.strip() for v in vv.split(",")] if vv else []

    @property
    def email(self):
        """Returns email, canonicalized"""
        v = self.airtable_data["fields"].get("Email")
        if not v:
            return "UNKNOWN"
        return v.strip().lower()

    def __getattr__(self, attr):
        """Resolves simple calls to _get_custom_field and _resolve for account data.
        Only called when self.attr doesn't exist - instance attribute access only.
        """
        resolvable_fields = {
            "member": ("Am Member", False),
            "email": ("Email", "UNKNOWN"),
            "status": ("Status", "UNKNOWN"),
            "name": ("Full Name", ""),
        }
        if attr in resolvable_fields:
            k, d = resolvable_fields[attr]
            return self.airtable_data["fields"].get(k) or d
        raise AttributeError(attr)
