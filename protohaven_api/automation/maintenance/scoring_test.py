"""Tests for maintenance task scoring"""

import pytest

from protohaven_api.automation.maintenance import scoring
from protohaven_api.integrations.models import Member
from protohaven_api.testing import d

AREA_BY_CODE = {"LAS1": "Lasers", "LAS2": "Lasers", "SAW1": "Woodshop", "SBL1": "Shop"}
CATALOG = {
    "saw-train": {
        "id": "saw-train",
        "name": "Replace table saw blade",
        "section": "Woodshop",
        "level": "training_required",
        "tool_codes": ["SAW1"],
    },
    "shop-sweep": {
        "id": "shop-sweep",
        "name": "Sweep the shop floor",
        "section": "Shop",
        "level": "tech_ready",
        "tool_codes": [],
    },
    "laser-lens": {
        "id": "laser-lens",
        "name": "Polish laser lens",
        "section": "Lasers",
        "level": "tech_ready",
        "tool_codes": ["LAS1"],
    },
}


def _member(name, clearances=None, leads=None):
    """Build a tech as returned by a Neon member search."""
    return Member.from_neon_search(
        {
            "First Name": name,
            "Clearances": clearances or "",
            "Area Lead": leads or "",
        }
    )


def _maps(area_by_code=None):
    """Build the area lookup maps used when scoring tasks."""
    return scoring.area_maps(AREA_BY_CODE if area_by_code is None else area_by_code)


@pytest.mark.parametrize(
    "raw,want",
    [
        ("  Wood Shop  ", "wood shop"),
        ("Lasers", "lasers"),
        (None, ""),
        ("", ""),
    ],
)
def test_norm_area(raw, want):
    """Area names are compared case- and whitespace-insensitively."""
    assert scoring.norm_area(raw) == want


def test_tech_profiles_dedupes_techs_and_collects_clearances():
    """A tech covering both shifts is profiled once, with all their keys."""
    profiles = scoring.tech_profiles(
        [
            _member("Laser Tech", clearances="LAS: Laser Cutting", leads="Lasers"),
            _member("Laser Tech", clearances="LAS: Laser Cutting"),
            _member("Wood Lead", leads=" Woodshop "),
        ]
    )
    assert [p["name"] for p in profiles] == ["Laser Tech", "Wood Lead"]
    assert "las: laser cutting" in profiles[0]["clearance_keys"]
    assert "las" in profiles[0]["clearance_keys"]
    assert profiles[0]["lead_areas"] == {"lasers"}
    assert profiles[1]["lead_areas"] == {"woodshop"}
    assert profiles[1]["clearance_keys"] == set()


def test_tech_profiles_handles_no_techs():
    """No techs on duty means no profiles."""
    assert not scoring.tech_profiles(None)


def test_area_lead_counts():
    """Area lead counts tally how many on-duty techs lead each area."""
    profiles = [
        {"name": "A", "clearance_keys": set(), "lead_areas": {"lasers"}},
        {"name": "B", "clearance_keys": set(), "lead_areas": {"lasers", "shop"}},
    ]
    assert scoring.area_lead_counts(profiles) == {"lasers": 2, "shop": 1}


def test_area_maps():
    """Area maps expose known areas and the clearance keys for each area."""
    maps = _maps({"LAS1": "Lasers", "LAS2": " Lasers ", "BAD": None})
    assert maps.known_areas == {"lasers"}
    assert maps.clearance_keys_by_area == {"lasers": {"las"}}


def test_task_areas_uses_tool_codes_and_section():
    """Areas come from the task's tool codes, falling back to its section."""
    known_areas = _maps().known_areas
    tool_keys, areas = scoring.task_areas(
        CATALOG["saw-train"], AREA_BY_CODE, known_areas
    )
    assert tool_keys == {"saw"}
    assert areas == {"woodshop": "Woodshop"}

    # A task without tool codes still picks up its Asana section, when that
    # section names an area the shop knows about.
    _, areas = scoring.task_areas({"section": "Shop"}, AREA_BY_CODE, known_areas)
    assert areas == {"shop": "Shop"}

    # Unknown sections are not treated as areas
    _, areas = scoring.task_areas(
        {"section": "Shop & Maintenance"}, AREA_BY_CODE, known_areas
    )
    assert not areas


def test_match_profiles_weights_exact_and_area_clearances():
    """Exact tool clearance outweighs a clearance elsewhere in the same area."""
    profiles = [
        {"name": "Area Tech", "clearance_keys": {"las2", "las"}, "lead_areas": set()}
    ]
    score, leads, by_area = scoring.match_profiles(
        profiles, {"saw"}, {"las"}, {"lasers": "Lasers"}
    )
    assert score == 1
    assert not leads
    assert not by_area

    score, _, _ = scoring.match_profiles(
        profiles, {"las2"}, {"las"}, {"lasers": "Lasers"}
    )
    assert score == scoring.EXACT_CLEARANCE_WEIGHT


def test_match_profiles_reports_on_duty_leads_by_area():
    """Leads for a task's area are named once per area and per lead."""
    profiles = [
        {"name": "Laser Lead", "clearance_keys": set(), "lead_areas": {"lasers"}},
        {"name": "Wood Lead", "clearance_keys": set(), "lead_areas": {"woodshop"}},
        {"name": "Laser Lead", "clearance_keys": set(), "lead_areas": {"lasers"}},
    ]
    _, leads, by_area = scoring.match_profiles(
        profiles, set(), set(), {"lasers": "Lasers", "woodshop": "Woodshop"}
    )
    assert leads == 2
    assert by_area == {"Lasers": ["Laser Lead"], "Woodshop": ["Wood Lead"]}


def test_task_signals_marks_training_required():
    """Tasks needing training are flagged so they're routed to area leads."""
    signals = scoring.task_signals(CATALOG["saw-train"], [], AREA_BY_CODE, _maps())
    assert signals["training_required"] is True
    assert signals["areas"] == {"woodshop"}
    signals = scoring.task_signals(CATALOG["laser-lens"], [], AREA_BY_CODE, _maps())
    assert signals["training_required"] is False


def test_created_at():
    """Naive timestamps are read in the shop timezone; missing ones are zero."""
    assert scoring.created_at({}) == 0.0
    assert scoring.created_at({"created_at": None}) == 0.0
    assert scoring.created_at({"created_at": d(0)}) == d(0).timestamp()
    naive = d(0).replace(tzinfo=None)
    assert scoring.created_at({"created_at": naive}) == d(0).timestamp()


def test_score_task_prefers_leads_clearances_and_recency():
    """Lead matches outrank fit, which outranks clearances, which outrank age."""
    base = {
        "gid": "1",
        "name": "Task",
        "maint_ref": "shop-sweep",
        "created_at": d(-1),
        "areas": {"shop"},
        "area_leads": {},
        "lead_matches": 0,
        "clearance_score": 0,
        "training_required": False,
    }
    older = {**base, "created_at": d(-30)}
    assert scoring.score_task(base) > scoring.score_task(older)

    cleared = {**base, "clearance_score": 2}
    assert scoring.score_task(cleared) > scoring.score_task(base)

    training = {**base, "training_required": True}
    assert scoring.score_task(training) < scoring.score_task(base)
    lead_training = {
        **training,
        "lead_matches": 1,
        "area_leads": {"Shop": ["Shop Lead"]},
    }
    assert scoring.score_task(lead_training) > scoring.score_task(base)


def test_rank_open_tasks_orders_and_dedupes():
    """Open tasks are ranked best-first, ignoring duplicate Asana tasks."""
    profiles = scoring.tech_profiles([_member("Laser Tech", clearances="LAS: Lasers")])
    ranked = scoring.rank_open_tasks(
        [
            {
                "gid": "1",
                "name": "Sweep the shop floor",
                "maint_ref": "shop-sweep",
                "created_at": d(-1),
            },
            {
                "gid": "2",
                "name": "Polish laser lens",
                "maint_ref": "laser-lens",
                "created_at": d(-30),
            },
            {
                "gid": "2",
                "name": "Polish laser lens (dupe)",
                "maint_ref": "laser-lens",
                "created_at": d(-30),
            },
        ],
        CATALOG,
        profiles,
        AREA_BY_CODE,
        _maps(),
    )
    # The older laser task wins: an on-duty tech is cleared for it
    assert [t["gid"] for t in ranked] == ["2", "1"]
    # Task definitions are joined onto the open task by maint ref
    assert ranked[0]["training_required"] is False
    assert ranked[1]["name"] == "Sweep the shop floor"


def test_pick_tasks_reserves_slots_for_area_leads():
    """Slots are reserved for areas led by techs on duty, best covered first."""

    def task(gid, area, lead=None):
        return {
            "gid": gid,
            "name": f"Task {gid}",
            "maint_ref": "shop-sweep",
            "created_at": d(-1),
            "areas": {area},
            "area_leads": {area: [lead]} if lead else {},
            "lead_matches": 1 if lead else 0,
            "clearance_score": 0,
            "training_required": False,
        }

    ranked = [
        task("1", "lasers"),
        task("2", "woodshop", "Wood Lead"),
        task("3", "shop"),
    ]
    selected = scoring.pick_tasks(ranked, {"woodshop": 1, "lasers": 1}, 2)
    # One slot is reserved for a lead area; the other goes to the best ranked
    assert [t["gid"] for t in selected] == ["1", "2"]
    assert len(scoring.pick_tasks(ranked, {}, 2)) == 2
    assert len(scoring.pick_tasks(ranked, {"woodshop": 1}, 1)) == 1
