"""Neon QA fixture helpers."""

# pylint: disable=duplicate-code,too-many-arguments

import datetime
from dataclasses import dataclass
from typing import Any

from protohaven_api.integrations import neon, neon_base

QA_EMAIL_PREFIX = "qa-testing+qa-cronicle-"
QA_DELETED_EMAIL_PREFIX = "qa-deleted-"
QA_FIRST_NAME = "QA Cronicle"
QA_DELETED_FIRST_NAME = "QA Deleted"
_CART_ORDER_STATUSES = {"Pending", "Processing"}


def qa_email(job: str, run_id: str) -> str:
    """Build a unique, searchable QA Neon email address."""
    return f"{QA_EMAIL_PREFIX}{job}-{run_id}@protohaven.org"


def qa_name(job: str, run_id: str) -> str:
    """Build a unique, searchable QA Neon account name."""
    return f"{QA_FIRST_NAME} {job} {run_id}"


def deleted_qa_email(run_id: str, account_id: str) -> str:
    """Build the email address used for anonymized QA Neon accounts."""
    return f"{QA_DELETED_EMAIL_PREFIX}{run_id}-{account_id}@protohaven.org"


def search_qa_accounts():
    """Return all Neon accounts matching the QA email prefix."""
    return list(neon.search_members_by_email(QA_EMAIL_PREFIX, operator="CONTAIN"))


def search_deleted_qa_accounts():
    """Return all anonymized QA Neon accounts available for reuse.

    The email prefix is the first safeguard against treating a real member
    as QA test data. A signed member agreement is a strong additional signal
    that an account is a real member, so refuse to reuse any matching account
    that has one.
    """
    accts = list(
        neon.search_members_by_email(QA_DELETED_EMAIL_PREFIX, operator="CONTAIN")
    )
    for acct in accts:
        version, _ = acct.member_agreement_accepted
        if version is not None:
            raise RuntimeError(
                f"Refusing to reuse QA-deleted Neon account "
                f"{getattr(acct, 'neon_id', '?')}: member agreement is signed"
            )
    return accts


def anonymize_mock_account(account_id: str, run_id: str) -> None:
    """Rename a QA-created Neon account so it no longer matches the QA search.

    Neon's V2 API does not expose account deletion. This keeps the account
    from leaking into future QA runs while leaving an auditable record.
    """
    neon_base.patch_account(
        account_id,
        {
            "primaryContact": {
                "email1": deleted_qa_email(run_id, account_id),
                "firstName": QA_DELETED_FIRST_NAME,
                "lastName": f"{run_id}-{account_id}",
            },
            "accountCustomFields": [
                {"id": str(neon.CustomField.DISCORD_USER), "value": ""},
                {"id": str(neon.CustomField.BOOKED_USER_ID), "value": ""},
                {
                    "id": str(neon.CustomField.ACCOUNT_AUTOMATION_RAN),
                    "value": "",
                },
                {
                    "id": str(neon.CustomField.SIGN_IN_RECOMMENDATIONS),
                    "value": "",
                },
                {
                    "id": str(neon.CustomField.API_SERVER_ROLE),
                    "optionValues": [],
                },
            ],
        },
    )


def _clear_account_cart(account_id: str) -> None:
    """Delete active Neon cart/order items attached to a QA account.

    These otherwise leave the account "dirty" and can block manual deletion
    from the Neon admin UI.
    """
    for order in neon_base.paginated_fetch(
        "api_key2", f"/accounts/{account_id}/orders"
    ):
        order_id = order.get("id")
        if order_id and order.get("status") in _CART_ORDER_STATUSES:
            neon_base.delete("api_key2", f"/orders/{order_id}")


def _clear_account_memberships(account_id: str) -> None:
    """Delete Neon memberships attached to a QA account.

    QA-deleted accounts may still carry memberships from the previous QA run.
    Leaving them in place makes the recycled account look active before the
    job under test has created its own membership.
    """
    for membership in neon_base.paginated_fetch(
        "api_key2", f"/accounts/{account_id}/memberships"
    ):
        membership_id = membership.get("id")
        if membership_id:
            neon_base.delete("api_key2", f"/memberships/{membership_id}")


def reuse_deleted_account(account_id: str, email: str, name: str) -> None:
    """Point a QA-deleted Neon account at a fresh QA identity."""
    _clear_account_cart(account_id)
    _clear_account_memberships(account_id)
    neon_base.patch_account(
        account_id,
        {
            "primaryContact": {
                "email1": email,
                "firstName": QA_FIRST_NAME,
                "lastName": name.removeprefix(f"{QA_FIRST_NAME} "),
            },
            "accountCustomFields": [
                {"id": str(neon.CustomField.DISCORD_USER), "value": ""},
                {"id": str(neon.CustomField.BOOKED_USER_ID), "value": ""},
                {
                    "id": str(neon.CustomField.ACCOUNT_AUTOMATION_RAN),
                    "value": "",
                },
                {
                    "id": str(neon.CustomField.SIGN_IN_RECOMMENDATIONS),
                    "value": "",
                },
                {
                    "id": str(neon.CustomField.API_SERVER_ROLE),
                    "optionValues": [],
                },
            ],
        },
    )


def anonymize_legacy_qa_accounts() -> None:
    """Anonymize any QA-prefixed accounts left by previous failed runs."""
    for acct in search_qa_accounts():
        account_id = getattr(acct, "neon_id", None)
        if account_id:
            anonymize_mock_account(account_id, f"legacy-{account_id}")


@dataclass
class MockNeonAccount:
    """Handle for a QA-created Neon account."""

    neon_id: str
    email: str
    name: str


def create_mock_account(ctx: Any, job: str) -> MockNeonAccount:
    """Return a uniquely identifiable Neon account and register cleanup.

    Follows the plan convention: first name is ``QA Cronicle`` and last name
    is ``<Job> <run_id>``.

    Neon's V2 API does not expose account deletion, so QA-deleted accounts are
    recycled when possible. A new account is created only when the deleted
    account pool has been exhausted.
    """
    email = qa_email(job, ctx.run_id)
    name = qa_name(job, ctx.run_id)

    for acct in search_deleted_qa_accounts():
        neon_id = getattr(acct, "neon_id", None)
        if neon_id:
            reuse_deleted_account(neon_id, email, name)
            break
    else:
        neon_id = neon.create_member(
            QA_FIRST_NAME, email, last_name=f"{job} {ctx.run_id}"
        )

    ctx.cleanup.register(
        f"anonymize Neon account {neon_id}",
        lambda: anonymize_mock_account(neon_id, ctx.run_id),
    )
    return MockNeonAccount(neon_id=neon_id, email=email, name=name)


def create_membership(
    account_id: str,
    start: datetime.datetime,
    end: datetime.datetime,
    level: dict[str, Any] | None = None,
    term: dict[str, Any] | None = None,
    fee: int = 0,
    status: str = "SUCCEEDED",
) -> dict[str, Any]:
    """Create a finite, monthly membership for a mock Neon account.

    QA memberships must never use a lifetime term. Lifetime memberships reject
    ``termEndDate`` updates, which breaks new-member init and sign-in activation
    flows that set placeholder/current membership dates.
    """
    payload: dict[str, Any] = {
        "accountId": account_id,
        "membershipLevel": level or {"id": 1, "name": "General Membership"},
        "membershipTerm": term or {"id": 1, "name": "General - $115/mo (Join)"},
        "termStartDate": start.strftime("%Y-%m-%d"),
        "termEndDate": end.strftime("%Y-%m-%d"),
        "termUnit": "MONTH",
        "transactionDate": start.strftime("%Y-%m-%d"),
        "autoRenewal": False,
        "enrollType": "JOIN",
        "fee": fee,
        "totalCharge": fee,
        "status": status,
    }
    if fee > 0:
        # Neon requires at least one payment when creating a paid membership.
        payload["payments"] = [
            {
                "amount": fee,
                "paymentStatus": "Succeeded",
                "note": "",
                "tenderType": 3,  # Check
                "receivedDate": None,
                "creditCardOnline": None,
                "creditCardOffline": None,
                "ach": None,
                "check": {
                    "institution": "",
                    "routingNumber": "",
                    "accountNumber": None,
                    "accountOwner": "QA Cronicle",
                    "checkNumber": "",
                    "accountType": "Checking",
                },
                "wire": None,
                "inKind": None,
                "dafpay": None,
            }
        ]
    return neon_base.post("api_key2", "/memberships", payload)
