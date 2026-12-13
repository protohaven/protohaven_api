# pylint: disable=duplicate-code
"""handlers for main landing page"""

import datetime
import json
import logging
import time
from typing import Any

from flask import Blueprint, Response, current_app, redirect, request, session
from flask_sock import Sock

from protohaven_api.automation.classes import events as eauto
from protohaven_api.automation.membership import sign_in
from protohaven_api.config import get_config, safe_parse_datetime, tznow
from protohaven_api.integrations import booked, mqtt, neon
from protohaven_api.integrations.data.neon import CustomField
from protohaven_api.integrations.models import Event, Member
from protohaven_api.integrations.neon_base import set_custom_fields
from protohaven_api.integrations.schedule import fetch_shop_events
from protohaven_api.rbac import Role, require_login, require_login_role

page = Blueprint("index", __name__, template_folder="templates")

log = logging.getLogger("handlers.index")


@page.route("/")
@require_login
def index():
    """Redirect to the member page"""
    return redirect("/member")


@page.route("/whoami")
def whoami():
    """Returns data about the logged in user"""
    neon_account = session.get("neon_account")
    if not neon_account:
        return Response("You are not logged in", status=400)
    acct = Member.from_neon_fetch(neon_account)
    return {
        "fullname": acct.name,
        "email": acct.email,
        "neon_id": acct.neon_id,
        "clearances": acct.clearances,
        "roles": [v["name"] for v in (acct.roles or [])],
        "event_discount_pct": acct.event_discount_pct(),
    }


def _is_advertised_event(evt, now, until):
    """Return True when an event should be shown in the event ticker."""
    return bool(
        evt.start_date
        and now <= evt.start_date <= until
        and evt.registration
        and evt.attendee_count
        and evt.capacity > evt.attendee_count
    )


@page.route("/event_ticker")
def event_ticker():
    """Get upcoming events for advertisement purposes"""
    now = tznow()
    until = now + datetime.timedelta(days=30)
    result = []
    for evt in eauto.fetch_upcoming_events(back_days=0, published=True, tickets=True):
        if not _is_advertised_event(evt, now, until):
            continue
        result.append(
            {
                "url": evt.url,
                "name": evt.name,
                "date": evt.start_date.strftime("%b %-d, %-I%p"),
                "seats_left": evt.capacity - evt.attendee_count,
            }
        )
        if len(result) >= 3:
            break
    return result


@page.route("/welcome/_app/immutable/<typ>/<path>")
def welcome_svelte_files(typ, path):
    """Return svelte compiled static pages for welcome page"""
    return current_app.send_static_file(f"svelte/_app/immutable/{typ}/{path}")


@page.route("/logo_color.svg")
def welcome_logo():
    """Return svelte compiled static pages for welcome page"""
    return current_app.send_static_file("svelte/logo_color.svg")


def welcome_sock(ws):
    """Websocket for handling front desk sign-in process. Status is reported back periodically"""

    def _send_error_result():
        """Send a terminal response so the kiosk doesn't wait forever."""
        result = sign_in.result_base()
        result["notfound"] = True
        try:
            ws.send(json.dumps(result))
        except Exception:  # pylint: disable=broad-exception-caught
            log.exception("Failed to send welcome sign-in error response")
        return result

    try:
        data = json.loads(ws.receive())
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception("Failed to parse welcome sign-in request")
        return _send_error_result()

    def _send(msg, pct):
        ws.send(json.dumps({"msg": msg, "pct": pct}))

    try:
        if data["person"] == "member":
            result = sign_in.as_member(data, _send)
        else:  # if data["person"] == "guest":
            result = sign_in.as_guest(data)

        if result.get("status") == "Active":
            mqtt.notify_member_signed_in(result.get("neon_id"))
        ws.send(json.dumps(result))
        return result
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception("Error processing welcome sign-in")
        return _send_error_result()


def welcome_neon_ws(ws):  # pylint: disable=too-many-statements
    """Persistent websocket that listens for Neon ID badge scans and toast
    notifications via MQTT. Messages are forwarded to the Svelte frontend.
    Also tracks NFC device heartbeat and MQTT broker status, sending periodic
    status updates to the client.

    Note: mqtt.py subscribes using MQTTv5 "subscription groups", so messages
    only send to a single subscribed client.
    """
    log.info("welcome_neon_ws init")
    neon_signin_topic = get_config("mqtt/neon_signin_topic")
    neon_toast_topic = get_config("mqtt/neon_toast_topic")
    nfc_heartbeat_topic = get_config("mqtt/nfc_heartbeat_topic")
    nfc_written_topic = get_config("mqtt/nfc_written_topic")

    # Track NFC device heartbeat
    nfc_last_heartbeat = None

    def handle_message(topic: str, data: dict):
        """Forward MQTT message to the Svelte frontend"""
        ws.send(json.dumps({"origin": topic, "data": data}))

    def handle_nfc_heartbeat(_topic: str, data: dict):
        """Track NFC device heartbeats"""
        nonlocal nfc_last_heartbeat
        nfc_last_heartbeat = time.time()
        log.debug(f"NFC heartbeat received: {data}")

    def handle_nfc_written(topic: str, data: dict):
        """Handle NFC enrollment result: forward to frontend AND update Neon.

        If the Neon update fails, tell the frontend so the member is not left
        thinking their tag was enrolled when the write was not persisted.
        """
        handle_message(topic, data)
        if not _store_nfc_write_info(data):
            try:
                ws.send(
                    json.dumps(
                        {
                            "type": "nfc_enroll_error",
                            "message": (
                                "NFC tag was read, but the server could not "
                                "save it to Neon. Please see staff for help."
                            ),
                            "data": data,
                        }
                    )
                )
            except Exception:  # pylint: disable=broad-exception-caught
                log.exception("Failed to send NFC enrollment error to client")

    def send_status():
        """Send NFC/MQTT connection status to the client"""
        mqtt_connected = mqtt_client and mqtt_client.c.is_connected()
        nfc_age = (
            None if nfc_last_heartbeat is None else time.time() - nfc_last_heartbeat
        )
        ws.send(
            json.dumps(
                {
                    "type": "status",
                    "server_mqtt_connected": bool(mqtt_connected),
                    "nfc_heartbeat_age_sec": nfc_age,
                }
            )
        )

    mqtt_client = mqtt.get()
    if mqtt_client:
        mqtt_client.register_topic_callback(neon_signin_topic, handle_message)
        mqtt_client.register_topic_callback(neon_toast_topic, handle_message)
        # Heartbeat is delivered to all connected clients
        mqtt_client.register_topic_callback(
            nfc_heartbeat_topic, handle_nfc_heartbeat, as_group=False
        )
        # NFC writes are sent to all connected clients; only those
        # in an enrollment flow actually use the message
        mqtt_client.register_topic_callback(
            nfc_written_topic, handle_nfc_written, as_group=False
        )
        log.info("Registered welcome_neon_ws listeners")
    else:
        log.info("MQTT client not set up; aborting")
        return Response("MQTT client not set up", status=500)
    try:
        # Send initial status
        send_status()
        while True:
            data = ws.receive(timeout=5)
            if data is None:
                # Timeout — send periodic status update
                send_status()
                continue
            msg = json.loads(data)
            if msg.get("type") == "ping":
                ws.send(json.dumps({"type": "pong"}))
    finally:
        if mqtt_client:
            mqtt_client.unregister_topic_callback(neon_signin_topic, handle_message)
            mqtt_client.unregister_topic_callback(neon_toast_topic, handle_message)
            mqtt_client.unregister_topic_callback(
                nfc_heartbeat_topic, handle_nfc_heartbeat, as_group=False
            )
            mqtt_client.unregister_topic_callback(
                nfc_written_topic, handle_nfc_written, as_group=False
            )
    log.info("Neon sign-in WS listener ended")


def setup_sock_routes(app):
    """Set up all websocket routes; called by main.py"""
    sock = Sock(app)
    sock.route("/welcome/ws")(welcome_sock)
    sock.route("/welcome/neon_ws")(welcome_neon_ws)


@page.route("/welcome", methods=["GET"])
def welcome_signin():
    """Sign-in page at front desk"""
    return current_app.send_static_file("svelte/welcome.html")


@page.route("/welcome/announcement_ack", methods=["POST"])
def acknowledge_announcements():
    """Set the acknowledgement date to `now` so prior announcements
    are no longer displayed"""
    data = request.json
    m = list(neon.search_members_by_email(data["email"]))
    if len(m) == 0:
        raise KeyError("Member not found")
    neon.update_announcement_status(m[0].neon_id)
    return {"status": "OK"}


@page.route("/welcome/recommendations_opt_out", methods=["POST"])
def recommendations_opt_out():
    """Opt the signing-in member out of future class recommendations.

    Writes ``opted out YYYY-MM-DD`` to the member's Sign In Recommendations
    custom field and updates AccountCache so the kiosk does not show more
    recommendations while the Neon cache is still warm.
    """
    data = request.json or {}
    email = str(data.get("email", "") or "").strip()
    neon_id = str(data.get("neon_id", "") or "").strip()
    if not neon_id and not email:
        return Response("email or neon_id is required", status=400)

    value = "opted out " + tznow().strftime("%Y-%m-%d")
    if not neon_id:
        accounts = neon.cached_get(email) or {}
        members = [m for m in accounts.values() if m.neon_id != m.company_id]
        if not members:
            raise KeyError("Member not found")
        neon_id = members[0].neon_id
        email = members[0].email or email

    neon.set_sign_in_recommendations(neon_id, value)
    try:
        neon.cache_sign_in_recommendations(email, neon_id, value)
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception("Failed to update cached sign-in recommendations")
    return {"status": "OK"}


@page.route("/welcome/recommendations_opt_in", methods=["POST"])
def recommendations_opt_in():
    """Clear the recommendation opt-out state for the signing-in member.

    Writes a JSON state with ``opted_out=false`` so recommendation
    suppression is removed while keeping the field non-empty for the cache
    server update path.
    """
    data = request.json or {}
    email = str(data.get("email", "") or "").strip()
    neon_id = str(data.get("neon_id", "") or "").strip()
    if not neon_id and not email:
        return Response("email or neon_id is required", status=400)

    value = '{"opted_out": false}'
    if not neon_id:
        accounts = neon.cached_get(email) or {}
        members = [m for m in accounts.values() if m.neon_id != m.company_id]
        if not members:
            raise KeyError("Member not found")
        neon_id = members[0].neon_id
        email = members[0].email or email

    neon.set_sign_in_recommendations(neon_id, value)
    try:
        neon.cache_sign_in_recommendations(email, neon_id, value)
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception("Failed to update cached sign-in recommendations")
    return {"status": "OK"}


@page.route("/member/enroll_nfc", methods=["POST"])
def member_enroll_nfc():
    """Initiate NFC tag enrollment for a user.

    Expects JSON body: {neon_id, email}
    Publishes an MQTT message to the NFC kiosk device to begin enrollment.
    """
    nfc_enroll_topic = get_config("mqtt/nfc_enroll_topic")
    data = request.json
    if not data:
        return Response("JSON body required", status=400)

    neon_id = str(data.get("neon_id", "")).strip()
    email = str(data.get("email", "")).strip()

    if not neon_id or not email:
        return Response("neon_id and email fields are required", status=400)

    log.info(f"Initiating NFC enrollment for neon_id={neon_id}, email={email}")

    mqtt_client = mqtt.get()
    if not mqtt_client or not mqtt_client.c.is_connected():
        return Response("MQTT client not available", status=503)

    try:
        mqtt_client.c.publish(
            nfc_enroll_topic,
            json.dumps({"neon_id": neon_id, "email": email}),
        )
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception("Failed to publish NFC enrollment request")
        return Response("Failed to publish NFC enrollment request", status=503)

    log.info(f"Published enrollment request to {nfc_enroll_topic}")

    return {"status": "ok", "message": "Enrollment initiated"}


def _store_nfc_write_info(data: dict):
    """Handle an NFC enrollment result from the kiosk device.

    Expects payload: {neon_id, timestamp, nfc_id}
    Appends the enrollment to the user's NFC Token IDs custom field (ID 168).
    If too many have been enrolled, older token information
    is deleted.
    """
    max_tracked_tokens = get_config("mqtt/nfc_max_tracked_tokens", default=3)
    neon_id = str(data.get("neon_id", "")).strip()
    timestamp = data.get("timestamp", "")
    nfc_id = str(data.get("nfc_id", "")).strip()

    if not neon_id or not timestamp or not nfc_id:
        log.error(f"Invalid nfc_written payload (missing fields): {data}")
        return False

    log.info(
        f"Processing NFC enrollment: neon_id={neon_id}, "
        f"timestamp={timestamp}, nfc_id={nfc_id}"
    )

    try:
        m = neon.search_member_by_neon_id(
            neon_id,
            fields=[CustomField.NFC_TOKEN_IDS],
        )
        existing_tokens = m.nfc_token_ids if m else []
        existing_tokens.append((timestamp, nfc_id))
        existing_tokens = existing_tokens[-max_tracked_tokens:]

        # Update Neon custom field
        set_custom_fields(
            neon_id,
            (CustomField.NFC_TOKEN_IDS, json.dumps(existing_tokens)),
        )
        log.info(f"Updated NFC Token IDs for neon_id={neon_id}: {existing_tokens}")
        return True
    except Exception as e:  # pylint: disable=broad-exception-caught
        log.error(f"Failed to update NFC Token IDs for neon_id={neon_id}: {e}")
        return False


@page.route("/class_listing", methods=["GET"])
def class_listing():
    """Returns a list of classes that are upcoming"""
    result = []
    for evt in eauto.fetch_upcoming_events(back_days=0, merge_airtable=True):
        result.append(
            {
                "id": evt.event_id,
                "name": evt.name,
                "timestamp": evt.start_date.isoformat(),
                "description": evt.description,
                "day": evt.start_date.strftime("%A, %b %-d"),
                "time": evt.start_date.strftime("%-I:%M %p"),
                "airtable_data": evt.airtable_data,
            }
        )
    result.sort(key=lambda c: c["timestamp"])
    return result


@page.route("/neon_lookup", methods=["POST"])
@require_login_role(
    Role.SHOP_TECH_LEAD,
    Role.STAFF,
    Role.EDUCATION_LEAD,
    Role.SHOP_TECH,
    redirect_to_login=False,
)
def neon_id_lookup():
    """Look up basic info of a user in Neon based on a search by name or email"""
    result: list[dict[str, Any]] = []
    search = request.values.get("search")
    if search is None:
        log.info("No search data provided")
        return result
    for i in neon.cached_find_best_match(
        search, score_cutoff=int(request.values.get("min_score") or 65)
    ):
        result.append(
            {
                "neon_id": i.neon_id,
                "name": f"{i.fname} {i.lname}",
                "email": i.email,
                "display": f"{i.fname} {i.lname} (#{i.neon_id})",
            }
        )
    return result


@page.route("/events", methods=["GET"])
def events_static():
    """Events dashboard"""
    return current_app.send_static_file("svelte/events.html")


@page.route("/events/_app/immutable/<typ>/<path>")
def events_svelte_files(typ, path):
    """Return svelte compiled static pages for welcome page"""
    return current_app.send_static_file(f"svelte/_app/immutable/{typ}/{path}")


@page.route("/events/attendees")
def events_dashboard_attendee_count():
    """Gets the attendee count for a given event, by its neon ID"""
    event_id = request.args.get("id")
    if event_id is None:
        raise RuntimeError("Requires param id")
    evt = eauto.fetch_event(event_id, attendees=True)
    if evt:
        return str(evt.attendee_count)
    return "0"


@page.route("/events/tickets")
def event_ticket_info():
    """Gets the attendee count for a given event, by its neon ID"""
    event_id = request.args.get("id")
    if event_id is None:
        raise RuntimeError("Requires param id")
    evt = eauto.fetch_event(event_id, tickets=True)
    tickets = []
    for t in evt.ticket_options:
        # While this is technically a no-op, it's a reminder that this response
        # format is expected to have exactly these fields when fetched from the
        # protohaven-events wordpress plugin.
        tickets.append({k: t[k] for k in ("id", "name", "price", "total", "sold")})
    return tickets


def humanize_sessions(evt: Event) -> str | None:
    """Humanized version of timing info based on
    the session data from Airtable"""
    if not evt.airtable_data:
        return None
    ss = evt.sessions
    if len(ss) == 0:
        return None

    durations = {round((s[1] - s[0]).total_seconds() / 60 / 60, 1) for s in ss}
    d = list(durations)[0]
    dstr = str(int(d) if d % 1 == 0 else round(d, 1))

    if len(durations) == 1 and len(ss) == 1:
        return f"Single {dstr}h Class"
    if len(durations) != 1:
        return f"{len(ss)} Sessions, Various Times"

    # Else single duration for all sessions
    return f"{len(ss)} Sessions, {dstr}h Each"


@page.route("/events/upcoming")
def upcoming_events():
    """Show relevant upcoming events."""
    events = []
    now = tznow()
    for evt in eauto.fetch_upcoming_events(merge_airtable=True):
        # Don't list private instruction, expired classes,
        # or classes without dates
        if not evt.start_date or evt.in_blocklist() or evt.end_date < now:
            continue
        events.append(
            {
                "id": evt.event_id,
                "name": evt.name,
                "description": evt.description,
                "instructor": evt.instructor_name,
                "start": evt.start_date.isoformat(),
                "end": evt.end_date.isoformat(),
                # Javascript is atrocious at correctly formatting
                # dates and times; we do this in python for EST/EDT consistency
                # across browsers and locale settings
                "humanized_start": evt.start_date.strftime("%a, %b %d, %I:%M%p"),
                "humanized_session_info": humanize_sessions(evt),
                "category": evt.display_category,
                "level": evt.display_level,
                "capacity": evt.capacity,
                "url": evt.url,
                "image_url": evt.image_url,
                "registration": evt.registration
                and evt.start_date - datetime.timedelta(hours=24) > now,
            }
        )

    events.sort(key=lambda e: e["start"])
    return {"now": now.isoformat(), "events": events}


@page.route("/events/shop")
def get_shop_events():
    """Show shop events."""
    shop_events = []
    for e, dates in fetch_shop_events().items():
        for start, _ in dates:
            start = safe_parse_datetime(start)
            shop_events.append({"name": e, "start": start})
    shop_events.sort(key=lambda v: v["start"])
    return shop_events


@page.route("/events/reservations")
def get_event_reservations():
    """Show reservations for the rest of the day."""
    reservations = []
    now = tznow()

    for r in booked.cache["reservations"]:
        start = r["startDate"]
        end = r["endDate"]
        open_time = now.replace(hour=10, minute=0, second=0, microsecond=0)
        close_time = now.replace(hour=22, minute=0, second=0, microsecond=0)
        tool_area, tool_name = [t.strip() for t in r["resourceName"].split("-", 1)]

        # We specifically want to include reservations
        # that have started but are still active.
        # We do NOT want reservations which are already over.
        if end > now:
            reservations.append(
                {
                    "ts": start.isoformat(),
                    "start": (
                        start.strftime("%-I:%M %p") if start > open_time else "open"
                    ),
                    "end": end.strftime("%-I:%M %p") if end < close_time else "close",
                    "name": f"{r['firstName']} {r['lastName']}",
                    "resource": tool_name,
                    "id": r["referenceNumber"],
                    "area": tool_area,
                }
            )
    return reservations
