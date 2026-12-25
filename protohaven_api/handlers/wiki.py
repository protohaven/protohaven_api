"""API endpoints supporting the BookStack wiki editor UI"""

from flask import Blueprint

from protohaven_api.config import get_config
from protohaven_api.integrations import airtable, tasks

page = Blueprint("wiki", __name__)


@page.route("/wiki/tool_codes")
def wiki_tool_codes():
    """Return tools and their codes for BookStack `tool_code` tags."""
    return airtable.get_tool_code_options()


@page.route("/wiki/maintenance_options")
def wiki_maintenance_options():
    """Return valid `maint_level`/`maint_asana_section` values and maintenance books."""
    return {
        "levels": tasks.get_maintenance_levels(),
        "sections": tasks.get_maintenance_sections(),
        "books": get_config("bookstack/maintenance/books") or [],
    }
