"""Functions for interfacing with Bookstack, hosted at https://wiki.protohaven.org"""

from protohaven_api.config import get_config
from protohaven_api.integrations.data.connector import get as get_connector


def get_maintenance_data(book_slug):
    """Fetches maintenance information stored in Bookstack as tags"""
    thresh = get_config("bookstack/maintenance/approval_threshold")
    return get_connector().bookstack_request(
        "GET", f"/maintenance_data/{book_slug}?approval_threshold={thresh}"
    )


def get_class_docs_report():
    """Fetch documentation for classes using Bookstack tag system"""
    return get_connector().bookstack_request("POST", "/class_docs_report")


def get_tool_docs_summary():
    """Fetch summary of documentation for tools"""
    return get_connector().bookstack_request("GET", "/tool_docs_report")


def get_users() -> list[dict]:
    """Fetch all BookStack users (id, name, email, ...) via the REST API."""
    users: list[dict] = []
    offset = 0
    count = 500
    while True:
        rep = get_connector().bookstack_request(
            "GET", f"/api/users?count={count}&offset={offset}"
        )
        data = rep.get("data") or []
        users += data
        offset += len(data)
        total = rep.get("total")
        if not data or (total is not None and len(users) >= int(total)):
            break
    return users


def get_page_tags(page_id: int) -> list[dict]:
    """Fetch all tags for a BookStack page via the REST API."""
    page = get_connector().bookstack_request("GET", f"/api/pages/{page_id}")
    return page.get("tags") or []


def update_page_tags(page_id: int, tags: list[dict]) -> dict:
    """Replace all tags on a BookStack page via the REST API.

    Callers are responsible for preserving any non-tool_code tags by
    fetching the page first (see ``get_page_tags``).
    """
    return get_connector().bookstack_request(
        "PUT", f"/api/pages/{page_id}", json={"tags": tags}
    )


def fetch_db_backup(dest: str) -> int:
    """Fetches a backup of the postgres DB for the wiki"""
    return get_connector().bookstack_download("/backups/dump_db", dest)


def fetch_files_backup(dest: str) -> int:
    """Fetches an archive of all files uploaded to the wiki"""
    return get_connector().bookstack_download("/backups/dump_files", dest)
