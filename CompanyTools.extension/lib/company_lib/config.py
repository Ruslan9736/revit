# -*- coding: utf-8 -*-
"""Office configuration: parameter codes and naming standards.

Values are hard-coded as constants for now. If the team grows, move them
to YAML/JSON under data/ and read them here.
"""

from __future__ import absolute_import, division, unicode_literals

# --- Sheet package duplication -----------------------------------------
#
# Everything that differs between the test model and the production one
# lives here. Moving to another model means editing these constants, not
# the code: the rules in company_lib.packages do not depend on the
# specific values.

#: Sheet parameter that groups sheets into packages. The name must match
#: character for character — ``LookupParameter`` does not normalise it.
#:
#: This is only a hint for the search: the button checks it against the
#: parameters the sheets actually have and falls back to asking the user.
SHEET_PACKAGE_PARAMETER = "Sheet Group"

#: Source package: the value of SHEET_PACKAGE_PARAMETER on the sheets
#: being copied.
#:
#: This is a default only — packages are picked in a dialog, from the
#: ones the open model actually has. The overrides below (numbers, view
#: names, sheet name replacements) apply only when the chosen pair
#: matches SOURCE_PACKAGE/TARGET_PACKAGE; otherwise they would describe a
#: different pair of packages and would silently corrupt the result.
SOURCE_PACKAGE = "GA"

#: Target package: the same value on the sheets being created.
TARGET_PACKAGE = "FS"

#: Separator between the package designation and the sheet number. Needed
#: when the source number carries no designation (``01`` → ``FS-01``); if
#: the designation is already in the number, it is simply replaced.
SHEET_NUMBER_SEPARATOR = "-"

#: Series codes for ``XXYYYY`` numbering: ``XX`` comes from here, ``YYYY``
#: is the running sheet number within the series, starting at ``0000``.
#:
#: A hint for the dialog, not a rule: the series number is typed by hand
#: and this value is only offered as the default when the package is
#: listed here.
PACKAGE_SERIES_CODES = {
    "GA": "02",
    "FS": "09",
    "DY": "22",
}

#: View template marked as the default in the selection dialog. The
#: template itself is created in Revit by hand: it is dozens of
#: visibility settings that have to be judged by eye.
TARGET_VIEW_TEMPLATE = "FS"

#: How new sheets and views are named.
#:
#: ``NAMING_BY_TEMPLATE`` appends the name of the view template chosen in
#: the same operation: ``GF Plan`` → ``GF Plan - FS``. This is the office
#: standard and the default behaviour.
#:
#: The rule came out of the production model: views in package
#: ``03-GA Plans`` are named ``B1``, ``GF Plan``, ``Level 11-22`` —
#: they carry no package designation at all, so there is nothing to
#: replace. The template name, on the other hand, says how the view
#: differs from the original, and it is taken from the operation itself,
#: so it cannot drift from the template actually applied.
#:
#: ``NAMING_BY_REPLACEMENT`` is the older rule: the package designation
#: in the name is replaced with the target one (``GA - Level 01`` →
#: ``FS - Level 01``). It only works when that designation is really
#: there.
NAMING_MODE = "template"

#: Separator between the original name and the template name.
NAME_SEPARATOR = " - "

#: Substrings replaced in the sheet name when a package is created.
#: Order matters: replacements are applied one after another.
#: Used only when ``NAMING_MODE = "replacement"``.
SHEET_NAME_REPLACEMENTS = [
    ("GA", "FS"),
]

#: View types that are not duplicated but placed on the new sheet as the
#: very same element. In Revit one schedule sits on many sheets at once,
#: so it needs no copy. Strings match :func:`revit_utils.view_type_name`.
SHARED_VIEW_TYPES = [
    "Schedule",
]

#: View types that are not carried over to the new sheet at all — they
#: land in "Will not be done" with a reason.
#:
#: ``Legend`` is here by office decision, not for a technical reason:
#: technically a legend places on many sheets perfectly well, but
#: different series use **different** legends. Carrying over the wrong
#: legend is worse than carrying none: the sheet would look finished
#: while its key referred to another discipline. The right legend is
#: added by hand.
#:
#: ``DraftingView`` is here for a technical reason: one drafting view
#: cannot sit on two sheets at the same time.
EXCLUDED_VIEW_TYPES = [
    "Legend",
    "DraftingView",
]

#: Package designation as it appears in the sheet number, when it differs
#: from the parameter value. In the production model the parameter reads
#: ``03-GA Plans`` while the number starts with ``03``
#: (``030098`` → ``090098``); without this pair the result would be
#: ``09-FS030098``. Empty values mean "use SOURCE_PACKAGE/TARGET_PACKAGE",
#: as in the test model.
NUMBER_SOURCE_PACKAGE = ""
NUMBER_TARGET_PACKAGE = ""

#: The same for view names. A view is called ``GA - Level 01`` while the
#: parameter value in the production model is ``03-GA Plans``: without
#: a separate pair the view name would not change at all, and Revit
#: rejects assigning a name that is already taken. Empty values mean "use
#: SOURCE_PACKAGE/TARGET_PACKAGE".
VIEW_SOURCE_PACKAGE = ""
VIEW_TARGET_PACKAGE = ""

# Production model settings. Provisional: check them against the model
# itself before moving them up into the constants above.
#
#     SHEET_PACKAGE_PARAMETER = "Package Number"
#     SOURCE_PACKAGE = "03-GA Plans"
#     TARGET_PACKAGE = "09-Fire Strategy"
#     NUMBER_SOURCE_PACKAGE = "03"
#     NUMBER_TARGET_PACKAGE = "09"
#     SHEET_NUMBER_SEPARATOR = ""
#     TARGET_VIEW_TEMPLATE = "09-Fire Strategy"


# --- Views for a single element ----------------------------------------
#
# Settings of the "Element Views" button. As above, everything that a
# neighbouring office would want to change lives here and not in the
# code: the rules in company_lib.element_views do not depend on the
# specific values.

#: Fixed margin around the element in the created views, in millimetres.
#: Written in millimetres and not in feet on purpose — the office thinks
#: in millimetres, and the conversion is one call to
#: ``element_views.mm_to_feet``.
ELEMENT_VIEW_MARGIN_MM = 200

#: Extra margin as a share of the element's largest dimension. The larger
#: of the two is used: without the share a ten-metre element would be
#: drawn edge to edge, without the fixed value a door handle would get a
#: margin measured in millimetres and look glued to the crop.
ELEMENT_VIEW_MARGIN_RATIO = 0.1

#: Scale of the created views. Applied to sections and to the callout;
#: elevations get it from their marker, which is created with the same
#: value.
ELEMENT_VIEW_SCALE = 50

#: How the created views are named. Fields: ``object`` — the element type
#: name (or the family name when the type has none), ``kind`` —
#: ``Section``/``Elevation``/``Callout``, ``index`` — the first free
#: number in the project, so a second run continues the numbering
#: instead of colliding with it.
ELEMENT_VIEW_NAME_TEMPLATE = "{object} - {kind}{index}"

#: Names of the view family types to create the views with. An empty
#: string means "the first one of the right family found in the
#: project" — enough for a default template, and the place to pin the
#: office's own types when there are several.
#:
#: The callout is created as a **detail** view: ``ViewSection.CreateCallout``
#: accepts either a Detail type or the type of the parent view, and a
#: detail callout is the one that goes onto a sheet as an enlarged plan.
ELEMENT_VIEW_SECTION_TYPE = ""
ELEMENT_VIEW_ELEVATION_TYPE = ""
ELEMENT_VIEW_CALLOUT_TYPE = ""
ELEMENT_VIEW_3D_TYPE = ""

#: Categories switched off in the created sections and elevations.
#:
#: **Empty on purpose.** Sections and elevations in the office carry view
#: templates with filters, and those already decide what is shown —
#: including the section and elevation marks. Switching categories off
#: from code would fight the template: the tool would hide what the
#: template shows, and the drawing would stop matching the rest of the
#: set for no reason visible to whoever opens it.
#:
#: The mechanism stays for the project that has no such template. Fill
#: the list with what runs across a whole project and therefore turns up
#: in a drawing of a cupboard — a section through the whole building
#: crosses the crop region for real, so no crop removes it:
#:
#:     ELEMENT_VIEW_HIDDEN_CATEGORIES = [
#:         "OST_Levels",
#:         "OST_Grids",
#:         "OST_Sections",
#:         "OST_Elev",
#:         "OST_Callouts",
#:         "OST_VolumeOfInterest",
#:         "OST_CLines",
#:     ]
#:
#: Written as ``BuiltInCategory`` names, not as category labels: labels
#: are localised by Revit and would match nothing on a machine running
#: another language. Anything not found in the model is skipped.
#:
#: The callout is never touched either way. It is a plan of the element,
#: and the section marks the tool has just created belong in it.
ELEMENT_VIEW_HIDDEN_CATEGORIES = []

#: View templates put on the created views, one per kind of drawing.
#:
#: An empty string does **not** mean "no template". It means "whatever
#: the view family type applies by default"
#: (``ViewFamilyType.DefaultTemplateId``) — the template Revit itself
#: puts on a section drawn by hand. That is the difference the office
#: noticed first: sections drawn by hand carried the office filters and
#: the ones this tool created did not, because the API creates a view
#: without consulting the type's default.
#:
#: Fill a name in to pin a template regardless of the type's default. A
#: name that is not in the project is reported and the views are created
#: without a template — refusing to draw over a template name would be a
#: poor trade.
ELEMENT_VIEW_SECTION_TEMPLATE = ""
ELEMENT_VIEW_ELEVATION_TEMPLATE = ""
ELEMENT_VIEW_CALLOUT_TEMPLATE = ""
ELEMENT_VIEW_3D_TEMPLATE = ""

#: Distance from the near face of the element to the view plane of an
#: elevation, in millimetres.
#:
#: This is the line Revit draws through the elevation marker in plan, and
#: it is a separate matter from the crop margins above. The two used to
#: share one number, which put the line a couple of hundred millimetres
#: out in front of the element — far enough to cut straight through
#: whatever stands nearby, which in a joinery plan is usually a wall.
#:
#: 200 mm because that is what the marker symbol needs, judged by eye in
#: a plan: any closer and the circle lies over the element it is meant to
#: point at. The symbol is drawn at paper size and does not shrink with
#: the scale, which is why this is a fixed number and not a share of the
#: element — a wardrobe and a shelf need the same room for the same
#: circle.
#:
#: The value used to be the crop margin, which came to much the same
#: 200 mm for a small element but grew with a large one. Pinning it here
#: is what separates "where the drawing is taken from" from "how much
#: white space it has".
#:
#: The trade-off is the one this number was split out to solve: at 200 mm
#: the line stands 200 mm off the face, so an object closer than that
#: still gets a line through it. Lower the value for a plan where that
#: matters more than the symbol, and never to zero — a view plane exactly
#: on the face of the element leaves Revit deciding whether a coplanar
#: surface is in front of the plane or behind it, and it does not always
#: decide in our favour.
#:
#: This one number governs both the line and the marker symbol. Moving
#: the **marker** further out than its view plane was tried and does not
#: separate them: Revit takes the line along with the symbol.
#:
#: The crop box does separate them, as it turned out later and the hard
#: way — a view left facing the wrong way had its line dragged across to
#: the far side of the element by the crop fitted afterwards. So the two
#: can be parted; it is just that the way to do it deliberately has not
#: been worked out, and the way found by accident produced a drawing
#: nobody wanted.
#:
#: So raising this value moves the line away from the element as well.
#: Raise it only if the symbol sits too close to read in the plan — it is
#: drawn at paper size and does not shrink with the scale — and accept
#: that the line goes with it.
ELEMENT_VIEW_ELEVATION_CLEARANCE_MM = 200

#: How the tool works out which sides of an element are worth drawing.
#:
#: An elevation is made for every side whose face is not covered as a
#: whole. A cupboard in a niche gets one elevation, a corner unit two, an
#: island four. This replaced guessing which side is the "front": that is
#: not written in the model, guessing it was wrong more often than right,
#: and an architect whose first run comes out backwards writes the tool
#: off.
#:
#: ``GAP`` is how far clear of the face a probe starts, so it never
#: catches the element itself. ``DEPTH`` is how far out it looks — deep
#: enough for the wall behind a unit pushed against it, shallow enough not
#: to catch the far side of the room. ``STRIPS`` and ``BANDS`` cut the
#: face into a grid across its width and up its height, and a side counts
#: as blocked only when every cell is hit. A column touching one corner
#: does not cost a drawing, and neither does a low piece standing against
#: a tall one — a bench before a wardrobe, a base unit beside a tall unit.
#: Before ``BANDS`` the face was cut across its width only, each strip as
#: tall as the element, and such a low piece blocked the side.
ELEMENT_VIEW_PROBE_GAP_MM = 5
ELEMENT_VIEW_PROBE_DEPTH_MM = 50
ELEMENT_VIEW_PROBE_STRIPS = 3
ELEMENT_VIEW_PROBE_BANDS = 3
