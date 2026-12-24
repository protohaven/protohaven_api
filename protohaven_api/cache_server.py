"""
Standalone Flask server exposing AccountCache methods over HTTP.

Intended to be run as a separate process so caching can be scaled
independently from the main Flask application.

Endpoints:
  GET /find_best_match?search=...&top_n=10&score_cutoff=65
  GET /find_account_matches?search=...&top_n=5&score_cutoff=80
  GET /neon_id_from_booked_id?booked_id=<int>
  GET /get?key=<email>
  GET /get_by_neon_id?neon_id=<id>
  GET /get_by_discord_user?discord_user=<username>
  GET /set_sign_in_recommendations?key=<email>&neon_id=<id>&value=<value>

Usage:
  python -m protohaven_api.cache_server
  gunicorn protohaven_api.cache_server:app
"""

import logging
from typing import Any, Dict

from flask import Flask, Response, jsonify, request

from protohaven_api.config import get_config
from protohaven_api.integrations import neon
from protohaven_api.integrations.data.connector import Connector
from protohaven_api.integrations.data.connector import init as init_connector
from protohaven_api.integrations.data.dev_connector import DevConnector
from protohaven_api.integrations.models import Member

logging.basicConfig(level=get_config("general/log_level", "INFO").upper())
log = logging.getLogger("cache_server")
log.info("Creating cache server")

server_mode: str = get_config("general/server_mode").lower()


def _serialize_member(member: Member) -> Dict[str, Any]:
    """Serialize a Member object to its raw dataclass fields.

    Returns the underlying dataclass fields (neon_raw_data, neon_search_data,
    neon_membership_data, airtable_bio_data) so the Member can be fully
    reconstructed on the client side via Member(**data).
    """
    return {
        "neon_raw_data": member.neon_raw_data,
        "neon_search_data": member.neon_search_data,
        "neon_membership_data": member.neon_membership_data,
        "airtable_bio_data": member.airtable_bio_data,
    }


def create_app() -> Flask:
    """Create and configure the cache server Flask app.

    Also sets the module-level `app` for gunicorn compatibility.
    """
    fapp: Flask = Flask(__name__)

    # Initialize connector so AccountCache can make Neon API calls on cache miss
    log.info("Initializing connector (%s)", server_mode)
    init_connector(Connector if server_mode == "prod" else DevConnector)
    neon.cache.start()
    log.info("AccountCache started for cache_server")

    @fapp.route("/find_best_match")
    def find_best_match() -> tuple[Response, int] | Response:
        """Fuzzy-search for members by name/email.

        Query params:
            search: The search string (required)
            top_n: Max results to return (default 10)
            score_cutoff: Minimum fuzzy match score 0-100 (default 65)
        """
        search: str = request.args.get("search", "")
        if not search:
            return jsonify({"error": "search parameter is required"}), 400

        top_n: int = int(request.args.get("top_n", 10))
        score_cutoff: int = int(request.args.get("score_cutoff", 65))

        results: list[Dict[str, Any]] = []
        for member in neon.cache.find_best_match(
            search, top_n=top_n, score_cutoff=score_cutoff
        ):
            results.append(_serialize_member(member))

        return jsonify(results)

    @fapp.route("/find_account_matches")
    def find_account_matches() -> tuple[Response, int] | Response:
        """Fuzzy-match a name or (mistyped) email against cached accounts.

        Query params:
            search: The name or email address to match (required)
            top_n: Max results to return (default 5)
            score_cutoff: Minimum fuzzy match score 0-100 (default 80)
        """
        search: str = request.args.get("search", "")
        if not search:
            return jsonify({"error": "search parameter is required"}), 400

        top_n: int = int(request.args.get("top_n", 5))
        score_cutoff: int = int(request.args.get("score_cutoff", 80))

        return jsonify(
            neon.cache.find_account_matches(
                search, top_n=top_n, score_cutoff=score_cutoff
            )
        )

    @fapp.route("/neon_id_from_booked_id")
    def neon_id_from_booked_id() -> tuple[Response, int] | Response:
        """Look up the Neon ID associated with a Booked scheduler user ID.

        Query params:
            booked_id: The Booked scheduler user ID (required, integer)
        """
        booked_id_str: str = request.args.get("booked_id", "")
        if not booked_id_str:
            return jsonify({"error": "booked_id parameter is required"}), 400

        try:
            booked_id: int = int(booked_id_str)
        except ValueError:
            return jsonify({"error": "booked_id must be an integer"}), 400

        neon_id: str = neon.cache.neon_id_from_booked_id(booked_id)
        return jsonify({"neon_id": neon_id})

    @fapp.route("/get")
    def get_member() -> tuple[Response, int] | Response:
        """Look up members by email.

        Query params:
            key: The email address to look up (required)
            fetch_if_missing: Whether to fall back to Neon API on cache miss
                              (default "1", set to "0" to disable)
        """
        key: str = request.args.get("key", "")
        if not key:
            return jsonify({"error": "key parameter is required"}), 400

        fetch_if_missing: bool = request.args.get("fetch_if_missing", "1") != "0"
        data: Dict[str, Member] = neon.cache.get(
            key, {}, fetch_if_missing=fetch_if_missing
        )
        result: Dict[str, Dict[str, Any]] = {}
        for neon_id, member in data.items():
            result[neon_id] = _serialize_member(member)

        return jsonify(result)

    @fapp.route("/get_by_neon_id")
    def get_member_by_neon_id() -> tuple[Response, int] | Response:
        """Look up a single member by Neon ID without Neon API fallback.

        Query params:
            neon_id: The Neon account ID to look up (required)
        """
        neon_id: str = str(request.args.get("neon_id", ""))
        if not neon_id:
            return jsonify({"error": "neon_id parameter is required"}), 400

        member: Member | None = neon.cache.get_by_neon_id(neon_id)
        if member is None:
            return jsonify({"member": None})
        return jsonify({"member": _serialize_member(member)})

    @fapp.route("/get_by_discord_user")
    def get_member_by_discord_user() -> tuple[Response, int] | Response:
        """Look up members by Discord username.

        Query params:
            discord_user: The Discord username to look up (required)
        """
        discord_user: str = request.args.get("discord_user", "")
        if not discord_user:
            return jsonify({"error": "discord_user parameter is required"}), 400

        data: Dict[str, Member] = neon.cache.get_by_discord_user(discord_user)
        result: Dict[str, Dict[str, Any]] = {}
        for neon_id, member in data.items():
            result[neon_id] = _serialize_member(member)

        return jsonify(result)

    @fapp.route("/set_sign_in_recommendations")
    def set_sign_in_recommendations() -> tuple[Response, int] | Response:
        """Update the cached Sign In Recommendations field for an account.

        Query params:
            key: The email address used as the AccountCache key (required)
            neon_id: The Neon account ID to update (required)
            value: The new field value (required)
        """
        key: str = request.args.get("key", "")
        neon_id: str = str(request.args.get("neon_id", ""))
        value: str = request.args.get("value", "")
        if not key or not neon_id or not value:
            return (
                jsonify({"error": "key, neon_id, and value parameters are required"}),
                400,
            )

        accounts: Dict[str, Member] = (
            neon.cache.get(key, {}, fetch_if_missing=False) or {}
        )
        member: Member | None = accounts.get(neon_id)
        if member is None:
            for account_id, candidate in accounts.items():
                if str(account_id) == str(neon_id):
                    member = candidate
                    break
        if member is None:
            return jsonify({"error": "member not found in cache"}), 404

        member.set_sign_in_recommendations(value)
        neon.cache.update(member)
        return jsonify({"status": "OK"})

    return fapp


# Module-level app for gunicorn
app: Flask = create_app()

if __name__ == "__main__":
    # pylint: disable=invalid-name
    port: int = int(get_config("cache_server/port", 5001))
    log.info("Starting cache server on port %s", port)
    app.run(host="0.0.0.0", port=port)
