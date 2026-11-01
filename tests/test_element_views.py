# -*- coding: utf-8 -*-
"""Unit tests for the rules of the per-element view set (no Revit API)."""

import math

import pytest

from company_lib import element_views
from company_lib.exceptions import RevitDataError

#: Family axes matching the project axes: X is the "hand", Y the "facing".
UPRIGHT_FRAME = {
    "origin": (0.0, 0.0, 0.0),
    "x": (1.0, 0.0, 0.0),
    "y": (0.0, 1.0, 0.0),
    "z": (0.0, 0.0, 1.0),
}


def box_points(half_x, half_y, half_z, center=(0.0, 0.0, 0.0)):
    """Eight corners of a box — what reading geometry in Revit returns."""
    points = []
    for x in (center[0] - half_x, center[0] + half_x):
        for y in (center[1] - half_y, center[1] + half_y):
            for z in (center[2] - half_z, center[2] + half_z):
                points.append((x, y, z))
    return points


def entry_by_role(entries, role):
    for entry in entries:
        if entry["role"] == role:
            return entry
    raise AssertionError("The plan has no view with role '{}'".format(role))


def entry_by_side(entries, side):
    """The elevation looking at the given side of the element."""
    for entry in entries:
        if entry.get("side") == side:
            return entry
    raise AssertionError("The plan has no elevation from side '{}'".format(side))


def assert_vector(actual, expected, tolerance=1e-9):
    for index in range(3):
        assert (
            abs(actual[index] - expected[index]) < tolerance
        ), "coordinate {}: expected {}, got {}".format(index, expected, actual)


# --- Object name -------------------------------------------------------


def test_build_object_name_prefers_type_name():
    # The family name stays out of the prefix: in joinery it is usually a
    # generic container such as Generic Model, and in every view name it would
    # be a word that tells nothing apart. Tried it — reverted it.
    assert element_views.build_object_name("Counter 1200", "Generic Model") == (
        "Counter 1200"
    )


def test_build_object_name_falls_back_to_family():
    assert element_views.build_object_name("", "Joinery") == "Joinery"


def test_build_object_name_ignores_whitespace_only_type():
    assert element_views.build_object_name("   ", "Joinery") == "Joinery"


def test_build_object_name_strips_result():
    assert element_views.build_object_name("  Counter  ", "") == "Counter"


def test_build_object_name_rejects_two_empty_names():
    with pytest.raises(RevitDataError):
        element_views.build_object_name("", "")


# --- View names --------------------------------------------------------


def planned_entries():
    """A plan of views — only what naming depends on."""
    return [
        {"kind": element_views.KIND_SECTION},
        {"kind": element_views.KIND_SECTION},
        {"kind": element_views.KIND_ELEVATION},
        {"kind": element_views.KIND_ELEVATION},
        {"kind": element_views.KIND_CALLOUT},
        {"kind": element_views.KIND_3D},
    ]


def test_assign_view_names_numbers_each_kind_from_one():
    entries = element_views.assign_view_names(planned_entries(), "Counter", set())
    assert [entry["name"] for entry in entries] == [
        "Counter - Section1",
        "Counter - Section2",
        "Counter - Elevation1",
        "Counter - Elevation2",
        "Counter - Callout1",
        "Counter - 3Dview1",
    ]


def test_assign_view_names_continues_past_taken_names():
    # Second run on the same element: the names of the first run are taken.
    taken = {
        "Counter - Section1",
        "Counter - Section2",
        "Counter - Elevation1",
        "Counter - Elevation2",
        "Counter - Callout1",
        "Counter - 3Dview1",
    }
    entries = element_views.assign_view_names(planned_entries(), "Counter", taken)
    assert [entry["name"] for entry in entries] == [
        "Counter - Section3",
        "Counter - Section4",
        "Counter - Elevation3",
        "Counter - Elevation4",
        "Counter - Callout2",
        "Counter - 3Dview2",
    ]


def test_assign_view_names_skips_a_hole_in_the_numbering():
    # Someone deleted the first view by hand: number 1 is free and reused.
    taken = {"Counter - Section2"}
    entries = element_views.assign_view_names(planned_entries(), "Counter", taken)
    assert entries[0]["name"] == "Counter - Section1"
    assert entries[1]["name"] == "Counter - Section3"


def test_assign_view_names_does_not_collide_inside_one_run():
    entries = element_views.assign_view_names(planned_entries(), "Counter", set())
    names = [entry["name"] for entry in entries]
    assert len(set(names)) == len(names)


def test_assign_view_names_honours_the_template():
    entries = element_views.assign_view_names(
        planned_entries(), "Counter", set(), template="{kind} {index} ({object})"
    )
    assert entries[0]["name"] == "Section 1 (Counter)"


def test_assign_view_names_leaves_the_document_names_alone():
    taken = {"Counter - Section1"}
    element_views.assign_view_names(planned_entries(), "Counter", taken)
    assert taken == {"Counter - Section1"}


# --- Axes --------------------------------------------------------------


def test_view_axes_of_an_upright_family_match_the_project():
    axis_x, axis_y, axis_z = element_views.view_axes(UPRIGHT_FRAME)
    assert_vector(axis_x, (1.0, 0.0, 0.0))
    assert_vector(axis_y, (0.0, 1.0, 0.0))
    assert_vector(axis_z, (0.0, 0.0, 1.0))


def test_view_axes_follow_a_rotated_family():
    frame = {"x": (0.0, 1.0, 0.0), "y": (-1.0, 0.0, 0.0), "z": (0.0, 0.0, 1.0)}
    axis_x, axis_y, _ = element_views.view_axes(frame)
    assert_vector(axis_x, (0.0, 1.0, 0.0))
    assert_vector(axis_y, (-1.0, 0.0, 0.0))


def test_view_axes_stay_horizontal_for_a_tilted_family():
    # The family is tilted: its axes have a vertical component, but the
    # drawings are still vertical.
    frame = {"x": (1.0, 0.0, 1.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
    axis_x, _, _ = element_views.view_axes(frame)
    assert abs(axis_x[2]) < 1e-9
    assert abs(math.sqrt(sum(value * value for value in axis_x)) - 1.0) < 1e-9


def test_view_axes_recover_from_a_vertical_x():
    # The family lies on its side: its own X points up, and the plan has to
    # be recovered from Y.
    frame = {"x": (0.0, 0.0, 1.0), "y": (0.0, 1.0, 0.0), "z": (1.0, 0.0, 0.0)}
    axis_x, axis_y, _ = element_views.view_axes(frame)
    assert abs(axis_x[2]) < 1e-9
    assert_vector(axis_y, (0.0, 1.0, 0.0))


def test_view_axes_survive_a_frame_without_direction():
    axis_x, axis_y, axis_z = element_views.view_axes(
        {"x": (0.0, 0.0, 1.0), "y": (0.0, 0.0, 2.0), "z": (1.0, 0.0, 0.0)}
    )
    assert_vector(axis_x, (1.0, 0.0, 0.0))
    assert_vector(axis_y, (0.0, 1.0, 0.0))
    assert_vector(axis_z, (0.0, 0.0, 1.0))


def test_view_axes_are_right_handed():
    frame = {"x": (0.7, 0.7, 0.0), "y": (-0.7, 0.7, 0.0), "z": (0.0, 0.0, 1.0)}
    axis_x, axis_y, axis_z = element_views.view_axes(frame)
    assert_vector(element_views._cross(axis_x, axis_y), axis_z, tolerance=1e-9)


# --- Extents -----------------------------------------------------------


def test_measure_extents_finds_centre_and_half_sizes():
    axes = element_views.view_axes(UPRIGHT_FRAME)
    extents = element_views.measure_extents(
        box_points(2.0, 1.0, 3.0, center=(10.0, 20.0, 30.0)), axes
    )
    assert_vector(extents["center"], (10.0, 20.0, 30.0), tolerance=1e-9)
    assert extents["half"] == (2.0, 1.0, 3.0)


def test_measure_extents_rejects_an_empty_cloud():
    with pytest.raises(RevitDataError):
        element_views.measure_extents([], element_views.view_axes(UPRIGHT_FRAME))


# --- View plan ---------------------------------------------------------


def plan_for(
    half_x,
    half_y,
    half_z,
    frame=None,
    margin=0.0,
    margin_ratio=0.0,
    center_offset=False,
):
    center = (10.0, 20.0, 30.0) if center_offset else (0.0, 0.0, 0.0)
    return element_views.plan_element_views(
        frame or UPRIGHT_FRAME,
        box_points(half_x, half_y, half_z, center=center),
        margin=margin,
        margin_ratio=margin_ratio,
    )


def test_plan_draws_every_side_when_nothing_is_measured():
    # Nothing was measured — draw all four sides: losing a drawing to a
    # failed measurement is worse than drawing an extra one.
    entries = plan_for(2.0, 1.0, 3.0)
    assert [entry["kind"] for entry in entries] == [
        element_views.KIND_SECTION,
        element_views.KIND_SECTION,
        element_views.KIND_ELEVATION,
        element_views.KIND_ELEVATION,
        element_views.KIND_ELEVATION,
        element_views.KIND_ELEVATION,
        element_views.KIND_CALLOUT,
        element_views.KIND_3D,
    ]
    assert [
        entry["side"]
        for entry in entries
        if entry["kind"] == element_views.KIND_ELEVATION
    ] == list(element_views.SIDE_ORDER)


def test_longitudinal_section_cuts_along_the_longer_side():
    # The element is wider than deep: the long side is X, so we look along
    # -Y and see the whole width.
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0), element_views.ROLE_LONGITUDINAL)
    assert_vector(entry["sight"], (0.0, -1.0, 0.0))
    assert entry["half_width"] == 2.0


def test_longitudinal_section_turns_with_a_deep_element():
    # The element is deeper than wide: the long side is Y, the section turns.
    entry = entry_by_role(plan_for(1.0, 2.0, 3.0), element_views.ROLE_LONGITUDINAL)
    assert_vector(entry["sight"], (-1.0, 0.0, 0.0))
    assert entry["half_width"] == 2.0


def test_cross_section_looks_along_the_longer_side():
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0), element_views.ROLE_CROSS)
    assert_vector(entry["sight"], (-1.0, 0.0, 0.0))
    assert entry["half_width"] == 1.0


def test_sections_cut_through_the_centre():
    for role in (element_views.ROLE_LONGITUDINAL, element_views.ROLE_CROSS):
        entry = entry_by_role(plan_for(2.0, 1.0, 3.0), role)
        assert entry["near"] == 0.0, "the section must cut through the centre"
        assert entry["far"] > 0.0


def test_elevations_do_not_depend_on_the_longer_side():
    # The front always looks at the family's facing, the side from the "hand",
    # whichever side is longer.
    for half_x, half_y in ((2.0, 1.0), (1.0, 2.0)):
        entries = plan_for(half_x, half_y, 3.0)
        assert_vector(
            entry_by_side(entries, element_views.SIDE_PLUS_Y)["sight"],
            (0.0, -1.0, 0.0),
        )
        assert_vector(
            entry_by_side(entries, element_views.SIDE_PLUS_X)["sight"],
            (-1.0, 0.0, 0.0),
        )


def test_elevations_keep_the_whole_element_in_front_of_the_view_plane():
    entry = entry_by_side(plan_for(2.0, 1.0, 3.0), element_views.SIDE_PLUS_Y)
    assert entry["near"] == 1.0, "an elevation does not cut — the near half shows"
    assert entry["far"] == 1.0


def test_view_frame_is_right_handed():
    entry = entry_by_side(plan_for(2.0, 1.0, 3.0), element_views.SIDE_PLUS_Y)
    assert_vector(
        element_views._cross(entry["right"], entry["up"]), entry["toward_viewer"]
    )
    assert_vector(entry["toward_viewer"], (0.0, 1.0, 0.0))


def test_view_corners_enclose_the_planned_region():
    entry = entry_by_side(plan_for(2.0, 1.0, 3.0), element_views.SIDE_PLUS_Y)
    assert len(entry["corners"]) == 8
    xs = [corner[0] for corner in entry["corners"]]
    ys = [corner[1] for corner in entry["corners"]]
    zs = [corner[2] for corner in entry["corners"]]
    # The front looks along -Y: the width lies on X, the depth on Y.
    assert (min(xs), max(xs)) == (-2.0, 2.0)
    assert (min(ys), max(ys)) == (-1.0, 1.0)
    assert (min(zs), max(zs)) == (-3.0, 3.0)


def test_margin_is_the_larger_of_the_fixed_and_the_share():
    # The share of the size is larger: 0.1 * 40 = 4 against the fixed 0.5.
    entry = entry_by_side(
        plan_for(20.0, 1.0, 1.0, margin=0.5, margin_ratio=0.1),
        element_views.SIDE_PLUS_Y,
    )
    assert entry["half_width"] == 24.0


def test_fixed_margin_wins_for_a_small_element():
    entry = entry_by_side(
        plan_for(0.5, 0.5, 0.5, margin=1.0, margin_ratio=0.1),
        element_views.SIDE_PLUS_Y,
    )
    assert entry["half_width"] == 1.5


def test_plan_follows_a_rotated_family():
    frame = {"x": (0.0, 1.0, 0.0), "y": (-1.0, 0.0, 0.0), "z": (0.0, 0.0, 1.0)}
    entry = entry_by_side(
        plan_for(2.0, 1.0, 3.0, frame=frame), element_views.SIDE_PLUS_Y
    )
    # The family's facing is turned 90°, and the front follows it.
    assert_vector(entry["sight"], (1.0, 0.0, 0.0))


def test_callout_covers_the_element_in_project_axes():
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0, margin=0.5), element_views.ROLE_PLAN)
    assert entry["corner_min"][0] == -2.5
    assert entry["corner_max"][0] == 2.5
    assert entry["corner_min"][1] == -1.5
    assert entry["corner_max"][1] == 1.5


def test_plan_rejects_an_element_without_geometry():
    with pytest.raises(RevitDataError):
        element_views.plan_element_views(UPRIGHT_FRAME, [])


def test_plan_rejects_an_element_without_size():
    with pytest.raises(RevitDataError):
        element_views.plan_element_views(UPRIGHT_FRAME, [(1.0, 1.0, 1.0)])


def test_build_plan_rows_names_the_role():
    entries = element_views.assign_view_names(plan_for(2.0, 1.0, 3.0), "Counter", set())
    rows = element_views.build_plan_rows(entries)
    assert rows[0] == ["Counter - Section1", "Longitudinal section"]
    assert len(rows) == 8


# --- Small things ------------------------------------------------------


def test_mm_to_feet():
    assert abs(element_views.mm_to_feet(304.8) - 1.0) < 1e-12


def test_horizontal_angle_turns_one_direction_into_another():
    angle = element_views.horizontal_angle((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    assert abs(angle - math.pi / 2) < 1e-9


def test_horizontal_angle_is_signed():
    angle = element_views.horizontal_angle((0.0, 1.0, 0.0), (1.0, 0.0, 0.0))
    assert abs(angle + math.pi / 2) < 1e-9


def test_horizontal_angle_ignores_the_vertical_component():
    angle = element_views.horizontal_angle((1.0, 0.0, 5.0), (1.0, 0.0, -5.0))
    assert abs(angle) < 1e-9


def test_horizontal_angle_of_a_vertical_vector_is_zero():
    assert element_views.horizontal_angle((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)) == 0.0


# --- Section box axes --------------------------------------------------
#
# A section box does not live in the view's coordinate system: its BasisZ
# is the direction of sight, not the direction to the viewer, and the section
# line is drawn along Min.Z. Mixing the two up cost a view looking at the
# element from behind and a section line outside its extents.


def test_section_box_z_is_the_line_of_sight():
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0), element_views.ROLE_LONGITUDINAL)
    assert_vector(entry["box_z"], entry["sight"])
    assert_vector(entry["box_z"], (0.0, -1.0, 0.0))


def test_section_box_z_is_opposite_the_view_direction():
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0), element_views.ROLE_CROSS)
    assert_vector(entry["box_z"], element_views._scaled(entry["toward_viewer"], -1.0))


def test_section_box_frame_is_right_handed():
    # A right-handed triple — so the transform is a rotation, not a mirror.
    for role in (element_views.ROLE_LONGITUDINAL, element_views.ROLE_CROSS):
        entry = entry_by_role(plan_for(2.0, 1.0, 3.0), role)
        assert_vector(
            element_views._cross(entry["box_x"], entry["box_y"]), entry["box_z"]
        )


def test_section_box_y_is_up():
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0), element_views.ROLE_LONGITUDINAL)
    assert_vector(entry["box_y"], (0.0, 0.0, 1.0))


def test_section_line_lands_on_the_centre_of_the_element():
    # near == 0 lands on Min.Z of the box, where Revit puts the section line.
    for role in (element_views.ROLE_LONGITUDINAL, element_views.ROLE_CROSS):
        entry = entry_by_role(plan_for(2.0, 1.0, 3.0, margin=0.5), role)
        assert entry["near"] == 0.0
        assert entry["far"] > 0.0


def test_both_section_lines_cross_at_the_centre():
    entries = plan_for(2.0, 1.0, 3.0, center_offset=True)
    longitudinal = entry_by_role(entries, element_views.ROLE_LONGITUDINAL)
    cross = entry_by_role(entries, element_views.ROLE_CROSS)
    # Each section line passes through the origin of its box, and that origin
    # is the element's centre for both.
    assert_vector(longitudinal["center"], cross["center"])
    assert_vector(longitudinal["center"], (10.0, 20.0, 30.0))


# --- Elevation view plane ----------------------------------------------
#
# The elevation line is the view plane, and Revit draws it through the plan
# marker. While it shared one number with the crop margin, the line moved a
# couple of hundred millimetres in front of the element and cut what stood by.


def test_elevation_view_plane_uses_the_clearance_not_the_margin():
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME,
        box_points(2.0, 1.0, 3.0),
        margin=0.5,
        elevation_clearance=0.1,
    )
    front = entry_by_side(entries, element_views.SIDE_PLUS_Y)
    # near is the distance to the view plane: half the depth plus the clearance.
    assert abs(front["near"] - 1.1) < 1e-9
    # far is the far clip, and the crop margin still suits it.
    assert abs(front["far"] - 1.5) < 1e-9


def test_elevation_clearance_applies_to_both_elevations():
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME,
        box_points(2.0, 1.0, 3.0),
        margin=0.5,
        elevation_clearance=0.1,
    )
    assert abs(entry_by_side(entries, element_views.SIDE_PLUS_X)["near"] - 2.1) < 1e-9


def test_elevation_crop_still_gets_the_full_margin_sideways():
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME,
        box_points(2.0, 1.0, 3.0),
        margin=0.5,
        elevation_clearance=0.1,
    )
    front = entry_by_side(entries, element_views.SIDE_PLUS_Y)
    assert front["half_width"] == 2.5
    assert front["half_height"] == 3.5


def test_elevation_clearance_falls_back_to_the_margin():
    # Without an explicit clearance the behaviour is as before — one number.
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME, box_points(2.0, 1.0, 3.0), margin=0.5
    )
    front = entry_by_side(entries, element_views.SIDE_PLUS_Y)
    assert front["near"] == front["far"] == 1.5


def test_elevation_clearance_is_never_zero():
    # A plane exactly on the face leaves Revit to decide whether it is in
    # front or behind, and it does not always decide in our favour.
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME,
        box_points(2.0, 1.0, 3.0),
        margin=0.5,
        elevation_clearance=0.0,
    )
    front = entry_by_side(entries, element_views.SIDE_PLUS_Y)
    assert front["near"] > 1.0


def test_sections_ignore_the_elevation_clearance():
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME,
        box_points(2.0, 1.0, 3.0),
        margin=0.5,
        elevation_clearance=0.1,
    )
    for role in (element_views.ROLE_LONGITUDINAL, element_views.ROLE_CROSS):
        assert entry_by_role(entries, role)["near"] == 0.0


# --- Elevation marker --------------------------------------------------
#
# The marker symbol and the elevation line cannot be separated: moving the
# marker further than its own view plane was tried, and Revit took the line
# along with the symbol. So there is one distance for both, and no separate
# field for the marker position in plan — this test guards exactly that, so
# the mechanism does not creep back.


def test_plan_carries_no_separate_marker_position():
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME, box_points(2.0, 1.0, 3.0), margin=0.5, elevation_clearance=0.1
    )
    for entry in entries:
        assert "marker_offset" not in entry


def test_clearance_governs_where_the_marker_goes():
    # The Revit layer places the marker by near, so near is what is checked:
    # it is both the view plane and the position of the symbol.
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME, box_points(2.0, 1.0, 3.0), margin=0.5, elevation_clearance=0.1
    )
    assert abs(entry_by_side(entries, element_views.SIDE_PLUS_Y)["near"] - 1.1) < 1e-9


# --- 3D view -----------------------------------------------------------
#
# The camera stands in the corner from which the face, the side and the top
# show at once — the three faces a joinery drawing is read by. The corner
# comes from the family axes, so a rotated element gives the same picture, not
# the same compass direction.


def test_3d_camera_sees_face_side_and_top():
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0), element_views.ROLE_ISOMETRIC)
    # Looking back along all three axes at once: so we stand on the side of
    # the facing (+y), the "hand" (+x) and above (+z).
    for index in range(3):
        assert entry["forward"][index] < 0.0


def test_3d_forward_is_a_unit_vector():
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0), element_views.ROLE_ISOMETRIC)
    assert abs(element_views._length(entry["forward"]) - 1.0) < 1e-9


def test_3d_up_is_perpendicular_to_the_line_of_sight():
    # Revit requires orthogonality, otherwise SetOrientation rejects the view.
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0), element_views.ROLE_ISOMETRIC)
    assert abs(element_views._dot(entry["up"], entry["forward"])) < 1e-9
    assert abs(element_views._length(entry["up"]) - 1.0) < 1e-9


def test_3d_up_points_upwards():
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0), element_views.ROLE_ISOMETRIC)
    assert entry["up"][2] > 0.0


def test_3d_camera_stands_clear_of_the_element():
    # A camera inside the element shows nothing.
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0), element_views.ROLE_ISOMETRIC)
    offset = tuple(entry["eye"][i] - entry["center"][i] for i in range(3))
    assert element_views._length(offset) > element_views._length((2.0, 1.0, 3.0))


def test_3d_camera_follows_a_rotated_family():
    frame = {"x": (0.0, 1.0, 0.0), "y": (-1.0, 0.0, 0.0), "z": (0.0, 0.0, 1.0)}
    entry = entry_by_role(
        plan_for(2.0, 1.0, 3.0, frame=frame), element_views.ROLE_ISOMETRIC
    )
    # The family axes are turned 90°, and the camera follows.
    assert entry["forward"][0] > 0.0
    assert entry["forward"][1] < 0.0
    assert entry["forward"][2] < 0.0


def test_3d_section_box_is_aligned_to_the_element():
    frame = {"x": (0.0, 1.0, 0.0), "y": (-1.0, 0.0, 0.0), "z": (0.0, 0.0, 1.0)}
    entry = entry_by_role(
        plan_for(2.0, 1.0, 3.0, frame=frame), element_views.ROLE_ISOMETRIC
    )
    assert_vector(entry["box_x"], (0.0, 1.0, 0.0))
    assert_vector(entry["box_y"], (-1.0, 0.0, 0.0))
    assert_vector(entry["box_z"], (0.0, 0.0, 1.0))


def test_3d_section_box_frame_is_right_handed():
    entry = entry_by_role(plan_for(2.0, 1.0, 3.0), element_views.ROLE_ISOMETRIC)
    assert_vector(element_views._cross(entry["box_x"], entry["box_y"]), entry["box_z"])


def test_3d_section_box_holds_the_element_with_the_margin():
    entry = entry_by_role(
        plan_for(2.0, 1.0, 3.0, margin=0.5), element_views.ROLE_ISOMETRIC
    )
    assert entry["half"] == (2.5, 1.5, 3.5)


def test_3d_view_is_named_last():
    entries = element_views.assign_view_names(plan_for(2.0, 1.0, 3.0), "Counter", set())
    assert entries[-1]["name"] == "Counter - 3Dview1"


# --- Mirrored instances ------------------------------------------------
#
# On a mirrored instance facing and "hand" stop being a right-handed pair:
# hand stays, facing flips. While the facing axis was computed as UP × hand,
# such elements were drawn from behind — 4 of 10 in a real model. Now
# facing is taken as given, and the "hand" is derived from it.


def mirrored_frame():
    """Axes of a mirrored instance: the hand on +X, the facing on -Y."""
    return {"x": (1.0, 0.0, 0.0), "y": (0.0, -1.0, 0.0), "z": (0.0, 0.0, 1.0)}


def test_view_axes_follow_a_mirrored_facing():
    axis_x, axis_y, _ = element_views.view_axes(mirrored_frame())
    assert_vector(axis_y, (0.0, -1.0, 0.0))
    # The "hand" axis flips along, so the triple stays right-handed.
    assert_vector(axis_x, (-1.0, 0.0, 0.0))


def test_view_axes_stay_right_handed_when_mirrored():
    axis_x, axis_y, axis_z = element_views.view_axes(mirrored_frame())
    assert_vector(element_views._cross(axis_x, axis_y), axis_z)


def test_front_elevation_of_a_mirrored_element_looks_at_its_face():
    entry = entry_by_side(
        plan_for(2.0, 1.0, 3.0, frame=mirrored_frame()), element_views.SIDE_PLUS_Y
    )
    # The facing looks at -Y, so the viewer stands on -Y and looks at +Y.
    assert_vector(entry["sight"], (0.0, 1.0, 0.0))


def test_3d_view_of_a_mirrored_element_sees_its_face():
    entry = entry_by_role(
        plan_for(2.0, 1.0, 3.0, frame=mirrored_frame()), element_views.ROLE_ISOMETRIC
    )
    # The camera stands where the element faces: on the -Y side, and above.
    assert entry["forward"][1] > 0.0
    assert entry["forward"][2] < 0.0


def test_facing_wins_over_hand():
    # Hand and facing contradict each other — the facing decides.
    frame = {"x": (1.0, 0.0, 0.0), "y": (0.0, -1.0, 0.0), "z": (0.0, 0.0, 1.0)}
    _, axis_y, _ = element_views.view_axes(frame)
    assert_vector(axis_y, (0.0, -1.0, 0.0))


# --- Flipping the facing -----------------------------------------------
#
# The model does not know which side of a family is the "front": facing comes
# from the family template, and a family drawn back to front honestly reports
# its facing where the joiner sees the back. Code cannot tell these apart, so
# the answer comes from whoever looks at the drawings.


def test_flip_turns_the_facing_round():
    _, axis_y, _ = element_views.view_axes(UPRIGHT_FRAME, flip_facing=True)
    assert_vector(axis_y, (0.0, -1.0, 0.0))


def test_flip_keeps_the_frame_right_handed():
    axis_x, axis_y, axis_z = element_views.view_axes(UPRIGHT_FRAME, flip_facing=True)
    assert_vector(element_views._cross(axis_x, axis_y), axis_z)


def test_flip_turns_the_front_elevation_round():
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME, box_points(2.0, 1.0, 3.0), flip_facing=True
    )
    assert_vector(entry_by_side(entries, element_views.SIDE_PLUS_Y)["sight"], (0, 1, 0))


def test_flip_turns_the_3d_camera_round():
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME, box_points(2.0, 1.0, 3.0), flip_facing=True
    )
    entry = entry_by_role(entries, element_views.ROLE_ISOMETRIC)
    # The camera moves to the other side with the facing but stays above: a
    # view from above and in front, not from below.
    assert entry["forward"][1] > 0.0
    assert entry["forward"][2] < 0.0


def test_flip_does_not_change_the_measured_size():
    # The extents do not depend on the sign of the axis: min and max both count.
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME, box_points(2.0, 1.0, 3.0), flip_facing=True
    )
    front = entry_by_side(entries, element_views.SIDE_PLUS_Y)
    assert front["half_width"] == 2.0
    assert front["half_height"] == 3.0


def test_flip_keeps_the_sections_cutting_through_the_centre():
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME, box_points(2.0, 1.0, 3.0), flip_facing=True
    )
    for role in (element_views.ROLE_LONGITUDINAL, element_views.ROLE_CROSS):
        assert entry_by_role(entries, role)["near"] == 0.0


# --- Front from reference planes ---------------------------------------
#
# The one place in a model that records where an element's front is: the name
# of a reference plane in the family. Its POSITION relative to the centre
# decides, not its normal: the normal points where the plane was drawn from,
# while "Front 300 mm to this side of the middle" is a fact about the element.


def test_offset_along_axis_finds_the_middle():
    points = box_points(2.0, 1.0, 3.0, center=(0.0, 5.0, 0.0))
    offset = element_views.offset_along_axis(points, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    assert abs(offset - 5.0) < 1e-9


def test_offset_along_axis_measures_from_the_origin():
    points = box_points(2.0, 1.0, 3.0, center=(0.0, 5.0, 0.0))
    offset = element_views.offset_along_axis(points, (0.0, 2.0, 0.0), (0.0, 1.0, 0.0))
    assert abs(offset - 3.0) < 1e-9


def test_offset_along_axis_rejects_an_empty_cloud():
    with pytest.raises(RevitDataError):
        element_views.offset_along_axis([], (0.0, 0.0, 0.0), (0.0, 1.0, 0.0))


def test_front_plane_in_front_of_the_centre_keeps_the_family_y():
    assert element_views.front_side_from_planes(1.0, None, 0.0) == 1


def test_front_plane_behind_the_centre_turns_the_family_round():
    # A family drawn back to front: the Front plane is on -Y.
    assert element_views.front_side_from_planes(-1.0, None, 0.0) == -1


def test_back_plane_answers_when_front_is_missing():
    # Back in front — so the front is behind.
    assert element_views.front_side_from_planes(None, 1.0, 0.0) == -1
    assert element_views.front_side_from_planes(None, -1.0, 0.0) == 1


def test_front_plane_wins_over_back():
    assert element_views.front_side_from_planes(1.0, 1.0, 0.0) == 1


def test_planes_crossing_at_the_centre_say_nothing():
    # Two planes crossing at the centre are a common way to build a family,
    # and they say nothing about any side.
    assert element_views.front_side_from_planes(0.0, 0.0, 0.0) == 0


def test_plane_within_tolerance_of_the_centre_says_nothing():
    tiny = element_views.PLANE_OFFSET_TOLERANCE / 2.0
    assert element_views.front_side_from_planes(tiny, None, 0.0) == 0


def test_no_planes_say_nothing():
    assert element_views.front_side_from_planes(None, None, 0.0) == 0


def test_plane_is_compared_with_the_centre_not_with_zero():
    # The element is off the family origin: comparing the plane with zero
    # instead of the centre would give the opposite answer.
    assert element_views.front_side_from_planes(3.0, None, 5.0) == -1


# --- Free sides --------------------------------------------------------
#
# Which side is the "front" is not recorded in the model, and three attempts
# to compute it failed. What is recorded is what stands next to it. A side
# with something against its whole width is not drawn — there is nothing
# to see from there anyway.


def probes_for(half_x=2.0, half_y=1.0, half_z=3.0, strips=3, bands=3):
    axes = element_views.view_axes(UPRIGHT_FRAME)
    return element_views.plan_side_probes(
        axes,
        (0.0, 0.0, 0.0),
        (half_x, half_y, half_z),
        0.1,
        0.5,
        strips=strips,
        bands=bands,
    )


def spans(probes, index):
    """Disjoint segments the probes cover along axis index."""
    found = set()
    for probe in probes:
        middle = probe["center"][index]
        half = probe["half"][0] if index == 0 else probe["half"][2]
        found.add((round(middle - half, 9), round(middle + half, 9)))
    return sorted(found)


def test_every_side_gets_a_grid_of_probes():
    probes = probes_for(strips=3, bands=3)
    assert sorted(probes) == sorted(element_views.SIDE_ORDER)
    for side in element_views.SIDE_ORDER:
        assert len(probes[side]) == 9


def test_probes_stand_outside_the_face():
    # A probe touching the element itself would report every side as taken.
    probes = probes_for()
    for probe in probes[element_views.SIDE_PLUS_Y]:
        near_edge = probe["center"][1] - probe["half"][1]
        assert near_edge > 1.0, "the probe starts beyond the element's face"


def test_probes_cover_the_width_without_gaps():
    found = spans(probes_for(strips=3, bands=3)[element_views.SIDE_PLUS_Y], 0)
    assert len(found) == 3
    assert abs(found[0][0] + 2.0) < 1e-9
    assert abs(found[-1][1] - 2.0) < 1e-9
    for first, second in zip(found, found[1:]):
        assert abs(first[1] - second[0]) < 1e-9


def test_probes_cover_the_height_without_gaps():
    found = spans(probes_for(strips=3, bands=3)[element_views.SIDE_PLUS_Y], 2)
    assert len(found) == 3
    for first, second in zip(found, found[1:]):
        assert abs(first[1] - second[0]) < 1e-9


def test_probes_are_shorter_than_the_element():
    # The floor under the element and the ceiling over it touch every side
    # and would block all four.
    found = spans(probes_for()[element_views.SIDE_PLUS_Y], 2)
    assert found[0][0] > -3.0
    assert found[-1][1] < 3.0


def low_piece_hits(probes, top):
    """Which cells an object with its top at height top would touch."""
    return [probe["center"][2] - probe["half"][2] < top for probe in probes]


def test_low_piece_in_front_leaves_the_side_free():
    # A bench in front of a wardrobe: the lower third is hit, the top shows.
    probes = probes_for(half_z=3.0)
    hits = low_piece_hits(probes[element_views.SIDE_PLUS_Y], top=-1.5)
    assert any(hits) and not all(hits)
    free = element_views.free_sides({element_views.SIDE_PLUS_Y: hits})
    assert element_views.SIDE_PLUS_Y in free


def test_piece_as_tall_as_the_element_blocks_the_side():
    # A wall or a neighbour of the same height covers the whole face.
    probes = probes_for(half_z=3.0)
    hits = low_piece_hits(probes[element_views.SIDE_PLUS_Y], top=3.0)
    assert all(hits)
    free = element_views.free_sides({element_views.SIDE_PLUS_Y: hits})
    assert element_views.SIDE_PLUS_Y not in free


def test_side_blocked_only_when_every_strip_is_hit():
    free = element_views.free_sides(
        {
            "+y": [False, False, False],
            "+x": [True, True, True],
            "-y": [True, False, True],
            "-x": [False, True, False],
        }
    )
    assert free == {"+y", "-y", "-x"}


def test_side_with_no_measurement_counts_as_free():
    assert element_views.free_sides({}) == set(element_views.SIDE_ORDER)
    assert element_views.free_sides(None) == set(element_views.SIDE_ORDER)


def test_one_free_side_gives_one_elevation():
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME, box_points(2.0, 1.0, 3.0), free={element_views.SIDE_PLUS_Y}
    )
    elevations = [e for e in entries if e["kind"] == element_views.KIND_ELEVATION]
    assert len(elevations) == 1
    assert_vector(elevations[0]["sight"], (0.0, -1.0, 0.0))


def test_camera_stands_over_the_only_free_side():
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME, box_points(2.0, 1.0, 3.0), free={element_views.SIDE_PLUS_Y}
    )
    entry = entry_by_role(entries, element_views.ROLE_ISOMETRIC)
    # Looking from +Y downwards: nowhere to go sideways, those are walls.
    assert abs(entry["forward"][0]) < 1e-9
    assert entry["forward"][1] < 0.0
    assert entry["forward"][2] < 0.0


def test_camera_stands_in_the_corner_of_two_free_sides():
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME,
        box_points(2.0, 1.0, 3.0),
        free={element_views.SIDE_PLUS_Y, element_views.SIDE_PLUS_X},
    )
    entry = entry_by_role(entries, element_views.ROLE_ISOMETRIC)
    assert entry["forward"][0] < 0.0
    assert entry["forward"][1] < 0.0
    assert entry["forward"][2] < 0.0


def test_two_opposite_free_sides_fall_back_to_the_family_axes():
    # Front and back are free: neither side is "more of a front".
    entries = element_views.plan_element_views(
        UPRIGHT_FRAME,
        box_points(2.0, 1.0, 3.0),
        free={element_views.SIDE_PLUS_Y, element_views.SIDE_MINUS_Y},
    )
    entry = entry_by_role(entries, element_views.ROLE_ISOMETRIC)
    assert entry["forward"][0] < 0.0
    assert entry["forward"][1] < 0.0


# --- Plan for markers and the callout ----------------------------------
#
# For a while area plans were discarded here, on the claim that Revit does
# not create a callout in one. The claim was not checked, and it is wrong:
# joinery callouts are drawn in area plans in practice. The tests now guard
# the opposite, so that area plans do not drop out again.


def rank(kind="FloorPlan", same_level=True, dependent=False, active=False):
    return element_views.plan_view_rank(kind, same_level, dependent, active=active)


def test_area_plan_is_usable():
    assert rank(kind="AreaPlan") is not None


def test_active_area_plan_beats_a_floor_plan_of_the_same_level():
    # An open area plan is the user's choice, not an accident.
    assert rank(kind="AreaPlan", active=True) < rank(kind="FloorPlan", active=False)


def test_non_plan_kinds_are_never_used():
    for kind in ("Section", "Elevation", "ThreeD", "DraftingView", ""):
        assert rank(kind=kind) is None


def test_plan_kinds_in_order_when_none_is_active():
    assert rank(kind="FloorPlan") < rank(kind="AreaPlan")
    assert rank(kind="AreaPlan") < rank(kind="EngineeringPlan")
    assert rank(kind="EngineeringPlan") < rank(kind="CeilingPlan")


def test_the_elements_level_outranks_the_kind_of_plan():
    assert rank(kind="CeilingPlan", same_level=True) < rank(
        kind="FloorPlan", same_level=False
    )


def test_plan_of_the_elements_level_beats_another_level():
    assert rank(same_level=True) < rank(same_level=False)


def test_active_view_does_not_beat_the_right_level():
    # Running from a plan of another floor must not take the drawings there.
    assert rank(same_level=True, active=False) < rank(same_level=False, active=True)


def test_active_view_outranks_the_kind_of_plan():
    assert rank(kind="CeilingPlan", active=True) < rank(kind="FloorPlan", active=False)


def test_primary_view_beats_a_dependent_one():
    assert rank(dependent=False) < rank(dependent=True)
