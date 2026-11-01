# -*- coding: utf-8 -*-
"""Rules for reproducing sheet packages — no dependency on the Revit API.

The module answers the question "what should come out of this": which names
and numbers the new sheets and views get, which view lands on which sheet,
what stands in the way. Creating the elements themselves lives in
``company_lib.revit_utils``.

The split gives the main thing: the plan can be built and shown to the user
before the transaction opens, while the rules can be covered by unit tests
outside Revit (see ``tests/test_packages.py``).
"""

from __future__ import absolute_import, division, unicode_literals

import re

from company_lib.exceptions import RevitDataError

#: The view is duplicated: every sheet of the package gets its own copy.
ACTION_DUPLICATE = "duplicate"

#: The view is placed as it is: in Revit a schedule sits on many sheets as
#: one and the same element, so it needs no copy.
ACTION_PLACE = "place"

#: The view is not carried over at all — the reason goes into ``skipped``.
ACTION_SKIP = "skip"

#: The new sheet number is built from the source one: by replacing the
#: package code or by adding a prefix.
NUMBERING_SOURCE = "source"

#: The new sheet number is built from scratch: ``XXYYYY``, where ``XX`` is
#: the series number and ``YYYY`` the sheet index within it.
NUMBERING_SERIES = "series"

#: Only the first two positions of the source sheet number are replaced:
#: ``030098`` → ``090098``, ``030201`` → ``090201``. The rest of the number
#: is kept, so the sheet stays recognisable — the last digits show which
#: source sheet it corresponds to.
NUMBERING_PREFIX = "prefix"

#: Sheet and view names get the name of the applied view template at the
#: end: ``GF Plan`` → ``GF Plan - FS``. The rule checks itself: the name
#: follows from the template applied in the same operation, so the two
#: cannot drift apart.
NAMING_BY_TEMPLATE = "template"

#: The former rule: the package code in the name is replaced with the target
#: one (``GA - Level 01`` → ``FS - Level 01``). Fit only when that code is
#: in the name at all — in the live model the views do not carry it.
NAMING_BY_REPLACEMENT = "replacement"

#: Number of digits in the series number (``XX``).
SERIES_WIDTH = 2

#: Number of digits in the sheet index within a series (``YYYY``).
SERIES_INDEX_WIDTH = 4


def normalize_series(value, width=SERIES_WIDTH):
    """Checks the series number and pads it with leading zeros.

    A series is exactly ``width`` digits (``02``, ``09``, ``22``). The input
    ``9`` is accepted and becomes ``09``: the user types the number from
    memory, and demanding the leading zero would be pedantry.

    Args:
        value (str): The series number as entered.
        width (int): The required number of digits.

    Returns:
        str: A series number of ``width`` digits.

    Raises:
        RevitDataError: if these are not digits, or there are too many.
    """
    text = (value or "").strip()
    if not text:
        raise RevitDataError("Series number is not set")
    if not all(char in "0123456789" for char in text):
        raise RevitDataError("Series number must be digits only, got '{}'".format(text))
    if len(text) > width:
        raise RevitDataError(
            "Series number is longer than {} digits: '{}'".format(width, text)
        )
    return text.zfill(width)


def derive_series_number(series, index, width=SERIES_INDEX_WIDTH):
    """Assembles a sheet number of the ``XXYYYY`` form.

    The numbering runs through the series and does not depend on the numbers
    of the source sheets: the first sheet of series ``09`` gets ``090000``,
    the second ``090001``. That way the number states the sheet's place in
    the package instead of inheriting somebody else's numbering.

    Args:
        series (str): The ``XX`` series number, already normalised.
        index (int): Sheet index, starting from 0.
        width (int): Number of digits in the index.

    Returns:
        str: The sheet number, for example ``090001``.

    Raises:
        RevitDataError: if the series is empty, the index is negative, or it
            does not fit into the digits available.
    """
    code = (series or "").strip()
    if not code:
        raise RevitDataError("Series number is not set")
    if index < 0:
        raise RevitDataError("Sheet index within the series cannot be negative")

    number = str(index)
    if len(number) > width:
        raise RevitDataError(
            "Series '{}' holds more than {} sheets — the number "
            "does not fit in {} digits".format(code, 10**width, width)
        )
    return code + number.zfill(width)


def series_from_name(name, width=SERIES_WIDTH):
    """Takes the series number from the start of a name: ``09-Fire`` → ``09``.

    In the office projects the names of view templates start with the series
    number, which saves the user from typing: both the package code and the
    series number follow from the chosen template.

    Args:
        name (str): Name of the view template or of the package.
        width (int): How many leading characters make up the series number.

    Returns:
        str: The series number, or an empty string when the name does not
        start with digits. An empty result is not an error: working
        templates such as ``WIP_Plan_1@500`` do not follow the convention, and
        then the number is entered by hand.
    """
    head = (name or "").strip()[:width]
    if len(head) == width and all(char in "0123456789" for char in head):
        return head
    return ""


def replace_number_prefix(sheet_number, series, width=SERIES_WIDTH):
    """Replaces the first ``width`` positions of a sheet number with a series.

    The replacement is **positional**, not a search for a code: the leading
    characters are taken whatever they are. So ``030098`` → ``090098``, and
    ``03S098`` → ``09S098`` — the letter inside the number is kept.

    The difference from :func:`replace_segment` matters. That one replaces
    the code only when the number starts with it, and otherwise adds a
    prefix — so a number that does not start with ``03`` would turn into
    ``09030098``. That does not happen here.

    Args:
        sheet_number (str): Number of the source sheet.
        series (str): The series number, entered by the user.
        width (int): How many leading positions are replaced.

    Returns:
        str: The number of the new sheet.

    Raises:
        RevitDataError: if the number is empty, shorter than ``width``
            characters, or the series number is not made of digits.
    """
    number = (sheet_number or "").strip()
    if not number:
        raise RevitDataError("Sheet number cannot be empty")

    code = normalize_series(series, width)
    if len(number) < width:
        raise RevitDataError(
            "Sheet number '{}' is shorter than the {}-digit series "
            "code".format(number, width)
        )
    return code + number[width:]


def replace_segment(value, source, target):
    """Replaces the package at the start of the string, leaving the rest.

    Tying the replacement to the start is deliberate: the name
    ``GA - Level 01`` has to become ``FS - Level 01``, while ``Detail GA``
    in the middle of a name must not be touched — otherwise the tool would
    quietly damage view names that belong to another package.

    Args:
        value (str): The source string (a sheet name, a view name, a number).
        source (str): Code of the source package, for example ``"GA"``.
        target (str): Code of the target package, for example ``"FS"``.

    Returns:
        str: The string with the package replaced. If the string does not
        start with ``source``, it is returned unchanged.
    """
    text = value or ""
    if not source:
        return text
    if text.startswith(source):
        return target + text[len(source) :]
    return text


def replace_token(value, source, target):
    """Replaces a package code that stands as a separate word.

    Unlike :func:`replace_segment`, the replacement is not tied to the start
    of the string — in a sheet name the package sits in the middle
    (``Building A - Proposed - Level -01``). But replacing every occurrence
    is not an option either: a naive ``str.replace`` turns
    ``Building GARAGE`` into ``Building FSRAGE``, quietly damaging names
    that have nothing to do with the package.

    The word boundary is checked with ``\\w`` on both sides, so the code is
    found both in ``GA - Level 01`` and in ``- GA -``, but not inside
    ``GARAGE``.

    Args:
        value (str): The source string.
        source (str): What is being replaced.
        target (str): What it is replaced with.

    Returns:
        str: The string with the occurrences replaced.
    """
    text = value or ""
    if not source:
        return text
    pattern = r"(?<!\w){}(?!\w)".format(re.escape(source))
    return re.sub(pattern, lambda match: target, text)


def append_suffix(value, suffix, separator=" - "):
    """Appends a suffix to the end of a name.

    Used by the :data:`NAMING_BY_TEMPLATE` rule: the name of the applied
    view template is added to the name of the source view or sheet.

    It is not added twice: if the name already ends with that suffix, it is
    returned as it is. Otherwise a second run would give
    ``GF Plan - FS - FS``, and the name would grow every time.

    Args:
        value (str): The source name.
        suffix (str): What to append, usually the view template name.
        separator (str): The separator.

    Returns:
        str: The name with the suffix.

    Raises:
        RevitDataError: if the name or the suffix is empty.
    """
    name = (value or "").strip()
    tail = (suffix or "").strip()
    if not name:
        raise RevitDataError("Name cannot be empty")
    if not tail:
        raise RevitDataError("Suffix cannot be empty")

    if name.endswith(separator + tail) or name == tail:
        return name
    return name + separator + tail


def make_unique(value, taken, separator="_"):
    """Finds a free name by adding a numeric suffix.

    A sheet number and a view name must be unique in Revit. Giving up on an
    element when it clashes is worse than creating it with a suffix: a sheet
    with no view is an invisible hole in the package, while
    ``FS - Level 01_1`` is visible and easy to rename.

    Args:
        value (str): The wanted name.
        taken (set[str]): Names already taken. Not modified.
        separator (str): Separator before the number.

    Returns:
        str: ``value``, or ``value`` with the suffix ``_1``, ``_2``…
    """
    if value not in taken:
        return value

    suffix = 1
    candidate = "{}{}{}".format(value, separator, suffix)
    while candidate in taken:
        suffix += 1
        candidate = "{}{}{}".format(value, separator, suffix)
    return candidate


def derive_view_name(view_name, source, target):
    """Builds the duplicated view name: ``GA - Level 01`` → ``FS - Level 01``.

    Args:
        view_name (str): Name of the source view.
        source (str): The source package.
        target (str): The target package.

    Returns:
        str: The name of the new view.

    Raises:
        RevitDataError: if the source view name is empty.
    """
    if not (view_name or "").strip():
        raise RevitDataError("View name cannot be empty")
    return replace_segment(view_name, source, target)


def derive_sheet_name(sheet_name, replacements):
    """Builds the new sheet name from a list of substring replacements.

    Unlike view names, a sheet name has more than its beginning replaced:
    ``Building A - Proposed - Level -01`` → ``Building A - Fire Strategy
    - Level -01``, where ``Proposed`` sits in the middle. The replacement
    still goes by word boundaries (:func:`replace_token`), otherwise ``GA``
    → ``FS`` turns ``GARAGE`` into ``FSRAGE``.

    Args:
        sheet_name (str): Name of the source sheet.
        replacements (list[tuple[str, str]]): Pairs ``(what, into what)``,
            applied one after another.

    Returns:
        str: The name of the new sheet.

    Raises:
        RevitDataError: if the source sheet name is empty.
    """
    name = sheet_name or ""
    if not name.strip():
        raise RevitDataError("Sheet name cannot be empty")

    for source, target in replacements or []:
        name = replace_token(name, source, target)
    return name


def derive_sheet_number(sheet_number, source, target, separator=""):
    """Builds the new sheet number: by replacing the code or adding a prefix.

    There are two ways of numbering, and the fitting one is chosen:

    1. The package code is already in the number, so it is replaced
       (``GA-01`` → ``FS-01``, ``030098`` → ``090098``).
    2. The number holds no code (``00``, ``01`` in the test model) — then a
       prefix is added: ``01`` → ``FS-01``. Without it the new number would
       match the source one and the sheet would not be created: a sheet
       number must be unique in Revit.

    Args:
        sheet_number (str): Number of the source sheet.
        source (str): The package code inside the number.
        target (str): The code of the target package.
        separator (str): Separator between the prefix and the number.

    Returns:
        str: The number of the new sheet.

    Raises:
        RevitDataError: if the source sheet number is empty.
    """
    number = (sheet_number or "").strip()
    if not number:
        raise RevitDataError("Sheet number cannot be empty")

    replaced = replace_segment(number, source, target)
    if replaced != number:
        return replaced
    return target + (separator or "") + number


def classify_view(view, shared_types, excluded_types):
    """Decides what to do with a view: duplicate, place or skip it.

    A view has three outcomes rather than two, because "do not duplicate"
    and "do not carry over" are different things. A schedule does not need
    duplicating but does need carrying over: in Revit the same element sits
    on many sheets at once. A legend is not carried over at all — every
    series has its own.

    The exclusion is checked before the placement: if a type ends up in both
    lists, the exclusion wins. That is the safer way round — leaving
    something out costs less than carrying the wrong thing over.

    Args:
        view (dict): A view of the form ``{"name": str, "view_type": str}``.
        shared_types (list[str]): Types placed by the same element.
        excluded_types (list[str]): Types that are not carried over at all.

    Returns:
        str: :data:`ACTION_DUPLICATE`, :data:`ACTION_PLACE` or
        :data:`ACTION_SKIP`.
    """
    view_type = (view or {}).get("view_type", "")
    if view_type in (excluded_types or []):
        return ACTION_SKIP
    if view_type in (shared_types or []):
        return ACTION_PLACE
    return ACTION_DUPLICATE


def plan_package(sheets_data, options):
    """Builds the full package plan before the transaction is opened.

    The plan is shown to the user for confirmation, so it covers both what
    will be done and what cannot be done, with the reasons. Sheet number
    clashes are looked for in advance: a sheet number must be unique in
    Revit, and catching that one exception at a time does not pay.

    Args:
        sheets_data (list[dict]): The surveyed sheets (see
            ``revit_utils.enrich_sheets``).
        options (dict): Options for the operation:
            ``package_param`` — name of the package parameter;
            ``source`` / ``target`` — values of that parameter;
            ``number_source`` / ``number_target`` — the package code inside
            the sheet number, when it differs from the parameter value;
            ``number_separator`` — separator for numbers without a code;
            ``view_source`` / ``view_target`` — the package code inside view
            names, when it differs from the parameter value;
            ``sheet_name_replacements`` — replacements in the sheet name;
            ``shared_view_types`` — view types placed as they are;
            ``excluded_view_types`` — view types that are not carried over;
            ``existing_view_names`` — view names already taken in the model;
            ``numbering`` — :data:`NUMBERING_SOURCE` (the default) or
            :data:`NUMBERING_SERIES`;
            ``series`` / ``series_start`` / ``series_index_width`` —
            options of the ``XXYYYY`` series numbering.

    Returns:
        dict: A plan of the form ``{"sheets": [...], "skipped": [...],
        "conflicts": [...], "renamed_views": [...]}``. Every item of
        ``sheets`` holds the source sheet, the new number and name, and the
        list of views with their new names and action (``action``).

    Raises:
        RevitDataError: if ``sheets_data`` is not a list, or the package
            codes are not given.
    """
    if not isinstance(sheets_data, list):
        raise RevitDataError("sheets_data must be a list of dicts")

    opts = options or {}
    package_param = opts.get("package_param")
    source = opts.get("source")
    target = opts.get("target")

    if not source or not target:
        raise RevitDataError("Source and target package designations are not set")
    if source == target:
        raise RevitDataError("Source and target packages are the same")

    # Inside the sheet number the package can be written differently from
    # the parameter value: in the live model the parameter reads
    # "03-GA Plans" while the number starts with "03" (030098 → 090098).
    # Without separate codes the number reuses the ones of the parameter.
    number_source = opts.get("number_source") or source
    number_target = opts.get("number_target") or target

    # The same goes for view names: a view is called "GA - Level 01" while
    # the parameter value may be "03-GA Plans". Without a separate pair of
    # codes the view name would not change at all, and Revit would reject an
    # already taken name — right in the middle of the transaction.
    view_source = opts.get("view_source") or source
    view_target = opts.get("view_target") or target

    replacements = opts.get("sheet_name_replacements") or []
    shared_types = opts.get("shared_view_types") or []
    excluded_types = opts.get("excluded_view_types") or []

    # Name of the applied view template. Under NAMING_BY_TEMPLATE it is
    # appended to the names of both the views and the sheets.
    naming = opts.get("naming") or NAMING_BY_REPLACEMENT
    name_suffix = (opts.get("name_suffix") or "").strip()
    name_separator = opts.get("name_separator") or " - "
    if naming == NAMING_BY_TEMPLATE and not name_suffix:
        raise RevitDataError(
            "Template-based naming needs a view template: its name becomes "
            "the suffix"
        )

    numbering = opts.get("numbering") or NUMBERING_SOURCE
    series = opts.get("series")
    series_start = opts.get("series_start") or 0
    series_index_width = opts.get("series_index_width") or SERIES_INDEX_WIDTH
    if numbering == NUMBERING_SERIES:
        # Normalised here and not only in the dialog: the rules have to hold
        # when they are called from the tests or from another script too.
        series = normalize_series(series)

    existing_numbers = set()
    for sheet in sheets_data:
        number = (sheet.get("number") or "").strip()
        if number:
            existing_numbers.add(number)

    planned = []
    skipped = []
    conflicts = []
    renamed_views = []
    # Numbers taken by the plan itself: two source sheets must not claim the
    # same new number.
    reserved = set()
    # A view name is unique in Revit, so the taken names accumulate across
    # the whole plan: they include both the views of the model and the ones
    # the plan is about to create.
    taken_view_names = set(opts.get("existing_view_names") or [])

    # The sheets of the package are selected and sorted before numbering:
    # with series numbering the order decides which sheet becomes 0000, and
    # the order a Revit collector walks in is undefined.
    source_sheets = []
    for sheet in sheets_data:
        package = ""
        if package_param:
            package = (sheet.get("params", {}).get(package_param) or "").strip()
        if package == source:
            source_sheets.append(sheet)
    source_sheets.sort(key=lambda s: (s.get("number") or "").strip())

    for position, sheet in enumerate(source_sheets):
        if numbering == NUMBERING_SERIES:
            new_number = derive_series_number(
                series, series_start + position, series_index_width
            )
        elif numbering == NUMBERING_PREFIX:
            try:
                new_number = replace_number_prefix(sheet.get("number"), series)
            except RevitDataError as err:
                # The number is shorter than the series code, so there is
                # nothing to replace. Such a sheet is skipped with a reason
                # rather than bringing the whole operation down: projects do
                # contain service sheets numbered "_".
                conflicts.append(
                    {
                        "number": sheet.get("number", ""),
                        "new_number": "",
                        "reason": str(err),
                    }
                )
                continue
        else:
            new_number = derive_sheet_number(
                sheet.get("number"),
                number_source,
                number_target,
                opts.get("number_separator", ""),
            )
        if naming == NAMING_BY_TEMPLATE:
            new_name = append_suffix(sheet.get("name"), name_suffix, name_separator)
        else:
            new_name = derive_sheet_name(sheet.get("name"), replacements)

        if new_number in existing_numbers or new_number in reserved:
            conflicts.append(
                {
                    "number": sheet.get("number", ""),
                    "new_number": new_number,
                    "reason": "a sheet with this number already exists",
                }
            )
            continue
        reserved.add(new_number)

        views = []
        for view in sheet.get("views") or []:
            action = classify_view(view, shared_types, excluded_types)
            source_name = view.get("name", "")

            if action == ACTION_SKIP:
                skipped.append(
                    {
                        "sheet": sheet.get("number", ""),
                        "view": source_name,
                        "reason": "view type '{}' is not transferred "
                        "to the new package".format(view.get("view_type", "?")),
                    }
                )
                continue

            if action == ACTION_PLACE:
                # A legend and a schedule move onto the new sheet as the same
                # element, so their names stay as they were.
                new_view_name = source_name
            else:
                if naming == NAMING_BY_TEMPLATE:
                    desired = append_suffix(source_name, name_suffix, name_separator)
                else:
                    desired = derive_view_name(source_name, view_source, view_target)
                new_view_name = make_unique(desired, taken_view_names)
                if new_view_name != desired:
                    renamed_views.append(
                        {
                            "sheet": sheet.get("number", ""),
                            "planned": desired,
                            "actual": new_view_name,
                        }
                    )
                taken_view_names.add(new_view_name)

            views.append(
                {
                    "source_name": source_name,
                    "new_name": new_view_name,
                    "view_type": view.get("view_type", ""),
                    "action": action,
                    # The Revit object and the viewport placement pass
                    # through the plan untouched: the rules do not read them,
                    # and revit_utils needs exactly those.
                    "element": view.get("element"),
                    "viewport_center": view.get("viewport_center"),
                }
            )

        planned.append(
            {
                "source_number": sheet.get("number", ""),
                "source_name": sheet.get("name", ""),
                "new_number": new_number,
                "new_name": new_name,
                "titleblock": sheet.get("titleblock", ""),
                "views": views,
                "element": sheet.get("element"),
            }
        )

    return {
        "sheets": planned,
        "skipped": skipped,
        "conflicts": conflicts,
        "renamed_views": renamed_views,
    }


def build_plan_rows(plan):
    """Prepares the preview table rows to show to the user.

    Args:
        plan (dict): The result of :func:`plan_package`.

    Returns:
        list[list[str]]: Rows ``[source sheet, new sheet, source view, new
        view, action]``. The action is spelled out: the difference between
        "a copy will be created" and "the same element will be placed"
        changes how the view is edited afterwards, and the user should see
        it before confirming.
    """
    labels = {
        ACTION_DUPLICATE: "copy",
        ACTION_PLACE: "place as is",
    }

    rows = []
    for sheet in (plan or {}).get("sheets", []):
        source_sheet = "{} — {}".format(
            sheet.get("source_number", ""), sheet.get("source_name", "")
        )
        new_sheet = "{} — {}".format(
            sheet.get("new_number", ""), sheet.get("new_name", "")
        )
        views = sheet.get("views") or []
        if not views:
            rows.append([source_sheet, new_sheet, "—", "—", "—"])
            continue
        for view in views:
            action = view.get("action", ACTION_DUPLICATE)
            rows.append(
                [
                    source_sheet,
                    new_sheet,
                    view.get("source_name", ""),
                    view.get("new_name", ""),
                    labels.get(action, action),
                ]
            )
    return rows


def count_views_by_action(plan):
    """Counts the views of the plan by action.

    Args:
        plan (dict): The result of :func:`plan_package`.

    Returns:
        dict: ``{action: count}``.
    """
    counts = {ACTION_DUPLICATE: 0, ACTION_PLACE: 0}
    for sheet in (plan or {}).get("sheets", []):
        for view in sheet.get("views") or []:
            action = view.get("action", ACTION_DUPLICATE)
            counts[action] = counts.get(action, 0) + 1
    return counts


def summarize_plan(plan):
    """Builds a short summary of the plan for the confirmation dialog.

    Args:
        plan (dict): The result of :func:`plan_package`.

    Returns:
        str: A human-readable description of what will be done.
    """
    data = plan or {}
    sheets = data.get("sheets", [])
    counts = count_views_by_action(data)

    lines = [
        "Sheets to create: {}".format(len(sheets)),
        "Views to duplicate: {}".format(counts.get(ACTION_DUPLICATE, 0)),
    ]
    if counts.get(ACTION_PLACE):
        lines.append(
            "Views to place without duplication: {}".format(counts[ACTION_PLACE])
        )
    if data.get("skipped"):
        lines.append("Views skipped: {}".format(len(data["skipped"])))
    if data.get("conflicts"):
        lines.append("Number conflicts: {}".format(len(data["conflicts"])))
    if data.get("renamed_views"):
        lines.append(
            "View names changed because they were taken: {}".format(
                len(data["renamed_views"])
            )
        )
    return "\n".join(lines)
