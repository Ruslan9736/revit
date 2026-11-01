# -*- coding: utf-8 -*-
"""Rules for finding elements standing in the same places — no Revit API here.

Elements of a group on one floor are matched to the ones standing right
under or over them on other floors: same category, same type, same X and
Y in project coordinates. Group types are not compared on purpose — floor
11 and floor 14 often hold different group types with the same walls in
them, and the member order of a group says nothing about its neighbours.

Height only breaks ties. Two horizontal mullions share X and Y and differ
in height alone, so when several elements stand at one place the height
above the level decides between them.

Compatibility: the code runs on the IronPython 2.7 engine, so there are no
f-strings, no ``pathlib`` and no other Python 3+ constructs here.
"""

from __future__ import absolute_import, division, unicode_literals

MM_PER_FOOT = 304.8

#: How far two elements may stand apart in plan and still be "the same
#: place", in feet. Five millimetres: on the live model walls of stacked
#: groups matched within one, and a real neighbour is never this close.
PLACE_TOLERANCE_FT = 5.0 / MM_PER_FOOT

#: Characters Revit does not accept in the name of a selection set.
FORBIDDEN_NAME_CHARACTERS = "{}[]|;<>?`~:\\"


def match_places(places, candidates, tolerance=PLACE_TOLERANCE_FT):
    """Finds the candidate standing at each of the places.

    Args:
        places (list[dict]): ``{"category_id", "type_id", "x", "y",
            "rel_z"}``, coordinates in feet.
        candidates (list[dict]): The same keys plus ``"id"``.
        tolerance (float): How far apart counts as the same place, in feet.

    Returns:
        dict: ``{"matched": [id], "missing": [place], "ambiguous":
        [place]}``. A place with several equal candidates is reported, not
        guessed at: selecting the wrong element is worse than selecting
        none, since the selection is what the user is about to change.
    """
    matched = []
    missing = []
    ambiguous = []
    used = set()
    for place in places or []:
        found = [
            candidate
            for candidate in candidates or []
            if candidate["id"] not in used
            and candidate["category_id"] == place["category_id"]
            and candidate["type_id"] == place["type_id"]
            and abs(candidate["x"] - place["x"]) <= tolerance
            and abs(candidate["y"] - place["y"]) <= tolerance
        ]
        if len(found) > 1 and place.get("rel_z") is not None:
            same_height = [
                candidate
                for candidate in found
                if candidate.get("rel_z") is not None
                and abs(candidate["rel_z"] - place["rel_z"]) <= tolerance
            ]
            if same_height:
                found = same_height
        if len(found) == 1:
            matched.append(found[0]["id"])
            used.add(found[0]["id"])
        elif found:
            ambiguous.append(place)
        else:
            missing.append(place)
    return {"matched": matched, "missing": missing, "ambiguous": ambiguous}


def prefer_grouped(candidates):
    """Keeps the grouped candidates when there are any.

    The tool is for elements in groups. An ungrouped wall standing at the
    same place on the same floor must not take the place of the grouped
    one being looked for.

    Args:
        candidates (list[dict]): Each with a ``"grouped"`` flag.

    Returns:
        list[dict]: The grouped ones, or all of them if none is grouped.
    """
    grouped = [candidate for candidate in candidates if candidate.get("grouped")]
    return grouped or list(candidates)


def match_by_level(places, candidates):
    """Matches the places on every level holding at least one of them.

    The source elements themselves are left out by their ids, so the floor
    they stand on is offered only if something else stands there too.

    Args:
        places (list[dict]): The places, each also with its ``"id"``.
        candidates (list[dict]): Candidates, each also with ``"level_id",
            "level_name", "level_elevation", "grouped"``.

    Returns:
        list[dict]: ``{"level_id", "level_name", "matched", "missing",
        "ambiguous", "total"}`` from the lowest level up, only levels with
        a match.
    """
    source_ids = set(place.get("id") for place in places)
    by_level = {}
    for candidate in candidates or []:
        if candidate["id"] in source_ids or candidate.get("level_id") is None:
            continue
        by_level.setdefault(candidate["level_id"], []).append(candidate)

    levels = []
    for level_id, on_level in by_level.items():
        result = match_places(places, prefer_grouped(on_level))
        if not result["matched"]:
            continue
        result["level_id"] = level_id
        result["level_name"] = on_level[0]["level_name"]
        result["elevation"] = on_level[0]["level_elevation"]
        result["total"] = len(places)
        levels.append(result)
    levels.sort(key=lambda level: level["elevation"])
    return levels


def describe_level(level):
    """List entry for a level: ``Level 14  —  6 of 6``."""
    return "{}  —  {} of {}".format(
        level["level_name"], len(level["matched"]), level["total"]
    )


def target_set_name(source_name, level_name):
    """Builds the name of the selection set for a level.

    ``Special_walls - Level 14``. The name is stable, so running the
    tool again for the same floor updates the set instead of piling up
    new ones.

    Args:
        source_name (str): What the places came from.
        level_name (str): The level.

    Returns:
        str: The name, without characters Revit refuses.
    """
    name = "{} - {}".format(source_name, level_name)
    return "".join(
        character for character in name if character not in FORBIDDEN_NAME_CHARACTERS
    ).strip()
