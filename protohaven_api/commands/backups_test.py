"""Tests for backup CLI commands."""

# pylint: disable=missing-function-docstring

import pytest

from protohaven_api.commands import backups as b
from protohaven_api.testing import d, mkcli


@pytest.fixture(name="cli")
def fixture_cli(capsys):
    return mkcli(capsys, b)


def test_backup_cronicle_tars_and_uploads(mocker, cli):
    mocker.patch.object(b, "tznow", return_value=d(0))
    mocker.patch.object(b, "get_config", return_value="https://cron.example.com")
    mocker.patch.object(b, "CronicleClient")
    schedule_backup = mocker.patch.object(b, "schedule_backup", return_value=1024)
    mock_upload = mocker.patch.object(b.drive, "upload_file", return_value="fileid")

    got = cli("backup_cronicle", ["--parent_id=test_parent_id", "--api_key=key"])

    b.CronicleClient.assert_called_once_with(  # pylint: disable=no-member
        "https://cron.example.com", "key"
    )
    schedule_backup.assert_called_once()
    mock_upload.assert_called_once()
    assert "test_parent_id" in got[0]["body"]


def test_backup_cronicle_dry_run_does_not_upload(mocker, cli):
    mocker.patch.object(b, "tznow", return_value=d(0))
    mocker.patch.object(b, "get_config", return_value="https://cron.example.com")
    mocker.patch.object(b, "CronicleClient")
    mocker.patch.object(b, "schedule_backup", return_value=1024)
    mock_upload = mocker.patch.object(b.drive, "upload_file")

    got = cli(
        "backup_cronicle",
        ["--parent_id=test_parent_id", "--api_key=key", "--no-apply"],
    )

    mock_upload.assert_not_called()
    assert "DRY_RUN" in got[0]["body"]


def test_backup_eventbrite(mocker, cli):
    """Test backing up Eventbrite events"""
    mocker.patch.object(b, "tznow", return_value=d(0))
    events_backup = mocker.patch.object(
        b.eventbrite, "events_backup", return_value=1024
    )
    mock_do_backup = mocker.patch.object(b.drive, "upload_file", return_value="fileid")

    got = cli("backup_eventbrite", ["--parent_id=test_parent_id", "--apply"])

    events_backup.assert_called_once()
    assert mock_do_backup.call_count == 1
    assert "test_parent_id" in got[0]["body"]


def test_backup_wiki(mocker, cli):
    """Test backing up with mocked actions"""
    mocker.patch.object(b, "tznow", return_value=d(0))
    mocker.patch.object(b.wiki, "fetch_db_backup", return_value=8 * 1024)
    mocker.patch.object(
        b.wiki, "fetch_files_backup", return_value=1 * 1024 * 1024 * 1024
    )
    mock_do_backup = mocker.patch.object(b.drive, "upload_file", return_value="fileid")

    got = cli("backup_wiki", ["--parent_id=test_parent_id", "--apply"])

    assert mock_do_backup.call_count == 2
    assert "test_parent_id" in got[0]["body"]
    assert len(got) == 1
    assert got[0]["target"] == "#docs-automation"
    assert "@SoftwareDev" not in got[0]["body"]


def test_backup_wiki_small_backups_alert_softwaredev(mocker, cli):
    """Small wiki backups alert @SoftwareDev in the normal #docs-automation message"""
    mocker.patch.object(b, "tznow", return_value=d(0))
    mocker.patch.object(b.wiki, "fetch_db_backup", return_value=1024)
    mocker.patch.object(b.wiki, "fetch_files_backup", return_value=2048)
    mocker.patch.object(b.drive, "upload_file", return_value="fileid")

    got = cli("backup_wiki", ["--parent_id=test_parent_id", "--apply"])

    assert len(got) == 1
    assert got[0]["target"] == "#docs-automation"
    assert "@SoftwareDev" in got[0]["body"]
    assert "db_backup" in got[0]["body"]
    assert "files_backup" in got[0]["body"]


def test_backup_wiki_dry_run_small_backups_do_not_alert(mocker, cli):
    """Dry-run backup_wiki should not emit a small-backup alert"""
    mocker.patch.object(b, "tznow", return_value=d(0))
    mocker.patch.object(b.wiki, "fetch_db_backup", return_value=1024)
    mocker.patch.object(b.wiki, "fetch_files_backup", return_value=2048)

    got = cli("backup_wiki", ["--parent_id=test_parent_id", "--no-apply"])

    assert len(got) == 1
    assert "@SoftwareDev" not in got[0]["body"]


def test_backup_neon(mocker, cli):
    """Test backing up neon stuff"""
    mocker.patch.object(b, "tznow", return_value=d(0))
    acc_backup = mocker.patch.object(b.neon, "accounts_backup", return_value=1024)
    mock_do_backup = mocker.patch.object(b.drive, "upload_file", return_value="fileid")

    got = cli(
        "backup_neon", ["--parent_id=test_parent_id", "--category=accounts", "--apply"]
    )
    acc_backup.assert_called_once()
    assert acc_backup.call_args.kwargs == {"limit": None}
    assert mock_do_backup.call_count == 1
    assert "test_parent_id" in got[0]["body"]


def test_backup_neon_limit(mocker, cli):
    """The accounts backup honors an optional account limit"""
    mocker.patch.object(b, "tznow", return_value=d(0))
    acc_backup = mocker.patch.object(b.neon, "accounts_backup", return_value=1024)
    mocker.patch.object(b.drive, "upload_file", return_value="fileid")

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
    mocker.patch.object(b, "tznow", return_value=d(0))
    sheets_backup = mocker.patch.object(
        b.sheets, "fetch_sheets_backup", return_value=1024
    )
    mock_do_backup = mocker.patch.object(b.drive, "upload_file", return_value="fileid")

    got = cli("backup_sheets", ["--parent_id=test_parent_id", "--apply"])
    sheets_backup.assert_called_once()
    assert mock_do_backup.call_count == 1
    assert "test_parent_id" in got[0]["body"]


def test_backup_airtable(mocker, cli):
    """Test backing up Airtable data"""
    mocker.patch.object(b, "tznow", return_value=d(0))
    airtable_backup = mocker.patch.object(
        b.airtable, "fetch_airtable_backup", return_value=1024
    )
    mock_do_backup = mocker.patch.object(b.drive, "upload_file", return_value="fileid")

    got = cli("backup_airtable", ["--parent_id=test_parent_id", "--apply"])
    airtable_backup.assert_called_once()
    assert mock_do_backup.call_count == 1
    assert "test_parent_id" in got[0]["body"]


def test_backup_nocodb(mocker, cli):
    """Test backing up NocoDB data"""
    mocker.patch.object(b, "tznow", return_value=d(0))
    nocodb_backup = mocker.patch.object(
        b.nocodb, "fetch_nocodb_backup", return_value=1024
    )
    mock_do_backup = mocker.patch.object(b.drive, "upload_file", return_value="fileid")

    got = cli("backup_nocodb", ["--parent_id=test_parent_id", "--apply"])
    nocodb_backup.assert_called_once()
    assert mock_do_backup.call_count == 1
    assert "test_parent_id" in got[0]["body"]
