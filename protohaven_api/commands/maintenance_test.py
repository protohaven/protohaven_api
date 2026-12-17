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
    mocker.patch.object(
        m.manager,
        "get_maintenance_needed_tasks",
        return_value=[
            {
                "id": "rec345",
                "section": "foo",
                "name": "test task",
                "detail": "details",
                "level": "tech_ready",
                "next_schedule": d(1),
            }
        ],
    )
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
    mocker.patch.object(
        m.manager,
        "get_maintenance_needed_tasks",
        return_value=[
            {
                "id": "rec345",
                "section": "foo",
                "name": "test task",
                "level": "tech_ready",
                # Note no details section
                "next_schedule": d(1),
            }
        ],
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
    mocker.patch.object(
        m.manager,
        "get_maintenance_needed_tasks",
        return_value=[
            {
                "id": "rec1",
                "section": "foo",
                "name": "task one",
                "detail": "details",
                "level": "tech_ready",
                "next_schedule": d(1),
            },
            {
                "id": "rec2",
                "section": "foo",
                "name": "task two",
                "detail": "details",
                "level": "tech_ready",
                "next_schedule": d(2),
            },
        ],
    )
    add_task = mocker.patch.object(
        m.tasks, "add_maintenance_task_if_not_exists", return_value="123"
    )
    mocker.patch.object(m.comms, "send_discord_message")

    cli("gen_maintenance_tasks", ["--apply", "--filter=rec1", "--num=1"])
    add_task.assert_called_once_with(
        "task one", "details", "rec1", "tech_ready", section="foo"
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
    mocker.patch.object(
        m.manager,
        "get_maintenance_needed_tasks",
        return_value=[
            {
                "id": "rec345",
                "section": "foo",
                "name": "test task",
                "detail": "details",
                "level": "tech_ready",
                "next_schedule": d(1),
            }
        ],
    )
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
    mocker.patch.object(
        m.manager,
        "get_maintenance_needed_tasks",
        return_value=[
            {
                "id": "rec345",
                "section": "foo",
                "name": "test task",
                "detail": "details",
                "level": "tech_ready",
                "next_schedule": d(1),
            }
        ],
    )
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
    mocker.patch.object(
        m.manager,
        "get_maintenance_needed_tasks",
        return_value=[
            {
                "id": "rec345",
                "section": "foo",
                "name": "test task",
                "detail": "details",
                "level": "tech_ready",
                "next_schedule": d(1),
            }
        ],
    )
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
    mocker.patch.object(
        m.manager,
        "get_maintenance_needed_tasks",
        return_value=[
            {
                "id": "rec345",
                "section": "foo",
                "name": "test task",
                "detail": "details",
                "level": "tech_ready",
                "next_schedule": d(1),
            }
        ],
    )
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


def test_backup_eventbrite(mocker, cli):
    """Test backing up Eventbrite events"""
    mocker.patch.object(m, "tznow", return_value=d(0))
    events_backup = mocker.patch.object(
        m.eventbrite, "events_backup", return_value=1024
    )
    mock_do_backup = mocker.patch.object(m.drive, "upload_file", return_value="fileid")

    got = cli("backup_eventbrite", ["--parent_id=test_parent_id", "--apply"])

    events_backup.assert_called_once()
    assert mock_do_backup.call_count == 1
    assert "test_parent_id" in got[0]["body"]


def test_backup_wiki(mocker, cli):
    """Test backing up with mocked actions"""
    mocker.patch.object(m, "tznow", return_value=d(0))
    mocker.patch.object(m.wiki, "fetch_db_backup", return_value=8 * 1024)
    mocker.patch.object(
        m.wiki, "fetch_files_backup", return_value=1 * 1024 * 1024 * 1024
    )
    mock_do_backup = mocker.patch.object(m.drive, "upload_file", return_value="fileid")

    got = cli("backup_wiki", ["--parent_id=test_parent_id", "--apply"])

    assert mock_do_backup.call_count == 2
    assert "test_parent_id" in got[0]["body"]
    assert len(got) == 1
    assert got[0]["target"] == "#docs-automation"
    assert "@SoftwareDev" not in got[0]["body"]


def test_backup_wiki_small_backups_alert_softwaredev(mocker, cli):
    """Small wiki backups alert @SoftwareDev in the normal #docs-automation message"""
    mocker.patch.object(m, "tznow", return_value=d(0))
    mocker.patch.object(m.wiki, "fetch_db_backup", return_value=1024)
    mocker.patch.object(m.wiki, "fetch_files_backup", return_value=2048)
    mocker.patch.object(m.drive, "upload_file", return_value="fileid")

    got = cli("backup_wiki", ["--parent_id=test_parent_id", "--apply"])

    assert len(got) == 1
    assert got[0]["target"] == "#docs-automation"
    assert "@SoftwareDev" in got[0]["body"]
    assert "db_backup" in got[0]["body"]
    assert "files_backup" in got[0]["body"]


def test_backup_wiki_dry_run_small_backups_do_not_alert(mocker, cli):
    """Dry-run backup_wiki should not emit a small-backup alert"""
    mocker.patch.object(m, "tznow", return_value=d(0))
    mocker.patch.object(m.wiki, "fetch_db_backup", return_value=1024)
    mocker.patch.object(m.wiki, "fetch_files_backup", return_value=2048)

    got = cli("backup_wiki", ["--parent_id=test_parent_id", "--no-apply"])

    assert len(got) == 1
    assert "@SoftwareDev" not in got[0]["body"]


def test_backup_neon(mocker, cli):
    """Test backing up neon stuff"""
    mocker.patch.object(m, "tznow", return_value=d(0))
    acc_backup = mocker.patch.object(m.neon, "accounts_backup", return_value=1024)
    mock_do_backup = mocker.patch.object(m.drive, "upload_file", return_value="fileid")

    got = cli(
        "backup_neon", ["--parent_id=test_parent_id", "--category=accounts", "--apply"]
    )
    acc_backup.assert_called_once()
    assert acc_backup.call_args.kwargs == {"limit": None}
    assert mock_do_backup.call_count == 1
    assert "test_parent_id" in got[0]["body"]


def test_backup_neon_limit(mocker, cli):
    """The accounts backup honors an optional account limit"""
    mocker.patch.object(m, "tznow", return_value=d(0))
    acc_backup = mocker.patch.object(m.neon, "accounts_backup", return_value=1024)
    mocker.patch.object(m.drive, "upload_file", return_value="fileid")

    cli(
        "backup_neon",
        [
            "--parent_id=test_parent_id",
            "--category=accounts",
            "--limit=10",
            "--apply",
        ],
    )
    acc_backup.assert_called_once()
    assert acc_backup.call_args.kwargs == {"limit": 10}


def test_backup_sheets(mocker, cli):
    """Test backing up sheets"""
    mocker.patch.object(m, "tznow", return_value=d(0))
    sheets_backup = mocker.patch.object(
        m.sheets, "fetch_sheets_backup", return_value=1024
    )
    mock_do_backup = mocker.patch.object(m.drive, "upload_file", return_value="fileid")

    got = cli("backup_sheets", ["--parent_id=test_parent_id", "--apply"])
    sheets_backup.assert_called_once()
    assert mock_do_backup.call_count == 1
    assert "test_parent_id" in got[0]["body"]


def test_backup_airtable(mocker, cli):
    """Test backing up Airtable data"""
    mocker.patch.object(m, "tznow", return_value=d(0))
    airtable_backup = mocker.patch.object(
        m.airtable, "fetch_airtable_backup", return_value=1024
    )
    mock_do_backup = mocker.patch.object(m.drive, "upload_file", return_value="fileid")

    got = cli("backup_airtable", ["--parent_id=test_parent_id", "--apply"])
    airtable_backup.assert_called_once()
    assert mock_do_backup.call_count == 1
    assert "test_parent_id" in got[0]["body"]


def test_backup_nocodb(mocker, cli):
    """Test backing up NocoDB data"""
    mocker.patch.object(m, "tznow", return_value=d(0))
    nocodb_backup = mocker.patch.object(
        m.nocodb, "fetch_nocodb_backup", return_value=1024
    )
    mock_do_backup = mocker.patch.object(m.drive, "upload_file", return_value="fileid")

    got = cli("backup_nocodb", ["--parent_id=test_parent_id", "--apply"])
    nocodb_backup.assert_called_once()
    assert mock_do_backup.call_count == 1
    assert "test_parent_id" in got[0]["body"]
