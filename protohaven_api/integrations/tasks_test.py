"""Test for Asana task integration"""

from protohaven_api.config import safe_parse_datetime
from protohaven_api.integrations import tasks as t
from protohaven_api.testing import d


def test_get_with_onhold_section(mocker):
    """Test get_with_onhold_section for task filtering"""
    mocker.patch.object(
        t,
        "get_config",
        side_effect=lambda k: {
            "general/server_mode": "prod",
            "asana": {"test_project": {"gid": "123", "on_hold_section": "456"}},
        }[k],
    )
    mt = mocker.patch.object(t, "_tasks")
    mt().get_tasks_for_project.return_value = [
        {
            "gid": "task1",
            "completed": False,
            "memberships": [{"section": {"gid": "456"}}],
            "modified_at": d(0),
        },
        {
            "gid": "task2",
            "completed": False,
            "memberships": [{"section": {"gid": "789"}}],
            "modified_at": d(1),
        },
        {
            "gid": "task3",
            "completed": True,
            "memberships": [{"section": {"gid": "456"}}],
            "modified_at": d(2),
        },
    ]

    # Test excluding on hold tasks
    tasks = list(t.get_with_onhold_section("test_project", exclude_on_hold=True))
    assert len(tasks) == 1  # Only one task not on hold and not completed
    assert "789" in tasks[0]["sections"]

    # Test excluding completed tasks
    tasks = list(t.get_with_onhold_section("test_project", exclude_complete=True))
    assert len(tasks) == 2  # Two tasks not completed
    assert "456" in tasks[0]["sections"]
    assert "789" in tasks[1]["sections"]

    # Test excluding both on hold and completed tasks
    tasks = list(
        t.get_with_onhold_section(
            "test_project", exclude_on_hold=True, exclude_complete=True
        )
    )
    assert len(tasks) == 1  # Only one task not on hold and not completed
    assert "789" in tasks[0]["sections"]

    # Test not excluding any tasks
    tasks = list(t.get_with_onhold_section("test_project"))
    assert len(tasks) == 3  # All tasks returned
    assert tasks[0]["gid"] == "task1"
    assert tasks[1]["gid"] == "task2"
    assert tasks[2]["gid"] == "task3"
    assert "456" in tasks[0]["sections"]
    assert "789" in tasks[1]["sections"]
    assert "456" in tasks[2]["sections"]


def test_last_maintenance_completion_map(mocker):
    """Test last_maintenance_completion_map function"""
    mocker.patch.object(t, "tznow", return_value=d(0))

    tasks = [
        {
            "completed": True,
            "modified_at": "2024-12-01T00:00:00Z",
            "custom_fields": [{"name": "Origin ID", "text_value": "123"}],
        },
        {
            "completed": False,
            "modified_at": "2025-01-01T00:00:00Z",
            "custom_fields": [{"name": "Origin ID", "text_value": "456"}],
        },
    ]

    mocker.patch.object(
        t,
        "_tasks",
        return_value=mocker.Mock(get_tasks_for_project=mocker.Mock(return_value=tasks)),
    )
    mocker.patch.object(t, "get_config", return_value="some_gid")
    mocker.patch.object(
        t, "_get_maint_ref", side_effect=lambda x: x["custom_fields"][0]["text_value"]
    )

    result = t.last_maintenance_completion_map()

    expected = {"123": safe_parse_datetime("2024-12-01T00:00:00Z"), "456": d(0)}
    assert result == expected


def test_add_maintenance_task_if_not_exists(mocker):
    """Test adding a maintenance task if it does not exist"""
    mocker.patch.object(
        t,
        "get_config",
        side_effect=lambda k: {  # pylint: disable=unnecessary-lambda
            "asana/gid": "workspace_gid",
            "asana/shop_and_maintenance_tasks/custom_fields/"
            "airtable_id/gid": "airtable_custom_field_id",
            "asana/shop_and_maintenance_tasks/gid": "shop_and_maintenance_tasks_gid",
            "asana/shop_and_maintenance_tasks/tags": {
                "training_needed": "training_needed_gid",
            },
            "general/server_mode": "prod",
        }.get(k),
    )

    mock_tasks = mocker.patch.object(t, "_tasks")
    mock_sections = mocker.patch.object(t, "_sections")

    # Test when the task already exists
    mock_tasks().search_tasks_for_workspace.return_value = [{"gid": "existing_gid"}]
    task_gid = t.add_maintenance_task_if_not_exists(
        "Task Name", "Task Desc", "rec12345", ["training_needed"]
    )
    assert task_gid == "existing_gid"
    mock_tasks().create_task.assert_not_called()
    mock_sections().add_task_for_section.assert_not_called()

    mock_sections().get_sections_for_project.return_value = [
        {"name": "section", "gid": "section_gid"}
    ]

    # Test when the task does not exist
    mock_tasks().search_tasks_for_workspace.return_value = []
    mock_tasks().create_task.return_value = {"gid": "new_gid"}
    task_gid = t.add_maintenance_task_if_not_exists(
        "Task Name", "Task Desc", "rec12345", "training_needed", "section"
    )
    assert task_gid == "new_gid"
    mock_tasks().create_task.assert_called_once_with(
        {
            "data": {
                "projects": ["shop_and_maintenance_tasks_gid"],
                "section": "section_gid",
                "tags": ["training_needed_gid"],
                "custom_fields": {
                    "airtable_custom_field_id": "rec12345",
                },
                "name": "Task Name",
                "notes": "Task Desc",
            }
        },
        {},
    )
    mock_sections().add_task_for_section.assert_called_once_with(
        "section_gid", {"body": {"data": {"task": "new_gid"}}}
    )


def test_ensure_purchase_requests_webhook(mocker):
    """Test ensure_purchase_requests_webhook function"""
    # Mock dependencies
    mock_connector = mocker.Mock()
    mock_webhooks_api = mocker.Mock()
    mock_connector.asana_webhooks.return_value = mock_webhooks_api
    mocker.patch.object(t, "get_connector", return_value=mock_connector)

    # Mock config
    mocker.patch.object(
        t,
        "get_config",
        side_effect=lambda key, default=None: {
            "asana/purchase_requests/gid": "project_gid_123",
            "asana/gid": "456",  # Must be convertible to int
        }.get(key, default),
    )

    # Test 1: Webhook already exists
    mock_webhooks_api.get_webhooks.return_value = [
        {
            "gid": "existing_webhook_gid",
            "resource": {"gid": "project_gid_123"},
            "target": "https://example.com/webhook",
        },
        {
            "gid": "other_webhook_gid",
            "resource": {"gid": "other_project_gid"},
            "target": "https://example.com/webhook",
        },
    ]

    result = t.ensure_purchase_requests_webhook("https://example.com/webhook")
    assert result == "existing_webhook_gid"
    mock_webhooks_api.get_webhooks.assert_called_once_with(456, opts={})
    mock_webhooks_api.create_webhook.assert_not_called()

    # Reset mocks
    mock_webhooks_api.reset_mock()

    # Test 2: Webhook doesn't exist, needs to be created
    mock_webhooks_api.get_webhooks.return_value = [
        {
            "gid": "other_webhook_gid",
            "resource": {"gid": "other_project_gid"},
            "target": "https://example.com/webhook",
        }
    ]
    mock_webhooks_api.create_webhook.return_value = {"gid": "new_webhook_gid"}

    result = t.ensure_purchase_requests_webhook("https://example.com/webhook")
    assert result == "new_webhook_gid"
    mock_webhooks_api.create_webhook.assert_called_once()
    call_args = mock_webhooks_api.create_webhook.call_args[0][0]
    assert call_args["data"]["resource"] == "project_gid_123"
    assert call_args["data"]["target"] == "https://example.com/webhook"
    assert call_args["data"]["filters"] == [
        {"resource_type": "task", "action": "added"}
    ]

    # Test 3: Exception during webhook creation
    mock_webhooks_api.reset_mock()
    mock_webhooks_api.get_webhooks.side_effect = Exception("API error")

    result = t.ensure_purchase_requests_webhook("https://example.com/webhook")
    assert result is None


def test_get_maintenance_levels(mocker):
    """Maintenance levels are Asana tag keys excluding tool_report"""
    mocker.patch.object(
        t,
        "get_config",
        return_value={
            "tool_report": "1",
            "tech_ready": "2",
            "training_required": "3",
            "admin_required": "4",
        },
    )
    assert t.get_maintenance_levels() == [
        "tech_ready",
        "training_required",
        "admin_required",
    ]


def test_get_maintenance_sections_prod(mocker):
    """Maintenance sections come from the Asana maintenance project"""
    mocker.patch.object(t, "_use_db", return_value=False)
    mocker.patch.object(t, "get_config", return_value="proj_gid")
    sections = mocker.patch.object(t, "_sections")
    sections().get_sections_for_project.return_value = [
        {"name": "Woodshop", "gid": "1"},
        {"name": "metal shop", "gid": "2"},
        {"name": "  ", "gid": "3"},
        {"name": "Woodshop", "gid": "4"},
    ]
    assert t.get_maintenance_sections() == ["metal shop", "Woodshop"]
    sections().get_sections_for_project.assert_called_once_with("proj_gid", {})


def test_get_maintenance_sections_dev(mocker):
    """In dev mode, maintenance sections come from dev task records"""
    mocker.patch.object(t, "_use_db", return_value=True)
    mocker.patch.object(
        t.airtable_base,
        "get_all_records",
        return_value=[
            {"fields": {"Section": "Woodshop"}},
            {"fields": {"Section": "Metal Shop"}},
            {"fields": {"Section": "Woodshop"}},
            {"fields": {"Section": None}},
            {"fields": {}},
        ],
    )
    assert t.get_maintenance_sections() == ["Metal Shop", "Woodshop"]


def test_get_open_maintenance_tasks_prod(mocker):
    """Open maintenance tasks include their gid, maint ref and creation time."""
    mocker.patch.object(t, "_use_db", return_value=False)
    mocker.patch.object(t, "tznow", return_value=d(0))
    mocker.patch.object(t, "get_config", return_value="proj_gid")
    mocker.patch.object(
        t,
        "_tasks",
        return_value=mocker.Mock(
            get_tasks_for_project=mocker.Mock(
                return_value=[
                    {
                        "gid": "1",
                        "name": "Clean laser lens",
                        "completed": False,
                        "created_at": "2024-12-01T00:00:00Z",
                        "custom_fields": [
                            {"name": "Airtable Record", "text_value": "rec1"}
                        ],
                    },
                    {
                        "gid": "2",
                        "name": "Done task",
                        "completed": True,
                        "created_at": "2024-12-02T00:00:00Z",
                        "custom_fields": [],
                    },
                    {
                        "gid": "3",
                        "name": "SawStop - needs repair",
                        "completed": False,
                        "created_at": "2024-12-03T00:00:00Z",
                        "custom_fields": [],  # Tool report, not a maint task
                    },
                ]
            )
        ),
    )

    got = t.get_open_maintenance_tasks()

    assert got == [
        {
            "gid": "1",
            "name": "Clean laser lens",
            "maint_ref": "rec1",
            "created_at": safe_parse_datetime("2024-12-01T00:00:00Z"),
        }
    ]


def test_get_open_maintenance_tasks_dev(mocker):
    """In dev mode, open tasks are read from the dev task records instead."""
    mocker.patch.object(t, "_use_db", return_value=True)
    mocker.patch.object(
        t.airtable_base,
        "get_all_records",
        return_value=[
            {
                "Id": "1",
                "fields": {
                    "Name": "Clean laser lens",
                    "Maint Ref": "rec1",
                    "completed": False,
                    "CreatedAt": "2024-12-01T00:00:00Z",
                },
            },
            {
                "Id": "2",
                "fields": {"Name": "Done task", "Maint Ref": "rec2", "completed": True},
            },
            {
                "Id": "3",
                "fields": {"Name": "SawStop report", "completed": False},
            },
        ],
    )

    got = t.get_open_maintenance_tasks()

    assert got == [
        {
            "gid": "1",
            "name": "Clean laser lens",
            "maint_ref": "rec1",
            "created_at": safe_parse_datetime("2024-12-01T00:00:00Z"),
        }
    ]
