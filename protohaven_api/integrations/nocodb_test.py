# pylint: skip-file
import json
import tarfile

from protohaven_api.integrations import nocodb as n


def test_fetch_nocodb_backup(mocker, tmp_path):
    """NocoDB backup tar contains one JSON dump per configured table"""
    mocker.patch.object(
        n,
        "get_config",
        return_value={
            "base1": {
                "base_id": "base1_id",
                "tbl1": "tbl1_id",
                "tbl2": "tbl2_id",
            },
            "base2": {
                "base_id": "base2_id",
                "tbl3": "tbl3_id",
            },
        },
    )
    mocker.patch.object(
        n,
        "get_nocodb_schema",
        side_effect=lambda base: {"list": [{"id": f"{base}_schema"}]},
    )
    get_all_records = mocker.patch.object(
        n,
        "get_all_records",
        side_effect=lambda base, tbl, fmt=None: [
            {"Id": 1, "fields": {"Name": f"{base}/{tbl}"}}
        ],
    )

    dest = str(tmp_path / "nocodb_backup.tar.gz")
    assert n.fetch_nocodb_backup(dest) > 0

    with tarfile.open(dest, "r:gz") as tar:
        names = sorted(tar.getnames())
        assert names == [
            "base1/_schema.json",
            "base1/tbl1.json",
            "base1/tbl2.json",
            "base2/_schema.json",
            "base2/tbl3.json",
        ]

        schema_content = json.loads(tar.extractfile("base1/_schema.json").read())
        assert schema_content == {"list": [{"id": "base1_schema"}]}

        record_content = json.loads(tar.extractfile("base1/tbl1.json").read())
        assert record_content == [{"Id": 1, "fields": {"Name": "base1/tbl1"}}]

    assert all(
        call.kwargs.get("fmt") == "nocodb" for call in get_all_records.mock_calls
    )
