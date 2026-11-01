# -*- coding: utf-8 -*-
"""Duplicates a sheet package: builds one package after the pattern of another.

The tool creates new sheets rather than duplicating existing ones, copies
the source metadata onto them, duplicates the placed views with a rename
and applies the chosen view template to them. Schedules are not
duplicated — the very same element is placed on the new sheet.

The plan is built before any transaction is opened and shown for
confirmation: the tool modifies the model, and a mistake is expensive.

Packages are picked in a dialog from the ones the open model actually
has. The GA→FS pair used to be hard-coded in config.py, and working with
another model meant editing the source and reinstalling the extension.
"""

from __future__ import absolute_import, division, unicode_literals

import time
import traceback

from pyrevit import forms, revit, script

from company_lib import config, inspection, packages, revit_utils
from company_lib.exceptions import CompanyLibError, RevitDataError

logger = script.get_logger()
output = script.get_output()

TITLE = "Create Sheet Package"


def _resolve_package_param(param_names):
    """Resolves the package parameter: from config, by search, or by asking.

    A typo in the parameter name used to look like "no sheets found in the
    package": ``LookupParameter`` compares the string character by
    character and silently returns ``None``, leaving an empty plan. So the
    name is checked against the parameters the sheets really have, and on
    failure the user is asked — with a list of what the model actually
    contains.

    Args:
        param_names (list[str]): Sheet parameter names.

    Returns:
        str: The parameter name exactly as written in the model.

    Raises:
        RevitDataError: if the sheets have no parameters at all.
    """
    if not param_names:
        raise RevitDataError(
            "Could not read a single parameter from the project sheets."
        )

    found = inspection.find_package_parameter(
        param_names, preferred=config.SHEET_PACKAGE_PARAMETER
    )
    if found:
        return found

    forms.alert(
        "Package parameter '{}' was not found on the sheets.\n\n"
        "Pick the parameter that groups sheets into packages.".format(
            config.SHEET_PACKAGE_PARAMETER
        ),
        title=TITLE,
    )
    chosen = forms.SelectFromList.show(
        sorted(param_names),
        title="Package parameter",
        button_name="Select",
    )
    if not chosen:
        raise RevitDataError("No package parameter selected — operation cancelled.")
    return chosen


def _package_values(sheets_data, package_param):
    """Collects package values together with the sheet count of each.

    Returns:
        list[tuple[str, int]]: ``(package, sheets)`` pairs, alphabetically.
    """
    counts = {}
    for sheet in sheets_data:
        value = (sheet.get("params", {}).get(package_param) or "").strip()
        if value:
            counts[value] = counts.get(value, 0) + 1
    return [(value, counts[value]) for value in sorted(counts)]


def _ask_source_package(values):
    """Asks for the source package among those present in the model.

    The default from config is marked inside the label itself:
    ``SelectFromList`` cannot pre-select an item for a single choice —
    ``_setup`` only knows ``default_group`` for the group switcher, and it
    reads unknown arguments through ``kwargs.get``, ignoring them
    silently.

    Args:
        values (list[tuple[str, int]]): ``(package, sheets)`` pairs.

    Returns:
        str: The chosen package, or ``None`` if the user cancelled.
    """
    labels = {}
    for value, count in values:
        mark = " ← default" if value == config.SOURCE_PACKAGE else ""
        labels["{} ({} sheets){}".format(value, count, mark)] = value

    chosen = forms.SelectFromList.show(
        sorted(labels),
        title="Source package",
        button_name="Next",
    )
    if not chosen:
        return None
    return labels[chosen]


#: Entries of the numbering dialog.
#:
#: The packages.NUMBERING_SOURCE mode was dropped from the dialog: it
#: replaces the designation only when the number starts with it, and
#: otherwise prepends a prefix — which on the office numbers produced
#: "09030098". NUMBERING_BY_PREFIX replaces the first two digits, and
#: does it predictably. In the library the mode remains the default for
#: calls from code.
#:
#: The schemes are spelled with letters rather than with digits of one
#: specific model: XX is the source series, YY the new one, ZZZZ the part
#: of the number that stays.
NUMBERING_BY_PREFIX = "Replace the first two digits: XXZZZZ → YYZZZZ"
NUMBERING_BY_SERIES = "Sequential series numbering: XX0000, XX0001…"

#: Entry of the view template dialog: leave the views as they are.
NO_TEMPLATE = "— no template —"


def _ask_numbering(target):
    """Asks how new sheets are numbered and for the series number.

    Args:
        target (str): Designation of the target package. Usually the name
            of the chosen view template, and the series number is taken
            from its beginning: ``09-Fire Strategy`` → ``09``.

    Returns:
        dict: Part of the operation options, or ``None`` if the user
        cancelled.
    """
    mode = forms.SelectFromList.show(
        [NUMBERING_BY_PREFIX, NUMBERING_BY_SERIES],
        title="Numbering of new sheets",
        button_name="Next",
    )
    if not mode:
        return None

    # The series number comes from the template name ("09-Fire Strategy"
    # gives "09"). Work-in-progress templates do not follow the
    # convention ("WIP_Plan_1@500"), hence the fallbacks — the code
    # dictionary and manual entry. Either way this is only a default: the
    # last word belongs to the user.
    suggested = packages.series_from_name(target) or config.PACKAGE_SERIES_CODES.get(
        target, ""
    )
    shown = suggested or "XX"

    if mode == NUMBERING_BY_PREFIX:
        prompt = (
            "Series number — two digits.\n"
            "Only the first two digits change, the rest of the number "
            "stays: XXZZZZ → {}ZZZZ.".format(shown)
        )
        numbering = packages.NUMBERING_PREFIX
    else:
        prompt = (
            "Series number — two digits.\n"
            "Sheets will be numbered {}0000, {}0001, {}0002…".format(
                shown, shown, shown
            )
        )
        numbering = packages.NUMBERING_SERIES

    series = forms.ask_for_string(
        default=suggested,
        prompt=prompt,
        title="Series number",
    )
    if not series:
        return None

    # Validated right here: an input mistake has to surface in the dialog,
    # not as an exception out of the planning rules.
    return {
        "numbering": numbering,
        "series": packages.normalize_series(series),
    }


def _ask_view_template(doc):
    """Asks for the view template to apply to the duplicated views.

    The template used to come from ``config.TARGET_VIEW_TEMPLATE`` and the
    operation aborted when no template of that name existed in the
    project. But a template is a styling choice, not an environment
    setting: it changes from package to package, and the user should pick
    it among those the model really has.

    Args:
        doc: The active Revit document.

    Returns:
        tuple: ``(template, cancelled)``. The template may be ``None`` —
        the user chose not to apply one.
    """
    names = revit_utils.collect_view_template_names(doc)
    if not names:
        if not forms.alert(
            "The project has no view templates at all.\n\n"
            "Create the package without styling the views?",
            title=TITLE,
            yes=True,
            no=True,
        ):
            return None, True
        return None, False

    labels = {}
    for name in names:
        mark = " ← default" if name == config.TARGET_VIEW_TEMPLATE else ""
        labels[name + mark] = name
    labels[NO_TEMPLATE] = None

    chosen = forms.SelectFromList.show(
        sorted(labels),
        title="View template for new views",
        button_name="Next",
    )
    if not chosen:
        return None, True

    template_name = labels[chosen]
    if template_name is None:
        return None, False
    return revit_utils.find_view_template(doc, template_name), False


def _build_options(doc, sheets_data, package_param):
    """Collects the operation options: the user's choices plus config.

    The overrides from ``config`` (designations inside the number and
    inside view names, sheet name replacements) describe one specific pair
    of packages. Applying them to an arbitrary pair is not allowed:
    replacing ``Proposed`` with ``Fire Strategy`` for a package it does
    not belong to would silently corrupt the names. So they take effect
    only when the chosen pair matches the one set in config.

    Returns:
        dict: Options for ``packages.plan_package``, or ``None`` if the
        user cancelled.
    """
    values = _package_values(sheets_data, package_param)
    if not values:
        raise RevitDataError(
            "Parameter '{}' is empty on the sheets: no packages "
            "are defined.".format(package_param)
        )

    source = _ask_source_package(values)
    if not source:
        return None

    # The view template is asked second and determines almost everything
    # else: its name becomes the designation of the new package, the
    # suffix of the names, and the source of the series number. In the
    # office project template names start with the series number
    # ("09-Fire Strategy"), so asking for the designation separately is
    # pointless — it could only drift away from the template.
    view_template, cancelled = _ask_view_template(doc)
    if cancelled:
        return None

    if view_template is not None:
        target = view_template.Name
    else:
        # With no template there is nothing to derive the designation
        # from, so we ask.
        target = forms.ask_for_string(
            default=config.TARGET_PACKAGE,
            prompt="No view template selected, so the package designation "
            "cannot be taken from it.\n\n"
            "Enter it manually (value of '{}' on the new sheets)".format(package_param),
            title=TITLE,
        )
        if not target:
            return None
        target = target.strip()

    options = {
        "package_param": package_param,
        "source": source,
        "target": target,
        "view_template": view_template,
        "number_separator": config.SHEET_NUMBER_SEPARATOR,
        "shared_view_types": config.SHARED_VIEW_TYPES,
        "excluded_view_types": config.EXCLUDED_VIEW_TYPES,
        "naming": config.NAMING_MODE,
        "name_separator": config.NAME_SEPARATOR,
    }

    if view_template is not None:
        options["name_suffix"] = view_template.Name
    elif config.NAMING_MODE == packages.NAMING_BY_TEMPLATE:
        # Without a template there is no suffix to take, so fall back to
        # replacing the designation — otherwise no plan can be built.
        options["naming"] = packages.NAMING_BY_REPLACEMENT

    if source == config.SOURCE_PACKAGE and target == config.TARGET_PACKAGE:
        options["number_source"] = config.NUMBER_SOURCE_PACKAGE
        options["number_target"] = config.NUMBER_TARGET_PACKAGE
        options["view_source"] = config.VIEW_SOURCE_PACKAGE
        options["view_target"] = config.VIEW_TARGET_PACKAGE
        options["sheet_name_replacements"] = config.SHEET_NAME_REPLACEMENTS
    else:
        # For a pair that is not in the config, the only sensible rule is
        # to replace the package designation itself wherever it appears as
        # a standalone word.
        options["sheet_name_replacements"] = [(source, target)]

    numbering = _ask_numbering(target)
    if numbering is None:
        return None
    options.update(numbering)

    return options


def _report_problems(plan):
    """Prints what cannot be done, before the operation is confirmed."""
    for conflict in plan.get("conflicts", []):
        output.print_md(
            "- Sheet **{}** → **{}**: {}".format(
                conflict["number"], conflict["new_number"], conflict["reason"]
            )
        )
    for skipped in plan.get("skipped", []):
        output.print_md(
            "- Sheet **{}**, view '{}': {}".format(
                skipped["sheet"], skipped["view"], skipped["reason"]
            )
        )


def _report_renamed_views(plan):
    """Lists the views the plan had to give a suffixed name.

    A mass rename here is a sign that the package designation in view
    names is wrong and the name effectively does not change. The user has
    to see that before confirming, not after.
    """
    renamed = plan.get("renamed_views") or []
    if not renamed:
        return

    output.print_md("## View names are taken — a suffix will be added")
    for item in renamed:
        output.print_md(
            "- Sheet **{}**: '{}' → '{}'".format(
                item["sheet"], item["planned"], item["actual"]
            )
        )
    output.print_md(
        "> If almost every view gets a suffix, the package designation in "
        "view names is wrong — check `VIEW_SOURCE_PACKAGE` / "
        "`VIEW_TARGET_PACKAGE` in `config.py`."
    )


def _describe_numbering(plan, options):
    """Describes the numbering in words: the number range or the rule.

    Numbers are what someone will have to answer for at issue time, so
    the confirmation shows specifics rather than the name of a mode: the
    first and the last number the package will get.
    """
    sheets = plan.get("sheets") or []
    if options.get("numbering") != packages.NUMBERING_SERIES:
        return "Numbering: from the source sheet number"
    if not sheets:
        return "Numbering: series {}".format(options.get("series", ""))

    return "Numbering: series {} — from {} to {}".format(
        options.get("series", ""),
        sheets[0]["new_number"],
        sheets[-1]["new_number"],
    )


def _report_result(result):
    """Prints the outcome and assembles the text for the dialog."""
    message = "Sheets created: {}\nViews duplicated: {}".format(
        result["sheets"], result["views"]
    )
    if result.get("placed"):
        message += "\nPlaced without duplication: {}".format(result["placed"])

    if result.get("renumbered"):
        # The number was taken by a sheet that was not in the plan — a
        # placeholder sheet, or one added after the plan was built.
        output.print_md("## Changed numbers")
        for item in result["renumbered"]:
            output.print_md(
                "- **{}** was taken, the sheet was created as **{}**".format(
                    item["planned"], item["actual"]
                )
            )
        message += "\nNumbers changed because of conflicts: {}".format(
            len(result["renumbered"])
        )

    if result["failed"]:
        output.print_md("## Errors during creation")
        for failure in result["failed"]:
            output.print_md("- '{}': {}".format(failure["view"], failure["reason"]))
        message += "\nWith errors: {} (details in the output window)".format(
            len(result["failed"])
        )

    return message


def _enrich_selected(doc, sheets_data, options, lookups):
    """Reads the heavy data only for the sheets of the chosen package.

    On a project where a package is 15 sheets out of 250, reading the
    views and viewports of every sheet is pointless: 94% of the work is
    wasted. That is exactly what made the pause before the first dialog
    run into minutes.
    """
    package_param = options["package_param"]
    source = options["source"]

    selected = [
        sheet
        for sheet in sheets_data
        if (sheet.get("params", {}).get(package_param) or "").strip() == source
    ]
    if not selected:
        return 0

    with forms.ProgressBar(title="Reading sheets: {value} of {max_value}") as bar:

        def report(done, total):
            bar.update_progress(done, total)

        revit_utils.enrich_sheets(doc, selected, lookups=lookups, progress=report)

    return len(selected)


def main():
    doc = revit.doc

    # The timing covers only the calls into the model. Dialogs are left
    # out deliberately: between the phases the user picks a package and
    # types designations, and that would measure the speed of a person
    # rather than of the program.
    started = time.time()
    param_names = revit_utils.collect_sheet_param_names(doc)
    has_sheets = any(True for _ in revit_utils.iter_sheets(doc))
    index_seconds = time.time() - started

    # Checked before reading parameters: otherwise an empty project would
    # complain about missing parameters rather than about missing sheets.
    if not has_sheets:
        forms.alert("The project has no sheets.", title=TITLE)
        return

    # The parameter dialog appears only when it could not be found.
    package_param = _resolve_package_param(param_names)

    # Phase 1 is cheap: number, name and one parameter per sheet. The
    # full data is read later and only for the sheets that need it.
    started = time.time()
    sheets_data = revit_utils.collect_sheet_index(doc, package_param)
    index_seconds += time.time() - started

    options = _build_options(doc, sheets_data, package_param)
    if options is None:
        return

    # Phase 2 is the heavy one, but only for the sheets of the package.
    started = time.time()
    lookups = revit_utils.build_sheet_lookups(doc)
    enriched = _enrich_selected(doc, sheets_data, options, lookups)
    options["lookups"] = lookups

    # The plan needs the view names of the model: a view name in Revit is
    # unique, and a collision is cheaper to find now than as an exception
    # inside the transaction.
    options["existing_view_names"] = revit_utils.collect_view_names(doc)
    details_seconds = time.time() - started

    output.print_md(
        "_Read {} sheets, of which {} in the package "
        "({:.1f} s index, {:.1f} s details; dialogs not counted)._".format(
            len(sheets_data),
            enriched,
            index_seconds,
            details_seconds,
        )
    )

    plan = packages.plan_package(sheets_data, options)

    if plan.get("conflicts") or plan.get("skipped"):
        output.print_md("## Will not be done")
        _report_problems(plan)

    if not plan.get("sheets"):
        forms.alert(
            "Nothing to create: no sheets found in package '{}', "
            "or all of them conflict with existing ones.".format(options["source"]),
            title=TITLE,
        )
        return

    output.print_md("## Operation plan")
    output.print_table(
        table_data=packages.build_plan_rows(plan),
        columns=[
            "Source sheet",
            "New sheet",
            "Source view",
            "New view",
            "Action",
        ],
    )
    _report_renamed_views(plan)

    view_template = options.get("view_template")
    if not forms.alert(
        "{}\n{}\nView template: {}\n\nCreate package '{}'?".format(
            packages.summarize_plan(plan),
            _describe_numbering(plan, options),
            view_template.Name if view_template is not None else "do not apply",
            options["target"],
        ),
        title=TITLE,
        yes=True,
        no=True,
    ):
        return

    # One transaction for the whole operation. A single view that could
    # not be created does not abort it — the reason goes into the report;
    # the emergency rollback is left for genuinely unexpected failures.
    started = time.time()
    with revit.Transaction(TITLE):
        result = revit_utils.create_package_sheets(doc, plan, options)
    create_seconds = time.time() - started

    message = _report_result(result)
    output.print_md("_Creation took {:.1f} s._".format(create_seconds))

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
        # Expected failures (no view template, invalid data) are shown as
        # text, without a traceback: the cause is clear as it is.
        output.print_md("## Operation not performed")
        output.print_md(str(err))
        forms.alert(str(err), title=TITLE)
        logger.error("Operation not performed: %s", err)
    except Exception:
        output.print_md("## Execution error")
        output.print_md("```\n" + traceback.format_exc() + "\n```")
        logger.error("Operation aborted:\n%s", traceback.format_exc())
