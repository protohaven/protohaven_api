# pylint: skip-file
import json
import tarfile

import pytest

from protohaven_api.integrations import airtable_base as ab
from protohaven_api.integrations import nocodb as n


@pytest.fixture(name="connector")
def fixture_connector(mocker):
    """Mock the connector shared by the nocodb and airtable_base modules"""
    connector = mocker.Mock()
    mocker.patch.object(n, "get_connector", return_value=connector)
    mocker.patch.object(ab, "get_connector", return_value=connector)
    return connector


def test_fetch_nocodb_backup(connector, tmp_path):
    """Bases and tables are discovered from the NocoDB schema and all dumped"""
    connector.nocodb_bases_request.return_value = (
        200,
        {
            "list": [
                {"id": "base1", "title": "Base One"},
                {"id": "base2", "title": "Base Two"},
            ]
        },
    )
    connector.nocodb_meta_request.side_effect = lambda base_id: (
        200,
        {
            "list": [
                {"id": f"{base_id}_tbl1", "title": "Tools & Equipment"},
                {"id": f"{base_id}_tbl2", "title": "Class Schedule"},
            ]
        },
    )

    def _records(base_id, table_id, params=None):
        if not table_id.endswith("tbl1"):
            return 200, {"records": [{"Id": f"{base_id}/tbl2"}]}
        if params and params.get("page") == "2":
            return 200, {"records": [{"Id": f"{base_id}/tbl1/page2"}]}
        return 200, {
            "records": [{"Id": f"{base_id}/tbl1/page1"}],
            "next": "?page=2&pageSize=1000",
        }

    connector.nocodb_records_request.side_effect = _records

    dest = str(tmp_path / "nocodb_backup.tar.gz")
    assert n.fetch_nocodb_backup(dest) > 0

    with tarfile.open(dest, "r:gz") as tar:
        assert sorted(tar.getnames()) == [
            "base_one/_schema.json",
            "base_one/class_schedule.json",
            "base_one/tools_equipment.json",
            "base_two/_schema.json",
            "base_two/class_schedule.json",
            "base_two/tools_equipment.json",
        ]
        schema = json.loads(tar.extractfile("base_one/_schema.json").read())
        assert schema["list"][0]["id"] == "base1_tbl1"
        records = json.loads(tar.extractfile("base_one/tools_equipment.json").read())
        assert records == [
            {"Id": "base1/tbl1/page1"},
            {"Id": "base1/tbl1/page2"},
        ]

    # Every table in the schema is backed up, regardless of config.yaml
    assert connector.nocodb_records_request.call_count == 6


def test_backup_base_disambiguates_duplicate_titles(connector, tmp_path):
    """Tables sharing a title in one base get distinct tar entries"""
    connector.nocodb_bases_request.return_value = (
        200,
        {"list": [{"id": "base1"}]},
    )
    connector.nocodb_meta_request.return_value = (
        200,
        {
            "list": [
                {"id": "tbl1", "title": "Tools"},
                {"id": "tbl2", "title": "Tools"},
            ]
        },
    )
    connector.nocodb_records_request.return_value = (200, {"records": []})

    dest = str(tmp_path / "nocodb_backup.tar.gz")
    n.fetch_nocodb_backup(dest)

    with tarfile.open(dest, "r:gz") as tar:
        assert sorted(tar.getnames()) == [
            "base1/_schema.json",
            "base1/tools.json",
            "base1/tools_tbl2.json",
        ]


def test_fetch_nocodb_backup_disambiguates_duplicate_base_titles(connector, tmp_path):
    """Bases sharing a title get distinct directories in the tar"""
    connector.nocodb_bases_request.return_value = (
        200,
        {"list": [{"id": "b1", "title": "Same"}, {"id": "b2", "title": "Same"}]},
    )
    connector.nocodb_meta_request.return_value = (200, {"list": []})

    dest = str(tmp_path / "nocodb_backup.tar.gz")
    n.fetch_nocodb_backup(dest)

    with tarfile.open(dest, "r:gz") as tar:
        assert sorted(tar.getnames()) == ["same/_schema.json", "same_b2/_schema.json"]


def test_fetch_nocodb_backup_raises_on_base_listing_error(connector, tmp_path):
    """Failure to list bases aborts the backup instead of writing an empty tar"""
    connector.nocodb_bases_request.return_value = (401, {"msg": "unauthorized"})

    with pytest.raises(RuntimeError, match="base listing"):
        n.fetch_nocodb_backup(str(tmp_path / "nocodb_backup.tar.gz"))
