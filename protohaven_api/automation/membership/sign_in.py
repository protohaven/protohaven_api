"""Automation for handling people signing in at the front desk"""

import datetime
import logging
import multiprocessing.pool as mp_pool
import re
import traceback
from typing import Any

from protohaven_api.automation import comms
from protohaven_api.automation.classes import events as eauto
from protohaven_api.automation.membership.membership import PLACEHOLDER_START_DATE
from protohaven_api.config import get_config, safe_parse_datetime, tznow
from protohaven_api.integrations import airtable, booked, forms, neon, neon_base
from protohaven_api.integrations.data.models import SignInEvent
from protohaven_api.integrations.models import (
    amp_bracket_for_term,
    amp_income_covers,
)

log = logging.getLogger("automation.membership.sign_in")

WAIVER_FMT = "version {version} on {accepted}"

# This is the thread pool for async execution of long-running
# commands produced during the sign-in process, e.g. membership
# activation, sign in form submission, waiver ack updates.
# Using ThreadPool instead of Pool (subprocesses) because all tasks
# are I/O-bound HTTP calls — threads avoid the ~10 MiB per-worker
# memory overhead of forked subprocesses.
pool = None  # pylint: disable=invalid-name


def initialize(num_procs=2):
    """Initialize caching & thread pools for faster results"""
    log.info("Initializing")
    global pool  # pylint: disable=global-statement
    pool = mp_pool.ThreadPool(num_procs)
    eauto.cache.start()


def _pool_err_cb(exc):
    log.error(f"Pool process errored: {exc}")


def _apply_async(func, args):
    pool.apply_async(func, args, error_callback=_pool_err_cb)


def notify_async(content):
    """Sends message to membership automation channel.
    Messages are sent asynchronously and not awaited"""
    return comms.send_discord_message(content, "#membership-automation", blocking=False)


def result_base():
    """Baseline result structure"""
    return {
        "neon_id": "",
        "notfound": False,
        "status": "Unknown",
        "violations": [],
        "waiver_signed": False,
        "member_agreement_accepted": False,
        "announcements": [],
        "firstname": "member",
        "reservations": [],
        "recommendations": [],
        "nfc_token_ids": [],
        "wrong_time": False,
        "wrong_time_window": "",
        "inactive_reason": "",
    }


# Python weekdays: Monday=0 .. Sunday=6
WEEKDAYS = frozenset(range(0, 5))
WEEKENDS = frozenset((5, 6))
ALL_DAYS = frozenset(range(7))

# Restricted membership levels and their valid sign-in windows. All
# times are Eastern, because Protohaven is in Pittsburgh and config.tz
# is America/New_York.
MEMBERSHIP_WINDOWS = {
    "General Membership": {
        "days": ALL_DAYS,
        "start_minutes": 10 * 60,
        "end_minutes": 22 * 60,
        "description": "10am-10pm, 7 days a week",
    },
    "Weekend Membership": {
        "days": WEEKENDS,
        "start_minutes": 10 * 60,
        "end_minutes": 22 * 60,
        "description": "10am-10pm on Saturdays and Sundays",
    },
    "Weekday Membership": {
        "days": WEEKDAYS,
        "start_minutes": 10 * 60,
        "end_minutes": 16 * 60,
        "description": "10am-4pm, Monday through Friday",
    },
    "Weeknight Membership": {
        "days": WEEKDAYS,
        "start_minutes": 16 * 60,
        "end_minutes": 22 * 60,
        "description": "4pm-10pm, Monday through Friday",
    },
}


def get_membership_window(level):
    """Return the valid sign-in window for a restricted membership level.

    Returns None for unlimited/unknown levels, so those members are not
    warned about their sign-in time.
    """
    if not isinstance(level, str):
        return None

    name = level.strip()
    if name.endswith(" - AMP"):
        # AMP is the reduced-rate version of a General Membership.
        name = name[: -len(" - AMP")].strip()

    if name not in MEMBERSHIP_WINDOWS and not name.endswith(" Membership"):
        # Accept the public membership-page names too (e.g. "Weeknight").
        name = f"{name} Membership"

    return MEMBERSHIP_WINDOWS.get(name)


def _window_contains(window, now):
    """Return True when now falls inside the membership window."""
    minutes = now.hour * 60 + now.minute
    return (
        now.weekday() in window["days"]
        and window["start_minutes"] <= minutes < window["end_minutes"]
    )


def is_membership_time_mismatch(level, now=None):
    """Return True when the current time is outside this membership's window."""
    window = get_membership_window(level)
    if window is None:
        return False
    return not _window_contains(window, now or tznow())


def is_membership_deferred(m):
    """check if membership is deferred based on account automation field or start date"""
    if "deferred" in (m.account_automation_ran or ""):
        return True
    if (m.account_current_membership_status or "").upper() != "FUTURE":
        return False

    # Cached member doesn't have membership data already, so we have to refetch.
    # 2025-11-19: We had a new member with two memberships; the initial creation
    # failed and caused automation to not modify the actual successful membership.
    # That's why we set successful_only=True here.
    latest_membership = neon_base.fetch_account(
        m.neon_id, fetch_memberships=True
    ).latest_membership(successful_only=True)
    if (
        latest_membership
        and latest_membership.start_date.date() == PLACEHOLDER_START_DATE.date()
    ):
        return True
    return False


def activate_membership(m):
    """Activate a member's deferred membership"""
    # We re-fetch the account to ensure we're not double-activating
    # a cached deferred account
    m = neon_base.fetch_account(m.neon_id, fetch_memberships=True)

    try:
        if not is_membership_deferred(m):
            log.error(f"activate_membership called on non-deferred account {m.neon_id}")
            return

        ms = m.latest_membership(successful_only=True)
        if not ms:
            raise RuntimeError(
                f"Could not fetch latest membership for account {m.neon_id}"
            )
        log.info(f"Resolved account {m.neon_id} latest membership ID {ms.neon_id}")
        neon.set_membership_date_range(
            ms.neon_id, tznow(), tznow() + datetime.timedelta(days=30)
        )

        neon.update_account_automation_run_status(m.neon_id, "activated")
        msg = comms.Msg.tmpl("membership_activated", fname=m.fname, target=m.email)
        comms.send_email(msg.subject, msg.body, [m.email], msg.html)
        log.info(f"Sent email {msg}")
        notify_async(
            f"Activated deferred membership for {m.fname} ({m.email}, "
            f"#{m.neon_id}) as they've just signed in at the front desk"
        )
    except Exception as e:  # pylint: disable=broad-exception-caught
        traceback.print_exc()
        notify_async(
            f"@Staff: Error activating membership for "
            f"#{m.neon_id}: "
            f"\n{e}\n"
            "Please sync with software folks to diagnose in protohaven_api. "
            "Allowing the member through anyways."
        )
        return


def submit_google_form(form_data):
    """Submits the sign-in event to Google Forms."""
    rep = forms.submit_google_form("signin", form_data.to_google_form())
    log.info(f"Google form submitted, response {rep}")


def submit_airtable_signin(form_data):
    """Submits the sign-in event to Airtable, raising on failure."""
    try:
        rep = airtable.insert_signin(form_data.to_airtable())
        if isinstance(rep, tuple):
            status, content = rep
            if status != 200:
                raise RuntimeError(
                    f"Airtable sign-in insert failed with status {status}: {content}"
                )
        log.info(f"Airtable log submitted, response {rep}")
    except Exception as e:  # pylint: disable=broad-exception-caught
        log.exception("Failed to insert sign-in record in Airtable")
        try:
            notify_async(
                f"@Staff: Failed to record sign-in in Airtable for "
                f"{form_data.email}: {e}"
            )
        except Exception:  # pylint: disable=broad-exception-caught
            log.exception("Failed to notify staff of Airtable sign-in failure")
        raise


def log_sign_in(data, result, meta):
    """Logs a sign-in based on form data. Sends to Airtable and Google Forms
    independently so one failing does not block the other."""
    # Note: setting `purpose` this way tricks the form into not requiring other fields
    form_data = SignInEvent(
        email=data["email"],
        dependent_info=data["dependent_info"],
        waiver_ack=result["waiver_signed"],
        member_agreement_accepted=result["member_agreement_accepted"],
        referrer=data.get("referrer"),
        purpose="I'm a member, just signing in!",  # Deprecated
        am_member=(data["person"] == "member"),
        full_name=meta.get("full_name") or "",
        clearances=meta.get("clearances") or [],
        violations=meta.get("violations") or [],
        status=result.get("status") or "UNKNOWN",
    )
    _apply_async(submit_airtable_signin, args=(form_data,))
    _apply_async(submit_google_form, args=(form_data,))


def _member_sort_key(m):
    """Rank duplicate Neon accounts so the most likely current member is used.

    Active accounts beat Future accounts beat everything else. Within the same
    status tier, prefer accounts with clearances and a Booked user link, since
    those are stronger signals that the account is the one used for shop access.
    """
    status = (m.account_current_membership_status or "").upper()
    status_rank = 2 if status == "ACTIVE" else 1 if status == "FUTURE" else 0
    try:
        clearance_count = len(m.clearances or [])
    except Exception:  # pylint: disable=broad-exception-caught
        clearance_count = 0
    try:
        has_booked_id = bool(m.booked_id)
    except Exception:  # pylint: disable=broad-exception-caught
        has_booked_id = False
    return (status_rank, clearance_count, has_booked_id)


def _neon_id_sign_in_candidate(neon_id):
    """Fetch a single individual Neon account by ID for badge/NFC sign-in.

    This is cache-only on purpose: a Neon ID that is not already in the
    account cache falls back to the email sign-in path instead of making a
    direct Neon API request.
    """
    try:
        m = neon.cached_get_by_neon_id(str(neon_id))
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception(f"Failed to resolve Neon ID {neon_id}")
        return None

    if not m or m.neon_id == m.company_id:
        log.warning(f"Neon ID {neon_id} did not resolve to an individual account")
        return None
    return m


# Values for result["inactive_reason"], consumed by the /welcome kiosk to give
# a non-active member self-service instructions instead of a generic error.
INACTIVE_REASON_AMP_UNVERIFIED = "amp_unverified"
INACTIVE_REASON_MEMBERSHIP_INACTIVE = "membership_inactive"


def _amp_membership_term(m):
    """Return the membership term that governs an AMP member's sign-in.

    Prefers the most recent successful membership, because a deferred
    membership that hasn't been activated yet is the one whose term (and thus
    income bracket) the member is signing in under.
    """
    try:
        ms = m.latest_membership(successful_only=True)
        if ms is not None and amp_bracket_for_term(ms.term) is not None:
            return ms.term
        return m.membership_term
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception(
            f"Failed to read membership term for member #{getattr(m, 'neon_id', '')}"
        )
        return ""


def amp_income_verified(m):
    """Return True when staff have confirmed an AMP member's income.

    The Neon `Income Based Rate` field must be set, and must represent an
    income bracket at least as low as the bracket the membership's term bills
    at (e.g. `VLI` income does not cover an `ELI` membership). When the
    membership term doesn't name a bracket we can only check that the field
    is filled in.
    """
    rate = m.income_based_rate
    if not rate:
        return False
    term = _amp_membership_term(m)
    if amp_bracket_for_term(term) is None:
        # The term doesn't name an income bracket, so all we can check is
        # that the `Income Based Rate` field has been filled in.
        return True
    return amp_income_covers(rate, term)


def _amp_income_problem(m):
    """Describe why an AMP member's income isn't verified, for staff notifications"""
    if not m.income_based_rate:
        return "missing `Income Based Rate` and/or `Proof of Income` field"
    return (
        f"`Income Based Rate` ({m.income_based_rate}) that does not meet or exceed "
        f"their `{_amp_membership_term(m)}` membership term"
    )


def get_inactive_reason(m):
    """Classify why a member account was not allowed to sign in.

    Returns INACTIVE_REASON_AMP_UNVERIFIED when the account holds an AMP
    (Income Based Rate) membership whose income has not been confirmed by
    staff yet, and INACTIVE_REASON_MEMBERSHIP_INACTIVE otherwise (e.g. an
    expired or lapsed membership, which the member can renew themselves).
    """
    try:
        if "AMP" in (m.membership_level or "") and not amp_income_verified(m):
            return INACTIVE_REASON_AMP_UNVERIFIED
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception(
            f"Failed to classify inactive reason for member #{getattr(m, 'neon_id', '')}"
        )
    return INACTIVE_REASON_MEMBERSHIP_INACTIVE


def _membership_deferral_outcome(m, identifier):
    """Return (is_deferred, should_skip) for a resolved member account.

    ``identifier`` is used in staff notifications when a deferred AMP
    membership has not had income verified. ``should_skip`` is True for those
    unverified AMP accounts: they must not be activated (or accepted as active)
    even though their account would otherwise defer.
    """
    if not is_membership_deferred(m):
        return False, False

    unverified_amp = "AMP" in (m.membership_level or "") and not amp_income_verified(m)
    if unverified_amp:
        notify_async(
            f"Sign-in attempt by {identifier} with {_amp_income_problem(m)} in Neon "
            f"CRM.\nThe AMP member is not considered active until their income has been "
            f"verified.\n@Staff: please meet with the member and verify their income, so "
            f"they can use the shop."
        )
        log.info("Notified of unverified AMP status")
        return False, True
    return True, False


def _single_member_activation_state(m):
    """Return activation state for a single resolved member account."""
    is_deferred, _ = _membership_deferral_outcome(m, f"#{m.neon_id}")
    return m, is_deferred


def get_member_and_activation_state(  # pylint: disable=too-many-return-statements
    email, neon_id=None
):
    """Fetch the candidate account from Neon, preferring active memberships.

    Prefers ``neon_id`` when supplied (e.g. an NFC badge scan). If that ID
    cannot be resolved, falls back to the email-based lookup. Returns
    (member info, is_deferred).

    More deferral info available at
    https://docs.google.com/document/d/1O8qsvyWyVF7qY0cBQTNUcT60DdfMaLGg8FUDQdciivM/edit?usp=sharing
    """
    if neon_id:
        m = _neon_id_sign_in_candidate(neon_id)
        if m:
            return _single_member_activation_state(m)
        if not email:
            return None, False

    if not email:
        return None, False

    # Only select individuals as members, not companies
    account_values = (neon.cached_get(email) or {}).values()
    mm = [m for m in account_values if m.neon_id != m.company_id]
    if len(mm) == 0:
        return None, False

    if len(mm) > 1:
        # Warn to membership automation channel that we have an account to deduplicate
        urls = [
            f"  [#{m.neon_id}]"
            + f"(https://protohaven.app.neoncrm.com/admin/accounts/{m.neon_id}) "
            + f"{m.fname} {m.lname} ({m.email})"
            for m in mm
        ]
        notify_async(
            f"Sign-in with {email} returned multiple accounts "
            f"in Neon with same email:\n" + "\n".join(urls) + "\n@Staff: please "
            "[deduplicate](https://wiki.protohaven.org/books/it-maintenance/"
            "page/membership-validation)"
        )
        log.info("Notified of multiple accounts")
        mm.sort(key=_member_sort_key, reverse=True)

    m = None
    fallback = None
    # Deferred memberships are returned first, followed by active membership accounts
    # and then inactive ones. Duplicate accounts are sorted above so the most
    # likely current member is considered first.
    for m in mm:
        is_deferred, should_skip = _membership_deferral_outcome(m, email)
        if is_deferred:
            return m, True
        if should_skip:
            continue
        if (m.account_current_membership_status or "").upper() == "ACTIVE":
            return m, False
        if fallback is None:
            fallback = m
    return (fallback if fallback is not None else m), False


def _guest_clearances(email):
    """Return clearances for `email` from cached Neon accounts.

    Guest sign-in intentionally reads only the account cache (no Neon API
    fallback) so front-desk sign-ins stay fast even when the email is unknown
    or belongs to an inactive account. Company accounts are ignored because
    they do not represent an individual signing in.
    """
    try:
        accounts = neon.cached_get(email, fetch_if_missing=False) or {}
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception("Error fetching cached clearances for guest %s", email)
        return []

    result = []
    for m in accounts.values():
        if m.neon_id == m.company_id:
            continue
        for c in m.clearances or []:
            if c and c not in result:
                result.append(c)
    return result


def handle_notify_board_and_staff(notify_str, fname, email, url):
    """Some accounts are marked as requiring notification when they sign in"""
    if "On Sign In" in notify_str:
        log.warning(f"Member sign-in with notify bit set: {fname} {email} {url}")
        notify_async(
            f"@Board and @Staff: [{fname} ({email})]({url}) "
            "just signed in at the front desk with `Notify Board & Staff = On Sign In`. "
            "This indicator suggests immediate followup with this member is needed. "
            "Click the name/email link for notes in Neon CRM."
        )
        log.info("Notified of member-of-interest sign in")


def handle_notify_inactive(status_str, fname, email, url):
    """Send a notification if an inactive member tries signing in"""
    if status_str.lower() != "active":
        notify_async(
            f"[{fname} ({email})]({url}) just signed in "
            "at the front desk but has a non-Active membership status in Neon: "
            f"status is {status_str} "
            "([wiki](https://wiki.protohaven.org/books/it-maintenance/"
            "page/membership-validation))\n"
        )
        log.info("Notified of non-active member sign in")


def _humanize_calculation(value):
    """Replace Airtable ISO timestamps in calculation strings with compact ET text."""
    if not isinstance(value, str):
        return value

    def format_timestamp(match):
        dt = safe_parse_datetime(match.group())
        return dt.strftime("%Y-%m-%d %H:%M ET")

    return re.sub(
        r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z\b",
        format_timestamp,
        value,
    )


def _as_list(value):
    """Normalize Airtable field values (scalar or list) to a list."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _evidence_link(evidence):
    """Return a Discord markdown link for an Airtable attachment, if possible."""
    if not isinstance(evidence, dict):
        return None
    url = evidence.get("url")
    if not url:
        thumbnails = evidence.get("thumbnails") or {}
        large = thumbnails.get("large") or {}
        url = large.get("url")
    if not url:
        return None
    filename = evidence.get("filename") or "evidence"
    return f"[{filename}]({url})"


def _format_violation_for_discord(violation):
    """Render a single policy violation as readable Discord markdown."""
    if not isinstance(violation, dict):
        return str(violation)

    fields = violation.get("fields") or {}
    section = " / ".join(
        str(s) for s in _as_list(fields.get("Section (from Relevant Sections)")) if s
    )
    calculation = _humanize_calculation(fields.get("Calculation"))
    title = section or calculation or "Policy violation"

    lines = [f"**{title}**"]
    if calculation and calculation != title:
        lines.append(f"- Details: {calculation}")

    notes = fields.get("Notes")
    if notes:
        lines.append(f"- Notes: {notes}")

    fee_parts = []
    daily_fee = fields.get("Daily Fee")
    if daily_fee is not None and daily_fee != "":
        fee_parts.append(f"${daily_fee}/day")
    accrued = fields.get("Accrued")
    if accrued is not None and accrued != "":
        fee_parts.append(f"${accrued} accrued")
    if fee_parts:
        lines.append("- Fees: " + " · ".join(fee_parts))

    evidence_links = [
        link
        for link in (_evidence_link(e) for e in _as_list(fields.get("Evidence")))
        if link
    ]
    if evidence_links:
        lines.append("- Evidence: " + ", ".join(evidence_links))

    return "\n".join(lines)


def handle_notify_violations(violations, fname, email, url):
    """Send async alert when member signs in with active violations"""
    if len(violations) > 0:
        count = len(violations)
        block = "\n\n".join(_format_violation_for_discord(v) for v in violations)
        notify_async(
            f"[{fname} ({email})]({url}) just signed in "
            f"at the front desk with {count} active policy "
            f"violation{'s' if count != 1 else ''}:\n{block}\n"
            "([wiki](https://wiki.protohaven.org/books/it-maintenance/"
            "page/membership-validation))\n"
        )
        log.info("Notified of sign-in with violations")


def handle_waiver(  # pylint: disable=too-many-arguments
    user_id,
    last_version: str,
    last_signed: datetime.datetime,
    ack,
    now=None,
    current_version=None,
    expiration_days=None,
):
    """Update the liability waiver status of a Neon account. Return True if
    the account is bound by the waiver, False otherwise."""

    # Lazy load config entries to prevent parsing errors on init
    now = now or tznow()
    current_version = current_version or get_config("neon/waiver_published_date")
    expiration_days = expiration_days or get_config("neon/waiver_expiration_days")

    if ack:
        # Always overwrite existing signature data since re-acknowledged
        # Done async to reduce login delay
        new_status = WAIVER_FMT.format(
            version=current_version, accepted=now.strftime("%Y-%m-%d")
        )
        _apply_async(neon.set_waiver_status, (user_id, new_status))
        return True

    # Precondition: ack = false
    # Check if signature on file, version is current, and not expired
    if last_version is None:
        return False
    if last_version != current_version:
        return False
    expiry = last_signed + datetime.timedelta(days=expiration_days)
    return now < expiry


def handle_member_agreement(  # pylint: disable=too-many-arguments
    user_id,
    last_version: str,
    last_signed: datetime.datetime,
    ack,
    now=None,
    current_version=None,
    expiration_days=None,
):
    """Update the member agreement status of a Neon account. Return True if
    the account has signed the member agreement, False otherwise."""
    # Lazy load config entries to prevent parsing errors on init
    now = now or tznow()
    current_version = current_version or get_config(
        "neon/member_agreement_published_date"
    )
    expiration_days = expiration_days or get_config(
        "neon/member_agreement_expiration_days"
    )

    if ack:
        # Always overwrite existing signature data since re-acknowledged
        # Done async to reduce login delay
        new_status = WAIVER_FMT.format(
            version=current_version, accepted=now.strftime("%Y-%m-%d")
        )
        _apply_async(neon.set_member_agreement_status, (user_id, new_status))
        return True

    # Precondition: ack = false
    # Check if signature on file, version is current, and not expired
    if last_version is None:
        return False
    if last_version != current_version:
        return False
    expiry = last_signed + datetime.timedelta(days=expiration_days)
    return now < expiry


def handle_recommendations(
    email, clearances, discount_pct=0, now=None, recommendation_state=None
):
    """Return cached Eventbrite class recommendations for a signee."""
    return list(
        eauto.cache.recommendations_for(
            email,
            clearances,
            discount_pct=discount_pct,
            now=now,
            recommendation_state=recommendation_state,
        )
    )


def handle_announcements(last_ack, roles: list, clearances: list, is_active, testing):
    """Handle fetching and display of announcements, plus updating
    acknowledgement date"""
    if last_ack:
        last_ack = safe_parse_datetime(last_ack)
    else:
        last_ack = tznow() - datetime.timedelta(30)

    if testing:  # Show testing announcements if ?testing=<anything> in URL
        roles.append("Testing")
    if is_active:
        roles.append("Member")
    return list(airtable.cache.announcements_after(last_ack, roles, set(clearances)))


def as_member(  # pylint: disable=too-many-statements,too-many-locals,too-many-branches
    data, send
):
    """Sign in as a member (per Neon CRM)"""
    result = result_base()

    email = str(data.get("email", "") or "").strip()
    neon_id = str(data.get("neon_id", "") or "").strip()
    if not email and not neon_id:
        result["notfound"] = True
        log.warning("Empty email and Neon ID provided; cannot sign in as member")
        return result

    send("Searching member database...", 40)
    log.info(f"Received sign in request email='{email}' neon_id='{neon_id}'")
    m, should_activate = get_member_and_activation_state(email, neon_id)
    if not m:
        result["notfound"] = True
        log.warning(f"Member not found: email='{email}' neon_id='{neon_id}'")
        return result

    # NFC/badge scans may arrive with only a Neon ID. Fill in the member's
    # email address so the rest of the sign-in pipeline works as before.
    if not data.get("email"):
        data["email"] = m.email or ""
    if not data["email"]:
        result["notfound"] = True
        log.warning(
            f"Resolved member #{m.neon_id} has no email address; cannot sign in"
        )
        return result

    if should_activate:
        send("Activating membership...", 50)
        log.info(f"Activating membership on account {m.neon_id}")
        # Do this all in a thread so we're not wasting time
        _apply_async(activate_membership, args=(m,))
        result["status"] = "Active"  # Assume the activation went through
    else:
        result["status"] = m.account_current_membership_status or "Unknown"

    if result["status"] != "Active":
        result["inactive_reason"] = get_inactive_reason(m)

    result["neon_id"] = m.neon_id
    result["firstname"] = m.fname
    result["nfc_token_ids"] = m.nfc_token_ids or []
    data["url"] = f"https://protohaven.app.neoncrm.com/admin/accounts/{m.neon_id}"

    try:
        now = tznow()
        window = get_membership_window(m.membership_level)
        result["wrong_time"] = window is not None and not _window_contains(window, now)
        result["wrong_time_window"] = window["description"] if window else ""
    except Exception:  # pylint: disable=broad-exception-caught
        # A missing/unexpected membership level should not prevent sign-in.
        traceback.print_exc()
        notify_async(
            f"Error checking membership hours (member #{data['email']}) - see log"
        )

    meta: dict[str, Any] = {"full_name": f"{m.fname} {m.lname}"}
    meta["clearances"] = m.clearances

    try:
        send("Fetching announcements...", 55)
        result["announcements"] = handle_announcements(
            last_ack=m.announcements_acknowledged,
            roles=[r["name"] for r in (m.roles or [])],
            is_active=result["status"] == "Active",
            testing=data.get("testing"),
            clearances=meta["clearances"],
        )
    except Exception:  # pylint: disable=broad-exception-caught
        traceback.print_exc()
        notify_async(
            f"Error fetching announcements (member #{data['email']}) - see log"
        )

    try:
        send("Checking reservations...", 65)
        # Get all today's reservations
        now = tznow()
        all_reservations = []
        booked_id = m.booked_id
        for r in booked.cache.get_next_24h_reservations():
            start = r["startDate"]
            end = r["endDate"]
            open_time = now.replace(hour=10, minute=0, second=0, microsecond=0)
            close_time = now.replace(hour=22, minute=0, second=0, microsecond=0)
            tool_area, tool_name = [t.strip() for t in r["resourceName"].split("-", 1)]

            # Format times
            start_str = "open" if start < open_time else start.strftime("%-I:%M %p")
            end_str = "close" if end > close_time else end.strftime("%-I:%M %p")

            # Check if this reservation belongs to the signing-in member
            is_member_reservation = booked_id and str(r["userId"]) == str(booked_id)

            all_reservations.append(
                {
                    "id": r["referenceNumber"],
                    "resource": tool_name,
                    "area": tool_area,
                    "start": start_str,
                    "end": end_str,
                    "name": f"{r.get('firstName', '')} {r.get('lastName', '')}".strip(),
                    "is_signed_in_member": is_member_reservation,
                }
            )

        result["reservations"] = all_reservations
    except Exception:  # pylint: disable=broad-exception-caught
        traceback.print_exc()
        notify_async(f"Error fetching reservations (member #{data['email']}) - see log")

    try:
        send("Checking storage...", 70)
        result["violations"] = list(airtable.cache.violations_for(m.neon_id))
    except Exception:  # pylint: disable=broad-exception-caught
        traceback.print_exc()
        notify_async(f"Error checking storage (member #{data['email']}) - see log")

    try:
        send("Checking upcoming events...", 75)
        now = tznow()
        recommendations = handle_recommendations(
            data["email"],
            meta["clearances"],
            discount_pct=int(m.event_discount_pct() or 0),
            now=now,
            recommendation_state=getattr(m, "sign_in_recommendations", None),
        )
        if recommendations:
            recommendation_state = eauto.build_recommendation_state(
                recommendations, now=now
            )
            _apply_async(
                neon.set_sign_in_recommendations, (m.neon_id, recommendation_state)
            )
            neon.cache_sign_in_recommendations(
                data["email"], m.neon_id, recommendation_state
            )
        result["recommendations"] = recommendations
    except Exception:  # pylint: disable=broad-exception-caught
        traceback.print_exc()
        notify_async(
            f"Error finding recommended classes (member #{data['email']}) - see log"
        )

    try:
        # These are sent out of band, no need to alert the sign-in member
        handle_notify_board_and_staff(
            m.notify_board_and_staff,
            result["firstname"],
            data["email"],
            data["url"],
        )
        handle_notify_inactive(
            str(result["status"]), result["firstname"], data["email"], data["url"]
        )
        handle_notify_violations(
            result["violations"], result["firstname"], data["email"], data["url"]
        )
    except Exception:  # pylint: disable=broad-exception-caught
        traceback.print_exc()
        notify_async(f"Error routing notifications (member #{data['email']}) - see log")

    send("Checking waiver...", 90)
    last_version, last_signed = m.waiver_accepted
    result["waiver_signed"] = handle_waiver(
        m.neon_id,
        last_version,
        last_signed,
        data.get("waiver_ack", False),
    )

    send("Checking member agreement...", 92)
    last_version, last_signed = m.member_agreement_accepted
    result["member_agreement_accepted"] = handle_member_agreement(
        m.neon_id,
        last_version,
        last_signed,
        data.get("member_agreement_accepted", False),
    )

    # Regardless of the state of the waiver or membership, we want to know when
    # people interact with the sign in kiosk. Always log all sign-in attempts
    # so we have forensics for later.
    send("Logging sign-in...", 95)
    log_sign_in(data, result, meta)
    log.info(f"Sign in result for {data['email']}: {result}")
    return result


def as_guest(data):
    """Sign in as a guest (no Neon info)"""
    result = result_base()
    if data["email"].strip() == "":
        result["notfound"] = True
        log.warning("Empty email provided; cannot sign in as guest")
        return result

    result["waiver_signed"] = data.get("waiver_ack", False)
    result["firstname"] = "Guest"
    meta = {"clearances": _guest_clearances(data["email"])}
    try:
        result["recommendations"] = handle_recommendations(
            data["email"], meta["clearances"], now=tznow()
        )
    except Exception:  # pylint: disable=broad-exception-caught
        traceback.print_exc()
        notify_async(
            f"Error finding recommended classes (guest #{data['email']}) - see log"
        )
    if data.get("referrer"):  # i.e. the survey was completed or passed
        log_sign_in(data, result, meta)
    return result
