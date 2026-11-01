# -*- coding: utf-8 -*-
"""Wrappers over the Revit API: transactions, element lookup and filtering.

The module imports ``pyrevit``/``Autodesk.Revit.DB`` and therefore only runs
inside Revit (through the pyRevit engine) — it is not covered by unit tests.
The business rules that can be checked without the Revit API live in
the pure modules of ``company_lib``, such as ``packages`` and ``room_tags``.

Element names are read only through :func:`element_name`, and view types only
through :func:`view_type_name`. Both calls behave differently on different
pyRevit engines, and direct access breaks on one or the other. The extension
has to work both on ``IPY342`` (Revit 2026) and on IronPython 2.7 (the
default engine in the office), so the code stays within the common subset of
Python 2.7 and 3 — see ``tools/check.py``.
"""

from __future__ import absolute_import, division, unicode_literals

import math

from pyrevit import DB
from System import Int64
from System.Collections.Generic import List

from company_lib import element_views, packages, room_tags
from company_lib.exceptions import RevitDataError


def element_name(element):
    """Reads the name of an element on any pyRevit engine.

    ``Element.Name`` is a property declared on the base class, and the way to
    reach it depends on the engine. On elements obtained through
    ``doc.GetElement`` (static type ``Element``) direct access can throw
    ``AttributeError``:

    * IronPython 2.7 — ``Element.Name.GetValue(element)`` works;
    * IronPython 3 and CPython — there ``Element.Name`` is a
      ``getset_descriptor`` with no ``GetValue``, so the descriptor protocol
      ``__get__``.

    The function comes from a version a colleague adapted to the engine of
    their office. The header of this module used to say that the ``GetValue``
    trick was deprecated — true for one engine only, and on the other it
    breaks exactly the other way round.

    Returns:
        str: The element name, or an empty string.
    """
    try:
        return element.Name
    except AttributeError:
        pass

    name_prop = DB.Element.Name
    try:
        return name_prop.GetValue(element)  # IronPython 2.7
    except (AttributeError, TypeError):
        pass
    try:
        return name_prop.__get__(element, DB.Element)  # IronPython 3, CPython
    except (AttributeError, TypeError):
        pass

    # The last resort: the type name is read through a parameter.
    for builtin in (
        DB.BuiltInParameter.ALL_MODEL_TYPE_NAME,
        DB.BuiltInParameter.SYMBOL_NAME_PARAM,
    ):
        param = element.get_Parameter(builtin)
        if param is not None:
            value = param.AsString()
            if value:
                return value
    return ""


def view_type_name(view):
    """Returns the view type name as a bare word: ``Legend``, ``Schedule``.

    It used to be ``str(view.ViewType)``, which is dangerous: the string
    representation of a .NET enum depends on the engine, and on CPython
    through Python.NET it can read as ``ViewType.Legend``. Whether a legend is
    recognised depends on that string — that is, whether another discipline's
    legend ends up on the new sheet.

    Here the name is taken after the last dot, so both forms give the same
    result.

    Returns:
        str: The view type name, or an empty string.
    """
    try:
        text = "{}".format(view.ViewType)
    except Exception:
        return ""
    return text.rsplit(".", 1)[-1]


def _has_value(param):
    """Checks that a parameter exists and holds a non-empty value.

    ``HasValue`` is true for an empty string as well, so strings are checked
    for emptiness on top of that.
    """
    if not param:
        return False
    if not param.HasValue:
        return False
    if param.StorageType == DB.StorageType.String:
        return bool((param.AsString() or "").strip())
    return True


def _param_value_as_string(param):
    """Returns a parameter value as a string whatever its type.

    For a model survey it matters to see the value as it is, so numbers and
    element references are turned into strings rather than dropped.
    """
    if param is None:
        return ""

    storage = param.StorageType
    if storage == DB.StorageType.String:
        return param.AsString() or ""

    # AsValueString gives the value with its units — what the user sees in
    # the properties palette; for an ElementId it returns the name.
    value = param.AsValueString()
    if value:
        return value

    if storage == DB.StorageType.Integer:
        return str(param.AsInteger())
    if storage == DB.StorageType.Double:
        return str(param.AsDouble())
    if storage == DB.StorageType.ElementId:
        return str(param.AsElementId())
    return ""


def _group_by_owner(collector):
    """Lays the elements out by the sheets they are placed on.

    Args:
        collector: A ready ``FilteredElementCollector``.

    Returns:
        dict: ``{sheet ElementId: [elements]}``.
    """
    grouped = {}
    for element in collector:
        owner_id = element.OwnerViewId
        if owner_id is None or owner_id == DB.ElementId.InvalidElementId:
            continue
        grouped.setdefault(owner_id, []).append(element)
    return grouped


def build_sheet_lookups(doc):
    """Collects everything placed on sheets in three passes over the document.

    The key optimisation of the tool. A collector
    ``FilteredElementCollector(doc, sheet.Id)`` used to be created for every
    sheet — bound to a view, and those are noticeably more expensive than
    ordinary ones: Revit works out which elements the view contains. For
    viewports a collector was created for **every view**, that is up to a
    dozen bound collectors per sheet. On a project of 250 sheets that is
    thousands of calls, and the tool thought for minutes before the first
    dialog even appeared.

    Here three ordinary passes over the whole document are made instead, and
    the result is laid out by sheet through ``OwnerViewId``. The number of
    passes stops depending on the number of sheets and views.

    Args:
        doc: The active Revit document.

    Returns:
        dict: ``{"viewports", "schedules", "titleblocks"}`` — each value is
        ``{sheet ElementId: [elements]}``; plus ``"elements"``, the shared
        ``doc.GetElement`` cache.
    """
    viewports = _group_by_owner(
        DB.FilteredElementCollector(doc)
        .OfClass(DB.Viewport)
        .WhereElementIsNotElementType()
    )
    schedules = _group_by_owner(
        DB.FilteredElementCollector(doc)
        .OfClass(DB.ScheduleSheetInstance)
        .WhereElementIsNotElementType()
    )
    titleblocks = _group_by_owner(
        DB.FilteredElementCollector(doc)
        .OfCategory(DB.BuiltInCategory.OST_TitleBlocks)
        .WhereElementIsNotElementType()
    )
    return {
        "viewports": viewports,
        "schedules": schedules,
        "titleblocks": titleblocks,
        # Titleblock types, view templates and schedules are asked for in
        # thousands of calls while there are dozens of unique elements — one
        # shared doc.GetElement cache for all of it.
        "elements": {},
    }


def _cached_element(doc, element_id, cache):
    """Returns an element by its ``ElementId``, remembering the result."""
    if element_id is None or element_id == DB.ElementId.InvalidElementId:
        return None
    if element_id not in cache:
        cache[element_id] = doc.GetElement(element_id)
    return cache[element_id]


def _titleblock_rotation(titleblock):
    """Returns the rotation of a titleblock instance as ``" (rotated 90°)"``.

    A diagnostic for sorting out sheet orientation: if the portrait sheets
    show a rotation and the landscape ones do not, the orientation is set by
    rotating the instance. If nothing is rotated anywhere and the sheet sizes
    still differ, it is the family or an instance parameter, and that is
    where to look.

    Returns:
        str: An empty string when there is no rotation, or it cannot be read.
    """
    try:
        location = titleblock.Location
        rotation = getattr(location, "Rotation", None)
        if not rotation:
            return ""
        return " (rotated {:.0f}°)".format(math.degrees(rotation))
    except Exception:
        # A rotation is not worth bringing the survey down for.
        return ""


def _titleblock_name(doc, sheet, lookups):
    """Returns the titleblock of a sheet as ``Family : Type``.

    The family is given on purpose. It used to return the type name alone,
    and that was misleading while sorting out sheet orientation: the type
    ``A1 Bottom`` looked the same on portrait and on landscape sheets, even
    though a type name can be shared by **different families**. Without the
    family the report cannot tell them apart.

    When a sheet carries several titleblocks, all of them are shown: two
    frames on top of each other are a defect in themselves, worth noticing.

    A sheet without a titleblock is rare but possible (a service sheet, for
    example), so its absence is not treated as an error.
    """
    names = []
    for titleblock in lookups["titleblocks"].get(sheet.Id, []):
        titleblock_type = _cached_element(
            doc, titleblock.GetTypeId(), lookups["elements"]
        )
        if titleblock_type is None:
            continue
        names.append(
            "{} : {}{}".format(
                titleblock_type.FamilyName,
                element_name(titleblock_type),
                _titleblock_rotation(titleblock),
            )
        )

    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return "{} items: {}".format(len(names), "; ".join(names))


def _view_template_name(doc, view, lookups):
    """Returns the name of the template applied to a view, or an empty one."""
    template = _cached_element(doc, view.ViewTemplateId, lookups["elements"])
    if template is None:
        return ""
    return element_name(template)


def _collect_schedule_instances(doc, sheet, lookups):
    """Collects the schedules placed on a sheet.

    ``ViewSheet.GetAllPlacedViews()`` does not return schedules: they are
    placed by a ``ScheduleSheetInstance`` element rather than a ``Viewport``.
    Without collecting them separately the schedules never reached the survey
    at all, and the new sheet of the package was left without them.

    Revision panels inside a titleblock are ``ScheduleSheetInstance`` as
    well, but they belong to the stamp and are created with it, so they are
    excluded.

    Args:
        doc: The active Revit document.
        sheet: The sheet.
        lookups (dict): The result of :func:`build_sheet_lookups`.

    Returns:
        list[dict]: The schedules in the same format as the views.
    """
    schedules = []
    for instance in lookups["schedules"].get(sheet.Id, []):
        if instance.IsTitleblockRevisionSchedule:
            continue
        schedule = _cached_element(doc, instance.ScheduleId, lookups["elements"])
        if schedule is None:
            continue
        schedules.append(
            {
                "name": element_name(schedule),
                "view_type": view_type_name(schedule),
                "template": "",
                "element": schedule,
                # For a ScheduleSheetInstance the point is the top left
                # corner rather than the centre, but placing it again needs
                # exactly that one.
                "viewport_center": instance.Point,
            }
        )
    return schedules


def collect_view_names(doc):
    """Collects the names of every view in the document, templates included.

    A view name is unique within a Revit document, so the set is needed to
    check for clashes before the transaction opens: assigning a taken name
    inside the transaction rolls the whole operation back.

    Args:
        doc: The active Revit document.

    Returns:
        set[str]: The view names already taken.
    """
    names = set()
    collector = (
        DB.FilteredElementCollector(doc).OfClass(DB.View).WhereElementIsNotElementType()
    )
    for view in collector:
        name = (element_name(view) or "").strip()
        if name:
            names.add(name)
    return names


def iter_sheets(doc):
    """Returns every sheet of the document, placeholders included."""
    return (
        DB.FilteredElementCollector(doc)
        .OfClass(DB.ViewSheet)
        .WhereElementIsNotElementType()
    )


def collect_sheet_param_names(doc):
    """Returns the sheet parameter names, taken from the first sheet found.

    Sheets of one project share the same set of parameters, so there is no
    point in reading them from every sheet. Only the **names** are taken:
    values are expensive — ``AsValueString`` formats a number with its units.

    Args:
        doc: The active Revit document.

    Returns:
        list[str]: The parameter names in the order they are walked.
    """
    for sheet in iter_sheets(doc):
        names = []
        for param in sheet.Parameters:
            try:
                names.append(param.Definition.Name)
            except Exception:
                continue
        return names
    return []


def collect_sheet_index(doc, package_param):
    """Cheaply reads only the number, the name and one parameter per sheet.

    The first dialog of the tool shows the list of packages, and one
    parameter is enough for it. The full data (views, viewports, schedules,
    titleblock) is needed later and only for the sheets of the chosen
    package — :func:`enrich_sheets` fetches those.

    The split matters for big projects: in a model where the package is 15
    sheets out of 250, the heavy work is done for 6% of the sheets instead of
    100%.

    Args:
        doc: The active Revit document.
        package_param (str): Name of the package parameter. May be ``None``.

    Returns:
        list[dict]: Sheets of the form ``{"number", "name", "params",
        "views": [], "element"}``. The ``views`` key is empty until enriched.
    """
    sheets_data = []
    for sheet in iter_sheets(doc):
        params = {}
        if package_param:
            param = sheet.LookupParameter(package_param)
            params[package_param] = _param_value_as_string(param)
        sheets_data.append(
            {
                "number": sheet.SheetNumber,
                "name": element_name(sheet),
                "titleblock": "",
                "params": params,
                "views": [],
                "element": sheet,
            }
        )
    return sheets_data


def enrich_sheets(doc, sheets_data, lookups=None, progress=None):
    """Fetches the views, viewports and titleblock for the given sheets.

    Called after the selection: only the sheets that ended up in the package
    are enriched.

    Args:
        doc: The active Revit document.
        sheets_data (list[dict]): Sheets from :func:`collect_sheet_index`.
            Modified in place.
        lookups (dict): The result of :func:`build_sheet_lookups`; built here
            when it is not passed in.
        progress (callable): Called as ``progress(done, total)``.

    Returns:
        list[dict]: The same list, filled in.
    """
    if lookups is None:
        lookups = build_sheet_lookups(doc)

    total = len(sheets_data)
    for index, entry in enumerate(sheets_data, start=1):
        sheet = entry.get("element")
        if sheet is None:
            continue

        centers = {}
        for viewport in lookups["viewports"].get(sheet.Id, []):
            centers[viewport.ViewId] = viewport.GetBoxCenter()

        views = []
        for view_id in sheet.GetAllPlacedViews():
            view = doc.GetElement(view_id)
            if view is None:
                continue
            views.append(
                {
                    "name": element_name(view),
                    "view_type": view_type_name(view),
                    "template": _view_template_name(doc, view, lookups),
                    # The Revit object itself is needed when the package is
                    # created. The rules in company_lib.packages do not read
                    # it — they work with the string fields only.
                    "element": view,
                    # Position of the viewport on the source sheet: the new
                    # viewport goes to the same place, otherwise the layout
                    # of the package falls apart.
                    "viewport_center": centers.get(view_id),
                }
            )

        views.extend(_collect_schedule_instances(doc, sheet, lookups))

        entry["titleblock"] = _titleblock_name(doc, sheet, lookups)
        entry["views"] = sorted(views, key=lambda v: v["name"])

        if progress is not None:
            progress(index, total)

    return sheets_data


def collect_view_template_names(doc):
    """Returns the sorted names of every view template in the project.

    Needed to check in advance whether the target template (``09-FS``, for
    example) exists before anything refers to it.

    Args:
        doc: The active Revit document.

    Returns:
        list[str]: The view template names.
    """
    names = []
    collector = (
        DB.FilteredElementCollector(doc).OfClass(DB.View).WhereElementIsNotElementType()
    )
    for view in collector:
        if view.IsTemplate:
            names.append(element_name(view))
    return sorted(names)


def collect_view_templates(doc, view_types=None):
    """Collects the view templates of the project, keyed by name.

    Filtering by view type is not cosmetic: Revit refuses a floor plan
    template on a section, so offering one would be offering a mistake.
    A project with no template of the right type gets the unfiltered
    list — better a long list than an empty dialog.

    Args:
        doc: Active Revit document.
        view_types (list[str]): Bare view type names to keep, as returned
            by :func:`view_type_name` — ``Section``, ``Elevation``,
            ``Detail``. ``None`` keeps every template.

    Returns:
        dict: ``{name: template view}``.
    """
    wanted = set(view_types or [])
    found = {}
    collector = (
        DB.FilteredElementCollector(doc).OfClass(DB.View).WhereElementIsNotElementType()
    )
    for view in collector:
        if not view.IsTemplate:
            continue
        if wanted and view_type_name(view) not in wanted:
            continue
        name = (element_name(view) or "").strip()
        if name:
            found[name] = view
    return found


def find_view_template(doc, template_name):
    """Finds a view template by name.

    A template is created in Revit by hand — dozens of visibility settings
    that are made by eye. The tool only finds a ready one and reports an
    error when there is none.

    Args:
        doc: The active Revit document.
        template_name (str): Name of the template.

    Returns:
        DB.View: The view template.

    Raises:
        RevitDataError: if no template of that name exists in the project.
    """
    collector = (
        DB.FilteredElementCollector(doc).OfClass(DB.View).WhereElementIsNotElementType()
    )
    for view in collector:
        if view.IsTemplate and element_name(view) == template_name:
            return view
    raise RevitDataError(
        "View template '{}' not found. Create it in the project manually.".format(
            template_name
        )
    )


def collect_sheet_numbers(doc):
    """Collects the numbers of every sheet, placeholders included.

    A sheet number is unique within a Revit document, and placeholder sheets
    take numbers on the same footing as ordinary ones, even though they carry
    no titleblock.

    Args:
        doc: The active Revit document.

    Returns:
        set[str]: The sheet numbers already taken.
    """
    numbers = set()
    collector = (
        DB.FilteredElementCollector(doc)
        .OfClass(DB.ViewSheet)
        .WhereElementIsNotElementType()
    )
    for sheet in collector:
        number = (sheet.SheetNumber or "").strip()
        if number:
            numbers.add(number)
    return numbers


def _assign_sheet_number(sheet, desired_number, taken_numbers):
    """Gives a sheet its number, working around clashes.

    ``ViewSheet.Create`` gives the new sheet an automatic number, and that
    number can match the wanted number of the next sheet in the same
    operation. Placeholder sheets can hold numbers too. So the number is
    assigned with a check, and on a clash it gets a suffix.

    Args:
        sheet: The created sheet.
        desired_number (str): The wanted number.
        taken_numbers (set[str]): Numbers already taken; added to.

    Returns:
        str: The number actually assigned.
    """
    # The automatic number of the new sheet is released: otherwise it stays
    # taken and gets in the way of the next sheet of the same operation.
    taken_numbers.discard((sheet.SheetNumber or "").strip())

    number = packages.make_unique(desired_number, taken_numbers)
    sheet.SheetNumber = number
    taken_numbers.add(number)
    return number


def _find_titleblock_type_id(sheet, lookups):
    """Returns the ElementId of the source sheet's titleblock type.

    The new sheet must get the same titleblock as the source one: the sheet
    size and the frame depend on it.
    """
    for titleblock in lookups["titleblocks"].get(sheet.Id, []):
        return titleblock.GetTypeId()
    return DB.ElementId.InvalidElementId


#: Built-in sheet parameters that must not be copied from the source sheet.
#: The number and the name are set separately: copying the number overwrites
#: the unique number already assigned with the source sheet's value, and
#: Revit rejects the operation with "sheet number already in use".
_PROTECTED_SHEET_PARAMS = [
    DB.BuiltInParameter.SHEET_NUMBER,
    DB.BuiltInParameter.SHEET_NAME,
]


def _builtin_id(param):
    """Returns the BuiltInParameter of a parameter, ``None`` for shared ones."""
    definition = param.Definition
    if isinstance(definition, DB.InternalDefinition):
        return definition.BuiltInParameter
    return None


def _param_raw_value(param):
    """Returns the parameter value in its own type.

    Unlike :func:`_param_value_as_string`, the value is not turned into a
    string: it is about to be written into a parameter of the same kind, and
    ``Set`` takes the original type.

    Returns:
        The value, or ``None`` if the parameter is empty or the type unknown.
    """
    if not _has_value(param):
        return None

    storage = param.StorageType
    if storage == DB.StorageType.String:
        return param.AsString()
    if storage == DB.StorageType.Integer:
        return param.AsInteger()
    if storage == DB.StorageType.Double:
        return param.AsDouble()
    if storage == DB.StorageType.ElementId:
        return param.AsElementId()
    return None


def _copy_parameters(source, target, skip_params=None, skip_builtins=None):
    """Copies the filled instance parameters from one element onto another.

    Parameters of **all** storage types are copied, not only strings. The
    earlier version handled strings only, and because of that everything set
    by a checkbox or a choice was lost on the new sheets — in particular the
    titleblock orientation parameter ``landscape/portrait``. New sheets came
    out landscape where the source ones were portrait.

    Args:
        source: The source element.
        target: The target element.
        skip_params (list[str]): Names of parameters that are not copied.
        skip_builtins (list): ``BuiltInParameter`` values that are not
            copied. Given exactly this way rather than by name: names are
            localised and do not match the English ones in a Russian Revit.

    Returns:
        int: The number of parameters copied.
    """
    copied = 0
    for param in source.Parameters:
        if param.IsReadOnly:
            continue
        if _builtin_id(param) in (skip_builtins or []):
            continue
        try:
            name = param.Definition.Name
        except Exception:
            continue
        if name in (skip_params or []):
            continue

        value = _param_raw_value(param)
        if value is None:
            continue

        target_param = target.LookupParameter(name)
        if target_param is None or target_param.IsReadOnly:
            continue
        if target_param.StorageType != param.StorageType:
            # Parameters of the same name but different types are not our
            # case, but writing blindly is not allowed either.
            continue
        try:
            target_param.Set(value)
            copied += 1
        except Exception:
            # A parameter can be unwritable for reasons IsReadOnly does not
            # reflect (worksets, links). It is skipped: that is no reason to
            # abort the whole operation.
            continue
    return copied


def _copy_sheet_parameters(source_sheet, new_sheet, skip_params):
    """Copies the filled parameters of the source sheet onto the new one.

    The number and the name are excluded explicitly by ``BuiltInParameter``:
    copying the number overwrites the unique number already assigned with the
    source sheet's value, and Revit rejects the operation.

    Args:
        source_sheet: The source sheet.
        new_sheet: The created sheet.
        skip_params (list[str]): Additional parameter names that are not
            copied.

    Returns:
        int: The number of parameters copied.
    """
    return _copy_parameters(
        source_sheet,
        new_sheet,
        skip_params=skip_params,
        skip_builtins=_PROTECTED_SHEET_PARAMS,
    )


def _apply_view_name(new_view, desired_name, taken_view_names):
    """Gives the view a name, working around clashes.

    The plan has checked the names already, but between building the plan and
    the transaction another tool may have taken the name, and ``Duplicate``
    itself gives a copy a name like ``GA - Level 01 copy 1``. Revit rejects
    an already taken name with an exception, and that rolls the whole
    transaction back — so the name is chosen with a check, like the number.

    Args:
        new_view: The created view.
        desired_name (str): The wanted name.
        taken_view_names (set[str]): Names already taken; added to.

    Returns:
        str: The name actually given.
    """
    taken_view_names.discard((new_view.Name or "").strip())

    name = packages.make_unique(desired_name, taken_view_names)
    new_view.Name = name
    taken_view_names.add(name)
    return name


def _place_view(doc, new_sheet, view_id, center):
    """Places a view on a sheet with a viewport.

    Returns:
        str: An empty string on success, or the reason for the refusal.
    """
    if not DB.Viewport.CanAddViewToSheet(doc, new_sheet.Id, view_id):
        return "view cannot be placed on a sheet"
    try:
        DB.Viewport.Create(doc, new_sheet.Id, view_id, center)
    except Exception as err:
        return "could not place: {}".format(err)
    return ""


def _place_schedule(doc, new_sheet, schedule, point):
    """Places a schedule on a sheet.

    A schedule is placed by a ``ScheduleSheetInstance`` rather than a
    ``Viewport``, and one and the same element is allowed on many sheets —
    it does not need duplicating.

    Returns:
        str: An empty string on success, or the reason for the refusal.
    """
    try:
        DB.ScheduleSheetInstance.Create(doc, new_sheet.Id, schedule.Id, point)
    except Exception as err:
        return "could not place schedule: {}".format(err)
    return ""


def _create_duplicated_view(doc, new_sheet, planned_view, context):
    """Duplicates a view, renames it, applies the template and places it.

    Returns:
        str: An empty string on success, or the reason for the refusal.
    """
    source_view = planned_view.get("element")
    try:
        new_view_id = source_view.Duplicate(DB.ViewDuplicateOption.WithDetailing)
    except Exception as err:
        return "could not duplicate: {}".format(err)

    new_view = doc.GetElement(new_view_id)
    if new_view is None:
        return "duplicated view not found in the model"

    try:
        _apply_view_name(new_view, planned_view["new_name"], context["view_names"])
    except Exception as err:
        # The name is not critical to the view's existence: a sheet with a
        # properly formatted but badly named view beats rolling the whole
        # operation back. The copy keeps the automatic Revit name.
        context["failed"].append(
            {
                "view": planned_view.get("source_name", ""),
                "reason": "name not assigned: {}".format(err),
            }
        )

    view_template = context.get("view_template")
    if view_template is not None:
        try:
            new_view.ViewTemplateId = view_template.Id
        except Exception as err:
            context["failed"].append(
                {
                    "view": new_view.Name,
                    "reason": "view template not applied: {}".format(err),
                }
            )

    # The viewport goes where the source one stood: the centre of the sheet
    # would upset the package layout. When the source position is unknown,
    # the centre remains — the view will not be lost.
    center = planned_view.get("viewport_center") or _sheet_center(new_sheet)
    return _place_view(doc, new_sheet, new_view_id, center)


def _match_titleblock(doc, source_sheet, new_sheet, lookups):
    """Makes the titleblock of the new sheet resemble the source one.

    ``ViewSheet.Create`` takes only the titleblock **type** and places a new
    instance with default parameter values. In the office family the sheet
    orientation is set by the instance parameter ``landscape/portrait``, and
    by default it is landscape — which is why new sheets came out horizontal
    where the source ones were vertical.

    The instance parameters are transferred rather than the element copied.
    Copying the element with ``ElementTransformUtils.CopyElements`` was tried
    and did not fix the orientation, while it did add the risk of two frames
    on one sheet. Transferring the parameters is simpler and reversible.

    Args:
        doc: The active Revit document.
        source_sheet: The source sheet.
        new_sheet: The created sheet.
        lookups (dict): The result of :func:`build_sheet_lookups`.

    Returns:
        str: An empty string on success, or the reason for the refusal.
    """
    source_blocks = lookups["titleblocks"].get(source_sheet.Id, [])
    if not source_blocks:
        # A sheet without a titleblock is rare but allowed.
        return ""

    new_blocks = list(
        DB.FilteredElementCollector(doc, new_sheet.Id)
        .OfCategory(DB.BuiltInCategory.OST_TitleBlocks)
        .WhereElementIsNotElementType()
    )
    if not new_blocks:
        return "new sheet has no title block to match"

    # The number and the name are protected here too: some titleblock
    # families print them through their own instance parameters, and writing
    # such a parameter changes the number of the sheet itself.
    _copy_parameters(
        source_blocks[0], new_blocks[0], skip_builtins=_PROTECTED_SHEET_PARAMS
    )
    return ""


def _create_package_sheet(doc, planned, context):
    """Creates one sheet of the package with everything on it.

    Returns:
        bool: ``True`` when the sheet was created.
    """
    source_sheet = planned.get("element")

    try:
        titleblock_id = _find_titleblock_type_id(source_sheet, context["lookups"])
        new_sheet = DB.ViewSheet.Create(doc, titleblock_id)
    except Exception as err:
        context["failed"].append(
            {
                "view": planned.get("new_number", ""),
                "reason": "sheet not created: {}".format(err),
            }
        )
        return False

    # Copying first, the number and the name afterwards. The order matters:
    # copying parameters can touch the sheet number — directly, or through a
    # parameter that affects where its number has to be unique. If the
    # number were assigned earlier, such an edit would spoil it and Revit
    # would reject the operation on commit with "sheet number already in
    # use". Assigning the number last covers everything that could move it.
    try:
        _copy_sheet_parameters(source_sheet, new_sheet, context["skip_params"])
    except Exception as err:
        # Individual parameters are skipped by the function itself; only a
        # refusal on the walk itself lands here. A sheet missing some
        # metadata beats rolling the whole package back.
        context["failed"].append(
            {
                "view": planned.get("new_number", ""),
                "reason": "metadata copied only partially: {}".format(err),
            }
        )

    # The sheet orientation is set by an instance parameter of the
    # titleblock, so its parameters are copied from the source sheet.
    reason = _match_titleblock(doc, source_sheet, new_sheet, context["lookups"])
    if reason:
        context["failed"].append(
            {"view": planned.get("new_number", ""), "reason": reason}
        )

    package_param = context.get("package_param")
    target_package = context.get("target")
    if package_param and target_package:
        package_value = new_sheet.LookupParameter(package_param)
        if package_value is not None and not package_value.IsReadOnly:
            try:
                package_value.Set(target_package)
            except Exception as err:
                context["failed"].append(
                    {
                        "view": planned.get("new_number", ""),
                        "reason": "package value not set: {}".format(err),
                    }
                )

    try:
        actual_number = _assign_sheet_number(
            new_sheet, planned["new_number"], context["numbers"]
        )
    except Exception as err:
        # The number can be rejected by project rules or by forbidden
        # characters. The sheet exists already — it keeps the Revit number.
        actual_number = (new_sheet.SheetNumber or "").strip()
        context["failed"].append(
            {
                "view": planned["new_number"],
                "reason": "number not assigned, sheet created as '{}': {}".format(
                    actual_number, err
                ),
            }
        )
    else:
        if actual_number != planned["new_number"]:
            context["renumbered"].append(
                {"planned": planned["new_number"], "actual": actual_number}
            )

    try:
        new_sheet.Name = planned["new_name"]
    except Exception as err:
        # A sheet name need not be unique, but the parameter can be held by
        # project rules. The sheet exists already — we report and carry on.
        context["failed"].append(
            {
                "view": actual_number,
                "reason": "sheet name not assigned: {}".format(err),
            }
        )

    for planned_view in planned.get("views", []):
        element = planned_view.get("element")
        if element is None:
            continue

        action = planned_view.get("action", packages.ACTION_DUPLICATE)
        center = planned_view.get("viewport_center")

        if action == packages.ACTION_PLACE:
            point = center or _sheet_center(new_sheet)
            # The type comes from the plan rather than from the object: it is
            # the same string the user saw in the preview.
            if planned_view.get("view_type") == "Schedule":
                reason = _place_schedule(doc, new_sheet, element, point)
            else:
                reason = _place_view(doc, new_sheet, element.Id, point)
        else:
            reason = _create_duplicated_view(doc, new_sheet, planned_view, context)

        if reason:
            context["failed"].append(
                {"view": planned_view.get("source_name", ""), "reason": reason}
            )
        elif action == packages.ACTION_PLACE:
            context["placed"] += 1
        else:
            context["views"] += 1

    return True


def create_package_sheets(doc, plan, options):
    """Creates the sheets and views of the target package from the plan.

    Called inside an already open transaction. A single view or sheet that
    could not be created does not abort the operation: the reason goes into
    ``failed`` and is shown to the user. Aborting everything over one view is
    worse — the user has confirmed the plan and is waiting for the result,
    and a rollback returns them to an empty place with no explanation.

    The order for each sheet: create the sheet → transfer the metadata →
    duplicate the views → apply the template → place them on the sheet.
    Legends and schedules are not duplicated: the same element goes onto the
    new sheet.

    Args:
        doc: The active Revit document.
        plan (dict): The plan from ``company_lib.packages.plan_package``.
        options (dict): Options for the operation:
            ``package_param`` — name of the package parameter;
            ``target`` — value of that parameter on the new sheets;
            ``view_template`` — the view template object (may be ``None``).

    Returns:
        dict: A result of the form ``{"sheets": int, "views": int,
        "placed": int, "failed": list, "renumbered": list}``. ``renumbered``
        holds the sheets that had to take a suffixed number after a clash.
    """
    opts = options or {}
    package_param = opts.get("package_param")

    context = {
        "package_param": package_param,
        "target": opts.get("target"),
        "view_template": opts.get("view_template"),
        # The number and the name are set directly, the package value
        # separately; they must not be copied from the source sheet.
        "skip_params": [package_param] if package_param else [],
        # Numbers and names are read from the document right before
        # creation: the plan was built earlier and knows nothing about
        # placeholder sheets or elements added by other tools.
        "numbers": collect_sheet_numbers(doc),
        "view_names": collect_view_names(doc),
        # The lookups are needed for the titleblocks of the source sheets.
        # The script built them while collecting the data — we reuse them
        # instead of building them again.
        "lookups": opts.get("lookups") or build_sheet_lookups(doc),
        "views": 0,
        "placed": 0,
        "failed": [],
        "renumbered": [],
    }

    created_sheets = 0
    for planned in plan.get("sheets", []):
        if planned.get("element") is None:
            continue
        if _create_package_sheet(doc, planned, context):
            created_sheets += 1

    return {
        "sheets": created_sheets,
        "views": context["views"],
        "placed": context["placed"],
        "failed": context["failed"],
        "renumbered": context["renumbered"],
    }


def _sheet_center(sheet):
    """Returns the centre point of a sheet for placing a viewport."""
    outline = sheet.Outline
    return DB.XYZ(
        (outline.Min.U + outline.Max.U) / 2.0,
        (outline.Min.V + outline.Max.V) / 2.0,
        0.0,
    )


# _find_viewport_center was removed: it created a sheet-bound collector for
# EVERY view and walked all the viewports of the sheet again. The centres now
# come from the build_sheet_lookups map, one dictionary per sheet — see
# enrich_sheets.


# --- Views for a single element ----------------------------------------
#
# Everything below serves the "Element Views" button. The decisions —
# where each view looks from, how large its crop is, what it is called —
# are made in ``company_lib.element_views`` on plain tuples; here they are
# only carried out.


def _xyz_tuple(point):
    """Turns a Revit ``XYZ`` into a plain tuple for the planning layer."""
    return (point.X, point.Y, point.Z)


def _to_xyz(values):
    """Turns a plain tuple back into a Revit ``XYZ``."""
    return DB.XYZ(values[0], values[1], values[2])


def _instance_direction(element, name):
    """Reads ``FacingOrientation`` or ``HandOrientation`` if there is one.

    Returns:
        tuple: The direction, or ``None`` when the element has no such
        property or it comes back as nothing usable.
    """
    try:
        vector = getattr(element, name, None)
    except Exception:
        return None
    if vector is None:
        return None
    try:
        values = _xyz_tuple(vector)
    except AttributeError:
        return None
    if abs(values[0]) < 1e-9 and abs(values[1]) < 1e-9 and abs(values[2]) < 1e-9:
        return None
    return values


def _probe_solid(probe):
    """Builds the box a planned probe describes."""
    across, outward, up = [_to_xyz(vector) for vector in probe["axes"]]
    half_across, half_out, half_up = probe["half"]

    base = _to_xyz(probe["center"]).Subtract(outward.Multiply(half_out))
    corners = [
        base.Add(across.Multiply(-half_across)).Add(up.Multiply(-half_up)),
        base.Add(across.Multiply(half_across)).Add(up.Multiply(-half_up)),
        base.Add(across.Multiply(half_across)).Add(up.Multiply(half_up)),
        base.Add(across.Multiply(-half_across)).Add(up.Multiply(half_up)),
    ]

    loop = DB.CurveLoop()
    for index in range(4):
        loop.Append(DB.Line.CreateBound(corners[index], corners[(index + 1) % 4]))

    loops = List[DB.CurveLoop]()
    loops.Add(loop)
    return DB.GeometryCreationUtilities.CreateExtrusionGeometry(
        loops, outward, 2.0 * half_out
    )


def _neighbours_of(doc, element, points, reach):
    """Ids of the elements near enough to block a side of this one.

    A cheap bounding-box pass first, because the solid test that follows
    is an expensive filter and there is no sense running it against a
    whole model. What comes back is a short list of candidates — the
    wall behind, the cupboard alongside — and the slow question is then
    asked only of them.
    """
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    zs = [point[2] for point in points]

    outline = DB.Outline(
        DB.XYZ(min(xs) - reach, min(ys) - reach, min(zs) - reach),
        DB.XYZ(max(xs) + reach, max(ys) + reach, max(zs) + reach),
    )

    found = List[DB.ElementId]()
    collector = (
        DB.FilteredElementCollector(doc)
        .WhereElementIsNotElementType()
        .WherePasses(DB.BoundingBoxIntersectsFilter(outline))
    )
    for element_id in collector.ToElementIds():
        if element_id != element.Id:
            found.Add(element_id)
    return found


def probe_sides(doc, element, points, probes, reach):
    """Asks what adjoins each side of an element.

    Args:
        doc: Active Revit document.
        element: The element being drawn.
        points (list[tuple]): Corner points of its geometry.
        probes (dict): The plan from ``element_views.plan_side_probes``.
        reach (float): How far out neighbours are looked for.

    Returns:
        dict: ``{side: [bool, ...]}`` — whether each strip of each side
        touched something. Empty when nothing could be measured, which
        the planning layer reads as "draw every side".
    """
    try:
        candidates = _neighbours_of(doc, element, points, reach)
    except Exception:
        return {}
    if not candidates:
        # Nothing anywhere near: every side is free, and the twelve
        # expensive tests below would all say so.
        return dict((side, [False]) for side in probes)

    hits = {}
    for side, side_probes in probes.items():
        results = []
        for probe in side_probes:
            try:
                solid = _probe_solid(probe)
                found = (
                    DB.FilteredElementCollector(doc, candidates)
                    .WherePasses(DB.ElementIntersectsSolidFilter(solid))
                    .FirstElementId()
                )
                results.append(found != DB.ElementId.InvalidElementId)
            except Exception:
                # A probe that cannot be built or run says nothing, and
                # saying nothing has to mean "not blocked": a drawing
                # lost to a failed measurement is worse than one too
                # many.
                results.append(False)
        hits[side] = results
    return hits


def read_family_reference_planes(doc, family):
    """Reads where a family puts its ``Front`` and ``Back`` planes.

    The office names reference planes in the family editor — ``Front``,
    ``Back``, ``Left``, ``Right`` — and those names are the only thing in
    the model that says which side of a piece of joinery is its face.
    The instance cannot be asked: reference planes live in the family
    document, so the family is opened to read them.

    Only the **position** is read, not the normal. A plane's normal
    points wherever it happened to be drawn from; "the Front plane sits
    300 mm this side of the middle" is a fact about the object.

    Planes that are not square to the family Y axis are ignored: a plane
    named ``Front`` running front to back says nothing about which side
    the front is on, and reading it would be worse than reading nothing.

    Args:
        doc: Active Revit document.
        family: The ``Family`` to open.

    Returns:
        dict: ``{"front": float|None, "back": float|None, "note": str}``.
        The offsets are along the family Y axis, in internal units;
        ``note`` says why there is nothing when there is nothing.
    """
    result = {"front": None, "back": None, "note": ""}
    if family is None:
        result["note"] = "no family"
        return result

    try:
        if family.IsInPlace:
            # An in-place family has no document to open.
            result["note"] = "in-place family"
            return result
    except AttributeError:
        pass

    try:
        family_doc = doc.EditFamily(family)
    except Exception as err:
        result["note"] = "could not be opened: {}".format(err)
        return result

    try:
        collector = DB.FilteredElementCollector(family_doc).OfClass(DB.ReferencePlane)
        for plane in collector:
            name = (element_name(plane) or "").strip().lower()
            if name not in (
                element_views.FRONT_PLANE_NAME,
                element_views.BACK_PLANE_NAME,
            ):
                continue
            try:
                normal = plane.Normal
                if abs(normal.Y) < 0.99:
                    continue
                result[name] = plane.BubbleEnd.Y
            except Exception:
                continue
        if result["front"] is None and result["back"] is None:
            result["note"] = "no plane named Front or Back"
    except Exception as err:
        result["note"] = "could not be read: {}".format(err)
    finally:
        try:
            family_doc.Close(False)
        except Exception:
            # A family that will not close is not worth failing over:
            # Revit keeps it in memory and the run carries on.
            pass

    return result


def describe_orientation(element):
    """Reads how an instance is turned, for the report.

    Which way an element faces has cost this tool three wrong guesses,
    each of which looked right until it met the model. The numbers behind
    the guess belong in the report: with them, "the front elevation shows
    the back" turns from a symptom into a row that says which family it
    is, where the instance points and whether it is mirrored.

    Args:
        element: The Revit element, normally a ``FamilyInstance``.

    Returns:
        dict: ``{"facing": tuple|None, "hand": tuple|None,
        "mirrored": bool|None}``, in model coordinates.
    """
    mirrored = None
    try:
        value = getattr(element, "Mirrored", None)
        if value is not None:
            mirrored = bool(value)
    except Exception:
        mirrored = None

    return {
        "facing": _instance_direction(element, "FacingOrientation"),
        "hand": _instance_direction(element, "HandOrientation"),
        "mirrored": mirrored,
    }


def _element_frame(element):
    """Reads the element's own axes: hand, facing and up.

    ``FacingOrientation`` first, and this is the correction of a mistake
    that reached the model. The docstring here used to argue for
    ``GetTransform`` instead, on the grounds that the transform is what
    Revit places the family with. It is — but its Y is the family's Y,
    not the direction the instance faces, and for a **mirrored** instance
    those are opposite. Four elements out of ten in a real run came out
    drawn from behind, and half a row of identical joinery units is
    mirrored by definition.

    ``FacingOrientation`` is Revit's own answer to "which way does this
    thing face", flips included, so it is the one to ask. The transform
    stays as the fallback for elements that carry no such property, and
    as the source of the origin.

    Returns:
        dict: ``{"origin": tuple, "x": tuple, "y": tuple, "z": tuple}``.
        The project axes if the element carries neither.
    """
    try:
        transform = element.GetTransform()
    except AttributeError:
        transform = None

    frame = {
        "origin": (0.0, 0.0, 0.0),
        "x": (1.0, 0.0, 0.0),
        "y": (0.0, 1.0, 0.0),
        "z": (0.0, 0.0, 1.0),
    }
    if transform is not None:
        frame["origin"] = _xyz_tuple(transform.Origin)
        frame["x"] = _xyz_tuple(transform.BasisX)
        frame["y"] = _xyz_tuple(transform.BasisY)
        frame["z"] = _xyz_tuple(transform.BasisZ)

    # The family's own Y, kept apart from the facing on purpose: the
    # reference planes are written in family coordinates, so comparing
    # them against the geometry needs the axis the family was drawn on,
    # not the direction Revit says the instance faces.
    frame["transform_y"] = frame["y"]

    facing = _instance_direction(element, "FacingOrientation")
    if facing is not None:
        frame["y"] = facing
    hand = _instance_direction(element, "HandOrientation")
    if hand is not None:
        frame["x"] = hand

    return frame


def _box_corners(box):
    """Returns the eight corners of a ``BoundingBoxXYZ``, in its own axes."""
    low = box.Min
    high = box.Max
    corners = []
    for x in (low.X, high.X):
        for y in (low.Y, high.Y):
            for z in (low.Z, high.Z):
                corners.append(DB.XYZ(x, y, z))
    return corners


#: How deep to follow nested families when reading geometry. Deep enough
#: for the office's families, shallow enough that a family that somehow
#: refers to itself cannot hang Revit.
_GEOMETRY_DEPTH_LIMIT = 4


def _collect_geometry_points(geometry, transform, points, depth=0):
    """Collects the corner points of the element geometry, in model space.

    The points come from bounding boxes of the individual solids rather
    than from one box around the whole element: a box per solid is taken
    in the coordinate system of the *family*, so a rotated instance gets
    a crop region as tight as an upright one. One box around the element
    in project axes would be up to half again too large for anything
    standing at an angle.
    """
    if geometry is None or depth > _GEOMETRY_DEPTH_LIMIT:
        return

    for item in geometry:
        if isinstance(item, DB.GeometryInstance):
            # Symbol geometry is the family's own, untransformed; the
            # instance transform puts it where the element stands.
            # ``Multiply`` applies the argument first, so nested families
            # accumulate correctly.
            _collect_geometry_points(
                item.GetSymbolGeometry(),
                transform.Multiply(item.Transform),
                points,
                depth + 1,
            )
        elif isinstance(item, DB.Solid):
            # Sketch-only geometry produces empty solids; they carry no
            # extent and would drag the crop region towards the origin.
            if item.Volume <= 0:
                continue
            box = item.GetBoundingBox()
            if box is None:
                continue
            for corner in _box_corners(box):
                points.append(
                    _xyz_tuple(transform.OfPoint(box.Transform.OfPoint(corner)))
                )
        elif isinstance(item, DB.Mesh):
            for vertex in item.Vertices:
                points.append(_xyz_tuple(transform.OfPoint(vertex)))


def read_element_geometry(element):
    """Reads what the planning layer needs to fit views around an element.

    Args:
        element: The Revit element, normally a ``FamilyInstance``.

    Returns:
        dict: ``{"frame": dict, "points": list[tuple]}`` — the element's
        own axes and the corner points of its geometry, both in model
        coordinates and in internal units.

    Raises:
        RevitDataError: if the element has no geometry at all.
    """
    options = DB.Options()
    options.DetailLevel = DB.ViewDetailLevel.Medium
    options.ComputeReferences = False
    options.IncludeNonVisibleObjects = False

    points = []
    try:
        geometry = element.get_Geometry(options)
    except Exception:
        geometry = None
    _collect_geometry_points(geometry, DB.Transform.Identity, points)

    if not points:
        # Families that draw themselves with lines only, and anything
        # else the geometry walk cannot read, still have a bounding box.
        # It is coarser, but a coarse view beats no view.
        box = element.get_BoundingBox(None)
        if box is None:
            raise RevitDataError(
                "Could not read the geometry of the element: there is "
                "nothing to fit views around."
            )
        for corner in _box_corners(box):
            points.append(_xyz_tuple(box.Transform.OfPoint(corner)))

    return {"frame": _element_frame(element), "points": points}


def _view_family_name(view_family_type):
    """Returns the view family as a bare word: ``Section``, ``Detail``.

    Same trap as :func:`view_type_name`: the string form of a .NET enum
    depends on the engine and can come out as ``ViewFamily.Section``.
    """
    try:
        text = "{}".format(view_family_type.ViewFamily)
    except Exception:
        return ""
    return text.rsplit(".", 1)[-1]


def find_view_family_type(doc, family, preferred_name=None):
    """Finds a view family type to create views with.

    Args:
        doc: Active Revit document.
        family (str): View family as a bare word — ``Section``,
            ``Elevation``, ``Detail``.
        preferred_name (str): Name of the office's own type. When it is
            not found, the first type of the right family is used: a
            project always has one, and having the tool refuse to run
            over a type name is worse than drawing with the default.

    Returns:
        DB.ViewFamilyType: The type, or ``None`` if the project has none
        of that family at all.
    """
    fallback = None
    for view_type in DB.FilteredElementCollector(doc).OfClass(DB.ViewFamilyType):
        if _view_family_name(view_type) != family:
            continue
        if preferred_name and element_name(view_type) == preferred_name:
            return view_type
        if fallback is None:
            fallback = view_type
    return fallback


def element_level_id(element):
    """Returns the level the element belongs to, or ``None``."""
    try:
        level_id = element.LevelId
    except AttributeError:
        return None
    if level_id is None or level_id == DB.ElementId.InvalidElementId:
        return None
    return level_id


def find_plan_view(doc, level_id=None, active_view=None):
    """Finds the plan view to host the elevation marker and the callout.

    Both need a plan: an elevation is created from a marker placed in
    one, and a callout is always a callout *of* something. Which plan is
    decided by ``element_views.plan_view_rank``; this function only reads
    the facts the rule needs off each view.

    Area plans are candidates like any other plan. They were excluded for
    a while on an unchecked claim that Revit makes no callout in them —
    it does, and the office draws callouts there.

    Args:
        doc: Active Revit document.
        level_id: Level of the element, used to prefer a plan of the
            floor the element actually stands on.
        active_view: The current view, if any.

    Returns:
        DB.ViewPlan: The plan view, or ``None`` if the project has none
        of a usable kind.
    """
    active_id = None
    if active_view is not None:
        try:
            active_id = active_view.Id
        except Exception:
            active_id = None

    best = None
    best_rank = None
    collector = (
        DB.FilteredElementCollector(doc)
        .OfClass(DB.ViewPlan)
        .WhereElementIsNotElementType()
    )
    for view in collector:
        if view.IsTemplate:
            continue

        level = view.GenLevel
        same_level = level_id is None or (level is not None and level.Id == level_id)
        try:
            dependent = view.GetPrimaryViewId() != DB.ElementId.InvalidElementId
        except Exception:
            dependent = False

        rank = element_views.plan_view_rank(
            view_type_name(view),
            same_level,
            dependent,
            active=active_id is not None and view.Id == active_id,
        )
        if rank is None:
            continue
        if best_rank is None or rank < best_rank:
            best = view
            best_rank = rank
    return best


def _apply_view_scale(view, scale):
    """Sets the view scale, quietly leaving views that refuse it alone.

    A view whose template pins the scale rejects the assignment. That is
    not a reason to lose the view — the scale is a comfort, the view is
    the result.
    """
    if not scale:
        return
    try:
        if view.Scale != scale:
            view.Scale = scale
    except Exception:
        return


def _set_param_value(element, builtin, value):
    """Sets a built-in parameter when the element has it and allows it."""
    try:
        param = element.get_Parameter(builtin)
    except Exception:
        return
    if param is None or param.IsReadOnly:
        return
    try:
        param.Set(value)
    except Exception:
        # A parameter driven by a view template refuses to be set. The
        # view is still usable, so this is not worth an error.
        return


def _fit_crop_box(view, entry):
    """Crops the view to the planned region.

    Every view the tool creates goes through here, sections included.
    Handing a section box to ``CreateSection`` sets the crop *region* but
    does not guarantee the crop is switched **on**, and a section with
    the crop off is not a drawing of the element: it runs the full width
    of the model out to the far clip, picking up the levels and the marks
    of every other section it crosses on the way.

    The region is handed over as its eight corners and projected into the
    view's own crop transform, so this works for any view Revit gives us
    without assuming which way its axes point.
    """
    box = view.CropBox
    inverse = box.Transform.Inverse

    xs = []
    ys = []
    zs = []
    for corner in entry.get("corners") or []:
        point = inverse.OfPoint(_to_xyz(corner))
        xs.append(point.X)
        ys.append(point.Y)
        zs.append(point.Z)
    if not xs:
        return

    box.Min = DB.XYZ(min(xs), min(ys), min(zs))
    box.Max = DB.XYZ(max(xs), max(ys), max(zs))
    view.CropBox = box
    view.CropBoxActive = True
    view.CropBoxVisible = False

    # Cropping the model is only half of it. Annotations are not bound by
    # the model crop, and the ones that reach across a project are
    # exactly the ones that turn up in a view of a cupboard: level lines
    # with their heads, grid bubbles, the section marks of every other
    # section that crosses this one. They set the visible size of the
    # view and the size of its viewport on the sheet, so with the
    # annotation crop off the drawing comes out the width of the
    # building while its model crop is tight around the element.
    #
    # Revit only honours this once the model crop is on, which is why it
    # is set above and not before.
    _set_param_value(view, DB.BuiltInParameter.VIEWER_ANNOTATION_CROP_ACTIVE, 1)

    # The depth of an elevation is governed by the far clip, and Revit
    # keeps it in step with the crop box only in one direction. Setting
    # it explicitly is what keeps the far half of the element visible.
    _set_param_value(view, DB.BuiltInParameter.VIEWER_BOUND_FAR_CLIPPING, 1)
    _set_param_value(
        view, DB.BuiltInParameter.VIEWER_BOUND_OFFSET_FAR, max(0.0, -min(zs))
    )


def resolve_view_template(doc, view_type, template_name=None):
    """Finds the view template to put on the views the tool creates.

    Two sources, in this order:

    1. the name from ``config`` — the office standard, written down;
    2. failing that, the default template of the view family type
       (``ViewFamilyType.DefaultTemplateId``).

    The second one is the point. It is the template Revit itself applies
    when a section is drawn by hand, which is why sections drawn by hand
    carry the office filters and the ones this tool created did not: the
    API creates a view without consulting the type's default.

    Args:
        doc: Active Revit document.
        view_type: The ``ViewFamilyType`` the view is created from.
        template_name (str): Name from ``config``, may be empty.

    Returns:
        tuple: ``(template, warning)``. ``template`` is ``None`` when
        there is nothing to apply, which is a normal outcome; ``warning``
        is non-empty only when a name was asked for and not found.
    """
    if template_name:
        try:
            return find_view_template(doc, template_name), ""
        except RevitDataError:
            return (
                None,
                "view template '{}' is not in the project — the views are "
                "created without one".format(template_name),
            )

    if view_type is None:
        return None, ""
    try:
        default_id = view_type.DefaultTemplateId
    except AttributeError:
        # Older API: the type simply cannot carry a default template.
        return None, ""
    if default_id is None or default_id == DB.ElementId.InvalidElementId:
        return None, ""
    return doc.GetElement(default_id), ""


def _apply_view_template(view, template):
    """Puts the view template on a created view.

    Returns:
        str: Empty string on success, otherwise the reason.
    """
    if template is None:
        return ""
    try:
        if not view.IsValidViewTemplate(template.Id):
            return "view template '{}' does not fit this kind of view".format(
                element_name(template)
            )
        view.ViewTemplateId = template.Id
    except Exception as err:
        return "could not apply view template '{}': {}".format(
            element_name(template), err
        )
    return ""


def _hide_categories(doc, view, category_names):
    """Switches off the categories that run across the whole project.

    Cropping cannot deal with these. A section through the whole building
    genuinely crosses the crop region of a view of a cupboard, and so do
    the levels it was drawn to show — they are inside the region, not
    beyond it, so no crop will remove them. The only thing that will is
    turning the category off.

    Args:
        doc: Active Revit document.
        view: The view to clean up.
        category_names (list[str]): ``BuiltInCategory`` names.

    Returns:
        list[str]: Categories that refused to be hidden, if any. A view
        template owning the visibility settings is the usual reason.
    """
    refused = []
    for name in category_names or []:
        builtin = getattr(DB.BuiltInCategory, name, None)
        if builtin is None:
            continue
        try:
            category = DB.Category.GetCategory(doc, builtin)
        except Exception:
            category = None
        # A category the model does not carry is not a problem: the
        # office template decides which disciplines are loaded.
        if category is None:
            continue
        try:
            if not view.CanCategoryBeHidden(category.Id):
                continue
            view.SetCategoryHidden(category.Id, True)
        except Exception:
            refused.append(name)
    return refused


def _crop_warning(doc, view):
    """Checks the crop actually took, and says what overrode it if not.

    A view template can own "Crop View" and then quietly refuse the
    assignment — the tool reports nothing wrong while the drawing is the
    width of the building. The office would rather know which template to
    edit than wonder why one type of view comes out uncropped.

    Returns:
        str: Empty string when the crop is on, otherwise the reason.
    """
    try:
        model_crop = bool(view.CropBoxActive)
    except Exception:
        return ""

    annotation_param = None
    try:
        annotation_param = view.get_Parameter(
            DB.BuiltInParameter.VIEWER_ANNOTATION_CROP_ACTIVE
        )
    except Exception:
        annotation_param = None
    annotation_crop = True
    if annotation_param is not None:
        annotation_crop = bool(annotation_param.AsInteger())

    if model_crop and annotation_crop:
        return ""

    what = "the crop region" if not model_crop else "the annotation crop"
    template_name = ""
    try:
        template_id = view.ViewTemplateId
    except Exception:
        template_id = None
    if template_id is not None and template_id != DB.ElementId.InvalidElementId:
        template = doc.GetElement(template_id)
        if template is not None:
            template_name = element_name(template)

    if template_name:
        return (
            "{} stayed off — view template '{}' controls it; the drawing "
            "is wider than the element".format(what, template_name)
        )
    return "{} stayed off — the drawing is wider than the element".format(what)


def _create_element_section(doc, entry, context):
    """Creates one section from a planned view."""
    view_type = context.get("section_type")
    if view_type is None:
        raise RevitDataError("The project has no section view type.")

    # The section box has a frame of its own: ``BasisZ`` is the direction
    # the section looks, not the direction of the viewer, which is what a
    # created view then reports as ``ViewDirection``.
    transform = DB.Transform.Identity
    transform.Origin = _to_xyz(entry["center"])
    transform.BasisX = _to_xyz(entry["box_x"])
    transform.BasisY = _to_xyz(entry["box_y"])
    transform.BasisZ = _to_xyz(entry["box_z"])

    section_box = DB.BoundingBoxXYZ()
    section_box.Transform = transform
    # Z is the depth, measured along the line of sight: ``Min.Z`` is
    # where Revit draws the section line, ``Max.Z`` is the far clip. A
    # cut section plans ``near`` as zero, so the line lands exactly on
    # the centre of the element and the two sections cross there.
    section_box.Min = DB.XYZ(
        -entry["half_width"], -entry["half_height"], -entry["near"]
    )
    section_box.Max = DB.XYZ(entry["half_width"], entry["half_height"], entry["far"])

    # The section box gives the region; the crop is switched on later, in
    # ``create_element_views``, after the view template has been applied.
    # Without that the section is as wide as the model.
    return DB.ViewSection.CreateSection(doc, view_type.Id, section_box)


#: How far a marker slot may be from the direction wanted and still be
#: worth using: half the 90 degrees between slots, plus a little.
_SLOT_REACH = math.pi / 4.0 + 0.01

#: Close enough to count as facing the right way — about half a degree.
_FACING_TOLERANCE = 0.01


def _elevation_facing(doc, marker, plan_view, center, toward_viewer):
    """Creates an elevation on the marker that ends up facing the element.

    Which of the marker's four slots looks which way is not documented,
    so it is measured. But measuring once and turning the marker by the
    difference is not enough, and that cost three drawings in a real
    run: when the difference came to 180 degrees the turn did not take,
    the view stayed looking away from the element, and the crop fitted
    afterwards quietly dragged its line across to the far side. What
    came out was a second copy of the opposite elevation with its line
    detached from its marker.

    So the slot is chosen instead of forced: each one is tried until one
    is found within half a slot of the direction wanted, which leaves a
    turn of at most 45 degrees — small turns have never failed. Then the
    result is checked rather than assumed, because the lesson of that
    run is that an instruction to Revit is not the same as a fact.

    Raises:
        RevitDataError: if no slot can be made to face the element. A
            missing drawing with a reason beats a duplicate without one.
    """
    axis = DB.Line.CreateBound(center, center.Add(DB.XYZ.BasisZ))
    view = None
    angle = None

    for index in range(4):
        try:
            candidate = marker.CreateElevation(doc, plan_view.Id, index)
        except Exception:
            # An occupied or refused slot is not a failure by itself.
            continue
        doc.Regenerate()

        candidate_angle = element_views.horizontal_angle(
            _xyz_tuple(candidate.ViewDirection), toward_viewer
        )
        if abs(candidate_angle) <= _SLOT_REACH:
            view = candidate
            angle = candidate_angle
            break
        doc.Delete(candidate.Id)
        doc.Regenerate()

    if view is None:
        raise RevitDataError(
            "None of the elevation marker's four slots could be turned to "
            "face the element."
        )

    # Two goes at the turn, then give up: this is where a 180 degree
    # correction used to be swallowed silently.
    for _attempt in range(2):
        if abs(angle) <= _FACING_TOLERANCE:
            break
        DB.ElementTransformUtils.RotateElement(doc, marker.Id, axis, angle)
        doc.Regenerate()
        angle = element_views.horizontal_angle(
            _xyz_tuple(view.ViewDirection), toward_viewer
        )

    if abs(angle) > _FACING_TOLERANCE:
        raise RevitDataError(
            "The elevation would not turn to face the element: it is off "
            "by {:.0f} degrees.".format(math.degrees(abs(angle)))
        )

    return view


def _create_element_elevation(doc, entry, context):
    """Creates one elevation: marker, view, turn, step back, crop.

    Why a marker per elevation and not one marker with four views: every
    elevation of a marker shares its position, and an elevation shows
    nothing between the viewer and the marker. A single marker in the
    middle of the element would hide the half of it closest to each
    viewer. Two markers, each stepped back out of its own view, show the
    whole element in both.
    """
    view_type = context.get("elevation_type")
    plan_view = context.get("plan_view")
    if view_type is None:
        raise RevitDataError("The project has no elevation view type.")
    if plan_view is None:
        raise RevitDataError(
            "An elevation is created from a marker placed in a plan, and "
            "the project has no plan view."
        )

    center = _to_xyz(entry["center"])
    scale = context.get("scale") or plan_view.Scale
    marker = DB.ElevationMarker.CreateElevationMarker(doc, view_type.Id, center, scale)
    doc.Regenerate()

    try:
        view = _elevation_facing(doc, marker, plan_view, center, entry["toward_viewer"])
    except RevitDataError:
        # An elevation that cannot be made to face the element leaves a
        # marker in the plan pointing at nothing. Take it out again: the
        # user is about to read that this drawing was not made, and a
        # stray symbol in the plan is not part of that message.
        try:
            doc.Delete(marker.Id)
            doc.Regenerate()
        except Exception:
            pass
        raise

    # Step the marker out of the element, so the whole of it lies in
    # front of the view plane. The symbol lands on that plane and stays
    # there: putting the marker further out than its own plane was tried,
    # and Revit moved the line in the plan out with the symbol rather
    # than leaving it by the element.
    offset = entry.get("near") or 0.0
    if offset > 0:
        DB.ElementTransformUtils.MoveElement(
            doc, marker.Id, _to_xyz(entry["toward_viewer"]).Multiply(offset)
        )
        doc.Regenerate()

    return view


def _crop_plan_to(view, corner_min, corner_max):
    """Crops a plan view to a rectangle in model coordinates.

    The rectangle is projected into the view's own crop transform, so a
    plan turned to true north is cropped to the same patch of the model
    as one that is not. Only X and Y are set: the depth of a plan is its
    view range, and the crop box's own Z is left as Revit keeps it.

    A scope box is taken off first. It drives the crop region of the
    view it is assigned to, and a duplicate inherits its original's —
    left in place, it would put the crop back to the whole plan whatever
    is set here. The view cropped here is always the tool's own copy, so
    only the copy loses it; the plan it was copied from keeps its own.
    """
    _set_param_value(
        view,
        DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP,
        DB.ElementId.InvalidElementId,
    )

    box = view.CropBox
    transform = box.Transform
    inverse = transform.Inverse

    xs = []
    ys = []
    for x in (corner_min[0], corner_max[0]):
        for y in (corner_min[1], corner_max[1]):
            point = inverse.OfPoint(DB.XYZ(x, y, transform.Origin.Z))
            xs.append(point.X)
            ys.append(point.Y)

    box.Min = DB.XYZ(min(xs), min(ys), box.Min.Z)
    box.Max = DB.XYZ(max(xs), max(ys), box.Max.Z)
    view.CropBox = box
    # A view template may own these two; the crop region itself it cannot
    # own, and that is the part that matters.
    for setter in (
        lambda: setattr(view, "CropBoxActive", True),
        lambda: setattr(view, "CropBoxVisible", False),
    ):
        try:
            setter()
        except Exception:
            pass
    _set_param_value(view, DB.BuiltInParameter.VIEWER_ANNOTATION_CROP_ACTIVE, 1)


def _crop_size_mm(view):
    """Width and depth of a plan view's crop region, as report text."""
    try:
        box = view.CropBox
        width = (box.Max.X - box.Min.X) * element_views.MM_PER_FOOT
        depth = (box.Max.Y - box.Min.Y) * element_views.MM_PER_FOOT
        active = "on" if view.CropBoxActive else "off"
    except Exception as err:
        return "unreadable: {}".format(err)
    return "{:.0f} x {:.0f} mm, crop {}".format(width, depth, active)


def describe_plan_crop(doc, view):
    """Crop size and scope box of a plan view, as report text.

    Meant to be read **after** the transaction is committed. Inside it, a
    crop set a moment ago reads back exactly as set, even when a scope box
    is going to pull it back to the whole plan at the next regeneration —
    which is how a callout logged its planned size and was still drawn
    the size of the floor.
    """
    text = _crop_size_mm(view)
    scope_id = DB.ElementId.InvalidElementId
    try:
        param = view.get_Parameter(DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
        if param is not None:
            scope_id = param.AsElementId()
    except Exception:
        pass
    if scope_id is not None and scope_id != DB.ElementId.InvalidElementId:
        scope = doc.GetElement(scope_id)
        label = element_name(scope) if scope is not None else "{}".format(scope_id)
        return "{}, scope box '{}'".format(text, label)
    return "{}, no scope box".format(text)


def _remove_scope_box(view):
    """Takes the scope box off a view, and says so if Revit refuses.

    Written out rather than left to ``_set_param_value``, which swallows
    refusals by design. That silence cost a round: a copied area plan kept
    its scope box, the crop was pulled back to the whole plan, and nothing
    in the report said the removal had not happened.

    Returns:
        str: Empty string when there was nothing to remove or it went,
        otherwise why it stayed.
    """
    try:
        param = view.get_Parameter(DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
    except Exception as err:
        return "scope box could not be read: {}".format(err)
    if param is None:
        return ""
    if param.AsElementId() == DB.ElementId.InvalidElementId:
        return ""
    if param.IsReadOnly:
        return "scope box is read-only on this view"
    try:
        param.Set(DB.ElementId.InvalidElementId)
    except Exception as err:
        return "scope box could not be removed: {}".format(err)
    return ""


def _view_for_reference_callout(doc, plan_view):
    """Makes the view a reference callout in an area plan will point at.

    A **new** area plan of the same area scheme and level comes first. It
    is made rather than copied because a copy inherits its original's
    scope box, a scope box drives the crop, and on the office model the
    inherited one could not be taken off — the callout came out cropped
    in the log and the size of the floor on screen. A new plan has no
    scope box to inherit.

    A copy of the plan is the fallback, for a plan whose scheme or level
    cannot be read; its scope box is then removed, and a refusal to
    remove it is reported instead of swallowed.

    Returns:
        tuple: ``(view, note)`` — the view, and how it was made.
    """
    scheme = None
    level = None
    try:
        scheme = plan_view.AreaScheme
        level = plan_view.GenLevel
    except Exception:
        pass

    if scheme is not None and level is not None:
        try:
            fresh = DB.ViewPlan.CreateAreaPlan(doc, scheme.Id, level.Id)
            return fresh, "a new area plan of scheme '{}'".format(element_name(scheme))
        except Exception as err:
            reason = "a new area plan was refused ({})".format(err)
    else:
        reason = "the plan's area scheme or level could not be read"

    option = DB.ViewDuplicateOption.Duplicate
    if not plan_view.CanViewBeDuplicated(option):
        raise RevitDataError(
            "No view could be made for the reference callout in '{}': {}, "
            "and the plan cannot be duplicated.".format(
                element_name(plan_view) or "the plan", reason
            )
        )
    copy = doc.GetElement(plan_view.Duplicate(option))
    note = "a copy of the plan, because {}".format(reason)
    refusal = _remove_scope_box(copy)
    if refusal:
        note += "; {}".format(refusal)
    return copy, note


def _create_reference_callout(doc, plan_view, corner_min, corner_max):
    """Makes a callout in a plan that refuses ordinary callouts.

    An area plan is such a plan, and the reason was read off Revit's own
    message, not guessed: "Non-reference callouts are not allowed in
    parent views of this type". The Revit interface can draw a callout
    there; ``ViewSection.CreateCallout`` cannot. What the message leaves
    open is a *reference* callout, so the result a hand-drawn callout
    gives is built from two parts the API does allow:

    1. an area plan of that patch — see :func:`_view_for_reference_callout`
       for why it is a new one and not a copy;
    2. a reference callout placed in the plan, pointing at it.

    The view is not a child of the plan the way a true callout is: moving
    the plan's crop leaves it alone, and deleting the callout symbol does
    not delete the view. Those are the costs of the only route the API
    leaves.

    Returns:
        tuple: ``(view, note)`` — the view the callout points at, and how
        it was made.

    Raises:
        RevitDataError: if no view can be made or Revit refuses the
            reference callout. A view already made is removed first, so a
            refusal leaves no stray view behind.
    """
    view, note = _view_for_reference_callout(doc, plan_view)
    try:
        _crop_plan_to(view, corner_min, corner_max)
        doc.Regenerate()
        DB.ViewSection.CreateReferenceCallout(
            doc, plan_view.Id, view.Id, _to_xyz(corner_min), _to_xyz(corner_max)
        )
    except Exception as err:
        try:
            doc.Delete(view.Id)
        except Exception:
            pass
        raise RevitDataError(
            "Revit refused the reference callout in '{}': {}".format(
                element_name(plan_view) or "the plan", err
            )
        )
    return view, note


def _create_element_callout(doc, entry, context):
    """Creates the callout covering the element in plan.

    In a floor plan it is an ordinary callout of the detail view type —
    the kind that goes onto a sheet as an enlarged fragment — with the
    plan's own type as the second try.

    In an area plan an ordinary callout is not possible through the API,
    so it goes straight to the reference route; see
    :func:`_create_reference_callout`. There were two rounds of fixes
    here before the actual refusal was read: first area plans were
    excluded altogether, then the order of the two callout types was
    swapped on the theory that one refusal spoils the next attempt. Both
    were aimed at a cause nobody had seen. Revit's message named it in
    one line, and it was about the parent view, not the callout type.

    Any other plan that turns out to refuse ordinary callouts falls back
    to the same reference route, and if that fails too, every refusal is
    reported together. How a reference callout's view was made is left
    in ``entry["callout_route"]`` for the creation log.
    """
    plan_view = context.get("plan_view")
    if plan_view is None:
        raise RevitDataError(
            "A callout is always a callout of another view, and the "
            "project has no plan view."
        )

    if view_type_name(plan_view) == "AreaPlan":
        view, note = _create_reference_callout(
            doc, plan_view, entry["corner_min"], entry["corner_max"]
        )
        entry["callout_route"] = note
        return view

    corner_min = _to_xyz(entry["corner_min"])
    corner_max = _to_xyz(entry["corner_max"])

    candidates = []
    detail_type = context.get("callout_type")
    if detail_type is not None:
        candidates.append(("detail view type", detail_type.Id))
    try:
        parent_type_id = plan_view.GetTypeId()
    except Exception:
        parent_type_id = None
    if parent_type_id is not None and parent_type_id != DB.ElementId.InvalidElementId:
        candidates.append(("type of the plan itself", parent_type_id))

    refusals = []
    for label, type_id in candidates:
        try:
            view = DB.ViewSection.CreateCallout(
                doc, plan_view.Id, type_id, corner_min, corner_max
            )
        except Exception as err:
            refusals.append("{}: {}".format(label, err))
            continue
        if view is not None:
            return view
        refusals.append("{}: Revit returned no view".format(label))

    try:
        view, note = _create_reference_callout(
            doc, plan_view, entry["corner_min"], entry["corner_max"]
        )
        entry["callout_route"] = note
        return view
    except RevitDataError as err:
        refusals.append("reference callout: {}".format(err))

    raise RevitDataError(
        "Revit refused the callout in '{}' — {}".format(
            element_name(plan_view) or "the plan", "; ".join(refusals)
        )
    )


def _create_element_3d(doc, entry, context):
    """Creates the 3D view: isometric, aimed at the element, boxed to it.

    Isometric and not perspective: a perspective view cannot go onto a
    sheet until its orientation is locked, and a locked view cannot be
    turned afterwards. An isometric one is placed as it is.
    """
    view_type = context.get("view_3d_type")
    if view_type is None:
        raise RevitDataError("The project has no 3D view type.")

    view = DB.View3D.CreateIsometric(doc, view_type.Id)

    view.SetOrientation(
        DB.ViewOrientation3D(
            _to_xyz(entry["eye"]), _to_xyz(entry["up"]), _to_xyz(entry["forward"])
        )
    )

    transform = DB.Transform.Identity
    transform.Origin = _to_xyz(entry["center"])
    transform.BasisX = _to_xyz(entry["box_x"])
    transform.BasisY = _to_xyz(entry["box_y"])
    transform.BasisZ = _to_xyz(entry["box_z"])

    half_x, half_y, half_z = entry["half"]
    section_box = DB.BoundingBoxXYZ()
    section_box.Transform = transform
    section_box.Min = DB.XYZ(-half_x, -half_y, -half_z)
    section_box.Max = DB.XYZ(half_x, half_y, half_z)
    view.SetSectionBox(section_box)
    view.IsSectionBoxActive = True

    # The one category this tool switches off on its own, and the reason
    # it is not in config with the others: the box is not something the
    # project drew, it is what the tool has just added, and its outline
    # would print around the element as if it meant something.
    _hide_categories(doc, view, ["OST_SectionBox"])
    return view


#: Which creator handles which planned view.
_ELEMENT_VIEW_CREATORS = {
    element_views.KIND_SECTION: _create_element_section,
    element_views.KIND_ELEVATION: _create_element_elevation,
    element_views.KIND_CALLOUT: _create_element_callout,
    element_views.KIND_3D: _create_element_3d,
}


def create_element_views(doc, entries, options):
    """Creates the planned drawing set. Called inside an open transaction.

    A view that could not be created does not abort the rest: the reason
    goes into ``failed`` and is shown to the user. Four views out of five
    plus an explanation is a better answer than an empty model and a
    traceback — the user has already confirmed the plan and is waiting
    for a result.

    Args:
        doc: Active Revit document.
        entries (list[dict]): The plan from
            ``element_views.plan_element_views``, already named.
        options (dict): ``section_type``, ``elevation_type``,
            ``callout_type`` — view family types; ``plan_view`` — the
            plan hosting the marker and the callout; ``scale`` — scale of
            the created views; ``templates`` — view templates by view
            kind; ``hidden_categories`` — ``BuiltInCategory`` names to
            switch off in the sections and elevations; ``view_names`` —
            names already taken.

    Returns:
        dict: ``{"created": list[tuple], "failed": list[tuple],
        "warnings": list[tuple], "log": list[tuple]}``. Each created item
        is ``(name, role, view_id)``, each failure and each warning
        ``(name, reason)``. A warning means the view exists but is not
        what was asked for. ``log`` has one ``(planned name, kind,
        outcome)`` row for **every** planned view, so a view that ends up
        in none of the other lists shows up there as exactly that.
    """
    opts = options or {}
    context = {
        "section_type": opts.get("section_type"),
        "elevation_type": opts.get("elevation_type"),
        "callout_type": opts.get("callout_type"),
        "view_3d_type": opts.get("view_3d_type"),
        "plan_view": opts.get("plan_view"),
        "scale": opts.get("scale"),
    }
    # Names are read from the document rather than trusted from the plan:
    # the plan was built before the dialog, and another tool may have
    # taken a name in the meantime.
    taken_names = opts.get("view_names")
    if taken_names is None:
        taken_names = collect_view_names(doc)

    templates = opts.get("templates") or {}

    created = []
    failed = []
    warnings = []
    # One row per planned view, whatever became of it. In an area plan a
    # callout was reported as neither created nor refused, which this
    # code cannot produce — so the log does not summarise, it traces.
    log = []

    for entry in entries or []:
        kind = entry.get("kind")
        planned_name = entry.get("name") or kind
        creator = _ELEMENT_VIEW_CREATORS.get(kind)
        if creator is None:
            log.append((planned_name, kind, "skipped: nothing creates this kind"))
            continue
        try:
            view = creator(doc, entry, context)
        except RevitDataError as err:
            failed.append((planned_name, "{}".format(err)))
            log.append((planned_name, kind, "not created"))
            continue
        except Exception as err:
            failed.append((planned_name, "Revit refused: {}".format(err)))
            log.append((planned_name, kind, "not created"))
            continue

        if view is None:
            failed.append((planned_name, "Revit created no view"))
            log.append((planned_name, kind, "not created: no view returned"))
            continue

        view_id = view.Id
        try:
            name = _apply_view_name(view, planned_name, taken_names)
        except Exception as err:
            name = planned_name
            warnings.append((name, "could not be renamed: {}".format(err)))
        created.append((name, entry.get("role"), view_id))
        log.append((planned_name, kind, "created as {}".format(name)))
        if entry.get("callout_route"):
            log.append(
                (planned_name, kind, "made as {}".format(entry["callout_route"]))
            )

        # Finishing the view — template, crop, scale — used to run bare,
        # so a failure in any of it escaped the loop, rolled back the whole
        # batch and cost every view already made. The view exists by now;
        # what goes wrong from here is a note on it, not its end.
        try:
            # Order matters, and it is the reverse of the obvious one. The
            # view template owns whichever parameters it lists — crop, far
            # clip, scale — so it goes on first; what the tool sets after
            # it either takes, or is refused and reported.
            warning = _apply_view_template(view, templates.get(kind))
            if warning:
                warnings.append((name, warning))

            _fit_crop_box(view, entry)

            # A callout made through the reference route is a copy of an
            # area plan, cropped before its template went on. Cropped once
            # more now, after the template, so nothing applied later can
            # have put it back to the whole plan. The size is logged
            # either way: the first run of this route showed the whole
            # plan, and whether the crop did not hold or annotations were
            # spilling past it is a question a number settles.
            if (
                kind == element_views.KIND_CALLOUT
                and view_type_name(view) == "AreaPlan"
            ):
                try:
                    _crop_plan_to(view, entry["corner_min"], entry["corner_max"])
                except Exception as err:
                    warnings.append((name, "could not be cropped: {}".format(err)))
                planned = "{:.0f} x {:.0f} mm".format(
                    (entry["corner_max"][0] - entry["corner_min"][0])
                    * element_views.MM_PER_FOOT,
                    (entry["corner_max"][1] - entry["corner_min"][1])
                    * element_views.MM_PER_FOOT,
                )
                log.append(
                    (
                        planned_name,
                        kind,
                        "crop region {} (planned {})".format(
                            _crop_size_mm(view), planned
                        ),
                    )
                )

            _apply_view_scale(view, context.get("scale"))

            # The callout is left as Revit makes it: it is a plan of the
            # element, and the section marks just created belong in it.
            if kind != element_views.KIND_CALLOUT:
                refused = _hide_categories(doc, view, opts.get("hidden_categories"))
                if refused:
                    warnings.append(
                        (
                            name,
                            "could not switch off: {} — a view template most "
                            "likely owns the visibility settings".format(
                                ", ".join(refused)
                            ),
                        )
                    )

            # The 3D view is framed by a section box, not by a crop, so
            # the crop check would report a problem that is not one.
            if kind != element_views.KIND_3D:
                warning = _crop_warning(doc, view)
                if warning:
                    warnings.append((name, warning))
        except Exception as err:
            warnings.append((name, "created, but finishing it failed: {}".format(err)))

    return {
        "created": created,
        "failed": failed,
        "warnings": warnings,
        "log": log,
    }


# --- Shared helpers ----------------------------------------------------


def id_value(element_id):
    """Returns the number behind an ``ElementId`` on any Revit version.

    ``IntegerValue`` was replaced by the 64-bit ``Value`` in Revit 2024 and
    removed later; the old property is still the only one before 2024.
    """
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def _enum_name(value):
    """Returns a .NET enum value as a bare word on any engine.

    ``str()`` of an enum reads ``FloorPlan`` on IronPython but may read
    ``ViewType.FloorPlan`` through Python.NET; see :func:`view_type_name`.
    """
    return str(value).split(".")[-1]


class _FailureCollector(DB.IFailuresPreprocessor):
    """Collects the errors of a transaction and rolls it back on any of them.

    Warnings are left to Revit, which shows them as usual. An error rolls
    the whole change back — half a batch is worse than none, because
    nobody can tell which half.
    """

    def __init__(self):
        self.errors = []

    def PreprocessFailures(self, accessor):
        for message in accessor.GetFailureMessages():
            if message.GetSeverity() == DB.FailureSeverity.Warning:
                continue
            text = message.GetDescriptionText()
            if text not in self.errors:
                self.errors.append(text)
        if self.errors:
            return DB.FailureProcessingResult.ProceedWithRollBack
        return DB.FailureProcessingResult.Continue


# --- Room tags ---------------------------------------------------------

#: Views the room tags are placed in. Sections can carry room tags too, but
#: there the tag point lies in the section plane, which is a rule of its
#: own; plans are what the office tags.
ROOM_TAG_VIEW_TYPES = ("FloorPlan", "CeilingPlan", "AreaPlan", "EngineeringPlan")


def can_tag_rooms_in(view):
    """Tells whether room tags can be placed in the view by this tool."""
    return (not view.IsTemplate) and _enum_name(view.ViewType) in ROOM_TAG_VIEW_TYPES


def _room_record(room, link_instance, transform, source):
    """Reads what the tagging rules and the tag creation need about a room.

    The point is taken in the coordinates of the host model: a linked
    room's location is in the link's own coordinates and is carried over
    by the link transform. It only has to land the tag in the room — the
    tag is moved to the room's reference point right after it is made.
    """
    location = room.Location
    point = None
    if location is not None:
        point = location.Point
        if transform is not None:
            point = transform.OfPoint(point)
    name_param = room.get_Parameter(DB.BuiltInParameter.ROOM_NAME)
    return {
        "room_id": id_value(room.Id),
        "link_id": id_value(link_instance.Id) if link_instance is not None else None,
        "source": source,
        "placed": location is not None,
        "enclosed": room.Area > 0,
        "grouped": room.GroupId != DB.ElementId.InvalidElementId,
        "number": room.Number or "",
        "name": (name_param.AsString() if name_param else "") or "",
        "room": room,
        "link_instance": link_instance,
        "point": point,
    }


def collect_view_rooms(doc, view):
    """Collects the rooms visible in the view, the model's and the links'.

    Visibility is Revit's own: the view collector leaves out what the view
    does not show — another phase, outside the crop, a hidden category —
    and the collector over a link instance (Revit 2024+) does the same for
    the linked rooms, following the link's visibility settings in this
    view. A room in a group is collected like any other, in the model and
    in a link alike.

    Args:
        doc: The active Revit document.
        view: The plan view.

    Returns:
        tuple[list[dict], list[tuple[str, str]]]: The room records and a
        note per link instance — ``(file name, what was found)`` — so the
        report says why a link gave nothing.
    """
    rooms = []
    collector = (
        DB.FilteredElementCollector(doc, view.Id)
        .OfCategory(DB.BuiltInCategory.OST_Rooms)
        .WhereElementIsNotElementType()
    )
    for room in collector:
        rooms.append(_room_record(room, None, None, room_tags.MODEL_SOURCE))

    notes = []
    for link in DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance):
        label = room_tags.link_label(element_name(link))
        if link.GetLinkDocument() is None:
            notes.append((label, "not loaded"))
            continue
        if link.IsHidden(view):
            notes.append((label, "hidden in the view"))
            continue
        try:
            linked = (
                DB.FilteredElementCollector(doc, view.Id, link.Id)
                .OfCategory(DB.BuiltInCategory.OST_Rooms)
                .WhereElementIsNotElementType()
            )
            transform = link.GetTotalTransform()
            count = 0
            for room in linked:
                rooms.append(_room_record(room, link, transform, label))
                count += 1
        except Exception as err:
            notes.append((label, "could not be read: {}".format(err)))
            continue
        notes.append((label, "{} rooms visible".format(count)))
    return rooms, notes


def collect_tagged_room_keys(doc, view):
    """Collects the keys of the rooms already tagged in the view.

    The tags are taken by owner view, not by visibility: a tag hidden in
    the view still tags its room, and a visibility-based collector would
    miss it and a second tag would be added on top.

    Returns:
        set[tuple]: Keys as :func:`company_lib.room_tags.room_key` makes them.
    """
    keys = set()
    tags = (
        DB.FilteredElementCollector(doc)
        .OwnedByView(view.Id)
        .OfCategory(DB.BuiltInCategory.OST_RoomTags)
        .WhereElementIsNotElementType()
    )
    for tag in tags:
        # Either id comes back empty for a tag whose room is gone — an
        # orphaned tag, or one pointing into a link that is not loaded.
        # Such a tag tags nothing that can be seen, so it is passed over.
        if tag.IsTaggingLink:
            tagged = tag.TaggedRoomId
            if tagged is None:
                continue
            keys.add(
                room_tags.room_key(
                    id_value(tagged.LinkInstanceId), id_value(tagged.LinkedElementId)
                )
            )
        else:
            local = tag.TaggedLocalRoomId
            if local is None:
                continue
            keys.add(room_tags.room_key(None, id_value(local)))
    return keys


def collect_room_tag_types(doc):
    """Collects the room tag types of the project and the default one.

    Returns:
        tuple[list[tuple[int, str]], int or None, dict]: ``(id, "Family:
        Type")`` per type, the id of the default room tag type, and the
        ``ElementId`` per id.
    """
    types = []
    element_ids = {}
    symbols = (
        DB.FilteredElementCollector(doc)
        .OfCategory(DB.BuiltInCategory.OST_RoomTags)
        .WhereElementIsElementType()
    )
    for symbol in symbols:
        family = getattr(symbol, "FamilyName", "") or ""
        name = element_name(symbol)
        label = "{}: {}".format(family, name) if family else name
        types.append((id_value(symbol.Id), label))
        element_ids[id_value(symbol.Id)] = symbol.Id
    default = doc.GetDefaultFamilyTypeId(DB.ElementId(DB.BuiltInCategory.OST_RoomTags))
    default_id = None
    if default is not None and default != DB.ElementId.InvalidElementId:
        default_id = id_value(default)
    return types, default_id, element_ids


def describe_room(room):
    """Short room description for the report: ``Model | 1.02 Kitchen``."""
    title = " ".join(part for part in (room["number"], room["name"]) if part)
    return "{} | {}".format(room["source"], title or room["room_id"])


def create_room_tags(doc, view, rooms, tag_type_id, title):
    """Tags the rooms in the view, each moved to its room reference.

    Every tag is made at the room's location point, switched to the chosen
    type and then moved to the room's reference location — the "Move to
    Room Reference" of the Revit interface — so it sits where a tag placed
    by hand and reset would sit.

    One transaction for all of them: a single Ctrl+Z removes the lot. A room
    Revit refuses is reported and skipped; an error at commit rolls the
    whole batch back (see :class:`_FailureCollector`).

    Args:
        doc: The active Revit document.
        view: The plan view.
        rooms (list[dict]): Records from :func:`collect_view_rooms`.
        tag_type_id: ``ElementId`` of the room tag type.
        title (str): Transaction name, shown in the undo list.

    Returns:
        dict: ``{"committed": bool, "created": int, "failed": [(room,
        reason)], "errors": [str]}``.
    """
    collector = _FailureCollector()
    transaction = DB.Transaction(doc, title)
    options = transaction.GetFailureHandlingOptions()
    options.SetFailuresPreprocessor(collector)
    options.SetClearAfterRollback(True)
    transaction.SetFailureHandlingOptions(options)

    created = 0
    failed = []
    transaction.Start()
    try:
        for room in rooms:
            link = room["link_instance"]
            if link is not None:
                target = DB.LinkElementId(link.Id, room["room"].Id)
            else:
                target = DB.LinkElementId(room["room"].Id)
            point = room["point"]
            try:
                tag = doc.Create.NewRoomTag(target, DB.UV(point.X, point.Y), view.Id)
                if tag is None:
                    failed.append((describe_room(room), "Revit made no tag"))
                    continue
                if tag.GetTypeId() != tag_type_id:
                    tag.ChangeTypeId(tag_type_id)
                tag.MoveToReferenceLocation()
                created += 1
            except Exception as err:
                failed.append((describe_room(room), str(err)))
        status = transaction.Commit()
    except Exception:
        if transaction.HasStarted() and not transaction.HasEnded():
            transaction.RollBack()
        raise

    committed = status == DB.TransactionStatus.Committed
    return {
        "committed": committed,
        "created": created if committed else 0,
        "failed": failed,
        "errors": list(collector.errors),
    }


# --- Elements in the same places ---------------------------------------


def _level_of(doc, element):
    """Returns the level an element belongs to, through its group if it has one.

    A grouped element is judged by its group's level: that is the floor
    the user is thinking of, while a member's own level can be left over
    from where the group was first drawn.
    """
    group = None
    if element.GroupId != DB.ElementId.InvalidElementId:
        group = doc.GetElement(element.GroupId)
    for owner in (group, element):
        if owner is None:
            continue
        level_id = owner.LevelId
        if level_id != DB.ElementId.InvalidElementId:
            level = doc.GetElement(level_id)
            if isinstance(level, DB.Level):
                return level
    return None


def _place_point(element):
    """Returns the point an element is compared by, or ``None``.

    The middle of the location curve for walls and other linear elements,
    the location point for placed ones. The bounding box is the last
    resort, for elements with neither.
    """
    location = element.Location
    if isinstance(location, DB.LocationCurve):
        return location.Curve.Evaluate(0.5, True)
    if isinstance(location, DB.LocationPoint):
        return location.Point
    box = element.get_BoundingBox(None)
    if box is None:
        return None
    return (box.Min + box.Max) / 2.0


def _place_record(doc, element):
    """Reads where an element stands, or ``None`` if it has no place to read."""
    point = _place_point(element)
    if point is None or element.Category is None:
        return None
    level = _level_of(doc, element)
    return {
        "id": id_value(element.Id),
        "category_id": id_value(element.Category.Id),
        "type_id": id_value(element.GetTypeId()),
        "x": point.X,
        "y": point.Y,
        "rel_z": point.Z - level.ProjectElevation if level is not None else None,
        "level_id": id_value(level.Id) if level is not None else None,
        "group_id": id_value(element.GroupId),
        "grouped": element.GroupId != DB.ElementId.InvalidElementId,
        "label": element.Category.Name,
    }


def read_places(doc, elements):
    """Reads the places of the elements.

    Returns:
        tuple[list[dict], int]: The places and how many elements had no
        place that could be read.
    """
    places = []
    unread = 0
    for element in elements:
        record = _place_record(doc, element)
        if record is None:
            unread += 1
        else:
            places.append(record)
    return places, unread


def collect_place_candidates(doc, places):
    """Collects the elements that can stand at the places, on any level.

    The whole document is searched rather than the view: elements hard to
    see on a plan, such as mullions, are the reason the tool exists.

    Args:
        doc: The active Revit document.
        places (list[dict]): The places, for their categories and types.

    Returns:
        list[dict]: Candidate records, each also with its ``element_id``,
        ``level_name`` and ``level_elevation``.
    """
    type_ids = set(place["type_id"] for place in places)
    candidates = []
    for category_id in set(place["category_id"] for place in places):
        collector = (
            DB.FilteredElementCollector(doc)
            .OfCategoryId(DB.ElementId(Int64(category_id)))
            .WhereElementIsNotElementType()
        )
        for element in collector:
            if id_value(element.GetTypeId()) not in type_ids:
                continue
            record = _place_record(doc, element)
            if record is None:
                continue
            level = _level_of(doc, element)
            record["element_id"] = element.Id
            record["level_name"] = level.Name if level is not None else ""
            record["level_elevation"] = (
                level.ProjectElevation if level is not None else 0.0
            )
            candidates.append(record)
    return candidates


def read_selection_sets(doc):
    """Reads the saved selection sets holding anything but whole groups.

    A set of whole groups has no members to find on another floor, so it
    is only noise in the list. The newest set comes first: it is almost
    always the one just saved.

    Returns:
        list[dict]: ``{"name", "elements"}``, the elements as a list.
    """
    sets = []
    for selection_set in DB.FilteredElementCollector(doc).OfClass(
        DB.SelectionFilterElement
    ):
        elements = [doc.GetElement(i) for i in selection_set.GetElementIds()]
        elements = [
            element
            for element in elements
            if element is not None and not isinstance(element, DB.Group)
        ]
        if elements:
            sets.append(
                {
                    "id": id_value(selection_set.Id),
                    "name": selection_set.Name,
                    "elements": elements,
                }
            )
    sets.sort(key=lambda item: item["id"], reverse=True)
    return sets


def save_selection_sets(doc, sets, title):
    """Creates the selection sets, or replaces what sets of those names hold.

    One transaction for all of them: a single Ctrl+Z takes back the whole
    run, however many floors were chosen.

    Args:
        doc: The active Revit document.
        sets (list[tuple]): ``(name, [ElementId])`` per set.
        title (str): Transaction name, shown in the undo list.

    Returns:
        list[str]: The names that existed and were replaced.
    """
    existing = {}
    for selection_set in DB.FilteredElementCollector(doc).OfClass(
        DB.SelectionFilterElement
    ):
        existing[selection_set.Name] = selection_set

    replaced = []
    transaction = DB.Transaction(doc, title)
    transaction.Start()
    try:
        for name, element_ids in sets:
            target = existing.get(name)
            if target is None:
                target = DB.SelectionFilterElement.Create(doc, name)
            else:
                replaced.append(name)
            target.SetElementIds(List[DB.ElementId](element_ids))
        transaction.Commit()
    except Exception:
        if transaction.HasStarted() and not transaction.HasEnded():
            transaction.RollBack()
        raise
    return replaced
