"""Asana task integration methods"""

import datetime
import json
import logging
from functools import lru_cache

from protohaven_api.config import get_config, safe_parse_datetime, tznow
from protohaven_api.integrations import airtable_base
from protohaven_api.integrations.data.connector import get as get_connector


def _use_db():
    return get_config("general/server_mode").lower() == "dev"


def _sections():
    """Fetches the sections API client via the connector module"""
    return get_connector().asana_sections()


def _tasks():
    """Fetches the asana client via the connector module"""
    return get_connector().asana_tasks()


def _projects():
    """Fetches the projets API client via connector"""
    return get_connector().asana_projects()


def get_all_projects():
    """Get all projects in the Protohaven workspace"""
    return _projects().get_projects_for_workspace(
        get_config("asana/gid"), {}, opt_pretty=True
    )


def get_tech_ready_tasks(modified_before):
    """Get tasks assigned to techs"""
    if _use_db():
        for rec in airtable_base.get_all_records("tasks", "shop_and_maintenance_tasks"):
            yield (
                rec["fields"]["Name"],
                (
                    safe_parse_datetime(rec["fields"]["UpdatedAt"])
                    if rec["fields"]["UpdatedAt"]
                    else None
                ),
                rec["fields"]["Section"],
            )
        return

    for t in _tasks().search_tasks_for_workspace(
        get_config("asana/gid"),
        {
            "projects.all": get_config("asana/shop_and_maintenance_tasks/gid"),
            "completed": False,
            "modified_on.before": modified_before.strftime("%Y-%m-%d"),
            "tags.all": get_config("asana/shop_and_maintenance_tasks/tags/tech_ready"),
            "opt_fields": ",".join(
                [
                    "name",
                    "modified_at",
                    "custom_fields.name",
                    "custom_fields.number_value",
                    "custom_fields.text_value",
                    "memberships.section",
                ]
            ),
        },
    ):
        yield (
            t["name"],
            safe_parse_datetime(t["modified_at"]),
            t.get("section", {}).get("gid"),
        )


def get_project_tracker(include_complete=False):
    """Get status of proposals sent to ops committee"""
    section_map = {
        v: k
        for k, v in (get_config("asana/project_tracker/section_gids") or {}).items()
    }

    def _build(name, completed, section_gid, modified_at):
        if not include_complete and completed:
            return None
        # Resolve section - resistant to renaming in Asana
        section_gid = section_map.get(section_gid) or section_gid
        return (name, section_gid, completed, safe_parse_datetime(modified_at))

    if _use_db():
        for t in airtable_base.get_all_records("tasks", "project_tracker"):
            b = _build(
                t["fields"]["Name"],
                t["fields"]["Completed"],
                t["fields"]["Section GID"],
                t["fields"]["Modified"],
            )
            if b:
                yield b
    else:
        for p in _tasks().get_tasks_for_project(
            get_config("asana/project_tracker/gid"),
            {
                "opt_fields": ",".join(
                    ["completed", "name", "memberships.section", "modified_at"]
                ),
            },
        ):
            b = _build(
                p.get("name"),
                p.get("completed"),
                p.get("section", {}).get("gid"),
                p.get("modified_at"),
            )
            if b:
                yield b


def get_project_requests():
    """Get project requests submitted by members & nonmembers"""
    return _tasks().get_tasks_for_project(
        get_config("asana/project_requests"),
        {
            "opt_fields": ",".join(["completed", "notes", "name"]),
        },
    )


def get_private_instruction_requests():
    """Get instruction requests submitted by members"""
    if _use_db():
        for rec in airtable_base.get_all_records("tasks", "private_instruction"):
            yield {**rec["fields"], "created_at": rec["fields"]["Created time"]}
    else:
        yield from _tasks().get_tasks_for_project(
            get_config("asana/private_instruction_requests"),
            {
                "opt_fields": ",".join(["completed", "notes", "name", "created_at"]),
            },
        )


def get_with_onhold_section(project, exclude_on_hold=False, exclude_complete=False):
    """Gets a list of tasks in the project, optionally filtering by completion state
    or presence in an "On Hold" section"""
    cfg = get_config("asana")[project]
    section_map = {v: k for k, v in (cfg.get("section_gids") or {}).items()}

    def _build(name, completed, section_gids, modified_at, gid=None):
        if exclude_complete and completed:
            return None
        if exclude_on_hold and section_gids and cfg["on_hold_section"] in section_gids:
            return None
        if isinstance(modified_at, str):
            modified_at = safe_parse_datetime(modified_at)
        section_gids = [section_map.get(g) or g for g in section_gids]
        result = {
            "name": name,
            "completed": completed,
            "sections": section_gids,
            "modified_at": modified_at,
        }
        if gid is not None:
            result["gid"] = gid
        return result

    if _use_db():
        for t in airtable_base.get_all_records("tasks", project):
            b = _build(
                t["fields"]["Name"],
                t["fields"]["Completed"],
                [t["fields"]["Section GID"]],
                t["fields"]["Modified"],
                t.get("id"),
            )
            if b:
                yield b
        return

    for req in _tasks().get_tasks_for_project(
        cfg["gid"],
        {
            "opt_fields": ",".join(
                ["completed", "name", "memberships.section", "modified_at"]
            ),
        },
    ):
        section_gids = [
            m.get("section", {}).get("gid") for m in req.get("memberships", [])
        ]
        b = _build(
            req.get("name"),
            req.get("completed"),
            section_gids,
            req.get("modified_at"),
            req.get("gid"),
        )
        if b:
            yield b


def get_donation_requests(exclude_complete=False):
    """Get requests for donations"""
    return get_with_onhold_section(
        "donation_requests",
        exclude_on_hold=False,
        exclude_complete=exclude_complete,
    )


def get_purchase_requests(exclude_complete=False):
    """Get requests for donations"""
    return get_with_onhold_section(
        "purchase_requests",
        exclude_on_hold=False,
        exclude_complete=exclude_complete,
    )


def get_task(task_gid):
    """Gets a single task"""
    return _tasks().get_task(task_gid, {})


def get_asset_disposal(exclude_complete=False):
    """Get requests for donations"""
    return get_with_onhold_section(
        "asset_disposal",
        exclude_on_hold=False,
        exclude_complete=exclude_complete,
    )


def get_instructor_applicants(exclude_on_hold=False, exclude_complete=False):
    """Get applications for instructor position that aren't completed"""
    return get_with_onhold_section(
        "instructor_applicants", exclude_on_hold, exclude_complete
    )


def get_shop_tech_applicants(exclude_on_hold=False, exclude_complete=False):
    """Get applications for shop tech position that aren't completed"""
    return get_with_onhold_section(
        "shop_tech_applicants", exclude_on_hold, exclude_complete
    )


def get_phone_messages():
    """Get all uncompleted phone messages"""
    return _tasks().get_tasks_for_project(
        get_config("asana/phone_messages"),
        {
            "opt_fields": ",".join(["completed", "name", "notes", "created_at"]),
        },
    )


def complete(gid):
    """Complete a task"""
    # https://developers.asana.com/reference/updatetask
    return _tasks().update_task({"data": {"completed": True}}, gid, {})


def _get_maint_ref(t):
    """Extracts the "airtable ID" custom field from a maintenance task"""
    for cf in t.get("custom_fields") or []:
        if cf["name"] == "Airtable Record":
            return cf["text_value"]
    return None


def get_open_maintenance_tasks():
    """Return the maintenance tasks in the shop & maintenance project that are
    still incomplete.

    Each entry is a dict with the Asana ``gid``, task ``name``, maintenance
    ``maint_ref`` (the "Airtable Record" custom field) and ``created_at``
    (datetime, or None when unknown). Tool report tasks share the project but
    aren't recurring maintenance, so they're skipped (they have no maint ref).
    """
    if _use_db():
        result = []
        for rec in airtable_base.get_all_records("tasks", "shop_and_maintenance_tasks"):
            fields = rec.get("fields") or {}
            if fields.get("completed") or not fields.get("Maint Ref"):
                continue
            raw = fields.get("CreatedAt") or fields.get("Created time")
            result.append(
                {
                    "gid": rec.get("Id"),
                    "name": fields.get("Name"),
                    "maint_ref": fields.get("Maint Ref"),
                    "created_at": safe_parse_datetime(raw) if raw else None,
                }
            )
        return result

    now = tznow()
    result = []
    for t in _tasks().get_tasks_for_project(
        get_config("asana/shop_and_maintenance_tasks/gid"),
        {
            "completed_since": (now - datetime.timedelta(days=400)).isoformat(),
            "opt_fields": ",".join(
                [
                    "completed",
                    "name",
                    "created_at",
                    "custom_fields.name",
                    "custom_fields.text_value",
                ]
            ),
        },
    ):
        maint_ref = _get_maint_ref(t)
        if t.get("completed") or not maint_ref:
            continue
        raw = t.get("created_at")
        result.append(
            {
                "gid": t.get("gid"),
                "name": t.get("name"),
                "maint_ref": maint_ref,
                "created_at": safe_parse_datetime(raw) if raw else None,
            }
        )
    return result


def last_maintenance_completion_map():
    """Builds a map of origin IDs to the last completion date.
    Returns the current time for all incomplete tasks.

    Tasks completed earlier than 400 days ago are excluded.
    """
    result = {}

    def _build_map(aid, completed, modified_at, now):
        if not completed:
            result[aid] = now
            return
        mod = safe_parse_datetime(modified_at)
        if aid not in result or mod > result[aid]:
            result[aid] = mod

    now = tznow()

    for t in _tasks().get_tasks_for_project(
        get_config("asana/shop_and_maintenance_tasks/gid"),
        {
            # Python Asana lib is auto-paginated
            # See https://forum.asana.com/t/pagination-using-python/38930
            # We use completed_since to prevent excessive loading of super old tasks
            # since there's no way to order fetch by time data
            "completed_since": (now - datetime.timedelta(days=400)).isoformat(),
            "opt_fields": ",".join(
                [
                    "completed",
                    "name",
                    "modified_at",
                    "uri",
                    "custom_fields.name",
                    "custom_fields.number_value",
                    "custom_fields.text_value",
                ]
            ),
        },
    ):
        _build_map(_get_maint_ref(t), t["completed"], t["modified_at"], now)
    return result


def add_tool_report_task(  # pylint: disable=too-many-arguments
    tools, summary, status, images, reporter, urgent=False
):
    """Adds a tool report to the asana maintenance project"""
    s = summary.replace("\n", " ")
    name = f"{', '.join(tools)} - {s}"
    name = name.replace("<", "&lt;").replace(">", "&gt;")
    notes = (
        f"{status}\nImages: {json.dumps(images)}\n"
        f"Report created by {reporter} via Airtable form"
    )
    notes = notes.replace("<", "&lt;").replace(">", "&gt;")

    if _use_db():
        status, result = airtable_base.insert_records(
            [
                {
                    "Tool Report": True,
                    "Priority": "P0" if urgent else None,
                    "Name": name,
                    "Notes": notes,
                }
            ],
            "tasks",
            "shop_and_maintenance_tasks",
        )
        print(result)
        return result[0]["Id"]

    custom_fields = {}
    if urgent:
        custom_fields[
            get_config("asana/shop_and_maintenance_tasks/custom_fields/priority/gid")
        ] = get_config(
            "asana/shop_and_maintenance_tasks/custom_fields/priority/values/p0"
        )

    result = _tasks().create_task(
        {
            "data": {
                "projects": [get_config("asana/shop_and_maintenance_tasks/gid")],
                "tags": [
                    get_config("asana/shop_and_maintenance_tasks/tags/tool_report")
                ],
                "custom_fields": custom_fields,
                "name": name,
                "html_notes": f"<body>{notes}</body>",
            }
        },
        {},
    )
    return result.get("gid")


@lru_cache(maxsize=1)
def _resolve_section_gid(section):
    """Gets a mapping of Asana section names to their ID's"""
    for r in _sections().get_sections_for_project(
        get_config("asana/shop_and_maintenance_tasks/gid"), {}
    ):
        if r["name"].lower().strip() == section.lower().strip():
            return r["gid"]
    return None


def get_maintenance_levels() -> list[str]:
    """Return valid `maint_level` values, which are Asana tag keys.

    The `tool_report` tag isn't a maintenance level, so it's excluded.
    """
    tags = get_config("asana/shop_and_maintenance_tasks/tags") or {}
    return [str(k) for k in tags if str(k) != "tool_report"]


def get_maintenance_sections() -> list[str]:
    """Return valid `maint_asana_section` values for maintenance tasks.

    In dev mode the section names are read from the dev task records rather
    than the Asana API.
    """
    if _use_db():
        names = set()
        for rec in airtable_base.get_all_records("tasks", "shop_and_maintenance_tasks"):
            section = (rec.get("fields") or {}).get("Section")
            if section and str(section).strip():
                names.add(str(section).strip())
        return sorted(names, key=str.lower)

    project_gid = get_config("asana/shop_and_maintenance_tasks/gid")
    names = set()
    for section in _sections().get_sections_for_project(project_gid, {}):
        name = str(section.get("name") or "").strip()
        if name:
            names.add(name)
    return sorted(names, key=str.lower)


# Could also create tech task for maintenance here
def add_maintenance_task_if_not_exists(name, notes, maint_ref, level, section=None):
    """Add a task to the shop tech asana project if it doesn't already exist"""

    if _use_db():
        for rec in airtable_base.get_all_records("tasks", "shop_and_maintenance_tasks"):
            if (
                rec["fields"]["Maint Ref"] == maint_ref
                and not rec["fields"]["completed"]
            ):
                return rec["Id"]
        _, result = airtable_base.insert_records(
            [
                {
                    "Name": name,
                    "Notes": notes,
                    "Maint Ref": maint_ref,
                    "Level": level.strip().lower(),
                    "Section": section,
                }
            ],
            "tasks",
            "shop_and_maintenance_tasks",
        )
        return result[0]["Id"]

    if section is not None:
        section = _resolve_section_gid(section)

    matching = list(
        _tasks().search_tasks_for_workspace(
            get_config("asana/gid"),
            {
                f"custom_fields.{get_config('asana/shop_and_maintenance_tasks/custom_fields/airtable_id/gid')}.value": maint_ref,  # pylint: disable=line-too-long
                "completed": False,
                "limit": 1,
            },
        )
    )
    if len(matching) > 0:
        return matching[0].get("gid")  # Already exists

    tag_ids = get_config("asana/shop_and_maintenance_tasks/tags")
    tags = [tag_ids[level.strip().lower()]]  # tags MUST have a lookup ID
    result = _tasks().create_task(
        {
            "data": {
                "projects": [get_config("asana/shop_and_maintenance_tasks/gid")],
                "section": section,
                "tags": tags,
                "custom_fields": {
                    get_config(
                        "asana/shop_and_maintenance_tasks/custom_fields/airtable_id/gid"
                    ): str(maint_ref),
                },
                "name": name,
                "notes": notes,
            }
        },
        {},
    )
    # print(result)
    task_gid = result.get("gid")
    if section and task_gid:
        _sections().add_task_for_section(
            str(section), {"body": {"data": {"task": task_gid}}}
        )
    return task_gid


def ensure_purchase_requests_webhook(webhook_url):
    """Ensure an Asana webhook exists for the purchase_requests project.

    Checks if a webhook already exists for the project and target URL.
    If not, creates a new webhook.
    Returns the webhook GID if successful, None otherwise.
    """
    try:
        # Get the webhooks API client
        webhooks_api = get_connector().asana_webhooks()

        # Get the purchase requests project GID from config
        project_gid = get_config("asana/purchase_requests/gid")

        # First, get all existing webhooks
        existing_webhooks = webhooks_api.get_webhooks(
            int(get_config("asana/gid")),
            opts={},
        )

        # Check if a webhook already exists for this project and URL
        for webhook in existing_webhooks:
            if (
                webhook["resource"]["gid"] == project_gid
                and webhook["target"] == webhook_url
            ):
                logging.getLogger("asana_webhook").info(
                    "Webhook already exists for purchase_requests project "
                    f"and target {webhook_url}: {webhook['gid']}"
                )
                return webhook["gid"]

        # Create a new webhook
        webhook_body = {
            "data": {
                "resource": project_gid,
                "target": webhook_url,
                "filters": [{"resource_type": "task", "action": "added"}],
            }
        }

        result = webhooks_api.create_webhook(webhook_body, opts={})
        logging.getLogger("asana_webhook").info(
            f"Created new webhook for purchase_requests project: {result['gid']}"
        )
        return result["gid"]

    except Exception as e:  # pylint: disable=broad-exception-caught
        logging.getLogger("asana_webhook").error(
            f"Failed to ensure purchase_requests webhook: {e}"
        )
        return None
