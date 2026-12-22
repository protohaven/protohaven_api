"""Testing of maintenance commands"""

import pytest

from protohaven_api.commands import maintenance as m
from protohaven_api.testing import d, mkcli


@pytest.fixture(name="cli")
def fixture_cli(capsys):
    """Create cli test fixture for maintenance commands"""
    return mkcli(capsys, m)


def _patch_tool_status(mocker, changed=None, counts=None):
    """Avoid live Airtable calls in gen_maintenance_tasks tests."""
    return mocker.patch.object(
        m.manager,
        "get_recent_tool_status_changes",
        return_value={
            "changed": changed or [],
            "counts": counts or {"red": 0, "yellow": 0, "green": 0},
        },
    )


def _task(rec_id, name, next_schedule=None):
    """Build a maintenance task candidate as returned by the manager."""
    return {
        "id": rec_id,
        "section": "foo",
        "name": name,
        "detail": "details",
        "level": "tech_ready",
        "tool_codes": [],
        "next_schedule": next_schedule or d(1),
    }


def _patch_candidates(mocker, needed, advertised=None):
    """Patch Bookstack/Asana lookups used to schedule & advertise tasks.

    `advertised` defaults to advertising every task that was created, with the
    Asana gid `add_maintenance_task_if_not_exists` is mocked to return.
    """
    mocker.patch.object(m.manager, "get_maintenance_candidates", return_value=needed)
    mocker.patch.object(m.manager, "get_maintenance_needed_tasks", return_value=needed)
    if advertised is None:
        advertised = {
            "lead_tasks": [],
            "tasks": [{**t, "gid": "123"} for t in needed],
            "open_count": len(needed),
        }
    return mocker.patch.object(
        m.manager, "select_tasks_to_advertise", return_value=advertised
    )


def test_tool_maintenance_reminder(mocker, cli):
    """The reminder lists red/yellow tools and links to the techs tools page."""
    mocker.patch.object(
        m.manager,
        "get_tools_needing_maintenance",
        return_value=[
            {
                "name": "Jointer (JNT)",
                "status": "red",
                "status_label": "Red (awaiting parts)",
            },
            {
                "name": "CNC Router (CNC)",
                "status": "yellow",
                "status_label": "Yellow (maintenance scheduled)",
            },
        ],
    )
    mocker.patch.object(m, "get_config", return_value="https://api.protohaven.org")

    got = cli("tool_maintenance_reminder", [])

    assert len(got) == 1
    assert got[0]["target"] == "#maintenance"
    assert "Jointer (JNT): Red (awaiting parts)" in got[0]["body"]
    assert "CNC Router (CNC): Yellow (maintenance scheduled)" in got[0]["body"]
    assert (
        "See [the /techs#tools page](https://api.protohaven.org/techs#tools)"
        in got[0]["body"]
    )


def test_tool_maintenance_reminder_no_tools(mocker, cli):
    """No reminder is generated when every tool is green or otherwise healthy."""
    mocker.patch.object(m.manager, "get_tools_needing_maintenance", return_value=[])

    assert cli("tool_maintenance_reminder", []) == []


def test_gen_maintenance_tasks(mocker, cli):
    """Confirm generation of maintenance tasks summary"""
    mocker.patch.object(m.forecast, "generate", return_value={})
    mocker.patch.object(
        m.neon, "search_members_with_discord_association", return_value={}
    )
    _patch_tool_status(mocker)
    _patch_candidates(mocker, [_task("rec345", "test task")])
    mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    mocker.patch.object(m.comms, "send_discord_message")
    got = cli("gen_maintenance_tasks", ["--apply"])
    assert len(got) == 1
    assert "[test task](https://app.asana.com/0/1202469740885594/123)" in got[0]["body"]
    m.comms.send_discord_message.assert_not_called()  # pylint: disable=no-member


def test_gen_maintenance_tasks_corrupted(mocker, cli):
    """Confirm generation of maintenance tasks even if one has bad data"""
    mocker.patch.object(m.forecast, "generate", return_value={})
    mocker.patch.object(
        m.neon, "search_members_with_discord_association", return_value={}
    )
    _patch_tool_status(mocker)
    corrupted = _task("rec345", "test task")
    del corrupted["detail"]  # Note no details section
    _patch_candidates(
        mocker,
        [corrupted],
        advertised={"lead_tasks": [], "tasks": [], "open_count": 0},
    )
    mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    mocker.patch.object(m.comms, "send_discord_message")
    got = cli("gen_maintenance_tasks", ["--apply"])
    assert len(got) == 1
    assert "caught up" in got[0]["subject"]
    m.comms.send_discord_message.assert_called_once()  # pylint: disable=no-member


def test_gen_maintenance_tasks_filter(mocker, cli):
    """--filter restricts scheduling to the named maintenance record IDs."""
    mocker.patch.object(m.forecast, "generate", return_value={})
    mocker.patch.object(
        m.neon, "search_members_with_discord_association", return_value={}
    )
    _patch_tool_status(mocker)
    needed = [
        _task("rec1", "task one", d(1)),
        _task("rec2", "task two", d(2)),
    ]
    _patch_candidates(
        mocker,
        needed,
        advertised={
            "lead_tasks": [],
            "tasks": [{**needed[0], "gid": "123"}],
            "open_count": 1,
        },
    )
    add_task = mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    mocker.patch.object(m.comms, "send_discord_message")

    cli("gen_maintenance_tasks", ["--apply", "--filter=rec1", "--num=1"])
    add_task.assert_called_once_with(
        "task one", "details", "rec1", "tech_ready", section="foo"
    )


def test_gen_maintenance_tasks_creates_all_due_tasks(mocker, cli):
    """Every due task is created in Asana; only --num are advertised to techs."""
    mocker.patch.object(m.forecast, "generate", return_value={})
    mocker.patch.object(
        m.neon, "search_members_with_discord_association", return_value={}
    )
    _patch_tool_status(mocker)
    needed = [_task(f"rec{i}", f"task {i}", d(i)) for i in range(6)]
    select = _patch_candidates(
        mocker,
        needed,
        advertised={
            "lead_tasks": [],
            "tasks": [{**needed[0], "gid": "123"}],
            "open_count": 6,
        },
    )
    add_task = mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    mocker.patch.object(m.comms, "send_discord_message")

    got = cli("gen_maintenance_tasks", ["--apply", "--num=1"])

    assert add_task.call_count == 6  # All due tasks scheduled, not just --num
    assert select.call_args.args[1] == 1  # --num only limits advertising
    assert "[task 0](https://app.asana.com/0/1202469740885594/123)" in got[0]["body"]
    assert "1 of 6 open maintenance tasks" in got[0]["subject"]


def test_gen_maintenance_tasks_passes_onduty_techs_to_selection(mocker, cli):
    """The on-duty techs (with clearances/area leads) drive task selection."""
    am_tech = mocker.MagicMock(discord_user="am")
    am_tech.name = "AM Tech"
    pm_tech = mocker.MagicMock(discord_user="pm")
    pm_tech.name = "PM Tech"
    mocker.patch.object(
        m.forecast,
        "generate",
        return_value={
            "calendar_view": [
                {"AM": {"people": [am_tech]}, "PM": {"people": [pm_tech]}}
            ]
        },
    )
    mocker.patch.object(
        m.neon, "search_members_with_discord_association", return_value=[]
    )
    _patch_tool_status(mocker)
    needed = [_task("rec1", "task one")]
    select = _patch_candidates(mocker, needed)
    mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    mocker.patch.object(m.comms, "send_discord_message")

    cli("gen_maintenance_tasks", ["--apply"])

    assert select.call_args.args[0] == [am_tech, pm_tech]


def test_gen_maintenance_tasks_selection_error_advertises_created(mocker, cli):
    """If advertisement selection fails, fall back to the tasks just created."""
    mocker.patch.object(m.forecast, "generate", return_value={})
    mocker.patch.object(
        m.neon, "search_members_with_discord_association", return_value={}
    )
    _patch_tool_status(mocker)
    needed = [_task("rec1", "task one"), _task("rec2", "task two", d(2))]
    mocker.patch.object(m.manager, "get_maintenance_candidates", return_value=needed)
    mocker.patch.object(m.manager, "get_maintenance_needed_tasks", return_value=needed)
    mocker.patch.object(
        m.manager,
        "select_tasks_to_advertise",
        side_effect=RuntimeError("cannot read asana"),
    )
    mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    send = mocker.patch.object(m.comms, "send_discord_message")

    got = cli("gen_maintenance_tasks", ["--apply", "--num=1"])

    assert "[task one](https://app.asana.com/0/1202469740885594/123)" in got[0]["body"]
    assert "task two" not in got[0]["body"]
    assert "#tech-automation" in str(send.call_args_list)


def test_gen_maintenance_tasks_lists_area_lead_tasks_separately(mocker, cli):
    """Area lead tasks are called out separately from general tech tasks."""
    mocker.patch.object(m.forecast, "generate", return_value={})
    mocker.patch.object(
        m.neon, "search_members_with_discord_association", return_value={}
    )
    _patch_tool_status(mocker)
    needed = [_task("rec1", "task one")]
    _patch_candidates(
        mocker,
        needed,
        advertised={
            "lead_tasks": [
                {
                    **needed[0],
                    "gid": "111",
                    "area_leads": {"Lasers": ["Jane Smith"]},
                }
            ],
            "tasks": [{**needed[0], "name": "task two", "gid": "222"}],
            "open_count": 2,
        },
    )
    mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    mocker.patch.object(m.comms, "send_discord_message")

    got = cli("gen_maintenance_tasks", ["--apply"])

    body = got[0]["body"]
    assert "**Area tasks (Lasers Lead: Jane Smith)**" in body
    assert "**Other tech tasks**" in body
    # Area leads are named in the header, not on the tasks themselves
    assert "- [task one](https://app.asana.com/0/1202469740885594/111)\n" in body
    assert "- [task two](https://app.asana.com/0/1202469740885594/222)\n" in body
    assert "2 open maintenance tasks to start off today:" in got[0]["subject"]


def test_lead_areas_label_groups_leads_by_area():
    """Area leads are labeled by the area they lead, deduplicated."""
    assert m.lead_areas_label([]) == ""
    assert (
        m.lead_areas_label(
            [
                {"area_leads": {"Lasers": ["Jane Smith"], "Woodshop": ["John Doe"]}},
                {"area_leads": {"Lasers": ["Jane Smith", "Bob Ross"]}},
            ]
        )
        == "Lasers Lead: Jane Smith, Bob Ross, Woodshop Lead: John Doe"
    )


def test_tech_discord_mapping(mocker, cli):
    """Test that tech discord handles are correctly mapped from forecast data"""
    _patch_tool_status(mocker)
    t1 = mocker.MagicMock(discord_user="tech1")
    t1.name = "Tech One"
    t2 = mocker.MagicMock(discord_user="tech2")
    t2.name = "Tech Two"
    t3 = mocker.MagicMock(discord_user="tech3")
    t3.name = "Tech Three"
    t4 = mocker.MagicMock(discord_user=None)
    t4.name = "Tech Four"
    mocker.patch.object(
        m.forecast,
        "generate",
        return_value={
            "calendar_view": [
                {
                    "AM": {"people": [t1, t2]},
                    "PM": {"people": [t3, t4]},
                }
            ]
        },
    )
    mocker.patch.object(
        m.neon,
        "search_members_with_discord_association",
        return_value=[t1, t2, t3],
    )
    _patch_candidates(mocker, [_task("rec345", "test task")])
    mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    mocker.patch.object(m.comms, "send_discord_message")

    # Run command
    got = cli("gen_maintenance_tasks", ["--apply"])
    assert "AM Shift: @tech1, @tech2" in got[0]["body"]
    assert "PM Shift: @tech3, Tech Four" in got[0]["body"]


def test_tech_discord_exception(mocker, cli):
    """Test that tech discord handles are correctly mapped from forecast data"""
    _patch_tool_status(mocker)
    mocker.patch.object(
        m.forecast,
        "generate",
        return_value={"calendar_view": [{}]},  # Note: missing data raises KeyError
    )
    mocker.patch.object(
        m.neon,
        "search_members_with_discord_association",
        return_value=[],
    )
    _patch_candidates(mocker, [_task("rec345", "test task")])
    mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    mocker.patch.object(m.comms, "send_discord_message")

    # Run command
    got = cli("gen_maintenance_tasks", ["--apply"])
    assert got


def test_gen_maintenance_tasks_lists_few_status_changes(mocker, cli):
    """One or two tool status changes are listed by name in the daily message."""
    mocker.patch.object(m.forecast, "generate", return_value={})
    mocker.patch.object(
        m.neon, "search_members_with_discord_association", return_value={}
    )
    _patch_candidates(mocker, [_task("rec345", "test task")])
    mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    mocker.patch.object(m.comms, "send_discord_message")
    _patch_tool_status(
        mocker,
        changed=[
            {"name": "SawStop (SAW)", "status": "red", "previous": "green"},
            {"name": "Laser Cutter (LAS)", "status": "yellow", "previous": "red"},
        ],
    )

    got = cli("gen_maintenance_tasks", ["--apply"])
    assert "SawStop (SAW): green -> red" in got[0]["body"]
    assert "Laser Cutter (LAS): red -> yellow" in got[0]["body"]
    assert "See #maintenance for details." in got[0]["body"]


def test_gen_maintenance_tasks_aggregates_many_status_changes(mocker, cli):
    """More than two tool status changes are summarized with aggregate counts."""
    mocker.patch.object(m.forecast, "generate", return_value={})
    mocker.patch.object(
        m.neon, "search_members_with_discord_association", return_value={}
    )
    _patch_candidates(mocker, [_task("rec345", "test task")])
    mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    mocker.patch.object(m.comms, "send_discord_message")
    _patch_tool_status(
        mocker,
        changed=[
            {"name": "SawStop (SAW)", "status": "red", "previous": "green"},
            {"name": "Laser Cutter (LAS)", "status": "yellow", "previous": "red"},
            {"name": "Planer (PLN)", "status": "green", "previous": "yellow"},
        ],
        counts={"red": 1, "yellow": 1, "green": 1},
    )

    got = cli("gen_maintenance_tasks", ["--apply"])
    assert "3 tools (Red: 1, Yellow: 1, Green: 1)" in got[0]["body"]
    assert "See #maintenance for details." in got[0]["body"]


def test_check_door_sensors(mocker, cli):
    """Test check_door_sensors command for doors configured and closed"""
    mocker.patch.object(
        m.wyze,
        "get_door_states",
        return_value=[
            {"name": "Front Door", "is_online": True, "open_close_state": False},
            {"name": "Back Door", "is_online": True, "open_close_state": False},
        ],
    )
    assert not cli("check_door_sensors", ["Front Door", "Back Door"])


def test_check_door_sensors_with_warnings(mocker, cli):
    """Test check_door_sensors command with warnings"""
    mocker.patch.object(
        m.wyze,
        "get_door_states",
        return_value=[
            {"name": "Front Door", "is_online": False, "open_close_state": False},
            {"name": "Back Door", "is_online": True, "open_close_state": True},
        ],
    )
    got = cli("check_door_sensors", ["Front Door", "Garage Door"])
    assert len(got) == 1
    assert (
        "Door(s) {'Back Door'} configured in Wyze, but not in config" in got[0]["body"]
    )
    assert (
        "Door(s) {'Garage Door'} expected per config, but not present in Wyze"
        in got[0]["body"]
    )
    assert (
        "Door Front Door offline; check battery and/or "
        "[Wyze Sense Hub](<https://www.wyze.com/products/wyze-hms-bundle>)"
        in got[0]["body"]
    )
    assert "**IMPORTANT**: Door Back Door is open" in got[0]["body"]


def test_check_cameras(mocker, cli):
    """Test the check_cameras command with mocked dependencies."""
    mock_camera_states = [
        {"name": "Camera1", "is_online": True},
        {"name": "Camera3", "is_online": False},
    ]
    mocker.patch.object(m.wyze, "get_camera_states", return_value=mock_camera_states)
    got = cli("check_cameras", ["Camera1", "Camera2"])
    for expected in [
        "{'Camera3'} configured in Wyze, but not in config",
        "{'Camera2'} expected per config, but not present in Wyze",
        "Camera3 offline (check power cable/network connection)",
    ]:
        assert expected in got[0]["body"]
