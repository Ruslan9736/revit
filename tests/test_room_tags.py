# -*- coding: utf-8 -*-
"""Unit tests for the rules of tagging untagged rooms (no Revit API)."""

import pytest

from company_lib import room_tags
from company_lib.exceptions import RevitDataError


def room(room_id, link_id=None, source="Model", placed=True, enclosed=True):
    return {
        "room_id": room_id,
        "link_id": link_id,
        "source": source,
        "placed": placed,
        "enclosed": enclosed,
    }


# --- Keys --------------------------------------------------------------


def test_room_key_of_a_model_room_has_no_link():
    assert room_tags.room_key(None, 5) == (0, 5)


def test_room_key_takes_revits_minus_one_as_no_link():
    # LinkElementId reports "no link" as -1, so a tag on a model room
    # must meet the room on the same key.
    assert room_tags.room_key(-1, 5) == room_tags.room_key(None, 5)


def test_room_key_of_a_linked_room_keeps_the_instance():
    assert room_tags.room_key(900, 5) == (900, 5)


def test_room_key_tells_two_instances_of_one_link_apart():
    assert room_tags.room_key(900, 5) != room_tags.room_key(901, 5)


def test_link_label_keeps_the_file_name():
    name = "Building A.rvt : 3 : location <Not Shared>"
    assert room_tags.link_label(name) == "Building A.rvt"


def test_link_label_of_an_empty_name():
    assert room_tags.link_label("") == "?"


# --- Plan --------------------------------------------------------------


def test_plan_tags_only_the_untagged_rooms():
    plan = room_tags.plan_room_tags([room(1), room(2), room(3)], {(0, 2)})
    assert [entry["room_id"] for entry in plan["to_tag"]] == [1, 3]
    assert plan["tagged"] == 1


def test_plan_matches_linked_tags_by_instance():
    rooms = [room(1, link_id=900, source="A.rvt"), room(1, link_id=901, source="A.rvt")]
    plan = room_tags.plan_room_tags(rooms, {(900, 1)})
    assert [entry["link_id"] for entry in plan["to_tag"]] == [901]


def test_plan_does_not_confuse_a_model_room_with_a_linked_one():
    # Room 7 of the model and room 7 of a link are different rooms.
    plan = room_tags.plan_room_tags([room(7), room(7, link_id=900)], {(0, 7)})
    assert [entry["link_id"] for entry in plan["to_tag"]] == [900]


def test_plan_skips_unplaced_rooms():
    plan = room_tags.plan_room_tags([room(1, placed=False), room(2)], set())
    assert [entry["room_id"] for entry in plan["unplaced"]] == [1]
    assert [entry["room_id"] for entry in plan["to_tag"]] == [2]


def test_plan_still_tags_rooms_that_are_not_enclosed():
    plan = room_tags.plan_room_tags([room(1, enclosed=False)], set())
    assert len(plan["to_tag"]) == 1
    assert plan["not_enclosed"] == 1


def test_plan_counts_a_room_listed_twice_once():
    plan = room_tags.plan_room_tags([room(1), room(1)], set())
    assert len(plan["to_tag"]) == 1


def test_plan_counts_by_source_with_the_model_first():
    rooms = [
        room(1, link_id=900, source="B.rvt"),
        room(2),
        room(3, link_id=901, source="A.rvt"),
        room(4),
    ]
    plan = room_tags.plan_room_tags(rooms, set())
    assert plan["by_source"] == [("Model", 2), ("A.rvt", 1), ("B.rvt", 1)]


def test_plan_of_no_rooms_is_empty():
    plan = room_tags.plan_room_tags([], set())
    assert plan["to_tag"] == []
    assert plan["by_source"] == []


# --- Tag types ---------------------------------------------------------


def test_order_tag_types_puts_the_default_first_and_marks_it():
    ordered = room_tags.order_tag_types(
        [(1, "Tag: Name"), (2, "Tag: Area"), (3, "Tag: Number")], default_id=3
    )
    assert ordered[0] == ("Tag: Number" + room_tags.DEFAULT_MARK, 3)
    assert [label for label, _ in ordered[1:]] == ["Tag: Area", "Tag: Name"]


def test_order_tag_types_without_a_default_sorts_by_label():
    ordered = room_tags.order_tag_types([(1, "B"), (2, "a")], default_id=None)
    assert [type_id for _, type_id in ordered] == [2, 1]


def test_order_tag_types_rejects_a_project_without_room_tags():
    with pytest.raises(RevitDataError):
        room_tags.order_tag_types([], default_id=None)
