# -*- coding: utf-8 -*-
"""Creates the standard drawing set for the selected elements.

Five to eight views per element: a longitudinal and a cross section, an
elevation from each free side, a callout in plan, and a 3D view. They
are named after the element — ``Pump P-01 - Section1`` — so each set sits
together in the project browser and is easy to find when the sheets are
laid out.

Several elements at once, because a project has dozens of joinery items
and the view templates are the same for all of them: asking once instead
of once per item is most of what the batch is for. Fifteen elements can
be over a hundred views, so the work runs behind a stoppable progress bar.

The plan is built and shown before any transaction is opened: the tool
adds views to the model, and views created in the wrong place have to be
deleted by hand one at a time.

An element must be a loadable family instance. Its own axes are what
"longitudinal", "front" and "side" mean here, and a system element —
a wall, a floor, a pipe — has no such axes to read; those are listed as
skipped rather than guessed at.
"""

from __future__ import absolute_import, division, unicode_literals

import io
import math
import os
import tempfile
import traceback

from pyrevit import DB, forms, revit, script

from company_lib import config, element_views, revit_utils
from company_lib.exceptions import CompanyLibError

logger = script.get_logger()
output = script.get_output()

TITLE = "Joinery Views"


def _select_elements(doc):
    """Takes the elements from the selection, or asks the user to pick them.

    Both ways are kept because both are natural: the user either has the
    elements selected already, or is looking at them and wants to click.
    Several at once is the point of the batch — a project has dozens of
    joinery items, and asking for the view templates once instead of once
    per item is most of what the batch is for.

    Returns:
        list: The elements, empty if the user cancelled.
    """
    selected_ids = list(revit.uidoc.Selection.GetElementIds())
    if selected_ids:
        return [doc.GetElement(element_id) for element_id in selected_ids]

    picked = revit.pick_elements(message="Select the elements to draw")
    return list(picked) if picked else []


def _element_problem(element):
    """Says why an element cannot be drawn, or nothing if it can.

    Returns:
        str: Empty string if the element is usable, otherwise the reason.
    """
    if element is None:
        return "nothing selected"
    if not isinstance(element, DB.FamilyInstance):
        return (
            "not a loadable family instance — a wall, a floor or a pipe "
            "carries no family axes, so there is no way to tell its front "
            "from its side"
        )
    return ""


def _element_label(element):
    """Names an element for a report line, whatever state it is in."""
    try:
        name = revit_utils.element_name(element) or ""
    except Exception:
        name = ""
    return "{} (Id {})".format(name or "element", element.Id)


def _sort_elements(elements):
    """Splits the selection into what can be drawn and what cannot.

    Returns:
        tuple: ``(usable, skipped)``, where ``skipped`` holds report rows.
    """
    usable = []
    skipped = []
    for element in elements:
        problem = _element_problem(element)
        if problem:
            skipped.append([_element_label(element), problem])
        else:
            usable.append(element)
    return usable, skipped


def _family_name(element):
    """Name of the family an instance belongs to, or an empty string."""
    symbol = getattr(element, "Symbol", None)
    if symbol is None or symbol.Family is None:
        return ""
    return revit_utils.element_name(symbol.Family) or ""


def _object_name(doc, element):
    """Reads the name the views are named after: the type, then the family.

    Raises:
        RevitDataError: if the element has neither name.
    """
    element_type = doc.GetElement(element.GetTypeId())
    type_name = revit_utils.element_name(element_type) if element_type else ""

    return element_views.build_object_name(type_name, _family_name(element))


def _family_of(element):
    """The ``Family`` an instance belongs to, or ``None``."""
    symbol = getattr(element, "Symbol", None)
    return symbol.Family if symbol is not None else None


def _decide_front(doc, element, geometry, planes_cache):
    """Decides which way the element's front faces, and says how it knew.

    Two sources, in order of how much they can be trusted:

    1. a reference plane named ``Front`` (or ``Back``) in the family —
       the only statement about the front that exists in the model, put
       there deliberately by whoever drew the family;
    2. ``FacingOrientation`` — which is not a statement about the front
       at all, only about the family's Y axis, and is right about half
       the time.

    There used to be a third: a list in the dialog for inverting a
    family by hand. It went when the elevations stopped depending on the
    answer — they follow the sides that are free — and what was left was
    a question asked on every run to aim a single 3D view.

    Returns:
        tuple: ``(facing_vector, source_text)``.
    """
    frame = geometry["frame"]
    family_y = frame.get("transform_y") or frame.get("y")

    family = _family_of(element)
    family_id = family.Id if family is not None else None
    if family_id is not None and family_id not in planes_cache:
        planes_cache[family_id] = revit_utils.read_family_reference_planes(doc, family)
    planes = planes_cache.get(family_id) or {}

    center = element_views.offset_along_axis(
        geometry["points"], frame["origin"], family_y
    )
    side = element_views.front_side_from_planes(
        planes.get("front"), planes.get("back"), center
    )

    if side:
        facing = family_y if side > 0 else element_views._scaled(family_y, -1.0)
        source = "plane {}".format(
            "Front" if planes.get("front") is not None else "Back"
        )
    else:
        facing = frame.get("y")
        source = "facing"
        note = planes.get("note")
        if note:
            source = "facing ({})".format(note)

    return facing, source


def _plan_for_element(doc, element, taken_names, planes_cache=None):
    """Plans the whole set for one element, names included.

    ``taken_names`` is carried from element to element on purpose. Two
    instances of the same type give the same object name, and without a
    shared set of taken names both would plan ``Counter - Section1``;
    the collision would only surface inside the transaction, where the
    second set would come out as ``Counter - Section1_1``.

    Raises:
        CompanyLibError: if the element has no name or no geometry.
    """
    object_name = _object_name(doc, element)
    geometry = revit_utils.read_element_geometry(element)

    # Which way a family faces is a property of the family, not of the
    # batch: one selection can hold both conventions, and a single
    # answer for all of them fixes half the drawings by breaking the
    # other half. That is exactly what happened when this was one tick
    # box for the whole run.
    facing, front_source = _decide_front(
        doc,
        element,
        geometry,
        planes_cache if planes_cache is not None else {},
    )
    geometry["frame"]["y"] = facing

    # Which sides can be seen at all is a fact about the room, and
    # unlike "which side is the front" it can be measured.
    axes = element_views.view_axes(geometry["frame"])
    extents = element_views.measure_extents(geometry["points"], axes)
    probes = element_views.plan_side_probes(
        axes,
        extents["center"],
        extents["half"],
        element_views.mm_to_feet(config.ELEMENT_VIEW_PROBE_GAP_MM),
        element_views.mm_to_feet(config.ELEMENT_VIEW_PROBE_DEPTH_MM),
        strips=config.ELEMENT_VIEW_PROBE_STRIPS,
        bands=config.ELEMENT_VIEW_PROBE_BANDS,
    )
    free = element_views.free_sides(
        revit_utils.probe_sides(
            doc,
            element,
            geometry["points"],
            probes,
            element_views.mm_to_feet(
                config.ELEMENT_VIEW_PROBE_GAP_MM + config.ELEMENT_VIEW_PROBE_DEPTH_MM
            ),
        )
    )

    entries = element_views.plan_element_views(
        geometry["frame"],
        geometry["points"],
        margin=element_views.mm_to_feet(config.ELEMENT_VIEW_MARGIN_MM),
        margin_ratio=config.ELEMENT_VIEW_MARGIN_RATIO,
        elevation_clearance=element_views.mm_to_feet(
            config.ELEMENT_VIEW_ELEVATION_CLEARANCE_MM
        ),
        free=free,
    )
    element_views.assign_view_names(
        entries,
        object_name,
        taken_names,
        template=config.ELEMENT_VIEW_NAME_TEMPLATE,
    )
    # assign_view_names leaves the caller's set alone, so the names just
    # planned are added here — the next element must not reuse them.
    for entry in entries:
        taken_names.add(entry["name"])

    return {
        "element": element,
        "name": object_name,
        "entries": entries,
        "size": _describe_size(geometry),
        "family": _family_name(element) or "—",
        "facing": _describe_facing(element),
        "front_source": front_source,
        "free": sorted(free),
        "plan_view": _find_plan_view(doc, element),
    }


def _build_plans(doc, elements):
    """Plans every element, keeping the ones that cannot be planned aside.

    One element without geometry does not cancel the batch: its reason
    goes into the report and the rest are still drawn. With fifteen
    elements selected, stopping on the first bad one would waste the
    other fourteen decisions the user has already made.

    Returns:
        tuple: ``(plans, failed, taken_names)``.
    """
    taken_names = revit_utils.collect_view_names(doc)
    # One read per family, not per element: opening a family document is
    # the slow part, and ten cupboards are usually three families.
    planes_cache = {}
    plans = []
    failed = []

    for element in elements:
        try:
            plans.append(
                _plan_for_element(
                    doc,
                    element,
                    taken_names,
                    planes_cache=planes_cache,
                )
            )
        except CompanyLibError as err:
            failed.append([_element_label(element), "{}".format(err)])
            logger.warning("Could not plan %s: %s", _element_label(element), err)

    return plans, failed, taken_names


def _describe_problems(missing, plans):
    """Builds the warning about what will not be created, if anything."""
    problems = list(missing)

    without_plan = [plan["name"] for plan in plans if plan["plan_view"] is None]
    if without_plan:
        problems.append(
            "no plan view for {} — their elevations and callouts".format(
                ", ".join(without_plan)
            )
        )
    return problems


def _collect_view_types(doc):
    """Finds the view family types the six views are created from.

    Returns:
        tuple: ``(options_dict, missing_list)``. A missing type is not
        fatal: the views that do not need it are still created, and the
        user is told what is not going to appear.
    """
    section_type = revit_utils.find_view_family_type(
        doc, "Section", config.ELEMENT_VIEW_SECTION_TYPE
    )
    elevation_type = revit_utils.find_view_family_type(
        doc, "Elevation", config.ELEMENT_VIEW_ELEVATION_TYPE
    )
    # A callout is created as a detail view: ``CreateCallout`` takes
    # either a Detail type or the type of the parent view, and a detail
    # callout is the one that goes on a sheet as an enlarged plan.
    callout_type = revit_utils.find_view_family_type(
        doc, "Detail", config.ELEMENT_VIEW_CALLOUT_TYPE
    )
    view_3d_type = revit_utils.find_view_family_type(
        doc, "ThreeDimensional", config.ELEMENT_VIEW_3D_TYPE
    )

    missing = []
    if section_type is None:
        missing.append("section view type — the two sections")
    if elevation_type is None:
        missing.append("elevation view type — the two elevations")
    # No detail view type is not a reason to promise no callout: the
    # callout falls back to the type of the plan it is drawn in.
    if view_3d_type is None:
        missing.append("3D view type — the 3D view")

    return (
        {
            "section_type": section_type,
            "elevation_type": elevation_type,
            "callout_type": callout_type,
            "view_3d_type": view_3d_type,
        },
        missing,
    )


#: Entry of every template list: leave the views as Revit makes them.
NO_TEMPLATE = "- no template -"

#: What the dialog asks about, in the order the drop-downs appear.
#: Each row: the kind of view, the label in the dialog, the view types
#: whose templates may be applied to it, the key of the view family type
#: in the options, and the name pinned in config.
#: Templates Revit itself treats as one group — its View Templates dialog
#: lists "Elevations, Sections, Detail Views" together, and a template
#: made from an elevation goes onto a section without complaint. The
#: lists here used to split them by the kind of view each template was
#: made from, and the template the office uses for sections was made from
#: an elevation: it showed up under Elevations and was missing under
#: Sections. The tool was stricter than Revit, and hid a valid choice.
SECTION_LIKE_TEMPLATES = ["Section", "Elevation", "Detail"]

TEMPLATE_CHOICES = [
    (
        element_views.KIND_SECTION,
        "Sections",
        SECTION_LIKE_TEMPLATES,
        "section_type",
        config.ELEMENT_VIEW_SECTION_TEMPLATE,
    ),
    (
        element_views.KIND_ELEVATION,
        "Elevations",
        SECTION_LIKE_TEMPLATES,
        "elevation_type",
        config.ELEMENT_VIEW_ELEVATION_TEMPLATE,
    ),
    (
        element_views.KIND_CALLOUT,
        "Callout",
        # A callout comes out as a detail view in a floor plan and as an
        # area plan in an area plan, so templates of both kinds belong in
        # its list. With Detail alone, a project that had no detail
        # templates fell back to every template there is — 133 entries.
        ["Detail", "FloorPlan", "AreaPlan", "EngineeringPlan", "CeilingPlan"],
        "callout_type",
        config.ELEMENT_VIEW_CALLOUT_TEMPLATE,
    ),
    (
        element_views.KIND_3D,
        "3D view",
        # ``ThreeD`` and not ``ThreeDimensional``: a view reports its
        # ViewType, a view family type its ViewFamily, and for 3D alone
        # the two words differ. Filtering templates by the other one
        # quietly matches nothing.
        ["ThreeD"],
        "view_3d_type",
        config.ELEMENT_VIEW_3D_TEMPLATE,
    ),
]

#: The dialog itself, as literal XAML.
#:
#: A window rather than three ``SelectFromList`` dialogs in a row: the
#: three templates are one decision — how this set of drawings is to
#: look — and a person making it wants to see the three answers next to
#: each other, not remember the previous two.
#:
#: pyRevit builds the window from this string with ``literal_string``,
#: and wires ``Click`` to the methods of the class by name. Should that
#: fail on an engine this office runs, ``_ask_templates`` falls back to
#: the plain dialogs — an unfamiliar window is a nuisance, a tool that
#: cannot start is not.
TEMPLATE_DIALOG_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Joinery Views - view templates"
        SizeToContent="Height" Width="470" ResizeMode="NoResize"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False">
  <StackPanel Margin="18">
    <TextBlock TextWrapping="Wrap" Margin="0,0,0,14" Text="Which view
template goes on each kind of drawing. The template decides what the
drawing shows - its filters are what keep the levels and other sections
out of a view of one piece of joinery."/>
    <TextBlock Text="Sections" FontWeight="Bold" Margin="0,0,0,4"/>
    <ComboBox x:Name="sections_combo" Margin="0,0,0,14"/>
    <TextBlock Text="Elevations" FontWeight="Bold" Margin="0,0,0,4"/>
    <ComboBox x:Name="elevations_combo" Margin="0,0,0,14"/>
    <TextBlock Text="Callout" FontWeight="Bold" Margin="0,0,0,4"/>
    <ComboBox x:Name="callout_combo" Margin="0,0,0,14"/>
    <TextBlock Text="3D view" FontWeight="Bold" Margin="0,0,0,4"/>
    <ComboBox x:Name="view_3d_combo" Margin="0,0,0,18"/>
    <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
      <Button Content="Cancel" Width="90" Height="26" Margin="0,0,8,0"
              IsCancel="True" Click="cancel_clicked"/>
      <Button Content="Continue" Width="110" Height="26"
              IsDefault="True" Click="ok_clicked"/>
    </StackPanel>
  </StackPanel>
</Window>
"""


class TemplateDialog(forms.WPFWindow):
    """One window, one drop-down per kind of drawing."""

    def __init__(self, choices):
        forms.WPFWindow.__init__(self, TEMPLATE_DIALOG_XAML, literal_string=True)
        # Closing the window by any means other than Continue counts as
        # a cancellation, including the cross and Esc.
        self.cancelled = True
        self._combos = [
            (element_views.KIND_SECTION, self.sections_combo),
            (element_views.KIND_ELEVATION, self.elevations_combo),
            (element_views.KIND_CALLOUT, self.callout_combo),
            (element_views.KIND_3D, self.view_3d_combo),
        ]
        for kind, combo in self._combos:
            choice = choices[kind]
            combo.ItemsSource = choice["labels"]
            combo.SelectedIndex = choice["default_index"]

    def ok_clicked(self, sender, args):
        self.cancelled = False
        self.Close()

    def cancel_clicked(self, sender, args):
        self.Close()

    def picked_labels(self):
        """Returns the chosen label per kind of drawing."""
        return dict(
            (kind, combo.SelectedItem or NO_TEMPLATE) for kind, combo in self._combos
        )


def _build_template_choices(doc, view_types):
    """Prepares the contents of the four drop-downs.

    Each list holds the templates of the view kinds Revit lets onto that
    drawing, grouped as Revit groups them — see ``SECTION_LIKE_TEMPLATES``.
    Whether a chosen template really fits is checked again when the view
    is made, with ``IsValidViewTemplate``; a misfit is reported, not
    applied.

    Pre-selected is a template only when its name is pinned in
    ``config``. Otherwise every list opens on "no template": the view
    family type's own default used to pre-select too, and it answered
    the 3D question by itself while the other three stayed empty.

    Returns:
        dict: Per kind of view, ``{"labels": list[str], "by_label":
        dict, "default_index": int, "note": str}``.
    """
    choices = {}
    for kind, label, wanted_types, type_key, configured in TEMPLATE_CHOICES:
        templates = revit_utils.collect_view_templates(doc, wanted_types)
        if not templates:
            templates = revit_utils.collect_view_templates(doc)

        # The view family type's own default template is deliberately
        # not offered: it pre-selected a template for the 3D view while
        # the other three lists opened empty, and a dialog that answers
        # one of four questions by itself is a dialog you stop reading.
        # A name pinned in config still pre-selects.
        default, note = revit_utils.resolve_view_template(doc, None, configured)
        default_name = revit_utils.element_name(default) if default else ""

        by_label = {NO_TEMPLATE: None}
        labels = [NO_TEMPLATE]
        default_index = 0
        for name in sorted(templates):
            entry = name
            if name == default_name:
                entry = "{} ← default".format(name)
                default_index = len(labels)
            by_label[entry] = templates[name]
            labels.append(entry)

        choices[kind] = {
            "label": label,
            "labels": labels,
            "by_label": by_label,
            "default_index": default_index,
            "note": note,
        }
    return choices


def _ask_templates_one_by_one(choices):
    """Fallback for engines the custom window will not build on.

    Returns:
        tuple: ``(labels_by_kind, cancelled)``.
    """
    picked = {}
    for kind, _label, _types, _type_key, _configured in TEMPLATE_CHOICES:
        choice = choices[kind]
        chosen = forms.SelectFromList.show(
            choice["labels"],
            title="View template for: {}".format(choice["label"].lower()),
            button_name="Next",
        )
        if not chosen:
            return {}, True
        picked[kind] = chosen
    return picked, False


def _ask_templates(doc, view_types):
    """Asks which view template goes on each kind of drawing.

    Returns:
        tuple: ``(templates_by_kind, notes, cancelled)``.
    """
    choices = _build_template_choices(doc, view_types)

    try:
        dialog = TemplateDialog(choices)
        dialog.show_dialog()
        if dialog.cancelled:
            return {}, [], True
        picked = dialog.picked_labels()
    except Exception as err:
        # The window is a convenience; the choice is not. If WPF refuses
        # to build it, ask the plain way rather than give up.
        logger.warning("Template window unavailable (%s), asking one by one", err)
        picked, cancelled = _ask_templates_one_by_one(choices)
        if cancelled:
            return {}, [], True

    templates = {}
    notes = []
    for kind, label, _types, _type_key, _configured in TEMPLATE_CHOICES:
        choice = choices[kind]
        template = choice["by_label"].get(picked.get(kind))
        templates[kind] = template
        if choice["note"]:
            notes.append([label, choice["note"]])
        elif template is None:
            notes.append([label, "no template"])
        else:
            notes.append([label, revit_utils.element_name(template)])
    return templates, notes, False


def _find_plan_view(doc, element):
    """Finds the plan the elevation markers and the callout live in."""
    return revit_utils.find_plan_view(
        doc,
        level_id=revit_utils.element_level_id(element),
        active_view=revit.active_view,
    )


def _describe_facing(element):
    """Describes how the instance is turned, in words a plan can confirm.

    The bearing is measured the way a plan is read: 0° is the project
    east (+X), 90° is north (+Y). Comparing that against which way the
    element visibly faces in the plan is what settles whether the model
    and the joiner agree about its front.
    """
    orientation = revit_utils.describe_orientation(element)
    facing = orientation.get("facing")
    if facing is None:
        text = "none"
    else:
        text = "{:.0f}° (x {:+.2f}, y {:+.2f})".format(
            math.degrees(math.atan2(facing[1], facing[0])), facing[0], facing[1]
        )

    mirrored = orientation.get("mirrored")
    if mirrored:
        text += ", mirrored"
    elif mirrored is None:
        text += ", mirrored unknown"
    return text


def _describe_plan_view(view):
    """Names the plan the elevation markers and the callout are made in.

    The callout is made *in* this plan, so everything that can refuse it
    is a property of this view: a crop region that does not reach the
    element, a plan kind that takes no callouts, a dependent view. The
    elevation markers are far less fussy, which is how a run can produce
    every elevation and no callout — and why the report has to say which
    plan it was, rather than leave it to be guessed.
    """
    if view is None:
        return "none"
    kind = revit_utils.view_type_name(view) or "plan"
    extras = []
    try:
        if view.CropBoxActive:
            extras.append("cropped")
    except Exception:
        pass
    try:
        if view.GetPrimaryViewId() != DB.ElementId.InvalidElementId:
            extras.append("dependent")
    except Exception:
        pass
    label = "{} ({})".format(revit_utils.element_name(view) or "unnamed", kind)
    if extras:
        label += ", " + ", ".join(extras)
    return label


def _describe_size(geometry):
    """Describes the element as the tool measured it, in millimetres.

    Args:
        geometry (dict): The result of ``revit_utils.read_element_geometry``.

    Returns:
        str: ``width × depth × height`` along the element's own axes.
    """
    extents = element_views.measure_extents(
        geometry["points"], element_views.view_axes(geometry["frame"])
    )
    sizes = [element_views.feet_to_mm(2.0 * half) for half in extents["half"]]
    return "{:.0f} × {:.0f} × {:.0f} mm (width × depth × height)".format(*sizes)


def _save_report(sections):
    """Writes the report to a text file, so it can be read outside Revit.

    The Output window lives inside Revit. Whoever is fixing a failure
    from outside has to be told what it says, and in the session that
    added this the cause of a missing callout sat in a table cell for
    several rounds while fixes were made around it. A file on disk can
    simply be read.

    Never allowed to break the run: a report that cannot be saved is a
    lesser loss than the views it describes.

    Args:
        sections (list[tuple]): ``(title, columns, rows)`` per table.

    Returns:
        str: Path of the file, or an empty string if it could not be
        written.
    """
    try:
        folder = os.path.join(tempfile.gettempdir(), "JoineryViews")
        if not os.path.isdir(folder):
            os.makedirs(folder)
        report_path = os.path.join(folder, "last_run.txt")
        with io.open(report_path, "w", encoding="utf-8") as handle:
            for title, columns, rows in sections:
                handle.write("## {}\n".format(title))
                handle.write(" | ".join(columns) + "\n")
                for row in rows:
                    handle.write(" | ".join("{}".format(cell) for cell in row) + "\n")
                handle.write("\n")
        return report_path
    except Exception:
        return ""


def _report_result(results, cancelled):
    """Prints the outcome and returns the text for the closing dialog.

    Args:
        results (list[tuple]): ``(element name, result)`` per element.
        cancelled (bool): Whether the user stopped the batch part way.

    Returns:
        str: The closing message.
    """
    created = []
    warnings = []
    failed = []
    removed = []
    log = []
    for object_name, result in results:
        for name, role, _view_id in result.get("created") or []:
            created.append(
                [object_name, name, element_views.ROLE_LABELS.get(role, role or "—")]
            )
        for name, reason in result.get("warnings") or []:
            warnings.append([object_name, name, reason])
        for name, reason in result.get("failed") or []:
            failed.append([object_name, name, reason])
        for name, reason in result.get("removed") or []:
            removed.append([object_name, name, reason])
        for planned, kind, outcome in result.get("log") or []:
            log.append([object_name, planned, kind, outcome])

    if created:
        output.print_md("## Created")
        output.print_table(
            table_data=created, columns=["Element", "View", "What it is"]
        )

    message = "Views created: {} for {} elements".format(len(created), len(results))

    if warnings:
        # The view exists but is not the drawing that was asked for.
        # Staying silent here would read as success, and the difference
        # would be found on the sheet.
        output.print_md("## Created, but check them")
        output.print_table(
            table_data=warnings, columns=["Element", "View", "What is wrong"]
        )
        message += "\nNeed checking: {}".format(len(warnings))

    if failed:
        output.print_md("## Not created")
        output.print_table(table_data=failed, columns=["Element", "View", "Reason"])
        message += "\nNot created: {}".format(len(failed))

    if removed:
        output.print_md("## Removed by Revit")
        output.print_table(
            table_data=removed, columns=["Element", "View", "What happened"]
        )
        message += "\nRemoved by Revit: {}".format(len(removed))

    if log:
        # Last and long on purpose: it is not for reading every time, it
        # is for the time a view is in none of the tables above.
        output.print_md("## Creation log")
        output.print_table(
            table_data=log, columns=["Element", "Planned view", "Kind", "Outcome"]
        )

    if cancelled:
        message += "\nStopped early: the elements already drawn are kept."

    if warnings or failed or removed:
        message += "\nSee the Output window for the details."

    report_path = _save_report(
        [
            ("Created", ["Element", "View", "What it is"], created),
            ("Created, but check them", ["Element", "View", "What is wrong"], warnings),
            ("Not created", ["Element", "View", "Reason"], failed),
            ("Removed by Revit", ["Element", "View", "What happened"], removed),
            ("Creation log", ["Element", "Planned view", "Kind", "Outcome"], log),
        ]
    )
    if report_path:
        output.print_md("_Full report saved to `{}`._".format(report_path))
    return message


def _create_all(doc, plans, options):
    """Creates every planned set inside one transaction.

    One transaction for the whole batch, not one per element. Ninety
    views created by mistake should undo in one step, not ninety; and a
    view Revit refuses does not abort anything — the reason goes into the
    report and the batch carries on.

    Returns:
        tuple: ``(results, cancelled)``.
    """
    results = []
    cancelled = False

    with revit.Transaction(TITLE):
        with forms.ProgressBar(
            title="Creating views: {value} of {max_value}", cancellable=True
        ) as bar:
            for index, plan in enumerate(plans, start=1):
                if bar.cancelled:
                    cancelled = True
                    break
                # The plan view is per element: elements can sit on
                # different levels, and an elevation marker belongs in
                # the plan of the floor its element stands on.
                options["plan_view"] = plan["plan_view"]
                results.append(
                    (
                        plan["name"],
                        revit_utils.create_element_views(doc, plan["entries"], options),
                    )
                )
                bar.update_progress(index, len(plans))

    # Revit settles failures when a transaction is committed, and one way
    # it settles them is deleting the element that caused them. A view the
    # creators handed back can be gone by the time the report is written,
    # so what exists is checked now — after the commit, because before it
    # everything still does.
    for _object_name, result in results:
        kept = []
        for name, role, view_id in result.get("created") or []:
            if doc.GetElement(view_id) is None:
                result.setdefault("removed", []).append(
                    (name, "created, then deleted by Revit when the changes were saved")
                )
            else:
                kept.append((name, role, view_id))
        result["created"] = kept

    # A plan crop measured inside the transaction reads back exactly as it
    # was set. What Revit draws is decided at the commit, when a scope box
    # gets its say — so the callout's crop is measured again now, and that
    # is the number that matches the screen.
    for _object_name, result in results:
        for name, role, view_id in result.get("created") or []:
            if role != element_views.ROLE_PLAN:
                continue
            view = doc.GetElement(view_id)
            if view is None:
                continue
            result.setdefault("log", []).append(
                (
                    name,
                    element_views.KIND_CALLOUT,
                    "after saving: {}".format(
                        revit_utils.describe_plan_crop(doc, view)
                    ),
                )
            )

    return results, cancelled


def main():
    doc = revit.doc

    elements = _select_elements(doc)
    if not elements:
        # A cancelled pick is not an error and needs no dialog.
        return

    usable, skipped = _sort_elements(elements)
    if skipped:
        output.print_md("## Skipped")
        output.print_table(table_data=skipped, columns=["Element", "Reason"])
    if not usable:
        forms.alert(
            "Nothing to draw: the tool works with loadable family "
            "instances — equipment, furniture, doors, generic models.",
            title=TITLE,
        )
        return

    # The templates are asked for first, straight after the selection:
    # they are the one decision the user makes, they are the same for the
    # whole batch, and asking before any reading keeps the tool from
    # working for a while and only then putting up a dialog.
    view_types, missing = _collect_view_types(doc)
    templates, template_notes, cancelled = _ask_templates(doc, view_types)
    if cancelled:
        return

    plans, unplanned, taken_names = _build_plans(doc, usable)
    if unplanned:
        output.print_md("## Cannot be planned")
        output.print_table(table_data=unplanned, columns=["Element", "Reason"])
    if not plans:
        forms.alert(
            "Nothing to draw: none of the selected elements could be "
            "measured. See the Output window for the reasons.",
            title=TITLE,
        )
        return

    total_views = sum(len(plan["entries"]) for plan in plans)
    problems = _describe_problems(missing, plans)

    output.print_md("## Elements")
    output.print_table(
        table_data=[
            [
                plan["name"],
                plan["family"],
                plan["facing"],
                ", ".join(plan["free"]) or "none",
                _describe_plan_view(plan["plan_view"]),
                plan["size"],
            ]
            for plan in plans
        ],
        # Two of these columns are there to be read against the plan on
        # screen. The measured size tells a crop region that came out too
        # large from geometry that was read wrong — without it both look
        # the same. The bearing tells whether the model agrees with the
        # joiner about which side is the front, which is the one question
        # no rule can answer on its own.
        columns=[
            "Element",
            "Family",
            "Faces",
            "Sides drawn",
            "Plan for markers and callout",
            "Measured size",
        ],
    )

    # The families whose front had to be guessed, gathered into one
    # list. The per-element column says it too, but scattered across ten
    # rows it reads as noise; gathered, it is a short job in the family
    # editor that makes the tool right about these for good.
    guessed = sorted(
        set(
            plan["family"]
            for plan in plans
            if plan["front_source"].startswith("facing")
        )
    )
    if guessed:
        output.print_md("## Families with no Front plane")
        output.print_md(
            "Which side of these is the front was taken from the family "
            "axis, which is not a statement about the front. It no longer "
            "decides the elevations — those follow the sides that are "
            "free — but it still aims the 3D view of an element standing "
            "clear of everything. Naming a reference plane `Front` in the "
            "family editor settles that too; the plane has to sit on the "
            "front of the object, not through its middle:"
        )
        for name in guessed:
            output.print_md("- {}".format(name))

    output.print_md("## Operation plan")
    rows = []
    for plan in plans:
        for name, label in element_views.build_plan_rows(plan["entries"]):
            rows.append([plan["name"], name, label])
    output.print_table(table_data=rows, columns=["Element", "View", "What it is"])

    output.print_md("## View templates")
    output.print_table(
        table_data=template_notes, columns=["Drawings", "Template applied"]
    )

    if problems:
        output.print_md("## Will not be created")
        for line in problems:
            output.print_md("- {}".format(line))

    confirmation = "Create {} views for {} elements?".format(total_views, len(plans))
    if problems:
        confirmation = "Some views cannot be created:\n{}\n\n{}".format(
            "\n".join("- " + line for line in problems), confirmation
        )
    if not forms.alert(confirmation, title=TITLE, yes=True, no=True):
        return

    options = dict(view_types)
    options["scale"] = config.ELEMENT_VIEW_SCALE
    options["hidden_categories"] = config.ELEMENT_VIEW_HIDDEN_CATEGORIES
    options["templates"] = templates
    # The names this run planned are taken out again before creating.
    # They went into the set so that the next element would not reuse
    # them, but to the creators a planned name looks like a name already
    # in the document — and every view came out as "Section1_1".
    planned_names = set(
        entry["name"]
        for plan in plans
        for entry in plan["entries"]
        if entry.get("name")
    )
    options["view_names"] = set(taken_names) - planned_names

    results, stopped = _create_all(doc, plans, options)

    message = _report_result(results, stopped)
    output.print_md("## Done")
    output.print_md(message.replace("\n", "\n\n"))
    forms.alert(message, title=TITLE)


if __name__ == "__main__":
    # An exception before the first output leaves the Output window empty
    # — the least informative symptom there is. Catch everything and
    # print it ourselves.
    output.print_md("# " + TITLE)
    try:
        main()
    except CompanyLibError as err:
        # Expected failures (an element without geometry, without a name)
        # are shown as text, without a traceback: the cause is clear.
        output.print_md("## Operation not performed")
        output.print_md(str(err))
        forms.alert(str(err), title=TITLE)
        logger.error("Operation not performed: %s", err)
    except Exception:
        output.print_md("## Execution error")
        output.print_md("```\n" + traceback.format_exc() + "\n```")
        logger.error("Operation aborted:\n%s", traceback.format_exc())
