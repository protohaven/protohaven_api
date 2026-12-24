"""Unit tests for Booked API integration"""

import pytest

from protohaven_api.config import safe_parse_datetime
from protohaven_api.integrations import booked


def test_get_resource_map(mocker):
    """Basic test of `get_resource_map`, that it calls out and returns mapped values"""
    mocker.patch.object(booked, "get_connector")
    booked.get_connector().booked_request.return_value = {
        "resources": [
            {"customAttributes": [{"id": 3, "value": "ABC"}], "resourceId": 123}
        ]
    }
    mocker.patch.object(booked, "get_config", return_value=3)
    assert booked.get_resource_map() == {"ABC": 123}


def test_get_resource_area_map_unescapes_html(mocker):
    """Booked HTML-escapes area names; the map should match Airtable names."""
    mocker.patch.object(booked, "get_connector")
    booked.get_connector().booked_request.return_value = {
        "resources": [
            {
                "customAttributes": [{"id": 2, "value": "Metal &amp; Wood"}],
                "resourceId": 123,
            }
        ]
    }
    mocker.patch.object(booked, "get_config", return_value=2)
    assert booked.get_resource_area_map() == {"Metal & Wood": [123]}


def test_get_resource_singleton(mocker):
    """Basic test of get_resource() to fetch a Booked resource"""
    mocker.patch.object(booked, "get_connector")
    booked.get_resource("test_id")
    booked.get_connector().booked_request.assert_called_once_with(  # pylint: disable=no-member
        "GET", "/Resources/test_id"
    )


def test_get_reservations(mocker):
    """Ensure the correct URL is formed when checking reservations"""
    mocker.patch.object(booked, "get_connector")
    booked.get_connector().booked_request.return_value = {
        "reservations": [
            {
                "startDate": "2024-01-02",
                "endDate": "2024-02-01",
                "bufferedStartDate": "2024-01-02",
                "bufferedEndDate": "2024-02-01",
            },
            {
                "startDate": "2024-11-05",
                "endDate": "2024-11-06",
                "bufferedStartDate": "2024-11-05",
                "bufferedEndDate": "2024-11-06",
            },
        ]
    }
    res = booked.get_reservations(
        safe_parse_datetime("2024-01-01"), safe_parse_datetime("2024-02-02")
    )
    booked.get_connector().booked_request.assert_called_once_with(  # pylint: disable=no-member
        "GET",
        "/Reservations/?startDateTime=2024-01-01T00:00:00-05:00&endDateTime=2024-02-02T00:00:00-05:00",  # pylint: disable=line-too-long
    )
    assert len(res["reservations"]) == 1


def test_reserve_resource(mocker):
    """Ensure data is properly formatted when submitting a reservation"""
    mocker.patch.object(booked, "get_connector")
    booked.reserve_resource(
        123, safe_parse_datetime("2024-01-01"), safe_parse_datetime("2024-01-02")
    )
    booked.get_connector().booked_request.assert_called_once_with(  # pylint: disable=no-member
        "POST",
        "/Reservations/",
        json={
            "description": "api.protohaven.org reservation",
            "endDateTime": "2024-01-02T00:00:00-05:00",
            "resourceId": 123,
            "startDateTime": "2024-01-01T00:00:00-05:00",
            "title": "System Reserved",
            "userId": 103,  # a specific "robot" user, configured in Booked
        },
    )


def test_apply_resource_custom_fields(mocker):
    """Test that custom fields are merged on existing fields"""
    mocker.patch.object(booked, "get_connector")
    mocker.patch.object(booked, "get_resource")
    booked.get_resource.return_value = {
        "customAttributes": [{"id": 3, "value": "ABC"}],
        "resourceId": 123,
    }
    booked.apply_resource_custom_fields(123, area="Foo")
    booked.get_connector().booked_request.assert_called_once_with(  # pylint: disable=no-member
        "POST",
        "/Resources/123",
        json={
            "customAttributes": [
                {"attributeId": 3, "attributeValue": "ABC"},
                {"attributeId": 2, "attributeValue": "Foo"},
            ],
            "resourceId": 123,
        },
    )


def test_stage_tool_update(mocker):
    """Test updating a tool's metadata"""
    mocker.patch.object(
        booked,
        "get_config",
        side_effect=lambda k: {
            "booked/resource_custom_attribute": {"attr": "123"},
            "booked/tool_type_id": 1,
        }[k],
    )

    r = {
        "statusId": booked.STATUS_UNAVAILABLE,
        "typeId": "0",
        # Yes, the API uses different key names for fecthing state
        # ("id"/"value") vs patching state ("attributeId", "attributeValue")
        "customAttributes": [{"id": "123", "value": "old_value"}],
    }
    r2, changes = booked.stage_tool_update(
        r, {"attr": "new_value"}, reservable=True, additional="info"
    )

    assert r2["statusId"] == booked.STATUS_AVAILABLE
    assert r2["typeId"] == "1"
    assert r2["customAttributes"][0]["attributeId"] == "123"
    assert r2["customAttributes"][0]["attributeValue"] == "new_value"
    assert set(changes) == {
        "additional (None->info)",
        "custom attributes ({'attr': True} -> {'attr': 'new_value'})",
        "statusId (NOT_AVAILABLE->AVAILABLE)",
        "typeId (0->1)",
    }


@pytest.mark.parametrize(
    "existing,reservable,expected",
    (
        # The Booked API returns numeric fields as strings, so the reported
        # transition must not depend on the type of the value we read back.
        ("2", True, "statusId (NOT_AVAILABLE->AVAILABLE)"),
        ("1", False, "statusId (AVAILABLE->NOT_AVAILABLE)"),
        ("3", True, "statusId (HIDDEN->AVAILABLE)"),
        (booked.STATUS_UNAVAILABLE, True, "statusId (NOT_AVAILABLE->AVAILABLE)"),
        (booked.STATUS_AVAILABLE, False, "statusId (AVAILABLE->NOT_AVAILABLE)"),
        ("nonsense", True, "statusId (UNKNOWN(nonsense)->AVAILABLE)"),
    ),
)
def test_stage_tool_update_status_transitions(mocker, existing, reservable, expected):
    """Tool state transitions are formatted correctly for both str and int
    representations of `statusId`"""
    mocker.patch.object(
        booked,
        "get_config",
        side_effect=lambda k: {
            "booked/resource_custom_attribute": {"attr": "123"},
            "booked/tool_type_id": 1,
        }[k],
    )
    r = {
        "statusId": existing,
        "typeId": "1",
        "customAttributes": [{"id": "123", "value": "same_value"}],
    }
    _, changes = booked.stage_tool_update(r, {"attr": "same_value"}, reservable)
    assert changes == [expected]


@pytest.mark.parametrize("existing", ("1", booked.STATUS_AVAILABLE))
def test_stage_tool_update_no_status_change(mocker, existing):
    """No status change is staged when the string form of the fetched status
    already matches the status we want to set"""
    mocker.patch.object(
        booked,
        "get_config",
        side_effect=lambda k: {
            "booked/resource_custom_attribute": {"attr": "123"},
            "booked/tool_type_id": 1,
        }[k],
    )
    r = {
        "statusId": existing,
        "typeId": "1",
        "customAttributes": [{"id": "123", "value": "same_value"}],
    }
    _, changes = booked.stage_tool_update(r, {"attr": "same_value"}, reservable=True)
    assert not changes
