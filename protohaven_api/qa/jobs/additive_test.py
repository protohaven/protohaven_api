"""Tests for Cronicle additive QA jobs."""

# pylint: disable=missing-function-docstring

from protohaven_api.qa.jobs import additive


def test_backup_nocodb_smoke(mocker):
    ctx = mocker.Mock()
    ctx.drive_folder_id = "qa-drive-folder"
    ctx.run.return_value = mocker.Mock(
        code=0,
        text=(
            "Uploaded, id qa-file-id\n"
            "Sent to Discord #qa-automation: nocodb_backup_summary\n"
        ),
    )

    additive.test_backup_nocodb(ctx)

    ctx.run.assert_called_once_with(
        "backup_nocodb",
        "emy1trsclsa",
        "--apply --parent_id=qa-drive-folder",
        send_comms=True,
    )
    ctx.cleanup.register.assert_called_once()
