"""Dev version of Connector class that operates on mock data"""

import logging
from functools import lru_cache
from json import loads
from typing import Literal

from protohaven_api.config import get_config
from protohaven_api.integrations.data import (
    dev_booked,
    dev_discord,
    dev_eventbrite,
    dev_google,
    dev_neon,
    dev_square,
    dev_wyze,
)
from protohaven_api.integrations.data.connector import Connector

log = logging.getLogger("integrations.data.dev_connector")


class DevConnector(Connector):
    """Dev version of Connector class"""

    def __init__(self):
        Connector.__init__(self)
        log.warning("DevConnector in use; mutations will not reach production")

    @lru_cache(maxsize=1)
    def db_format(
        self, base: str | None = None, tbl: str | None = None
    ) -> Literal["nocodb"] | Literal["airtable"]:
        """DevConnector retains the previous global db_mode behavior.

        Per-table routing from ``connector/nocodb_tables`` deliberately does
        not apply in dev mode.
        """
        return get_config("general/db_mode") or "nocodb"

    def _must_json(self, fn, *args, **kwargs):
        resp = fn(*args, **kwargs)
        status = resp.status_code
        content = resp.data
        if status != 200:
            raise RuntimeError(
                f"{fn}(args={args}, kwargs={kwargs}) returned {status}: {content}"
            )
        return loads(content)

    def neon_request(self, api_key, *args, **kwargs):
        """Make a neon request"""
        return self._must_json(dev_neon.handle, *args, **kwargs)

    def neon_session(self):
        """Create a new session using the requests lib, or dev alternative"""
        return dev_neon.Session()

    def google_form_submit(self, url, params):
        """Submit a google form with data"""
        log.info(
            f"\n============= DEV GOOGLE FORM SUBMISSION (FAKE) ===============\n"
            f"{url}\nparams {params}\n"
            "==========================================================\n"
        )

    def discord_webhook(self, webhook, content):
        """Send content to a Discord webhook"""
        log.info(
            f"\n============= DEV DISCORD MESSAGE {webhook} (FAKE) ===============\n"
            f"{content}\n"
            "==========================================================\n"
        )
        return dev_discord.Response()

    def email(self, subject, body, recipients, _):
        """Send an email via GMail SMTP"""
        log.info(
            f"\n============= DEV EMAIL MESSAGE (FAKE) ==========\n"
            f"To: {recipients}\n"
            f"Subject: {subject}\n\n"
            f"{body}\n\n"
            "==========================================================\n"
        )

    def _discord_fn(self, fn, args, kwargs):
        if not hasattr(dev_discord, fn):
            raise NotImplementedError(f"Function {fn} not implemented in dev_discord")
        return getattr(dev_discord, fn)(*args, **kwargs)

    def discord_bot_fn(self, fn, *args, **kwargs):
        """Executes a function synchronously on the discord bot"""
        return self._discord_fn(fn, args, kwargs)

    def discord_bot_genfn(self, fn, *args, **kwargs):
        """Properly interact with a generator function in the discord bot"""
        return self._discord_fn(fn, args, kwargs)

    def discord_bot_fn_nonblocking(self, fn, *args, **kwargs):
        """Executes a function synchronously on the discord bot"""
        return self._discord_fn(fn, args, kwargs)

    def booked_request(self, *args, **kwargs):
        """Make a request to the Booked reservation system"""
        return self._must_json(dev_booked.handle, *args, **kwargs)

    def attachment_upload(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, base, tbl, rec, field, filename, content_type, data
    ):
        """Dev mode: pretend the attachment was uploaded."""
        log.info(
            f"DEV attachment upload {base} {tbl} {rec} {field} {filename} "
            f"({len(data)} bytes)"
        )
        return (
            200,
            {
                "path": f"download/dev/{filename}",
                "title": filename,
                "mimetype": content_type,
                "size": len(data),
            },
        )

    def eventbrite_request(self, *args, **kwargs):
        """Make a request to the Booked reservation system"""
        return self._must_json(dev_eventbrite.handle, *args, **kwargs)

    def square_client(self):
        """Create and return Square API client"""
        return dev_square.Client()

    def asana_client(self):
        """Create and return an Asana API client"""
        raise NotImplementedError("Asana client not implemented in dev mode")

    @lru_cache(maxsize=1)
    def wyze_client(self):
        return dev_wyze.Client()

    def gcal_request(self, calendar_id, time_min, time_max):
        """Sends a calendar read request to Google Calendar"""
        return dev_google.get_calendar(calendar_id, time_min, time_max)

    def cache_server_request(  # pylint: disable=too-many-locals,too-many-return-statements,too-many-branches
        self, endpoint: str, params: dict
    ):
        """Dev mode: query the local AccountCache directly instead of making HTTP calls."""
        # Lazy import to avoid circular dependency at module load time
        from protohaven_api.integrations import (  # pylint: disable=import-outside-toplevel
            neon,
        )

        if endpoint == "/find_best_match":
            search: str = params.get("search", "")
            top_n: int = int(params.get("top_n", 10))
            score_cutoff: int = int(params.get("score_cutoff", 65))
            results: list[dict] = []
            for member in neon.cache.find_best_match(
                search, top_n=top_n, score_cutoff=score_cutoff
            ):
                results.append(
                    {
                        "neon_raw_data": member.neon_raw_data,
                        "neon_search_data": member.neon_search_data,
                        "neon_membership_data": member.neon_membership_data,
                        "airtable_bio_data": member.airtable_bio_data,
                    }
                )
            return results

        if endpoint == "/neon_id_from_booked_id":
            booked_id_str: str = params.get("booked_id", "")
            if not booked_id_str:
                return {"error": "booked_id parameter is required"}
            booked_id: int = int(booked_id_str)
            neon_id: str = neon.cache.neon_id_from_booked_id(booked_id)
            return {"neon_id": neon_id}

        if endpoint == "/get":
            key: str = params.get("key", "")
            if not key:
                return {"error": "key parameter is required"}
            fetch_if_missing: bool = str(params.get("fetch_if_missing", "1")) != "0"
            data = neon.cache.get(key, {}, fetch_if_missing=fetch_if_missing)
            result: dict = {}
            for neon_id, member in data.items():
                result[neon_id] = {
                    "neon_raw_data": member.neon_raw_data,
                    "neon_search_data": member.neon_search_data,
                    "neon_membership_data": member.neon_membership_data,
                    "airtable_bio_data": member.airtable_bio_data,
                }
            return result

        if endpoint == "/set_sign_in_recommendations":
            email_key: str = params.get("key", "")
            account_id: str = str(params.get("neon_id", ""))
            value: str = params.get("value", "")
            if not email_key or not account_id or not value:
                return {"error": "key, neon_id, and value parameters are required"}
            accounts = neon.cache.get(email_key, {}, fetch_if_missing=False) or {}
            member = accounts.get(account_id)
            if member is None:
                for cached_id, candidate in accounts.items():
                    if str(cached_id) == str(account_id):
                        member = candidate
                        break
            if member is None:
                return {"error": "member not found in cache"}
            member.set_sign_in_recommendations(value)
            neon.cache.update(member)
            return {"status": "OK"}

        raise ValueError(f"Unknown cache server endpoint: {endpoint}")
