"""A controller/driver for MQTT communications to `protohaven_embedded` devices."""

import json
import logging
import socket
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt
from paho.mqtt.enums import MQTTProtocolVersion

from protohaven_api.config import get_config

log = logging.getLogger("integrations.mqtt")


class TopicResource:  # pylint: disable=too-few-public-methods
    """Resource names for use in MQTT topics"""

    TOOL = "tool"
    USER = "user"
    SELF = "self"
    ACTION = "action"


class TopicAttribute:  # pylint: disable=too-few-public-methods
    """Attribute names for use in MQTT topics"""

    MAINTENANCE = "maint"
    RESERVATION = "resrv"
    HEARTBEAT = "heartbeat"
    SIGNIN = "signin"
    CLEARANCE = "clearance"


class Client:
    """An MQTT client for managing shop signals"""

    HEARTBEAT_PD_SEC = 5.0

    def __init__(self, notify_discord_cb):
        # Note: we use MQTTv5 to support shared subscription groups.
        self.c = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            protocol=MQTTProtocolVersion.MQTTv5,
        )
        self.notify_discord_cb = notify_discord_cb
        self._topic_callbacks = {}  # topic -> list of callbacks
        self._topic_groups = {}  # topic -> bool (True = shared subscription group)
        self._topic_callbacks_lock = threading.Lock()

        # For topics we subscribe to on all gunicorn workers,
        # we use MQTT5 shared subscription groups so that messages are only
        # delivered to one worker. This prevents duplicate handling.
        # https://www.hivemq.com/blog/mqtt5-essentials-part7-shared-subscriptions/
        #
        # Note that subscribe/unsubscribe requires the $share/group1/ prefix, but
        # `topic` values passed to the handler do not include this prefix.
        self._subscription_group = (
            get_config("mqtt/shared_subscription_group") or "group1"
        )

    def _start(self):
        self.c.on_connect = self.on_connect
        self.c.on_message = self.on_message
        cert_path = get_config("mqtt/ca_cert_path").strip()
        if cert_path != "":
            self.c.tls_set(cert_path)
        self.c.username_pw_set(get_config("mqtt/username"), get_config("mqtt/password"))
        self.c.connect(
            get_config("mqtt/host"),
            get_config("mqtt/port"),
            get_config("mqtt/keepalive_sec"),
        )

    def _group_topic(self, topic) -> str:
        """Convert a topic to a group topic for single-worker message actions.
        See self._subscription_group comment in __init__ of this class"""
        if topic.startswith("$share"):
            return topic
        return str(Path(f"$share/{self._subscription_group}") / topic)

    def register_topic_callback(self, topic, callback, as_group=True):
        """Register a callback for messages on a specific MQTT topic.
        The callback will be called with (topic, payload) for each message.
        If already subscribed, just adds the callback to the list.
        Topics are registered within a topic group by default.
        """
        with self._topic_callbacks_lock:
            if topic not in self._topic_callbacks:
                self._topic_callbacks[topic] = []
                self._topic_groups[topic] = as_group
                if self.c.is_connected():
                    t = self._group_topic(topic) if as_group else topic
                    self.c.subscribe(t)
                    log.info(f"Subscribed to {t}")
            self._topic_callbacks[topic].append(callback)

    def unregister_topic_callback(self, topic, callback, as_group=True):
        """Unregister a previously registered callback for a topic."""
        with self._topic_callbacks_lock:
            if topic in self._topic_callbacks:
                self._topic_callbacks[topic] = [
                    cb for cb in self._topic_callbacks[topic] if cb is not callback
                ]
                if not self._topic_callbacks[topic]:
                    del self._topic_callbacks[topic]
                    topic_as_group = self._topic_groups.pop(topic, as_group)
                    if self.c.is_connected():
                        self.c.unsubscribe(
                            self._group_topic(topic) if topic_as_group else topic
                        )
                        log.info(f"Unsubscribed from {topic}")

    def on_connect(
        self, _, userdata, flags, reason_code, properties
    ):  # pylint:disable=unused-argument
        """Connection update events"""

        log.info(f"Connected with result code {reason_code}")
        for sub in (self._group_topic("protohaven_api/v1/notify_discord"),):
            log.info(f"Subscribing to {sub}")
            self.c.subscribe(sub)
            log.info(f"Subscribed to {sub}")

        # Re-subscribe to any registered topic callbacks, preserving each
        # topic's original shared/group subscription behavior.
        with self._topic_callbacks_lock:
            for topic in self._topic_callbacks:
                topic_as_group = self._topic_groups.get(topic, True)
                t = self._group_topic(topic) if topic_as_group else topic
                self.c.subscribe(t)
                log.info(f"Subscribed to {t}")

    def on_message(self, _, userdata, msg):  # pylint:disable=unused-argument
        """Receive messages from MQTT"""
        # Wrap in a big ol' try as any uncaught exception kills the thread
        try:
            log.info(f"RECV {msg.topic}: {msg.payload[:128]}...")
            data = json.loads(msg.payload)

            if msg.topic == "protohaven_api/v1/notify_discord":
                if not data.get("channel") or not data.get("message"):
                    log.error(
                        "`channel` and `message` required for discord notiication"
                    )
                else:
                    self.notify_discord_cb(
                        data["message"], data["channel"], blocking=False
                    )

            # Dispatch to registered topic callbacks
            with self._topic_callbacks_lock:
                for topic, callbacks in list(self._topic_callbacks.items()):
                    if mqtt.topic_matches_sub(topic, msg.topic) and len(callbacks) > 0:
                        # Only one callback may fire per topic; we just pick
                        # the last one.
                        cb = callbacks[-1]
                        try:
                            cb(msg.topic, data)
                        except Exception as e:  # pylint: disable=broad-exception-caught
                            log.warning(f"Topic callback error for {msg.topic}: {e}")
        except Exception as e:  # pylint: disable=broad-exception-caught
            log.warning(f"on_message error: {e}")

    def _fmt_topic(self, resource, resource_id, attribute):
        """Constructs topic name based on the type of message being sent"""
        return f"protohaven_api/v1/{resource}/{resource_id}/{attribute}"

    def pub(self, resource, resource_id, attribute, payload):
        """Publish a message using standard topic formatting"""
        if not isinstance(payload, str):
            payload = json.dumps(payload)
        return self.c.publish(
            self._fmt_topic(resource, resource_id, attribute), payload
        )

    def _notify_heartbeat(self):
        """A periodic message published to reassure listeners that the server is operational"""
        return self.pub(
            TopicResource.SELF, socket.gethostname(), TopicAttribute.HEARTBEAT, "1"
        )

    def run_forever(self):
        """Starts up dependent threads and loops forever"""
        self._start()
        threading.Thread(target=client.c.loop_forever, daemon=True).start()
        while True:
            time.sleep(self.HEARTBEAT_PD_SEC)
            self._notify_heartbeat()


client = None  # pylint: disable=invalid-name


def run(notify_discord_cb):
    """Run the MQTT client"""
    global client  # pylint: disable=global-statement
    log.info("Initializing MQTT client")
    client = Client(notify_discord_cb)
    client.run_forever()


def get():
    """Gets the client"""
    return client


def notify_reservation(tool_code, ref, start_time, end_time, user_id):
    """Notify that equipment is being reserved"""
    if not client:
        return None
    return client.pub(
        TopicResource.TOOL,
        tool_code,
        TopicAttribute.RESERVATION,
        {
            "ref": ref,
            "start": start_time,
            "end": end_time,
            "uid": user_id,
        },
    )


def notify_maintenance(tool_code, status, reason):
    """Notify that equipment maintenance status is changing"""
    if not client:
        return None
    return client.pub(
        TopicResource.TOOL,
        tool_code,
        TopicAttribute.MAINTENANCE,
        {"status": status, "reason": reason},
    )


def notify_member_signed_in(user_id):
    """Notify that a user has signed in at the front desk"""
    if not client:
        return None
    return client.pub(TopicResource.USER, user_id, TopicAttribute.SIGNIN, "1")


def notify_clearance(user_id: str, tool_code: str, added: bool = True):
    """Notify that a user's clearance has been added or removed"""
    if not client:
        return None
    return client.pub(
        TopicResource.TOOL,
        tool_code,
        TopicAttribute.CLEARANCE,
        {"uid": user_id, "added": added, "level": "MEMBER"},
    )
