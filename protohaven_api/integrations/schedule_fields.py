"""Field-name mapping for the Class Automation Schedule table.

Airtable names fields that are looked up from a linked ``Class`` record with
``(from Class)`` appended (for example, ``Short Description (from Class)``).
When the Schedule table is unlinked from Class Templates, those same values
live in ordinary fields without the suffix (``Short Description``).

The switch is controlled by the
``AIRTABLE_CLASS_AUTOMATION_LINKED_SCHEDULE_FIELDS`` environment variable via
``config.yaml``.
"""

from protohaven_api.config import get_config

CONFIG_PATH = "airtable/class_automation/linked_schedule_fields"
DEFAULT_LINKED = True

# Base names of fields that are looked up from Class Templates on Schedule
# rows. These are the fields that must be copied onto unlinked rows when a
# class is scheduled.
SCHEDULE_TEMPLATE_FIELDS = (
    "Hours",
    "Days",
    "Name",
    "Period",
    "Capacity",
    "Name (from Area)",
    "Image Link",
    "Form Name (from Clearance)",
    "Price",
    "Summary (max 140 chars)",
    "Short Description",
    "What you Will Create",
    "What to Bring/Wear",
    "Clearances Earned",
    "Age Requirement",
    "Supply Cost",
    "Category",
    "Level",
    "Eventbrite",
)


def linked_schedule_fields_enabled() -> bool:
    """Return True when Schedule uses linked Class Template field names."""
    return get_config(CONFIG_PATH, default=DEFAULT_LINKED, as_bool=True)


def schedule_field(base_name: str) -> str:
    """Return the configured Schedule field name for a Class Template field."""
    if linked_schedule_fields_enabled():
        return f"{base_name} (from Class)"
    return base_name
