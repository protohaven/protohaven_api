# pylint: skip-file
import json

import pytest

from protohaven_api.integrations import airtable_base as a
from protohaven_api.testing import d


def test_get_airtable_schema(mocker):
    mocker.patch.object(a, "get_connector")
    a.get_connector().airtable_meta_request.return_value = (
        200,
        {"tables": [{"id": "tbl1", "fields": []}]},
    )
    assert a.get_airtable_schema("test_base") == {
        "tables": [{"id": "tbl1", "fields": []}]
    }


def test_get_nocodb_schema(mocker):
    mocker.patch.object(a, "get_connector")
    a.get_connector().nocodb_meta_request.return_value = (
        200,
        {"list": [{"id": "tbl1", "fields": []}]},
    )
    assert a.get_nocodb_schema("test_base") == {"list": [{"id": "tbl1", "fields": []}]}


def test_get_all_records_airtable(mocker):
    mocker.patch.object(a, "get_connector")
    a.get_connector().db_format.return_value = "airtable"
    a.get_connector().db_request.side_effect = [
        (200, {"records": ["foo", "bar", "baz"], "offset": 1}),
        (200, {"records": ["fizz", "buzz"]}),
    ]
    assert a.get_all_records("test_base", "test_tbl", {"a": "test_param"}) == [
        "foo",
        "bar",
        "baz",
        "fizz",
        "buzz",
    ]
    _, args, kwargs = a.get_connector().db_request.mock_calls[0]
    assert kwargs["params"]["a"] == "test_param"

    _, args, kwargs = a.get_connector().db_request.mock_calls[1]
    assert kwargs["params"]["a"] == "test_param"


def test_get_all_records_forced_nocodb(mocker):
    """A forced format override backs up NocoDB tables regardless of routing."""
    mocker.patch.object(a, "get_connector")
    a.get_connector().db_request.side_effect = [
        (200, {"records": ["foo"], "next": "?page=1&pageSize=5"}),
        (200, {"records": ["bar"]}),
    ]
    assert a.get_all_records("test_base", "test_tbl", fmt="nocodb") == [
        "foo",
        "bar",
    ]
    a.get_connector().db_format.assert_not_called()
    _, _, kwargs = a.get_connector().db_request.mock_calls[0]
    assert kwargs["params"]["pageSize"] == a.NOCODB_PAGE_SIZE
    assert kwargs["fmt"] == "nocodb"


def test_get_all_records_airtable_has_no_page_limit(mocker):
    """Airtable pagination is followed beyond the previous 100-request cap"""
    mocker.patch.object(a, "get_connector")
    a.get_connector().db_format.return_value = "airtable"
    a.get_connector().db_request.side_effect = [
        (200, {"records": [f"rec{i}"], "offset": f"off{i + 1}"}) for i in range(101)
    ] + [
        (200, {"records": ["rec101"]}),
    ]
    assert len(a.get_all_records("test_base", "test_tbl")) == 102


def test_get_all_records_airtable_repeated_offset_raises(mocker):
    """A non-advancing offset stops pagination instead of looping forever"""
    mocker.patch.object(a, "get_connector")
    a.get_connector().db_format.return_value = "airtable"
    a.get_connector().db_request.side_effect = [
        (200, {"records": ["foo"], "offset": "same"}),
        (200, {"records": ["bar"], "offset": "same"}),
    ]
    with pytest.raises(RuntimeError, match="did not advance"):
        a.get_all_records("test_base", "test_tbl")


def test_get_all_records_between_airtable(mocker):
    mocker.patch.object(a, "get_connector")
    a.get_connector().db_format.return_value = "airtable"
    a.get_connector().db_request.side_effect = [
        (200, {"records": ["foo", "bar", "baz"]}),
    ]
    assert a.get_all_records_between(
        "test_base", "test_tbl", d(0), d(1), fields=["Created", "Email"]
    ) == [
        "foo",
        "bar",
        "baz",
    ]
    _, args, kwargs = a.get_connector().db_request.mock_calls[0]
    assert d(0).isoformat() in kwargs["params"]["filterByFormula"]
    assert d(1).isoformat() in kwargs["params"]["filterByFormula"]
    assert kwargs["params"]["fields[]"] == ["Created", "Email"]


def test_get_all_records_nocodb(mocker):
    mocker.patch.object(a, "get_connector")
    a.get_connector().db_format.return_value = "nocodb"
    rec = {"id": "id1", "fields": {"a": 5}}
    a.get_connector().db_request.side_effect = [
        (
            200,
            {
                "records": [rec],
                "next": "?page=1&pageSize=5",
            },
        ),
        (
            200,
            {
                "records": [],
            },
        ),
    ]
    assert a.get_all_records("test_base", "test_tbl", params={"a": "test_param"}) == [
        rec
    ]
    _, args, kwargs = a.get_connector().db_request.mock_calls[0]
    assert kwargs["params"]["a"] == "test_param"
    assert kwargs["params"]["pageSize"] == a.NOCODB_PAGE_SIZE

    _, args, kwargs = a.get_connector().db_request.mock_calls[1]
    assert kwargs["params"]["a"] == "test_param"
    assert kwargs["params"]["page"] == "1"
    assert kwargs["params"]["pageSize"] == "5"


def test_get_all_records_between_nocodb(mocker):
    mocker.patch.object(a, "get_connector")
    a.get_connector().db_format.return_value = "nocodb"
    rec = {"id": "id1", "fields": {"a": 5}}
    a.get_connector().db_request.side_effect = [
        (
            200,
            {
                "records": [rec],
            },
        ),
    ]
    assert a.get_all_records_between(
        "test_base", "test_tbl", d(0), d(1), fields=["Created", "Email"]
    ) == [rec]
    _, args, kwargs = a.get_connector().db_request.mock_calls[0]
    assert d(0).isoformat() in kwargs["params"]["where"]
    assert d(1).isoformat() in kwargs["params"]["where"]
    assert kwargs["params"]["pageSize"] == a.NOCODB_PAGE_SIZE
    assert kwargs["params"]["fields"] == "Created,Email"
