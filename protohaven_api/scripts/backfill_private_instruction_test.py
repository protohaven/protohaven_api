"""Tests for the private instruction backfill script."""

# pylint: disable=protected-access


import datetime

from protohaven_api.config import tz
from protohaven_api.scripts import backfill_private_instruction as bpi


def _codes():
    """Return a small set of clearance code records for tests."""
    return [
        {"id": "cc_wwb", "code": "WWB", "name": "WWB: Basic Woodshop"},
        {"id": "cc_wdp", "code": "WDP", "name": "WDP: Woodshop Drill Press"},
        {"id": "cc_mab", "code": "MAB", "name": "MAB: Maintenance (Basics)"},
    ]


def test_split_logged_values():
    """Logged values are split on commas, semicolons, and newlines."""
    assert bpi._split_logged_values("A, B; C\nD") == ["A", "B", "C", "D"]
    assert bpi._split_logged_values(["A", "N/A", "B"]) == ["A", "B"]
    assert bpi._split_logged_values(None) == []


def test_resolve_clearance_matches_name_code_and_tool_prefix():
    """Clearance values resolve by name, code, and tool-log prefix."""
    codes = _codes()
    keys = bpi._clearance_key_index(codes)
    code_index = bpi._clearance_code_index(codes)

    assert (
        bpi._resolve_clearance("WWB: Basic Woodshop", keys, code_index)["id"]
        == "cc_wwb"
    )
    assert bpi._resolve_clearance("wdp", keys, code_index)["id"] == "cc_wdp"
    assert (
        bpi._resolve_clearance(
            "Tech Clearance - MAB: Maintenance (Basics)", keys, code_index
        )["id"]
        == "cc_mab"
    )
    assert (
        bpi._resolve_clearance("Maintenance (Basics)", keys, code_index)["id"]
        == "cc_mab"
    )
    assert bpi._resolve_clearance("Mystery Clearance", keys, code_index) is None


def test_collect_instructor_clearances(mocker):
    """Instructor logs are grouped by email and filtered by date."""
    mocker.patch.object(
        bpi.sheets,
        "get_instructor_submissions_raw",
        return_value=iter(
            [
                {
                    "Timestamp": datetime.datetime(2026, 1, 1, tzinfo=tz),
                    "Email Address": "Instructor@Example.com",
                    bpi.sheets.CLEARANCE_HDR: "WWB: Basic Woodshop",
                    bpi.sheets.TOOLS_HDR: (
                        "Tech Clearance - MAB: Maintenance (Basics), "
                        "WDP: Woodshop Drill Press"
                    ),
                },
                {
                    "Timestamp": datetime.datetime(2025, 1, 1, tzinfo=tz),
                    "Email Address": "old@example.com",
                    bpi.sheets.TOOLS_HDR: "WDP: Woodshop Drill Press",
                },
            ]
        ),
    )

    cutoff = datetime.datetime(2025, 6, 1, tzinfo=tz)
    instructors, warnings = bpi.collect_instructor_clearances(cutoff, 2, _codes())

    assert warnings == []
    assert set(instructors) == {"instructor@example.com"}
    entry = instructors["instructor@example.com"]
    assert entry["clearance_codes"] == {"WWB", "MAB", "WDP"}
    assert entry["clearance_ids"] == {"cc_wwb", "cc_mab", "cc_wdp"}
    assert entry["unmatched"] == set()


def test_build_mapping_enriches_capabilities_and_flags_missing(mocker):
    """Capabilities enrich the mapping and missing records are reported."""
    mocker.patch.object(
        bpi.sheets,
        "get_instructor_submissions_raw",
        return_value=iter(
            [
                {
                    "Timestamp": datetime.datetime(2026, 1, 1, tzinfo=tz),
                    "Email Address": "instructor@example.com",
                    bpi.sheets.TOOLS_HDR: "WDP: Woodshop Drill Press",
                },
                {
                    "Timestamp": datetime.datetime(2026, 1, 2, tzinfo=tz),
                    "Email Address": "ghost@example.com",
                    bpi.sheets.TOOLS_HDR: "MAB: Maintenance (Basics)",
                },
            ]
        ),
    )
    capabilities = [
        {
            "id": "rec_cap",
            "fields": {
                "Email": "instructor@example.com",
                "Instructor": "Jane Doe",
                "Neon ID": "123",
            },
        }
    ]

    mapping = bpi.build_mapping(
        datetime.datetime(2025, 6, 1, tzinfo=tz),
        12,
        2,
        _codes(),
        capabilities,
    )

    assert mapping["months"] == 12
    assert mapping["instructors"]["instructor@example.com"]["name"] == "Jane Doe"
    assert (
        mapping["instructors"]["instructor@example.com"]["capabilities_record_id"]
        == "rec_cap"
    )
    assert mapping["instructors"]["ghost@example.com"]["capabilities_record_id"] is None
    assert mapping["errors"] == [
        {
            "instructor": "ghost@example.com",
            "error": "No Instructor Capabilities record found",
        }
    ]


def test_apply_mapping_writes_matched_instructors_only(mocker):
    """Only instructors with a capability record and matched clearances are written."""
    set_instructor = mocker.patch.object(
        bpi.airtable, "set_instructor_private_instruction"
    )

    mapping = {
        "instructors": {
            "one@example.com": {
                "capabilities_record_id": "rec_one",
                "clearance_code_ids": ["cc_wdp", "cc_mab"],
            },
            "ghost@example.com": {
                "capabilities_record_id": None,
                "clearance_code_ids": ["cc_wdp"],
            },
            "empty@example.com": {
                "capabilities_record_id": "rec_empty",
                "clearance_code_ids": [],
            },
        }
    }

    written, skipped = bpi.apply_mapping(mapping)

    assert written == 1
    assert skipped == 2
    set_instructor.assert_called_once_with("rec_one", ["cc_wdp", "cc_mab"])
