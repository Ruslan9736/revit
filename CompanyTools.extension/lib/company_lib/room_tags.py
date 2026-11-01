# -*- coding: utf-8 -*-
"""Rules for tagging the untagged rooms of a view — no Revit API here.

A room is identified by the pair ``(link instance, room)``: a room of the
model itself has no link instance, and the same room of a linked model
seen through two instances of the link is two rooms on the plan, each
needing its own tag. That is also how Revit records what a tag points at
(``RoomTag.TaggedRoomId`` is a ``LinkElementId``), so a tag and the room
it tags meet on the same key.

Whether a room sits in a group, in the model or in the link, changes
nothing here: a tag is an annotation of the view, it is never part of
the group, and Revit accepts it on a grouped room — checked on a live
model.

The module takes plain records that the button reads out of Revit, so the
rules are covered by unit tests in ordinary CPython (see
``tests/test_room_tags.py``).

Compatibility: the code runs on the IronPython 2.7 engine, so there are no
f-strings, no ``pathlib`` and no other Python 3+ constructs here.
"""

from __future__ import absolute_import, division, unicode_literals

from company_lib.exceptions import RevitDataError

#: Source label for the rooms of the model itself.
MODEL_SOURCE = "Model"

#: Mark after the default tag type in the list of tag types.
DEFAULT_MARK = "  (default)"


def room_key(link_id, room_id):
    """Returns the key a room and the tags pointing at it share.

    Args:
        link_id (int or None): The link instance, ``None`` or ``0`` for a
            room of the model itself. Revit reports "no link" as ``-1``,
            which is taken as no link too.
        room_id (int): The room, in its own document.

    Returns:
        tuple: ``(link_id, room_id)``, ``link_id`` being ``0`` for the model.
    """
    if not link_id or link_id < 0:
        link_id = 0
    return (link_id, room_id)


def link_label(instance_name):
    """Shortens a link instance name to the file name.

    Revit names an instance ``Building A.rvt : 3 : location <Not Shared>``;
    in a report the file name is what tells the links apart.

    Args:
        instance_name (str): The name of the link instance.

    Returns:
        str: The part before the first `` : ``.
    """
    return (instance_name or "").split(" : ")[0].strip() or "?"


def plan_room_tags(rooms, tagged_keys):
    """Decides which rooms of the view get a tag.

    Args:
        rooms (list[dict]): The rooms visible in the view, each
            ``{"link_id", "room_id", "source", "placed": bool,
            "enclosed": bool, ...}``. Extra keys are passed through.
        tagged_keys (set[tuple]): Keys of the rooms that already carry a
            tag in this view, see :func:`room_key`.

    Returns:
        dict: ``{"to_tag": [room], "tagged": int, "unplaced": [room],
        "not_enclosed": int, "by_source": [(source, count)]}``.
        ``to_tag`` is in the order the rooms were given; ``by_source``
        counts the rooms to tag per source, the model first.
    """
    to_tag = []
    unplaced = []
    tagged = 0
    not_enclosed = 0
    seen = set()
    for room in rooms or []:
        key = room_key(room.get("link_id"), room["room_id"])
        if key in seen:
            continue
        seen.add(key)
        if key in tagged_keys:
            tagged += 1
            continue
        if not room.get("placed"):
            # An unplaced room has no point in the view to hang a tag on;
            # Revit would refuse it anyway.
            unplaced.append(room)
            continue
        if not room.get("enclosed"):
            # Tagged all the same: a room without walls round it is still
            # a room on the plan, and the tag is how one finds it.
            not_enclosed += 1
        to_tag.append(room)

    counts = {}
    for room in to_tag:
        source = room.get("source") or MODEL_SOURCE
        counts[source] = counts.get(source, 0) + 1
    by_source = sorted(
        counts.items(), key=lambda item: (item[0] != MODEL_SOURCE, item[0].lower())
    )
    return {
        "to_tag": to_tag,
        "tagged": tagged,
        "unplaced": unplaced,
        "not_enclosed": not_enclosed,
        "by_source": by_source,
    }


def order_tag_types(tag_types, default_id):
    """Orders the tag types for the list, the default one first and marked.

    Args:
        tag_types (list[tuple[int, str]]): ``(id, "Family: Type")``.
        default_id (int or None): The project's default room tag type.

    Returns:
        list[tuple[str, int]]: ``(label, id)``, the default first with
        :data:`DEFAULT_MARK` after it, the rest by label.

    Raises:
        RevitDataError: if the project has no room tag types at all.
    """
    if not tag_types:
        raise RevitDataError(
            "The project has no room tag types — load a room tag family first"
        )
    ordered = sorted(tag_types, key=lambda item: item[1].lower())
    result = []
    for type_id, label in ordered:
        if type_id == default_id:
            result.insert(0, (label + DEFAULT_MARK, type_id))
        else:
            result.append((label, type_id))
    return result
