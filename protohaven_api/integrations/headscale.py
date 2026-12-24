"""Integration with an adjacent Headscale control plane.

Headscale v0.30+ serves its own REST API under ``/api/headscale/v0``. That is
what the ``headscale`` CLI uses, and it is the only API that reports a node's
``createdBy`` user (needed to attribute tagged nodes to a person) and its
``owner`` (which replaces the old ``user`` field). The legacy gRPC-gateway API
under ``/api/v1`` reports tagged nodes as owned by the shared
``tagged-devices`` user, with no way back to their creator, so it is not used
here.

This module keeps the HTTP details here so command code can operate on plain
dictionaries.
"""

import logging
from typing import Any

from protohaven_api.integrations.data.connector import get as get_connector

log = logging.getLogger("integrations.headscale")

# Headscale's own REST API (v0.30+).
API_PREFIX = "/api/headscale/v0"
# Rows requested per page; the API caps this at 1000 and defaults to 25.
PAGE_SIZE = 250
# Safety valve so a misbehaving `nextPageToken` can't loop forever.
MAX_PAGES = 200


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


def _paged_list(api_suffix: str, key: str) -> list[dict[str, Any]]:
    """Walk every page of a list endpoint."""
    results: list[dict[str, Any]] = []
    token = None
    for page in range(MAX_PAGES):
        params: dict[str, Any] = {"pageSize": PAGE_SIZE}
        if token:
            params["pageToken"] = token
        rep = get_connector().headscale_request(
            "GET", f"{API_PREFIX}{api_suffix}", params=params
        )
        results.extend(_list_from_response(rep, key))
        token = rep.get("nextPageToken") if isinstance(rep, dict) else None
        if not token:
            return results
        if page == MAX_PAGES - 1:
            log.warning(
                f"Stopped paging {api_suffix} after {MAX_PAGES} pages with "
                f"{len(results)} result(s); more may exist"
            )
    return results


def get_users() -> list[dict[str, Any]]:
    """Fetch all users in the tailnet."""
    return _paged_list("/users", "users")


def get_nodes() -> list[dict[str, Any]]:
    """Fetch all nodes in the tailnet."""
    return _paged_list("/nodes", "nodes")


def delete_node(node_id: str) -> None:
    """Delete a node from the tailnet by its Headscale node ID."""
    get_connector().headscale_request("DELETE", f"{API_PREFIX}/nodes/{node_id}")
