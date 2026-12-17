"""Integration with an adjacent Headscale control plane.

Headscale exposes a small REST API under ``/api/v1``. This module keeps the
HTTP details here so command code can operate on plain dictionaries.
"""

import logging
from typing import Any

from protohaven_api.integrations.data.connector import get as get_connector

log = logging.getLogger("integrations.headscale")


def _list_from_response(rep: Any, key: str) -> list[dict[str, Any]]:
    """Normalize Headscale list responses.

    Headscale returns either a bare list or an object with a named list
    property (``{"users": [...]}`` / ``{"nodes": [...]}``).
    """
    if isinstance(rep, list):
        return rep
    if isinstance(rep, dict):
        value = rep.get(key)
        if isinstance(value, list):
            return value
    return []


def get_users() -> list[dict[str, Any]]:
    """Fetch all users in the tailnet."""
    return _list_from_response(
        get_connector().headscale_request("GET", "/api/v1/user"), "users"
    )


def get_nodes() -> list[dict[str, Any]]:
    """Fetch all nodes in the tailnet."""
    return _list_from_response(
        get_connector().headscale_request("GET", "/api/v1/node"), "nodes"
    )


def delete_node(node_id: str) -> None:
    """Delete a node from the tailnet by its Headscale node ID."""
    get_connector().headscale_request("DELETE", f"/api/v1/node/{node_id}")
