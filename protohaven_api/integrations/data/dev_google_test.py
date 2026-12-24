"""Tests for the dev Google services mock"""

# pylint: disable=protected-access

import pytest

from protohaven_api.config import get_config
from protohaven_api.integrations.data import dev_google as dg


def test_get_sheet_range_headers():
    """Dev sheet reads serve the instructor hours headers instead of reaching
    out to Google Sheets (which needs a token.json absent in dev)"""
    sheet_id = get_config("google/sheets/ids/instructor_hours")
    headers = dg.get_sheet_range(sheet_id, "Form Responses 1!A1:N")[0]
    assert headers[0] == "Timestamp"
    assert headers[1] == "Email Address"
    assert "Neon Event ID (please ignore)" in headers
    assert "Instructor Email" in headers


def test_get_sheet_range_rows(mocker):
    """Row offsets in the requested range are honored"""
    mocker.patch.dict(
        dg._SHEET_FIXTURES,
        {"instructor_hours": {"Form Responses 1": [["Timestamp"], ["row2"], ["row3"]]}},
    )
    sheet_id = get_config("google/sheets/ids/instructor_hours")
    assert dg.get_sheet_range(sheet_id, "Form Responses 1!A1:N") == [
        ["Timestamp"],
        ["row2"],
        ["row3"],
    ]
    assert dg.get_sheet_range(sheet_id, "Form Responses 1!A2:N") == [["row2"], ["row3"]]
    assert dg.get_sheet_range(sheet_id, "Form Responses 1!A1300:N") == []


def test_get_sheet_range_unknown(mocker):
    """Missing fixtures raise a helpful error rather than a missing-credentials one"""
    with pytest.raises(NotImplementedError, match="dev_google.py"):
        dg.get_sheet_range("not-a-sheet", "Form Responses 1!A1:N")
    sheet_id = get_config("google/sheets/ids/shop_manager_logbook")
    with pytest.raises(NotImplementedError, match="shop_manager_logbook"):
        dg.get_sheet_range(sheet_id, "Inventory!A1:F")
    mocker.patch.dict(dg._SHEET_FIXTURES, {"shop_manager_logbook": {}})
    assert dg.get_sheet_range(sheet_id, "Inventory!A1:F") == []
