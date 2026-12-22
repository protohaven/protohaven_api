"""Administrative pages and endpoints"""

import json
import logging
from typing import TypedDict, cast

from flask import Blueprint, Response, request, session

from protohaven_api.automation import comms
from protohaven_api.automation.membership import clearances as mclearance
from protohaven_api.automation.membership import membership as memauto
from protohaven_api.config import get_config
from protohaven_api.handlers.auth import login_with_neon_id
from protohaven_api.integrations import airtable, mqtt, neon, neon_base, tasks
from protohaven_api.integrations.models import Email
from protohaven_api.rbac import (
    Role,
    require_dev_environment,
    require_login_role,
    roles_from_api_key,
)

page = Blueprint("admin", __name__, template_folder="templates")

log = logging.getLogger("handlers.admin")


@page.route("/admin/login_as", methods=["GET"])
@require_dev_environment()
def login_as_user():
    """Force the browser session to a specific user (for dev)"""
    neon_id = int(request.values["neon_id"])
    log.warning(f"Logging in as user #{neon_id}")
    login_with_neon_id(neon_id)
    return session["neon_account"]


@page.route("/admin/discord_webhook", methods=["POST"])
@require_login_role(Role.AUTOMATION, redirect_to_login=False)
def admin_discord_webhook():
    """Send discord webhook message - use this if you get rate
    limited sending directly from third party services e.g.
    Appscript, Airtable..."""
    data = request.json
    content = data["content"]
    channel = data["channel"]
    log.info(f"/admin/discord_webhook: channel {channel}, content: {content}")
    comms.send_discord_message(content=content, channel=channel, blocking=False)
    return "Sent (non-blocking)"


class ClearanceResult(TypedDict):
    """Result of attempting to apply clearance data
    for an individual account.

    Clearance results data types must all be JSON
    serializable"""

    method: str
    delta: list[str]
    result: list[str]
    status: int
    message: str


def _format_codes_for_discord(codes: list[str]) -> str:
    """Render clearance codes as inline code snippets for Discord."""
    return ", ".join(f"`{c}`" for c in codes) if codes else "`(none)`"


def _format_clearance_update_for_discord(email: Email, result: ClearanceResult) -> str:
    """Render one clearance update result as Discord markdown."""
    method = result["method"]
    status = result["status"]
    requested = _format_codes_for_discord(result["delta"])
    icon = "✅" if status == 200 else "❌"

    lines = [f"- `{email}` `{method}` {icon}"]
    lines.append(f"  Requested: {requested}")
    if status == 200:
        lines.append(f"  Changed: {_format_codes_for_discord(result['result'])}")
    else:
        lines.append(f"  Error: {result['message']}")
        lines.append(f"  Status: `{status}`")
    return "\n".join(lines)


@page.route("/user/clearances", methods=["GET", "PATCH", "DELETE"])
@require_login_role(Role.AUTOMATION, redirect_to_login=False)
def user_clearances():
    """CRUD operations for member clearances.
    used to update clearances when instructor submits logs"""
    emails: list[Email] = [
        e.strip()
        for e in request.values.get("emails", "").split(",")
        if e.strip() != ""
    ]
    log.info(request.values)
    if len(emails) == 0:
        return Response("Missing required param 'emails'", status=400)
    results: dict[Email, ClearanceResult] = {}

    delta = []
    if request.method != "GET":
        delta = [c.strip() for c in request.values.get("codes").split(",")]
        if len(delta) == 0:
            return Response("Missing required param 'codes'", status=400)

    for e in emails:
        try:
            resolved = list(
                filter(
                    lambda d: d is not None,
                    [neon.resolve_clearance_code_full(d) for d in delta],
                )
            )
            if len(resolved) != len(delta):
                raise KeyError(
                    f"Could not fully resolve all codes: {delta}. Resolved codes: {resolved}"
                )

            results[e] = {
                "method": request.method,
                "delta": delta,
                "result": list(
                    mclearance.update(
                        e,
                        cast(mclearance.UpdateMethod, request.method),
                        resolved,
                    )
                ),
                "status": 200,
                "message": "success",
            }
        except RuntimeError as exc:
            results[e] = {
                "method": request.method,
                "delta": resolved,
                "result": [],
                "status": 500,
                "message": str(exc),
            }
        except KeyError as exc:
            results[e] = {
                "method": request.method,
                "delta": resolved,
                "result": [],
                "status": 404,
                "message": str(exc),
            }
        except TypeError as exc:
            results[e] = {
                "method": request.method,
                "delta": resolved,
                "result": [],
                "status": 400,
                "message": str(exc),
            }

    if request.method != "GET":
        comms.send_discord_message(
            "**Member clearance updates:**\n"
            + "\n".join(
                _format_clearance_update_for_discord(e, v) for e, v in results.items()
            ),
            "#membership-automation",
            blocking=False,
        )

    return Response(
        json.dumps(results),
        content_type="application/json",
        status=max(r["status"] for r in results.values()),
    )


@page.route("/admin/neon_membership_created_callback", methods=["POST"])
def neon_membership_created_callback():
    """Called whenever a new membership is created in Neon CRM.

    See https://developer.neoncrm.com/api/webhooks/membership-webhooks/
    """
    is_enabled = get_config(
        "neon/webhooks/new_membership/enabled", default=False, as_bool=True
    )
    if not is_enabled:
        log.info("Skipping new membership callback - not initialized")
        return Response("Membership initializer disabled via config", status=200)
    api_key = request.json.get("customParameters", {}).get("api_key")
    log.info("New membership callback received")
    roles = roles_from_api_key(api_key) or []
    if Role.AUTOMATION["name"] not in roles:
        log.warning("Membership callback not authorized; ignoring")
        return Response("Not authorized", status=400)

    data = request.json["data"]["membershipEnrollment"]
    account_id = data.get("accountId")
    membership_id = data.get("membershipId")
    membership_name = data.get("membershipName")
    fee = float(data.get("fee"))
    enrollment = data.get("enrollmentType")
    txn_status = request.json["data"]["transaction"].get("transactionStatus")
    log.info(
        f"NeonCRM new_membership callback: #{membership_id} (account #{account_id}) "
        f"{membership_name} for ${fee} ({enrollment} {txn_status})"
    )
    if fee < 10:
        log.info(f"Skipping init of atypical membership of ${fee}")
        return Response("Fee below threshold", 400)

    # We must make sure this is the only (i.e. first) membership for the account
    acct = neon_base.fetch_account(account_id, fetch_memberships=True, required=True)
    num_memberships = sum(1 for _ in acct.memberships())
    if num_memberships != 1:
        log.info(
            f"Member has {num_memberships} memberships; skipping new member init automation"
        )
        return Response("not a new member", status=200)

    if acct.account_automation_ran is not None:
        log.info(
            f"Skipping init of membership with auto_field_value={acct.account_automation_ran}"
        )
        return Response("Account already deferred", status=400)
    try:
        msgs = memauto.init_membership(
            account_id=account_id,
            membership_name=membership_name,
            membership_id=membership_id,
            email=acct.email,
            fname=acct.fname,
        )
    except Exception:
        comms.send_discord_message(
            "ERROR initializing membership "
            f"[#{membership_id}](https://protohaven.app.neoncrm.com/"
            f"np/admin/account/membershipDetail.do?id={membership_id}) for "
            f"[#{account_id}](https://protohaven.app.neoncrm.com/admin/accounts/{account_id}) "
            f"({acct.email}, {acct.fname}); see server logs for details. "
            "Account intervention may be needed.",
            "#membership-automation",
            blocking=False,
        )
        raise
    for msg in msgs:
        comms.send_email(msg.subject, msg.body, [acct.email], msg.html)
        log.info(f"Sent to {acct.email}: '{msg.subject}'")
        airtable.log_comms("neon_new_member_webhook", acct.email, msg.subject, "Sent")
        log.info("Logged to airtable")
    return Response("ok", status=200)


@page.route("/admin/maintenance", methods=["POST"])
@require_login_role(Role.AUTOMATION, redirect_to_login=False)
def tool_maintenance_submission():
    """Handle maintenance changes due to user submission"""
    data = request.json
    reporter = data["reporter"]
    tools = data["tools"]
    status = data["status"]
    summary = data["summary"]
    detail = data["detail"]
    urgent = data["urgent"]
    images = data["images"]
    create_task = data["create_task"]

    if create_task is True:
        tasks.add_tool_report_task(tools, summary, status, images, reporter, urgent)

    msg = (
        f"New Tool Report by {reporter}:\n"
        f"Tool(s): {', '.join(tools)}\n"
        f"Status: {status} {'(URGENT) ' if urgent else ''}- {summary}\n\n"
        f"{detail}\n\n"
        "See [all history](https://airtable.com/appbIlORlmbIxNU1L"
        "/shrb58zUuDBmcmTNQ/tblZbQcalfrvUiNM6)"
    )
    comms.send_discord_message(msg, "#maintenance", blocking=False)
    for tool in tools:
        mqtt.notify_maintenance(tool, status, summary)

    return "OK"


@page.route("/admin/asana_webhook", methods=["POST"])
def asana_webhook():  # pylint: disable=too-many-locals
    """Handle Asana webhooks for purchase request notifications.

    When a new task is created in the purchase_requests project, send a notification
    to the #supply-automation Discord channel.

    Security: This endpoint relies on the webhook URL being kept secret.
    Asana webhooks don't include signature verification by default.
    In production, consider adding IP whitelisting or a shared secret.
    """
    # Check if webhook is enabled
    is_enabled = get_config(
        "asana/webhooks/purchase_requests/enabled", default=False, as_bool=True
    )
    if not is_enabled:
        log.info(
            f"Skipping Asana webhook - not enabled in config (value: {is_enabled})"
        )
        return Response("Asana webhook disabled via config", status=200)

    # Handle webhook verification (Asana sends X-Hook-Secret for initial handshake)
    webhook_secret = request.headers.get("X-Hook-Secret")
    if webhook_secret:
        # This is a webhook verification request - echo back the secret
        response = Response("", status=200)
        response.headers["X-Hook-Secret"] = webhook_secret
        log.info(f"Asana webhook verification received with secret: {webhook_secret}")
        return response

    # Get the webhook payload
    if not request.is_json:
        log.warning("Asana webhook received without JSON content")
        return Response("Expected JSON payload", status=400)

    payload = request.json
    log.info(f"Received Asana webhook with {len(payload.get('events', []))} events")

    # Check if this is a task added event
    events = payload.get("events", [])
    for event in events:
        log.info(f"{event}")
        if (
            event.get("resource", {}).get("resource_type") == "task"
            and event.get("action") == "added"
        ):
            task_gid = event.get("resource", {}).get("gid")
            project_gid = event.get("parent", {}).get("gid")

            # Check if this is from the purchase_requests project
            purchase_requests_gid = get_config("asana/purchase_requests/gid")
            if str(project_gid) == str(purchase_requests_gid):
                # Fetch task details
                try:
                    task = tasks.get_task(task_gid)
                    task_url = (
                        f"https://app.asana.com/0/{purchase_requests_gid}/{task_gid}"
                    )

                    # Get notes/description if any
                    notes = task.get("notes", "")
                    if len(notes) < 16:
                        # Likely a premature webhook event; ignore it
                        log.warning(
                            "Ignoring too-early asana webhook for task "
                            f'{task_url} with notes "{notes}"'
                        )
                        continue

                    notes_preview = notes[:256] + "..." if len(notes) > 256 else notes
                    # Format Discord message
                    message = (
                        f"🛒 **New Purchase Request** - [link]({task_url})\n\n"
                        f"{notes_preview}"
                    )

                    # Send to Discord
                    comms.send_discord_message(
                        message, "#supply-automation", blocking=False
                    )
                    log.info(f"Sent purchase request notification for task {task_gid}")

                except Exception as e:  # pylint: disable=broad-exception-caught
                    message = f"Error processing Asana webhook for task {task_gid}: {e}"
                    log.error(message)
                    try:
                        comms.send_discord_message(
                            message, "#supply-automation", blocking=False
                        )
                    except Exception as e2:  # pylint: disable=broad-exception-caught
                        log.error(str(e2))
                    # Don't fail the webhook - Asana will retry
                    # Return 200 so Asana doesn't retry

    return Response("OK", status=200)
