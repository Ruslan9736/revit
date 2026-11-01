# -*- coding: utf-8 -*-
"""Unit tests for the rules of finding elements in the same places (no Revit API)."""

from company_lib import group_places


def place(x=10.0, y=20.0, category_id=1, type_id=7, rel_z=0.0, element_id=1):
    return {
        "id": element_id,
        "category_id": category_id,
        "type_id": type_id,
        "x": x,
        "y": y,
        "rel_z": rel_z,
    }


def candidate(element_id, level=14, elevation=40.0, grouped=True, **kwargs):
    record = place(element_id=element_id, **kwargs)
    record["level_id"] = level
    record["level_name"] = "Level {}".format(level)
    record["level_elevation"] = elevation
    record["grouped"] = grouped
    return record


# --- One place ---------------------------------------------------------


def test_match_finds_the_element_at_the_same_place():
    result = group_places.match_places([place()], [candidate(100)])
    assert result["matched"] == [100]
    assert result["missing"] == []


def test_match_accepts_a_small_difference_in_plan():
    result = group_places.match_places([place()], [candidate(100, x=10.01)])
    assert result["matched"] == [100]


def test_match_rejects_a_neighbour():
    result = group_places.match_places([place()], [candidate(100, x=10.5)])
    assert result["matched"] == []
    assert len(result["missing"]) == 1


def test_match_requires_the_same_type():
    result = group_places.match_places([place()], [candidate(100, type_id=8)])
    assert result["matched"] == []


def test_match_requires_the_same_category():
    result = group_places.match_places([place()], [candidate(100, category_id=2)])
    assert result["matched"] == []


def test_match_ignores_height_when_one_element_stands_there():
    # Floors differ in height, and a wall may start at another offset.
    result = group_places.match_places([place()], [candidate(100, rel_z=3.0)])
    assert result["matched"] == [100]


def test_match_uses_height_to_tell_stacked_elements_apart():
    # Two horizontal mullions: the same X and Y, different heights.
    result = group_places.match_places(
        [place(rel_z=3.0)], [candidate(100, rel_z=0.0), candidate(101, rel_z=3.0)]
    )
    assert result["matched"] == [101]


def test_match_reports_equal_candidates_instead_of_guessing():
    result = group_places.match_places([place()], [candidate(100), candidate(101)])
    assert result["matched"] == []
    assert len(result["ambiguous"]) == 1


def test_match_does_not_use_one_element_twice():
    result = group_places.match_places([place(), place()], [candidate(100)])
    assert result["matched"] == [100]
    assert len(result["missing"]) == 1


def test_match_of_no_places_is_empty():
    result = group_places.match_places([], [candidate(100)])
    assert result == {"matched": [], "missing": [], "ambiguous": []}


def test_prefer_grouped_drops_ungrouped_when_grouped_exist():
    kept = group_places.prefer_grouped(
        [{"id": 1, "grouped": True}, {"id": 2, "grouped": False}]
    )
    assert [item["id"] for item in kept] == [1]


def test_prefer_grouped_keeps_all_when_none_is_grouped():
    kept = group_places.prefer_grouped([{"id": 1, "grouped": False}])
    assert [item["id"] for item in kept] == [1]


# --- Levels ------------------------------------------------------------


def test_match_by_level_returns_each_floor_from_the_lowest_up():
    levels = group_places.match_by_level(
        [place()],
        [
            candidate(102, level=20, elevation=60.0),
            candidate(101, level=14, elevation=40.0),
        ],
    )
    assert [level["level_id"] for level in levels] == [14, 20]
    assert levels[0]["matched"] == [101]


def test_match_by_level_leaves_out_the_source_elements():
    levels = group_places.match_by_level(
        [place(element_id=100)], [candidate(100, level=11)]
    )
    assert levels == []


def test_match_by_level_prefers_grouped_elements_on_a_floor():
    # Without this the ungrouped wall would make the place ambiguous.
    levels = group_places.match_by_level(
        [place()], [candidate(101), candidate(102, grouped=False)]
    )
    assert levels[0]["matched"] == [101]


def test_match_by_level_skips_a_floor_with_no_match():
    levels = group_places.match_by_level([place()], [candidate(101, x=99.0)])
    assert levels == []


def test_match_by_level_skips_candidates_without_a_level():
    levels = group_places.match_by_level([place()], [candidate(101, level=None)])
    assert levels == []


def test_match_by_level_keeps_the_partial_result():
    levels = group_places.match_by_level(
        [place(), place(x=50.0, element_id=2)], [candidate(101)]
    )
    assert levels[0]["total"] == 2
    assert len(levels[0]["missing"]) == 1


def test_describe_level_shows_the_share_found():
    level = {"level_name": "Level 14", "matched": [1, 2], "total": 3}
    assert group_places.describe_level(level) == "Level 14  —  2 of 3"


# --- Names -------------------------------------------------------------


def test_target_set_name_joins_source_and_level():
    assert group_places.target_set_name("Special_walls", "Level 14") == (
        "Special_walls - Level 14"
    )


def test_target_set_name_drops_characters_revit_refuses():
    assert group_places.target_set_name("A:[B]", "Level;1") == "AB - Level1"
