# -*- coding: utf-8 -*-
"""Rules for the drawing set of a single element — without the Revit API.

The module answers the question "what should be created": how many views,
where each of them looks from, how large its crop region is and what it is
called. Creating the views themselves lives in
``company_lib.revit_utils``.

The split is the usual one for this repository: the plan is built and
shown to the user before a transaction is opened, and the rules are
covered by unit tests in ordinary CPython (see
``tests/test_element_views.py``).

Coordinates. The planner is given the element's own axes (``frame``) and
the corner points of its geometry, and it answers in the same model
coordinates. Lengths are Revit internal units — feet. The Revit layer
only converts tuples to ``XYZ`` and back, so no geometry decision is
hidden inside code that cannot be tested.

Compatibility: the code runs on the IronPython 2.7 engine, so there are
no f-strings, no ``math.isclose`` and no other Python 3 conveniences.
"""

from __future__ import absolute_import, division, unicode_literals

import math

from company_lib.exceptions import RevitDataError

#: View kinds. The strings go into view names as they are written here,
#: so ``Section`` gives ``Pump P-01 - Section1``.
KIND_SECTION = "Section"
KIND_ELEVATION = "Elevation"
KIND_CALLOUT = "Callout"
KIND_3D = "3Dview"

#: What each view is for. Used in the report and in the confirmation
#: dialog: the name alone does not say which section is which.
ROLE_LONGITUDINAL = "longitudinal"
ROLE_CROSS = "cross"
ROLE_ELEVATION = "elevation"
ROLE_PLAN = "plan"
ROLE_ISOMETRIC = "isometric"

#: The four horizontal sides, named by the family axis they face along.
#: The names are the family's, not the joiner's: which of them is the
#: front is exactly the question the model cannot answer, so the tool
#: stopped asking it and draws every side that is worth drawing.
SIDE_PLUS_Y = "+y"
SIDE_PLUS_X = "+x"
SIDE_MINUS_Y = "-y"
SIDE_MINUS_X = "-x"

#: Order the elevations are created in. Fixed so that two runs on the
#: same element number the views the same way round.
SIDE_ORDER = (SIDE_PLUS_Y, SIDE_PLUS_X, SIDE_MINUS_Y, SIDE_MINUS_X)

#: Human-readable role names for the report.
ROLE_LABELS = {
    ROLE_LONGITUDINAL: "Longitudinal section",
    ROLE_CROSS: "Cross section",
    ROLE_ELEVATION: "Elevation",
    ROLE_PLAN: "Callout in plan",
    ROLE_ISOMETRIC: "3D view",
}

#: How the views are named. ``index`` is not the number of the view in
#: this run but the first free number in the project: running the tool
#: twice on the same element gives ``Section1``, ``Section2`` and then
#: ``Section3``, ``Section4``.
DEFAULT_NAME_TEMPLATE = "{object} - {kind}{index}"

#: Millimetres in a foot. Revit stores lengths in feet, while the office
#: thinks in millimetres, so the margins in ``config`` are written in
#: millimetres and converted here. Converting with plain arithmetic and
#: not with ``UnitUtils`` is deliberate: the unit API changed between
#: Revit 2020 and 2021 (``DisplayUnitType`` → ``ForgeTypeId``), and the
#: extension has to work on everything from 2021 to 2026.
MM_PER_FOOT = 304.8

#: Below this length a vector counts as degenerate: normalising it would
#: divide by something indistinguishable from zero.
EPSILON = 1e-9

#: Closest an elevation's view plane may come to the element: one
#: millimetre. Small enough to be no worse than zero for drawing
#: purposes, large enough that Revit is not left judging two coplanar
#: surfaces against each other.
MIN_ELEVATION_CLEARANCE = 1.0 / MM_PER_FOOT

#: World "up". Every view created by the tool is vertical or horizontal —
#: the office draws no tilted sections — so up is always the model Z.
UP = (0.0, 0.0, 1.0)


# --- Vector arithmetic -------------------------------------------------
#
# Three-element tuples rather than a class: the values come from the
# Revit API as ``XYZ`` and go back to it as ``XYZ``, and anything in
# between only has to be readable in a test.


def _add(first, second):
    return (first[0] + second[0], first[1] + second[1], first[2] + second[2])


def _scaled(vector, factor):
    return (vector[0] * factor, vector[1] * factor, vector[2] * factor)


def _dot(first, second):
    return first[0] * second[0] + first[1] * second[1] + first[2] * second[2]


def _cross(first, second):
    return (
        first[1] * second[2] - first[2] * second[1],
        first[2] * second[0] - first[0] * second[2],
        first[0] * second[1] - first[1] * second[0],
    )


def _length(vector):
    return math.sqrt(_dot(vector, vector))


def _normalized(vector):
    """Returns the unit vector, or ``None`` if there is nothing to scale."""
    if vector is None:
        return None
    size = _length(vector)
    if size < EPSILON:
        return None
    return _scaled(vector, 1.0 / size)


def _flattened(vector):
    """Drops the vertical component: the tool draws upright views only."""
    if vector is None:
        return None
    return (vector[0], vector[1], 0.0)


def mm_to_feet(value_mm):
    """Converts millimetres to Revit internal units."""
    return value_mm / MM_PER_FOOT


def feet_to_mm(value_feet):
    """Converts Revit internal units to millimetres.

    Only used for the report: the measured size of the element is worth
    showing, because it is the one number that tells a crop that is too
    large from geometry that was read wrong.
    """
    return value_feet * MM_PER_FOOT


def horizontal_angle(from_vector, to_vector):
    """Signed angle about the world Z that turns one vector into another.

    Used for the elevation marker: the direction an elevation looks in is
    read from the created view and the marker is then turned to match the
    plan. Reading it and correcting is more reliable than assuming which
    of the marker's four slots looks where — that mapping is not part of
    the documented API.

    Args:
        from_vector (tuple): Where the view looks now.
        to_vector (tuple): Where it should look.

    Returns:
        float: Angle in radians, counterclockwise seen from above.
        ``0.0`` if either vector is vertical and has no direction in plan.
    """
    start = _normalized(_flattened(from_vector))
    end = _normalized(_flattened(to_vector))
    if start is None or end is None:
        return 0.0
    return math.atan2(
        start[0] * end[1] - start[1] * end[0],
        start[0] * end[0] + start[1] * end[1],
    )


# --- Naming ------------------------------------------------------------


def build_object_name(type_name, family_name):
    """Picks the name of the object the views are named after.

    The type name comes first, and it is the whole name: it is what the
    drawing is about, and in a joinery model the family is usually a
    generic container — ``Generic Model``, ``Casework`` — that would add
    a word to every view name without telling anyone anything. The name
    goes into the title under the drawing on the sheet, where short is
    better.

    Prefixing the family was tried and dropped for that reason. What it
    costs: two families holding types of the same name give the same
    prefix, and their sets are then told apart only by the numbering.

    The family name is the fallback for elements whose type carries no
    name of its own.

    Args:
        type_name (str): Name of the element type.
        family_name (str): Name of the family.

    Returns:
        str: The name to build view names from.

    Raises:
        RevitDataError: if neither name has anything in it.
    """
    for candidate in (type_name, family_name):
        cleaned = (candidate or "").strip()
        if cleaned:
            return cleaned
    raise RevitDataError(
        "The element has neither a type name nor a family name — "
        "there is nothing to name the views after."
    )


def assign_view_names(entries, object_name, taken_names, template=None):
    """Fills in ``name`` for every planned view, avoiding collisions.

    A view name in Revit is unique across the document, and assigning a
    taken one throws inside the transaction and rolls back everything
    created so far. So the numbering starts from the first free number
    rather than from one: run the tool a second time on the same element
    and the set continues as ``Section3``, ``Section4`` instead of
    failing.

    Args:
        entries (list[dict]): Planned views; each is given a ``name``.
        object_name (str): Name of the object, see ``build_object_name``.
        taken_names (set[str]): View names already in the document.
        template (str): Name template with ``object``, ``kind`` and
            ``index`` fields. Defaults to ``DEFAULT_NAME_TEMPLATE``.

    Returns:
        list[dict]: The same list, for chaining.
    """
    pattern = template or DEFAULT_NAME_TEMPLATE
    taken = set(taken_names or [])
    # The next number to try per kind. Kept between entries so the two
    # sections of one run do not both start their search at 1.
    next_index = {}

    for entry in entries:
        kind = entry.get("kind")
        index = next_index.get(kind, 1)
        name = pattern.format(object=object_name, kind=kind, index=index)
        while name in taken:
            index += 1
            name = pattern.format(object=object_name, kind=kind, index=index)
        entry["name"] = name
        taken.add(name)
        next_index[kind] = index + 1

    return entries


#: Reference plane names that say which side of a family its front is on,
#: as the office writes them in the plane's Name parameter. Lower case:
#: the comparison is case-insensitive, because "Front" and "front" are
#: the same intention typed by two different people.
FRONT_PLANE_NAME = "front"
BACK_PLANE_NAME = "back"

#: How far from the centre a reference plane has to sit before it says
#: anything about which side is the front, in feet. A family drawn with
#: two planes crossing at the centre has a "Front" plane that is exactly
#: as much in front as it is behind — an answer of zero information,
#: which has to read as "no answer" rather than as a coin toss.
PLANE_OFFSET_TOLERANCE = 10.0 / MM_PER_FOOT


#: Plan kinds the elevation markers and the callout may be made in, as
#: ``ViewType`` names, in the order preferred when the user is not looking
#: at one of them. Anything else — a section, a drafting view — is not a
#: plan and is never used.
#:
#: ``AreaPlan`` is here. For a while it was not, on the claim that Revit
#: makes no callout in an area plan. That claim was never checked, and it
#: is false: Revit does, and the office draws joinery callouts in area
#: plans. Taking it out removed a working feature to fix a failure whose
#: cause had not been read. What actually failed is handled where the
#: callout is made — see ``revit_utils._create_element_callout``.
#:
#: A ceiling plan is kept, last, only for a project with nothing better.
PLAN_KINDS = ("FloorPlan", "AreaPlan", "EngineeringPlan", "CeilingPlan")


def plan_view_rank(kind, same_level, dependent, active=False):
    """Orders candidate plans for the markers and the callout.

    In order of weight: whether it is a plan of the floor the element
    stands on, whether the user is looking at it, the kind of plan, and
    whether it is a primary view rather than a dependent one.

    The active view comes before the kind, because the plan someone is
    working in is the plan they mean: an area plan open on screen is a
    choice, not an accident. It comes after the level, so running the
    tool from a plan of another storey still draws on the element's own.

    Args:
        kind (str): ``ViewType`` name of the view.
        same_level (bool): Whether it is a plan of the element's level.
        dependent (bool): Whether it is a dependent view.
        active (bool): Whether it is the view the user has open.

    Returns:
        tuple: A sort key — smaller is better — or ``None`` when the view
        is not a plan at all.
    """
    if kind not in PLAN_KINDS:
        return None
    return (
        0 if same_level else 1,
        0 if active else 1,
        PLAN_KINDS.index(kind),
        1 if dependent else 0,
    )


def offset_along_axis(points, origin, axis):
    """Where the middle of a point cloud sits along one axis.

    Args:
        points (list[tuple]): Model points.
        origin (tuple): Point the offset is measured from.
        axis (tuple): Unit vector to measure along.

    Returns:
        float: Offset of the middle of the cloud, in the same units.

    Raises:
        RevitDataError: if there are no points to measure.
    """
    if not points:
        raise RevitDataError("No geometry to measure along the axis.")

    offsets = [
        _dot((point[0] - origin[0], point[1] - origin[1], point[2] - origin[2]), axis)
        for point in points
    ]
    return (min(offsets) + max(offsets)) / 2.0


def front_side_from_planes(front_offset, back_offset, center_offset, tolerance=None):
    """Says which side of the family's Y axis its front is on.

    The plane's **position** answers this, not its normal: a reference
    plane's normal points wherever it was drawn from, while "the Front
    plane sits 300 mm this side of the middle of the object" is a fact
    about the object.

    ``Back`` answers the same question upside down and is used when
    ``Front`` is missing — a family named one way round but not the
    other is common enough to be worth the four lines.

    Args:
        front_offset (float): Offset of the plane named ``Front`` along
            the family Y axis, or ``None`` if there is none.
        back_offset (float): The same for the plane named ``Back``.
        center_offset (float): Offset of the middle of the geometry.
        tolerance (float): How far from the middle a plane has to sit to
            count. Defaults to ``PLANE_OFFSET_TOLERANCE``.

    Returns:
        int: ``1`` if the front is the +Y side, ``-1`` if it is the -Y
        side, ``0`` when the planes say nothing.
    """
    limit = PLANE_OFFSET_TOLERANCE if tolerance is None else tolerance

    if front_offset is not None:
        gap = front_offset - center_offset
        if abs(gap) > limit:
            return 1 if gap > 0 else -1

    if back_offset is not None:
        gap = back_offset - center_offset
        if abs(gap) > limit:
            # The back on the +Y side puts the front on the -Y side.
            return -1 if gap > 0 else 1

    return 0


# --- Geometry ----------------------------------------------------------


def view_axes(frame, flip_facing=False):
    """Builds the upright right-handed axes the views are laid out on.

    The element's own axes are taken as they are given but flattened onto
    the horizontal plane: a family tilted in space would otherwise
    produce tilted sections, which the office does not draw. The result
    satisfies ``x × y = z``, so it can be handed to a Revit view
    transform unchanged.

    The axis that decides everything is ``y`` — the direction the element
    faces — and it is used as given rather than worked out from ``x``.
    That is the whole point of this function and it was wrong at first:
    ``axis_y`` used to be computed as ``UP × axis_x``, which is the same
    answer for an ordinary instance and the exact opposite for a mirrored
    one. Four elements out of ten in a real model came out drawn from
    behind, and mirrored joinery is not an edge case — half a run of
    identical units is mirrored by definition.

    ``axis_x`` is then the geometric partner of the facing rather than
    the family's own "hand". For a mirrored instance the two differ, and
    taking the geometric one is what keeps the side elevation on the same
    side of the front in every drawing of the set.

    ``flip_facing`` turns the whole frame round. It exists because which
    side of a family is its front is not something the model knows: the
    facing follows the family template, and a family drawn the other way
    round reports a front where the joiner sees a back. No rule can tell
    the two apart — the information is not there — so the answer comes
    from whoever is looking at the drawings.

    Args:
        frame (dict): The element's own axes as ``{"x": tuple,
            "y": tuple, "z": tuple}``. Missing or vertical axes are
            tolerated — see below.
        flip_facing (bool): Treat the opposite side as the front.

    Returns:
        tuple: ``(axis_x, axis_y, UP)``. ``axis_y`` is the direction the
        element faces, ``axis_x`` its right-handed partner.
    """
    frame = frame or {}

    axis_y = _normalized(_flattened(frame.get("y")))
    if axis_y is None:
        # The facing points straight up — rare, but a family may be
        # rotated onto its side. Then its X still says something about
        # the plan, and the facing is recovered from it.
        axis_x = _normalized(_flattened(frame.get("x")))
        axis_y = _cross(UP, axis_x) if axis_x is not None else None
    if axis_y is None:
        # Nothing horizontal to go on: fall back to the project axes, so
        # the views are at least reproducible.
        axis_y = (0.0, 1.0, 0.0)

    if flip_facing:
        axis_y = _scaled(axis_y, -1.0)

    # ``axis_x`` follows the sign of the facing, so the frame stays
    # right-handed and the side elevation stays on the same side of the
    # front whichever way round the front turns out to be.
    return _cross(axis_y, UP), axis_y, UP


def measure_extents(points, axes):
    """Measures a point cloud along the given orthonormal axes.

    Args:
        points (list[tuple]): Model points.
        axes (tuple): Three orthonormal vectors from :func:`view_axes`.

    Returns:
        dict: ``{"center": tuple, "half": (hx, hy, hz)}`` — the centre of
        the enclosing box in model coordinates and its half-sizes along
        each axis.

    Raises:
        RevitDataError: if there are no points to measure.
    """
    if not points:
        raise RevitDataError(
            "Could not read the geometry of the element: there is nothing "
            "to fit the views around."
        )

    center = (0.0, 0.0, 0.0)
    half = []
    for axis in axes:
        projections = [_dot(point, axis) for point in points]
        low = min(projections)
        high = max(projections)
        half.append((high - low) / 2.0)
        # The axes are orthonormal, so a point is the sum of its
        # projections and the centre can be summed up the same way.
        center = _add(center, _scaled(axis, (low + high) / 2.0))

    return {"center": center, "half": (half[0], half[1], half[2])}


def side_vectors(axes):
    """Outward unit vector of each horizontal side, keyed by side name."""
    axis_x, axis_y, _up = axes
    return {
        SIDE_PLUS_Y: axis_y,
        SIDE_MINUS_Y: _scaled(axis_y, -1.0),
        SIDE_PLUS_X: axis_x,
        SIDE_MINUS_X: _scaled(axis_x, -1.0),
    }


def plan_side_probes(
    axes, center, halves, gap, depth, strips=3, bands=3, height_share=0.9
):
    """Plans the boxes that say whether each side of an element is free.

    A side counts as blocked only when something covers its **whole
    face** — a cupboard against a wall has no back to draw. Anything less
    leaves the side drawable: a column touching one corner, or a lower
    piece standing against it — a bench before a wardrobe, a base unit
    beside a tall one — above which most of the face is still in sight.

    So the face is probed as a grid, ``strips`` across its width and
    ``bands`` up its height, and the answer is "blocked" only if every
    cell is hit. It used to be strips across the width alone, each as
    tall as the element: a low piece touched the bottom of all three and
    cost the elevation of a face that was two thirds visible.

    The probes stand just outside the face: ``gap`` clear of it so they
    never catch the element itself, ``depth`` deep so they catch what is
    next to it. The grid as a whole is a little shorter than the element,
    because the floor under it and the ceiling over it touch every side
    and would otherwise block all four.

    Args:
        axes (tuple): The axes from :func:`view_axes`.
        center (tuple): Centre of the element, model coordinates.
        halves (tuple): Half-sizes along the axes.
        gap (float): Clearance between the face and the probe.
        depth (float): How far out to look.
        strips (int): How many pieces the width is cut into.
        bands (int): How many pieces the height is cut into.
        height_share (float): Share of the height the grid spans.

    Returns:
        dict: ``{side: [probe, ...]}`` with ``strips * bands`` probes per
        side, where a probe is ``{"center": tuple, "axes": (across,
        outward, up), "half": tuple}`` — everything the Revit layer needs
        to build a box and ask what it touches.
    """
    axis_x, axis_y, up = axes
    half_x, half_y, half_z = halves
    across_count = max(1, int(strips))
    up_count = max(1, int(bands))
    half_depth_probe = max(depth, EPSILON) / 2.0
    half_height_probed = max(half_z * height_share, EPSILON)
    band_half = half_height_probed / up_count

    across_by_side = {
        SIDE_PLUS_Y: (axis_x, half_x, half_y),
        SIDE_MINUS_Y: (axis_x, half_x, half_y),
        SIDE_PLUS_X: (axis_y, half_y, half_x),
        SIDE_MINUS_X: (axis_y, half_y, half_x),
    }
    outward_by_side = side_vectors(axes)

    probes = {}
    for side in SIDE_ORDER:
        across, half_across, half_out = across_by_side[side]
        outward = outward_by_side[side]
        face = _add(center, _scaled(outward, half_out + gap + half_depth_probe))
        strip_half = half_across / across_count

        side_probes = []
        for column in range(across_count):
            # Cell centres run from one edge of the face to the other, and
            # from the bottom of the probed height to its top.
            column_point = _add(
                face, _scaled(across, -half_across + strip_half * (2 * column + 1))
            )
            for row in range(up_count):
                side_probes.append(
                    {
                        "center": _add(
                            column_point,
                            _scaled(
                                up, -half_height_probed + band_half * (2 * row + 1)
                            ),
                        ),
                        "axes": (across, outward, up),
                        "half": (strip_half, half_depth_probe, band_half),
                    }
                )
        probes[side] = side_probes
    return probes


def free_sides(probe_hits):
    """Turns probe results into the set of sides worth drawing.

    Args:
        probe_hits (dict): ``{side: [bool, ...]}`` — whether each cell
            of that side's grid touched something.

    Returns:
        set: Sides that are free. A side with no result at all counts as
        free: an unanswered question should not remove a drawing.
    """
    free = set()
    for side in SIDE_ORDER:
        hits = (probe_hits or {}).get(side)
        if not hits or not all(hits):
            free.add(side)
    return free


def _view_entry(kind, role, center, sight, half_width, half_height, near, far):
    """Assembles one planned view.

    Args:
        kind (str): One of the ``KIND_*`` constants.
        role (str): One of the ``ROLE_*`` constants.
        center (tuple): Centre of the element, model coordinates.
        sight (tuple): Unit vector the view looks along.
        half_width (float): Half the width of the crop region.
        half_height (float): Half its height.
        near (float): How far the region reaches towards the viewer from
            the centre. ``0.0`` means the view is cut through the centre.
        far (float): How far it reaches away from the viewer.

    Returns:
        dict: The planned view. ``toward_viewer``, ``right`` and ``up``
        are the axes of the Revit view frame; ``box_x``, ``box_y`` and
        ``box_z`` are the axes of a section box, which is a different
        frame — see below. ``corners`` are the eight corners of the
        region, which is all the Revit layer needs to fit a crop box
        without knowing anything about the layout.
    """
    toward_viewer = _scaled(sight, -1.0)
    # Revit view frame: right × up = towards the viewer. The element's
    # own X therefore appears mirrored in a front view, exactly as it
    # does when you walk round the object and look at it.
    right = _cross(UP, toward_viewer)

    # Section box frame, and it is NOT the view frame: ``BasisZ`` is the
    # direction the section looks, ``Min.Z`` is the cutting plane and
    # ``Max.Z`` the far clip. Both halves of that matter, and both were
    # got wrong the first time: with ``BasisZ`` pointing at the viewer
    # and the far clip in ``Min.Z``, Revit drew the section line at the
    # far clip — a hand's width beyond the back of the element — and
    # looked at it from behind.
    #
    # The sign of ``box_x`` never shows: the crop extents are symmetric
    # about the centre, and Revit derives the view's own right direction
    # from up and the view direction anyway. It is kept right-handed so
    # that the transform is a rotation and not a mirror.
    box_x = _cross(UP, sight)

    corners = []
    for width in (-half_width, half_width):
        for height in (-half_height, half_height):
            for depth in (-far, near):
                corner = _add(center, _scaled(right, width))
                corner = _add(corner, _scaled(UP, height))
                corners.append(_add(corner, _scaled(toward_viewer, depth)))

    return {
        "kind": kind,
        "role": role,
        "center": center,
        "sight": sight,
        "toward_viewer": toward_viewer,
        "right": right,
        "up": UP,
        "box_x": box_x,
        "box_y": UP,
        "box_z": sight,
        "half_width": half_width,
        "half_height": half_height,
        "near": near,
        "far": far,
        "corners": corners,
    }


def plan_element_views(
    frame,
    points,
    margin=0.0,
    margin_ratio=0.0,
    elevation_clearance=None,
    flip_facing=False,
    free=None,
):
    """Plans the whole drawing set for one element.

    Between five and eight views, always in the same order: a
    longitudinal and a cross section, an elevation for each side worth
    drawing, one callout covering the element in plan, and one 3D view.

    How many elevations depends on the element rather than on a
    convention: a cupboard built into a niche gets one, a corner unit
    two, an island four. A side with something adjoining it along its
    whole width gets none — there is nothing to see from there.

    Which section is "longitudinal" follows from the element itself: the
    longitudinal one is cut along its longer horizontal side, the cross
    one across it. Both are cut through the centre of the element —
    ``near`` is zero — because a section that only grazes the outside is
    a worse drawing than no section at all.

    The elevations do not depend on which side is longer: the front one
    looks at the face the family faces, the side one at its hand side.

    An elevation's view plane is a separate matter from its margins, and
    the two used to share one number. The plane is the line Revit draws
    through the elevation marker in plan, so pushing it out by the whole
    crop margin put a line a couple of hundred millimetres in front of
    the element — far enough to cut through whatever stands nearby.
    ``elevation_clearance`` sets that distance on its own and wants to be
    small; the margins stay as they are, because they are about how the
    drawing reads, not about where it is taken from.

    The marker symbol cannot be left behind. Placing it further out than
    its own view plane was tried, and Revit took the line with it — so
    the clearance decides where both of them sit.

    Args:
        frame (dict): The element's own axes, see :func:`view_axes`.
        points (list[tuple]): Corner points of the element geometry in
            model coordinates.
        margin (float): Fixed margin around the element, in feet.
        margin_ratio (float): Extra margin as a share of the element's
            largest dimension. Taken as the larger of the two, so a small
            element still gets a visible margin and a large one does not
            get a crop region the size of the site.
        elevation_clearance (float): Distance from the near face of the
            element to the elevation's view plane, in feet. ``None``
            falls back to the margin, which is the old behaviour. It
            governs the elevation marker symbol as well as the plane:
            checked in Revit, the line cannot be moved away from the
            symbol, so the two share one number.
        flip_facing (bool): Treat the opposite side of the element as its
            front. See :func:`view_axes`.
        free (set): Sides worth drawing, from :func:`free_sides`. ``None``
            means all four — the answer for an element standing clear of
            everything, and the safe answer when nothing was measured.

    Returns:
        list[dict]: The planned views, without names — those are added by
        :func:`assign_view_names`.

    Raises:
        RevitDataError: if the element has no measurable geometry.
    """
    axes = view_axes(frame, flip_facing=flip_facing)
    extents = measure_extents(points, axes)
    axis_x, axis_y, _up = axes
    half_x, half_y, half_z = extents["half"]
    center = extents["center"]

    if max(half_x, half_y, half_z) < EPSILON:
        raise RevitDataError(
            "The element has no size: views cannot be fitted around it."
        )

    gap = max(margin, margin_ratio * 2.0 * max(half_x, half_y, half_z))

    # No clearance asked for means "the margin will do" — that is what
    # the tool did before the two were separated. An explicit one is
    # floored instead: a view plane exactly on the face of the element
    # leaves Revit deciding whether a coplanar surface is in front of the
    # plane or behind it, and it does not always decide in our favour.
    if elevation_clearance is None:
        clearance = gap
    else:
        clearance = max(elevation_clearance, MIN_ELEVATION_CLEARANCE)

    # Looking along -Y means standing on the side the element faces and
    # looking back at it, which is what "front" means for a family.
    look_at_face = _scaled(axis_y, -1.0)
    look_at_side = _scaled(axis_x, -1.0)

    # The longer horizontal side decides which cut is which.
    along_x = half_x >= half_y
    if along_x:
        longitudinal = (look_at_face, half_x, half_y)
        cross = (look_at_side, half_y, half_x)
    else:
        longitudinal = (look_at_side, half_y, half_x)
        cross = (look_at_face, half_x, half_y)

    entries = []
    for role, plan in (
        (ROLE_LONGITUDINAL, longitudinal),
        (ROLE_CROSS, cross),
    ):
        sight, half_across, half_depth = plan
        entries.append(
            _view_entry(
                KIND_SECTION,
                role,
                center,
                sight,
                half_across + gap,
                half_z + gap,
                # The cut plane sits exactly on the centre of the
                # element; everything behind it, plus a margin, stays in
                # the view.
                0.0,
                half_depth + gap,
            )
        )

    # One elevation per side worth drawing. Four when the element stands
    # free, one when it is built into a niche — and that is the answer to
    # a question the model cannot otherwise be asked. Which side is the
    # "front" is not written anywhere reliable, but which sides can be
    # seen at all is a fact about the room, and it is measurable.
    outward_by_side = side_vectors(axes)
    depth_by_side = {
        SIDE_PLUS_Y: (half_x, half_y),
        SIDE_MINUS_Y: (half_x, half_y),
        SIDE_PLUS_X: (half_y, half_x),
        SIDE_MINUS_X: (half_y, half_x),
    }
    drawn_sides = free_sides(None) if free is None else set(free)

    for side in SIDE_ORDER:
        if side not in drawn_sides:
            continue
        half_across, half_depth = depth_by_side[side]
        entry = _view_entry(
            KIND_ELEVATION,
            ROLE_ELEVATION,
            center,
            _scaled(outward_by_side[side], -1.0),
            half_across + gap,
            half_z + gap,
            # An elevation is not a cut: the whole element has to be
            # in front of the view plane. How far in front is the
            # clearance, and it is deliberately not the margin — the
            # marker and its line sit on this plane, out in the plan
            # where other objects are.
            half_depth + clearance,
            half_depth + gap,
        )
        entry["side"] = side
        entries.append(entry)

    entries.append(_callout_entry(points, gap))
    entries.append(
        _isometric_entry(center, axes, (half_x, half_y, half_z), gap, drawn_sides)
    )
    return entries


def _isometric_entry(center, axes, halves, gap, drawn_sides=None):
    """Plans the 3D view: where the camera stands and what it may see.

    The camera stands where the element can actually be seen from. The
    free sides answer that: one free side puts the camera in front of
    it, two adjacent ones put it in their corner — the classic joinery
    view — and an element standing clear, with all four free, falls back
    to the family axes, where the unanswerable question of which side is
    the front returns and is answered as well as it can be.

    This is the same measurement that decides the elevations, and it
    matters more here: an elevation from the wrong side is one drawing
    too many, a 3D view from the wrong side is the only 3D view there
    is.

    What limits the view is a section box rather than a crop: a 3D view
    crops in the plane of the screen, which would cut the element the
    moment anyone turned the view. The box is aligned to the element too,
    so a rotated element gets a tight one.
    """
    axis_x, axis_y, up = axes
    half_x, half_y, half_z = halves

    outward_by_side = side_vectors(axes)
    sides = set(drawn_sides or ())

    # Where the element can be seen from, added up. Two opposite sides
    # cancel out, which is the honest answer: neither of them is more
    # the front than the other.
    viewpoint = (0.0, 0.0, 0.0)
    for side in SIDE_ORDER:
        if side in sides:
            viewpoint = _add(viewpoint, outward_by_side[side])

    horizontal = _normalized(_flattened(viewpoint))
    if horizontal is None:
        # Nothing to go on: stand at the +x, +y corner of the family.
        horizontal = _normalized(_flattened(_add(axis_x, axis_y)))
    if horizontal is None:
        horizontal = axis_y

    forward = _normalized(_scaled(_add(horizontal, up), -1.0))

    # The view's own up: world up with whatever leans along the line of
    # sight taken out of it, so the two are perpendicular as Revit wants.
    view_up = _normalized(_add(up, _scaled(forward, -_dot(up, forward))))

    # For an isometric view the eye position sets no scale — only the
    # direction matters — but it has to be clear of the element, or Revit
    # is left placing a camera inside the thing it is looking at.
    reach = 2.0 * _length((half_x, half_y, half_z)) + gap

    return {
        "kind": KIND_3D,
        "role": ROLE_ISOMETRIC,
        "center": center,
        "forward": forward,
        "up": view_up,
        "eye": _add(center, _scaled(forward, -reach)),
        # Section box frame: the element's own axes, as for a section.
        "box_x": axis_x,
        "box_y": axis_y,
        "box_z": up,
        "half": (half_x + gap, half_y + gap, half_z + gap),
    }


def _callout_entry(points, gap):
    """Plans the callout: a rectangle around the element in plan.

    A callout region in Revit is a rectangle aligned to the parent view,
    not to the element, so this one is measured along the project axes
    and not along the element's own — a rotated element simply gets a
    slightly larger rectangle.
    """
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    zs = [point[2] for point in points]

    return {
        "kind": KIND_CALLOUT,
        "role": ROLE_PLAN,
        "corner_min": (min(xs) - gap, min(ys) - gap, min(zs)),
        "corner_max": (max(xs) + gap, max(ys) + gap, max(zs)),
    }


def build_plan_rows(entries):
    """Lays the plan out as table rows for the confirmation dialog.

    Returns:
        list[list[str]]: Rows of ``[view name, what it is]``.
    """
    rows = []
    for entry in entries:
        label = ROLE_LABELS.get(entry.get("role"), entry.get("kind") or "—")
        if entry.get("role") == ROLE_ELEVATION:
            # Which of the four it is cannot be said in words the model
            # can back up — "front" is exactly what is not known. The
            # bearing can: it is read off the plan on screen, and that
            # is how the drawings get matched to the object.
            label = "{}, looks {:.0f}°".format(label, bearing(entry.get("sight")))
        rows.append([entry.get("name") or "—", label])
    return rows


def bearing(vector):
    """Direction of a vector in plan, in degrees: 0° is +X, 90° is +Y."""
    flat = _normalized(_flattened(vector))
    if flat is None:
        return 0.0
    return math.degrees(math.atan2(flat[1], flat[0])) % 360.0
