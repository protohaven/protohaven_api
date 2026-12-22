"""Tests for maintenance manager module"""

from protohaven_api.automation.maintenance import manager as m
from protohaven_api.automation.maintenance import scoring
from protohaven_api.integrations.models import Member
from protohaven_api.testing import d


def test_get_maintenance_needed_tasks(mocker):
    """Test get_maintenance_needed_tasks for wiki-sourced tasks."""
    # Mock the dependencies
    mocker.patch.object(m, "tznow", return_value=d(0))
    mocker.patch.object(
        m.tasks, "last_maintenance_completion_map", return_value={"task_1": d(0)}
    )
    mocker.patch.object(m, "get_config", return_value=["book-slug"])
    mocker.patch.object(
        m.wiki,
        "get_maintenance_data",
        return_value=[
            {
                "maint_ref": "task_1",
                "maint_task": "Check Inventory",
                "book_slug": "maintenance",
                "page_slug": "inventory-check",
                "approval_state": {"approved_revision": True, "approved_id": "rev_1"},
                "maint_freq_days": 7,
                "maint_level": "admin_required",
                "maint_asana_section": "Shop Section",
            }
        ],
    )
    # Too soon
    needed_tasks = m.get_maintenance_needed_tasks(d(2))
    assert len(needed_tasks) == 0

    # After freq timeout
    needed_tasks = m.get_maintenance_needed_tasks(d(8))
    assert len(needed_tasks) == 1
    assert needed_tasks[0]["id"] == "task_1"
    assert needed_tasks[0]["origin"] == "Bookstack"
    assert needed_tasks[0]["name"] == "Check Inventory"
    assert needed_tasks[0]["section"] == "Shop Section"
    assert needed_tasks[0]["level"] == "admin_required"


def test_unapproved_wiki_tasks_not_returned(mocker):
    """Ensure unapproved wiki tasks aren't returned on calls to
    get_maintenance_needed_tasks"""
    mocker.patch.object(m, "tznow", return_value=d(0))
    mocker.patch.object(m.tasks, "_resolve_section_gid", return_value=None)
    mocker.patch.object(m.tasks, "last_maintenance_completion_map", return_value={})
    mocker.patch.object(m, "get_config", return_value=["book-slug"])
    mocker.patch.object(
        m.wiki,
        "get_maintenance_data",
        return_value=[
            {
                "maint_ref": "task1",
                "maint_task": "Unapproved Task",
                "book_slug": "book1",
                "page_slug": "page1",
                "maint_level": "training_required",
                "approval_state": {},
                "maint_freq_days": 10,
            },
            {
                "maint_ref": "task2",
                "maint_task": "Approved Task",
                "book_slug": "book2",
                "page_slug": "page2",
                "maint_level": "admin_required",
                "approval_state": {"approved_revision": "rev1", "approved_id": "123"},
                "maint_freq_days": 5,
            },
        ],
    )

    got = m.get_maintenance_needed_tasks(d(0))
    assert len(got) == 1
    assert got[0]["id"] == "task2"


def test_missing_tag_skips_task_and_notifies_tech_automation(mocker):
    """Malformed Bookstack tasks are skipped and reported to #tech-automation
    rather than failing the entire maintenance generation run."""
    mocker.patch.object(m, "tznow", return_value=d(0))
    mocker.patch.object(m.tasks, "last_maintenance_completion_map", return_value={})
    mocker.patch.object(m, "get_config", return_value=["book-slug"])
    mocker.patch.object(
        m.wiki,
        "get_maintenance_data",
        return_value=[
            {
                "maint_ref": "bad-task",
                "maint_task": "Missing Level Tag",
                "book_slug": "maintenance",
                "page_slug": "missing-level",
                "approval_state": {"approved_revision": "rev1"},
                "maint_freq_days": 7,
            },
            {
                "maint_ref": "good-task",
                "maint_task": "Valid Task",
                "book_slug": "maintenance",
                "page_slug": "valid-task",
                "approval_state": {"approved_revision": "rev1"},
                "maint_freq_days": 7,
                "maint_level": "tech_ready",
            },
        ],
    )
    send = mocker.patch.object(m.comms, "send_discord_message")

    got = m.get_maintenance_needed_tasks(d(0))

    assert len(got) == 1
    assert got[0]["id"] == "good-task"
    send.assert_called_once()
    assert send.call_args.args[1] == "#tech-automation"
    assert "maint_level" in send.call_args.args[0]


def test_invalid_freq_skips_task_and_notifies_tech_automation(mocker):
    """Tasks with a non-integer maint_freq_days are skipped and reported."""
    mocker.patch.object(m, "tznow", return_value=d(0))
    mocker.patch.object(m.tasks, "last_maintenance_completion_map", return_value={})
    mocker.patch.object(m, "get_config", return_value=["book-slug"])
    mocker.patch.object(
        m.wiki,
        "get_maintenance_data",
        return_value=[
            {
                "maint_ref": "bad-task",
                "maint_task": "Bad Frequency",
                "book_slug": "maintenance",
                "page_slug": "bad-frequency",
                "approval_state": {"approved_revision": "rev1"},
                "maint_freq_days": "weekly",
                "maint_level": "tech_ready",
            }
        ],
    )
    send = mocker.patch.object(m.comms, "send_discord_message")

    got = m.get_maintenance_needed_tasks(d(0))

    assert not got
    send.assert_called_once()
    assert send.call_args.args[1] == "#tech-automation"
    assert "maint_freq_days" in send.call_args.args[0]


def test_get_tools_needing_maintenance(mocker):
    """Only red and yellow tools are returned, sorted and deduplicated."""
    mocker.patch.object(
        m.airtable,
        "get_tools",
        return_value=[
            {
                "id": "rec1",
                "fields": {
                    "Tool Name": "SawStop",
                    "Tool Code": "SAW",
                    "Current Status": "Red (needs repair)",
                },
            },
            {
                "id": "rec2",
                "fields": {
                    "Tool Name": "Laser Cutter",
                    "Tool Code": "LAS",
                    "Current Status": "Yellow",
                },
            },
            {
                "id": "rec3",
                "fields": {
                    "Tool Name": "Planer",
                    "Tool Code": "PLN",
                    "Current Status": "Green (fully operational)",
                },
            },
            {
                "id": "rec4",
                "fields": {
                    "Tool Name": "Drill Press",
                    "Tool Code": "DRL",
                    "Current Status": "Blue",
                },
            },
            {
                "id": "rec5",
                "fields": {
                    "Tool Name": "Band Saw",
                    "Tool Code": "BND",
                },
            },
            {
                "id": "rec1",
                "fields": {
                    "Tool Name": "SawStop",
                    "Tool Code": "SAW",
                    "Current Status": "Red (needs repair)",
                },
            },
        ],
    )

    got = m.get_tools_needing_maintenance()

    assert got == [
        {
            "name": "SawStop (SAW)",
            "status": "red",
            "status_label": "Red (needs repair)",
        },
        {
            "name": "Laser Cutter (LAS)",
            "status": "yellow",
            "status_label": "Yellow",
        },
    ]


def test_get_tools_needing_maintenance_empty(mocker):
    """No message-worthy tools results in an empty list."""
    mocker.patch.object(
        m.airtable,
        "get_tools",
        return_value=[
            {
                "id": "rec1",
                "fields": {
                    "Tool Name": "Planer",
                    "Current Status": "Green (fully operational)",
                },
            }
        ],
    )

    assert not m.get_tools_needing_maintenance()


def test_get_recent_tool_status_changes(mocker):
    """Tool status changes are limited to the last 24h and red/yellow/green states."""
    mocker.patch.object(
        m.airtable,
        "get_tools",
        return_value=[
            {
                "id": "rec1",
                "fields": {
                    "Tool Name": "SawStop",
                    "Tool Code": "SAW",
                    "Current Status": "Red (needs repair)",
                    "Status last modified": d(0, h=11).isoformat(),
                },
            },
            {
                "id": "rec2",
                "fields": {
                    "Tool Name": "Laser Cutter",
                    "Tool Code": "LAS",
                    "Current Status": "Yellow",
                    "Status last modified": d(0, h=10).isoformat(),
                },
            },
            {
                "id": "rec3",
                "fields": {
                    "Tool Name": "Planer",
                    "Tool Code": "PLN",
                    "Current Status": "Green (fully operational)",
                    "Status last modified": d(-2).isoformat(),
                },
            },
            {
                "id": "rec4",
                "fields": {
                    "Tool Name": "Drill Press",
                    "Tool Code": "DRL",
                    "Current Status": "Blue",
                    "Status last modified": d(0, h=10).isoformat(),
                },
            },
            {
                "id": "rec5",
                "fields": {
                    "Tool Name": "Band Saw",
                    "Tool Code": "BND",
                    "Current Status": "Green",
                },
            },
            {
                "id": "rec1",
                "fields": {
                    "Tool Name": "SawStop",
                    "Tool Code": "SAW",
                    "Current Status": "Red (needs repair)",
                    "Status last modified": d(0, h=11).isoformat(),
                },
            },
        ],
    )

    def reports(tool_id, back_days=90):
        assert back_days == 90
        if tool_id == "rec1":
            return [
                {"t": d(0, h=9), "state": "Green (fully operational)"},
                {"t": d(0, h=11), "state": "Red (needs repair)"},
            ]
        if tool_id == "rec2":
            return [
                {"t": d(0, h=8), "state": "Red"},
                {"t": d(0, h=10), "state": "Yellow"},
            ]
        return []

    report_fn = mocker.patch.object(
        m.airtable, "get_reports_for_tool", side_effect=reports
    )

    got = m.get_recent_tool_status_changes(now=d(0, h=12), hours=24)

    assert report_fn.call_count == 2  # rec1 is deduplicated
    assert got["counts"] == {"red": 1, "yellow": 1, "green": 0}
    assert got["changed"] == [
        {"name": "SawStop (SAW)", "status": "red", "previous": "green"},
        {"name": "Laser Cutter (LAS)", "status": "yellow", "previous": "red"},
    ]


def test_get_recent_tool_status_changes_same_color_history_unknown(mocker):
    """A recent status change is still reported when no prior color is recorded."""
    mocker.patch.object(
        m.airtable,
        "get_tools",
        return_value=[
            {
                "id": "rec1",
                "fields": {
                    "Tool Name": "SawStop",
                    "Current Status": "Red",
                    "Status last modified": d(0, h=11).isoformat(),
                },
            }
        ],
    )
    mocker.patch.object(
        m.airtable,
        "get_reports_for_tool",
        return_value=[{"t": d(0, h=10), "state": "Red"}],
    )

    got = m.get_recent_tool_status_changes(now=d(0, h=12), hours=24)

    assert got == {
        "changed": [{"name": "SawStop", "status": "red", "previous": "unknown"}],
        "counts": {"red": 1, "yellow": 0, "green": 0},
    }


def test_get_recent_tool_status_changes_trigger_report_before_last_modified(mocker):
    """Airtable stamps ``Status last modified`` after the trigger report exists.

    The report that caused the change can therefore appear just before the
    tool's ``Status last modified`` timestamp while already having the current
    color. The previous color must be found before that trigger report.
    """
    mocker.patch.object(
        m.airtable,
        "get_tools",
        return_value=[
            {
                "id": "rec1",
                "fields": {
                    "Tool Name": "Heat Press",
                    "Tool Code": "HPR",
                    "Current Status": "Yellow",
                    "Status last modified": d(0, h=11).isoformat(),
                },
            }
        ],
    )
    mocker.patch.object(
        m.airtable,
        "get_reports_for_tool",
        return_value=[
            {"t": d(-3, h=15), "state": "Red"},
            {"t": d(0, h=10), "state": "Yellow"},
        ],
    )

    got = m.get_recent_tool_status_changes(now=d(0, h=12), hours=24)

    assert got == {
        "changed": [
            {"name": "Heat Press (HPR)", "status": "yellow", "previous": "red"}
        ],
        "counts": {"red": 0, "yellow": 1, "green": 0},
    }


def _prior_status_reports(red_offset):
    """Build 52 reports ending just before a status change."""
    reports = []
    for i in range(52, 0, -1):
        reports.append({"t": d(-i), "state": "Red" if i == red_offset else "Yellow"})
    return reports


def test_previous_status_finds_prior_color_at_walk_back_limit(mocker):
    """The 50th report before the trigger is still within the walk-back limit."""
    mocker.patch.object(
        m.airtable,
        "get_reports_for_tool",
        return_value=_prior_status_reports(red_offset=51),
    )

    assert (
        m._previous_status(  # pylint: disable=protected-access
            "rec1",
            d(0, h=1),
            "yellow",
            {"red": 0, "yellow": 0, "green": 0},
        )
        == "red"
    )


def test_previous_status_walk_back_stops_after_50_reports(mocker):
    """Reports older than 50 entries before the trigger are not scanned."""
    mocker.patch.object(
        m.airtable,
        "get_reports_for_tool",
        return_value=_prior_status_reports(red_offset=52),
    )

    assert (
        m._previous_status(  # pylint: disable=protected-access
            "rec1",
            d(0, h=1),
            "yellow",
            {"red": 0, "yellow": 0, "green": 0},
        )
        is None
    )


def test_get_recent_tool_status_changes_unknown_previous(mocker):
    """A tool with no prior report history is shown with an unknown previous status."""
    mocker.patch.object(
        m.airtable,
        "get_tools",
        return_value=[
            {
                "id": "rec1",
                "fields": {
                    "Tool Name": "SawStop",
                    "Current Status": "Red",
                    "Status last modified": d(0, h=11).isoformat(),
                },
            }
        ],
    )
    mocker.patch.object(m.airtable, "get_reports_for_tool", return_value=[])

    got = m.get_recent_tool_status_changes(now=d(0, h=12), hours=24)

    assert got == {
        "changed": [{"name": "SawStop", "status": "red", "previous": "unknown"}],
        "counts": {"red": 1, "yellow": 0, "green": 0},
    }


def test_get_recent_tool_status_changes_date_only_previous_day(mocker):
    """Date-only status changes from the previous day fall within the last 24h."""
    mocker.patch.object(
        m.airtable,
        "get_tools",
        return_value=[
            {
                "id": "rec1",
                "fields": {
                    "Tool Name": "SawStop",
                    "Current Status": "Red",
                    "Status last modified": d(-1).strftime("%Y-%m-%d"),
                },
            }
        ],
    )
    mocker.patch.object(
        m.airtable,
        "get_reports_for_tool",
        return_value=[{"t": d(-2, h=12), "state": "Green"}],
    )

    got = m.get_recent_tool_status_changes(now=d(0, h=12), hours=24)

    assert got == {
        "changed": [{"name": "SawStop", "status": "red", "previous": "green"}],
        "counts": {"red": 1, "yellow": 0, "green": 0},
    }


def test_get_recent_tool_status_changes_bad_timestamp_skipped(mocker):
    """Tools with unparseable status timestamps are skipped, not fatal."""
    mocker.patch.object(
        m.airtable,
        "get_tools",
        return_value=[
            {
                "id": "rec1",
                "fields": {
                    "Tool Name": "SawStop",
                    "Current Status": "Red",
                    "Status last modified": "not-a-date",
                },
            }
        ],
    )

    got = m.get_recent_tool_status_changes(now=d(0, h=12), hours=24)

    assert got == {"changed": [], "counts": {"red": 0, "yellow": 0, "green": 0}}


def test_advertise_created_marks_tasks_for_advertising():
    """Created tasks are advertised without on-duty tech signals."""
    got = m.advertise_created(
        [
            {"id": "rec1", "name": "task one", "gid": "111", "level": "tech_ready"},
            {
                "id": "rec2",
                "name": "task two",
                "gid": "222",
                "level": "training_required",
            },
        ],
        1,
    )
    assert not got["lead_tasks"]
    assert got["open_count"] == 2
    assert got["tasks"] == [
        {
            "gid": "111",
            "name": "task one",
            "maint_ref": "rec1",
            "created_at": None,
            "areas": set(),
            "area_leads": {},
            "lead_matches": 0,
            "clearance_score": 0,
            "training_required": False,
        }
    ]


def _tech(name, clearances="", area_lead=""):
    """Build a Member as returned by a Neon search for a shop tech."""
    return Member.from_neon_search(
        {
            "First Name": name,
            "Clearances": clearances,
            "Area Lead": area_lead,
        }
    )


AREA_BY_CODE = {"LAS1": "Lasers", "LAS2": "Lasers", "SAW1": "Woodshop"}
CATALOG = {
    "las-old": {
        "id": "las-old",
        "name": "Clean laser lens",
        "section": "Lasers",
        "level": "tech_ready",
        "tool_codes": ["LAS1"],
    },
    "las-new": {
        "id": "las-new",
        "name": "Clean laser honeycomb",
        "section": "Lasers",
        "level": "tech_ready",
        "tool_codes": ["LAS2"],
    },
    "las-trained": {
        "id": "las-trained",
        "name": "Align laser mirrors",
        "section": "Lasers",
        "level": "training_required",
        "tool_codes": ["LAS2"],
    },
    "saw-new": {
        "id": "saw-new",
        "name": "Vacuum table saw",
        "section": "Woodshop",
        "level": "tech_ready",
        "tool_codes": ["SAW1"],
    },
}


def _open_tasks(mocker, tasks):
    """Patch the Asana lookup of open maintenance tasks."""
    return mocker.patch.object(
        m.tasks, "get_open_maintenance_tasks", return_value=tasks
    )


def _select(mocker, techs, max_tasks, open_tasks, **kwargs):
    """Run select_tasks_to_advertise against mocked Asana data."""
    _open_tasks(mocker, open_tasks)
    kwargs.setdefault("catalog", CATALOG)
    kwargs.setdefault("area_by_code", AREA_BY_CODE)
    return m.select_tasks_to_advertise(techs, max_tasks, **kwargs)


def test_select_tasks_prefers_recently_created(mocker):
    """Newer tasks (those that just came due) are advertised before older ones."""
    got = _select(
        mocker,
        [],
        1,
        [
            {
                "gid": "1",
                "name": "Clean laser lens",
                "maint_ref": "las-old",
                "created_at": d(-10),
            },
            {
                "gid": "2",
                "name": "Vacuum table saw",
                "maint_ref": "saw-new",
                "created_at": d(-1),
            },
        ],
    )
    assert [t["gid"] for t in got["tasks"]] == ["2"]
    assert got["open_count"] == 2


def test_select_tasks_prefers_tasks_matching_onduty_clearances(mocker):
    """A task an on-duty tech is cleared for beats a newer task they aren't."""
    tech = _tech("Laser Tech", clearances="LAS: Laser Cutting")
    got = _select(
        mocker,
        [tech],
        1,
        [
            {
                "gid": "1",
                "name": "Clean laser lens",
                "maint_ref": "las-old",
                "created_at": d(-10),
            },
            {
                "gid": "2",
                "name": "Vacuum table saw",
                "maint_ref": "saw-new",
                "created_at": d(-1),
            },
        ],
    )
    assert [t["gid"] for t in got["tasks"]] == ["1"]
    assert got["tasks"][0]["clearance_score"] == scoring.EXACT_CLEARANCE_WEIGHT


def test_select_tasks_matches_clearance_from_area_only(mocker):
    """A tech cleared for another tool in the same area still ranks the task up."""
    tech = _tech("Laser Tech", clearances="LAS2: Laser Cutting")
    got = _select(
        mocker,
        [tech],
        1,
        [
            {
                "gid": "1",
                "name": "Clean laser lens",
                "maint_ref": "las-old",
                "created_at": d(-10),
            },
        ],
        area_by_code={"XYZ9": "Lasers", "LAS1": "Lasers"},
        catalog={**CATALOG, "las-old": {**CATALOG["las-old"], "tool_codes": []}},
    )
    # No tool codes on the task, but its Asana section names a known area.
    assert [t["gid"] for t in got["tasks"]] == ["1"]
    assert got["tasks"][0]["clearance_score"] == 1


def test_select_tasks_reserves_slots_for_onduty_area_leads(mocker):
    """Area leads on duty always see some work for their own area."""
    lead = _tech("Wood Lead", area_lead="Woodshop")
    got = _select(
        mocker,
        [lead],
        2,
        [
            {
                "gid": "1",
                "name": "Clean laser lens",
                "maint_ref": "las-old",
                "created_at": d(-1),
            },
            {
                "gid": "2",
                "name": "Clean laser honeycomb",
                "maint_ref": "las-new",
                "created_at": d(0),
            },
            {
                "gid": "3",
                "name": "Vacuum table saw",
                "maint_ref": "saw-new",
                "created_at": d(-30),
            },
        ],
    )
    # The woodshop task is advertised as an area lead task, annotated with
    # the area and the on-duty lead; the other slot goes to the newest task.
    assert [t["gid"] for t in got["lead_tasks"]] == ["3"]
    assert got["lead_tasks"][0]["area_leads"] == {"Woodshop": ["Wood Lead"]}
    assert [t["gid"] for t in got["tasks"]] == ["2"]


def test_select_tasks_limits_advertised_count(mocker):
    """More open tasks than slots results in only the limit being advertised."""
    got = _select(
        mocker,
        [],
        2,
        [
            {
                "gid": str(i),
                "name": f"Task {i}",
                "maint_ref": "las-old",
                "created_at": d(-i),
            }
            for i in range(6)
        ],
    )
    assert len(got["tasks"]) == 2
    assert got["open_count"] == 6


def test_select_tasks_restricts_to_filtered_refs(mocker):
    """--filter keeps advertising scoped to the maintenance refs it names."""
    got = _select(
        mocker,
        [],
        4,
        [
            {
                "gid": "1",
                "name": "Clean laser lens",
                "maint_ref": "las-old",
                "created_at": d(-1),
            },
            {
                "gid": "2",
                "name": "Vacuum table saw",
                "maint_ref": "saw-new",
                "created_at": d(0),
            },
        ],
        maint_refs={"saw-new"},
    )
    assert [t["gid"] for t in got["tasks"]] == ["2"]
    assert got["open_count"] == 1


def test_select_tasks_handles_task_missing_from_catalog(mocker):
    """Tasks whose Bookstack definition vanished are still eligible by recency."""
    got = _select(
        mocker,
        [],
        1,
        [
            {
                "gid": "9",
                "name": "Orphaned task",
                "maint_ref": "gone",
                "created_at": d(0),
            }
        ],
    )
    assert [t["gid"] for t in got["tasks"]] == ["9"]


def test_select_tasks_none_when_limit_zero(mocker):
    """A zero limit advertises nothing without touching Asana."""
    open_tasks = _open_tasks(mocker, [])
    assert m.select_tasks_to_advertise([], 0, catalog=CATALOG) == {
        "lead_tasks": [],
        "tasks": [],
        "open_count": 0,
    }
    open_tasks.assert_not_called()


def test_get_maintenance_needed_tasks_accepts_preloaded_candidates(mocker):
    """Candidates loaded once can be reused for due-ness and task selection."""
    mocker.patch.object(m.tasks, "last_maintenance_completion_map", return_value={})
    wiki = mocker.patch.object(m.wiki, "get_maintenance_data")
    candidates = [
        {
            "id": "task_1",
            "origin": "Bookstack",
            "name": "Clean laser lens",
            "detail": "details",
            "level": "tech_ready",
            "freq": 7,
            "section": "Lasers",
            "tool_codes": ["LAS1"],
        }
    ]
    got = m.get_maintenance_needed_tasks(d(0), candidates=candidates)
    assert [t["id"] for t in got] == ["task_1"]
    wiki.assert_not_called()


def test_wiki_candidate_includes_tool_codes(mocker):
    """Tool codes tagged on the wiki page are carried onto the candidate."""
    mocker.patch.object(m, "tznow", return_value=d(0))
    mocker.patch.object(m.tasks, "last_maintenance_completion_map", return_value={})
    mocker.patch.object(m, "get_config", return_value=["book-slug"])
    mocker.patch.object(
        m.wiki,
        "get_maintenance_data",
        return_value=[
            {
                "maint_ref": "task_1",
                "maint_task": "Clean laser lens",
                "book_slug": "maintenance",
                "page_slug": "laser-lens",
                "approval_state": {"approved_revision": "rev_1"},
                "maint_freq_days": 7,
                "maint_level": "tech_ready",
                "tool_codes": ["las1", " LAS2 "],
            }
        ],
    )
    got = m.get_maintenance_needed_tasks(d(0))
    assert got[0]["tool_codes"] == ["LAS1", "LAS2"]


def _open(open_tasks):
    """Shorthand for an open Asana maintenance task entry."""
    return {"created_at": d(0), **open_tasks}


def test_select_tasks_prefers_training_required_for_area_leads(mocker):
    """training_required work goes to the area lead before tech_ready work."""
    lead = _tech("Laser Lead", area_lead="Lasers")
    got = _select(
        mocker,
        [lead],
        1,
        [
            _open(
                {
                    "gid": "1",
                    "name": "Clean laser lens",
                    "maint_ref": "las-old",
                    "created_at": d(0),
                }
            ),
            _open(
                {
                    "gid": "2",
                    "name": "Align laser mirrors",
                    "maint_ref": "las-trained",
                    "created_at": d(-5),
                }
            ),
        ],
    )
    assert [t["gid"] for t in got["lead_tasks"]] == ["2"]
    assert got["lead_tasks"][0]["area_leads"] == {"Lasers": ["Laser Lead"]}
    assert not got["tasks"]


def test_select_tasks_demotes_training_required_for_non_leads(mocker):
    """Techs who aren't the area lead get tech_ready work instead."""
    got = _select(
        mocker,
        [_tech("Laser Tech", clearances="LAS: Laser Cutting")],
        1,
        [
            _open(
                {
                    "gid": "1",
                    "name": "Clean laser lens",
                    "maint_ref": "las-old",
                    "created_at": d(-5),
                }
            ),
            _open(
                {
                    "gid": "2",
                    "name": "Align laser mirrors",
                    "maint_ref": "las-trained",
                    "created_at": d(0),
                }
            ),
        ],
    )
    assert [t["gid"] for t in got["tasks"]] == ["1"]
    assert not got["lead_tasks"]


def test_select_tasks_splits_lead_and_general_tasks(mocker):
    """Tasks for led areas are advertised separately, with their area lead."""
    leads = [
        _tech("Wood Lead", area_lead="Woodshop"),
        _tech("Laser Lead", area_lead="Lasers"),
    ]
    got = _select(
        mocker,
        leads,
        4,
        [
            _open({"gid": "1", "name": "Clean laser lens", "maint_ref": "las-old"}),
            _open({"gid": "2", "name": "Vacuum table saw", "maint_ref": "saw-new"}),
            _open({"gid": "3", "name": "Orphan task", "maint_ref": "gone"}),
        ],
    )
    assert sorted(t["gid"] for t in got["lead_tasks"]) == ["1", "2"]
    assert {
        gid: t["area_leads"] for gid, t in ((t["gid"], t) for t in got["lead_tasks"])
    } == {
        "1": {"Lasers": ["Laser Lead"]},
        "2": {"Woodshop": ["Wood Lead"]},
    }
    assert [t["gid"] for t in got["tasks"]] == ["3"]
    assert not got["tasks"][0]["area_leads"]
