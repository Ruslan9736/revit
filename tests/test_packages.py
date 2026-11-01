# -*- coding: utf-8 -*-
"""Unit tests for the sheet package rules (no Revit API)."""

import pytest

from company_lib import packages
from company_lib.exceptions import RevitDataError

#: Operation options for the test model: package GA → FS.
GA_TO_FS = {
    "package_param": "Sheet Group",
    "source": "GA",
    "target": "FS",
    "sheet_name_replacements": [("GA", "FS")],
    "shared_view_types": ["Legend", "Schedule"],
    "excluded_view_types": ["DraftingView"],
    "number_separator": "-",
}


def make_sheet(number, name, group=None, views=None):
    """Builds a sheet in the format of revit_utils.enrich_sheets."""
    params = {}
    if group is not None:
        params["Sheet Group"] = group
    return {
        "number": number,
        "name": name,
        "titleblock": "A1 metric",
        "params": params,
        "views": views or [],
    }


def view(name, view_type="FloorPlan"):
    return {"name": name, "view_type": view_type, "template": ""}


# --- replace_segment ---


def test_replace_segment_at_start():
    assert packages.replace_segment("GA - Level 01", "GA", "FS") == "FS - Level 01"


def test_replace_segment_ignores_match_in_middle():
    # Otherwise the tool would quietly damage names unrelated to the package.
    assert packages.replace_segment("Detail GA", "GA", "FS") == "Detail GA"


def test_replace_segment_works_for_numeric_codes():
    # Production model: 030098 → 090098.
    assert packages.replace_segment("030098", "03", "09") == "090098"


def test_replace_segment_leaves_other_strings_untouched():
    assert packages.replace_segment("PZT Legend", "GA", "FS") == "PZT Legend"


# --- replace_token ---


def test_replace_token_replaces_in_middle():
    result = packages.replace_token(
        "Building A - Proposed - Level -01", "Proposed", "Fire Strategy"
    )
    assert result == "Building A - Fire Strategy - Level -01"


def test_replace_token_ignores_match_inside_word():
    # A naive str.replace turned GARAGE into FSRAGE — silent name damage.
    assert packages.replace_token("Building GARAGE", "GA", "FS") == "Building GARAGE"


def test_replace_token_replaces_only_standalone_occurrence():
    assert (
        packages.replace_token("GARAGE - GA Level", "GA", "FS") == "GARAGE - FS Level"
    )


def test_replace_token_handles_punctuation_in_source():
    assert packages.replace_token("03-GA Plans x", "03-GA Plans", "09-FS") == (
        "09-FS x"
    )


def test_replace_token_does_not_expand_backreferences():
    # The replacement is literal: \1 in the target string must not be
    # taken by the regular expression as a group reference.
    assert packages.replace_token("GA - 01", "GA", r"F\1S") == r"F\1S - 01"


# --- make_unique ---


def test_make_unique_keeps_free_name():
    assert packages.make_unique("FS - Level 01", set()) == "FS - Level 01"


def test_make_unique_adds_suffix_when_taken():
    assert packages.make_unique("FS - Level 01", {"FS - Level 01"}) == "FS - Level 01_1"


def test_make_unique_skips_taken_suffixes():
    taken = {"FS - Level 01", "FS - Level 01_1", "FS - Level 01_2"}
    assert packages.make_unique("FS - Level 01", taken) == "FS - Level 01_3"


def test_make_unique_does_not_mutate_taken():
    taken = {"FS"}
    packages.make_unique("FS", taken)
    assert taken == {"FS"}


# --- append_suffix ---


def test_append_suffix_adds_template_name():
    # Production model: views have no designation to replace — the name of
    # the applied template is appended instead.
    assert packages.append_suffix("GF Plan", "FS") == "GF Plan - FS"


def test_append_suffix_handles_bare_name():
    assert packages.append_suffix("B1", "FS") == "B1 - FS"


def test_append_suffix_is_idempotent():
    # Otherwise a second run would give "GF Plan - FS - FS", and the name
    # would grow every time.
    assert packages.append_suffix("GF Plan - FS", "FS") == "GF Plan - FS"


def test_append_suffix_respects_custom_separator():
    assert packages.append_suffix("GF Plan", "FS", "_") == "GF Plan_FS"


def test_append_suffix_strips_whitespace():
    assert packages.append_suffix("  GF Plan  ", "  FS  ") == "GF Plan - FS"


@pytest.mark.parametrize("bad", ["", "   ", None])
def test_append_suffix_rejects_empty_name(bad):
    with pytest.raises(RevitDataError):
        packages.append_suffix(bad, "FS")


@pytest.mark.parametrize("bad", ["", "   ", None])
def test_append_suffix_rejects_empty_suffix(bad):
    with pytest.raises(RevitDataError):
        packages.append_suffix("GF Plan", bad)


# --- derive_view_name ---


def test_derive_view_name_replaces_package():
    assert packages.derive_view_name("GA - Level 00", "GA", "FS") == "FS - Level 00"


@pytest.mark.parametrize("bad_name", ["", "   ", None])
def test_derive_view_name_rejects_empty(bad_name):
    with pytest.raises(RevitDataError):
        packages.derive_view_name(bad_name, "GA", "FS")


# --- derive_sheet_name ---


def test_derive_sheet_name_replaces_in_middle():
    result = packages.derive_sheet_name(
        "Building A - Proposed - Level -01", [("Proposed", "Fire Strategy")]
    )
    assert result == "Building A - Fire Strategy - Level -01"


def test_derive_sheet_name_applies_replacements_in_order():
    assert (
        packages.derive_sheet_name("GA - Level 01", [("GA", "FS")]) == "FS - Level 01"
    )


def test_derive_sheet_name_without_replacements_keeps_name():
    assert packages.derive_sheet_name("GA - Level 01", []) == "GA - Level 01"


def test_derive_sheet_name_does_not_corrupt_words_containing_package():
    result = packages.derive_sheet_name("Building GARAGE - GA Level", [("GA", "FS")])
    assert result == "Building GARAGE - FS Level"


@pytest.mark.parametrize("bad_name", ["", "   ", None])
def test_derive_sheet_name_rejects_empty(bad_name):
    with pytest.raises(RevitDataError):
        packages.derive_sheet_name(bad_name, [])


# --- derive_sheet_number ---


def test_derive_sheet_number_for_numeric_package():
    assert packages.derive_sheet_number("030098", "03", "09") == "090098"


def test_derive_sheet_number_strips_whitespace():
    assert packages.derive_sheet_number("  GA-01  ", "GA", "FS") == "FS-01"


def test_derive_sheet_number_prefixes_when_package_absent():
    # Test model numbers (00, 01) hold no package code: without a prefix the
    # new number would match the source one, and it has to be unique.
    assert packages.derive_sheet_number("01", "GA", "FS", "-") == "FS-01"


def test_derive_sheet_number_prefixes_without_separator():
    assert packages.derive_sheet_number("01", "GA", "FS") == "FS01"


@pytest.mark.parametrize("bad_number", ["", "   ", None])
def test_derive_sheet_number_rejects_empty(bad_number):
    with pytest.raises(RevitDataError):
        packages.derive_sheet_number(bad_number, "GA", "FS")


# --- normalize_series ---


def test_normalize_series_keeps_two_digits():
    assert packages.normalize_series("09") == "09"


def test_normalize_series_pads_single_digit():
    # The user types the number from memory; a leading zero is optional.
    assert packages.normalize_series("9") == "09"


def test_normalize_series_strips_whitespace():
    assert packages.normalize_series("  22  ") == "22"


@pytest.mark.parametrize("bad", ["", "   ", None])
def test_normalize_series_rejects_empty(bad):
    with pytest.raises(RevitDataError):
        packages.normalize_series(bad)


@pytest.mark.parametrize("bad", ["GA", "0A", "9-", "09.5"])
def test_normalize_series_rejects_non_digits(bad):
    with pytest.raises(RevitDataError):
        packages.normalize_series(bad)


def test_normalize_series_rejects_too_long():
    with pytest.raises(RevitDataError):
        packages.normalize_series("123")


# --- derive_series_number ---


def test_derive_series_number_starts_at_zero():
    assert packages.derive_series_number("09", 0) == "090000"


def test_derive_series_number_increments():
    assert packages.derive_series_number("09", 1) == "090001"
    assert packages.derive_series_number("09", 2) == "090002"


def test_derive_series_number_for_other_series():
    assert packages.derive_series_number("02", 0) == "020000"
    assert packages.derive_series_number("22", 137) == "220137"


def test_derive_series_number_rejects_negative_index():
    with pytest.raises(RevitDataError):
        packages.derive_series_number("09", -1)


def test_derive_series_number_rejects_overflow():
    # Sheet 10000 of a series does not fit into four digits — the format
    # must not break silently, the number would stop being XXYYYY.
    with pytest.raises(RevitDataError):
        packages.derive_series_number("09", 10000)


def test_derive_series_number_rejects_empty_series():
    with pytest.raises(RevitDataError):
        packages.derive_series_number("", 0)


# --- series_from_name ---


def test_series_from_name_takes_leading_digits():
    # Office template names start with the series number.
    assert packages.series_from_name("09-Fire Strategy") == "09"
    assert packages.series_from_name("03-Part GA Plans") == "03"
    assert packages.series_from_name("12-Structure") == "12"


def test_series_from_name_ignores_non_conforming_templates():
    # Working templates do not follow the convention — typed by hand.
    assert packages.series_from_name("WIP_Plan_1@500") == ""
    assert packages.series_from_name("SK_WIP Plan-1@150") == ""
    assert packages.series_from_name("Setting Out Drawings") == ""


def test_series_from_name_needs_two_digits():
    assert packages.series_from_name("9-Fire Strategy") == ""


@pytest.mark.parametrize("bad", ["", "   ", None])
def test_series_from_name_handles_empty(bad):
    assert packages.series_from_name(bad) == ""


# --- replace_number_prefix ---


def test_replace_number_prefix_changes_only_first_two_digits():
    assert packages.replace_number_prefix("030098", "09") == "090098"
    assert packages.replace_number_prefix("030201", "09") == "090201"


def test_replace_number_prefix_works_for_any_series():
    assert packages.replace_number_prefix("030098", "12") == "120098"


def test_replace_number_prefix_keeps_letters_inside_number():
    # The replacement is positional, not a search for a code: a letter in
    # the middle of the number stays in place.
    assert packages.replace_number_prefix("03S098", "09") == "09S098"


def test_replace_number_prefix_pads_single_digit():
    assert packages.replace_number_prefix("030098", "9") == "090098"


def test_replace_number_prefix_handles_exact_length():
    assert packages.replace_number_prefix("03", "09") == "09"


def test_replace_number_prefix_rejects_short_number():
    # A service sheet numbered "_" has nothing to replace.
    with pytest.raises(RevitDataError):
        packages.replace_number_prefix("_", "09")


@pytest.mark.parametrize("bad", ["", "   ", None])
def test_replace_number_prefix_rejects_empty_number(bad):
    with pytest.raises(RevitDataError):
        packages.replace_number_prefix(bad, "09")


def test_replace_number_prefix_rejects_non_digit_series():
    with pytest.raises(RevitDataError):
        packages.replace_number_prefix("030098", "FS")


# --- classify_view ---


def test_classify_view_duplicates_floor_plan():
    action = packages.classify_view(view("GA - Level 01"), ["Legend"], ["DraftingView"])
    assert action == packages.ACTION_DUPLICATE


def test_classify_view_excludes_legend():
    # Every series has its own legend — another one must not be carried over.
    action = packages.classify_view(
        view("PZT Legend", "Legend"), ["Schedule"], ["Legend"]
    )
    assert action == packages.ACTION_SKIP


def test_classify_view_places_schedule_as_is():
    action = packages.classify_view(
        view("Door schedule", "Schedule"), ["Legend", "Schedule"], []
    )
    assert action == packages.ACTION_PLACE


def test_classify_view_skips_excluded():
    action = packages.classify_view(
        view("Detail 1", "DraftingView"), ["Legend"], ["DraftingView"]
    )
    assert action == packages.ACTION_SKIP


def test_classify_view_prefers_exclusion_over_sharing():
    # A type in both lists is excluded: leaving something out costs less
    # than carrying over the wrong legend.
    action = packages.classify_view(view("L", "Legend"), ["Legend"], ["Legend"])
    assert action == packages.ACTION_SKIP


# --- plan_package ---


def test_plan_package_builds_full_plan():
    sheets = [
        make_sheet("01", "GA - Level 01", group="GA", views=[view("GA - Level 01")]),
        make_sheet("99", "Other sheet", group="Other", views=[view("Other view")]),
    ]
    plan = packages.plan_package(sheets, GA_TO_FS)

    assert len(plan["sheets"]) == 1
    planned = plan["sheets"][0]
    assert planned["new_number"] == "FS-01"
    assert planned["new_name"] == "FS - Level 01"
    assert planned["views"][0]["new_name"] == "FS - Level 01"


def test_plan_package_ignores_sheets_of_other_packages():
    sheets = [make_sheet("1", "A", group="Other", views=[view("Drone View")])]
    plan = packages.plan_package(sheets, GA_TO_FS)

    assert plan["sheets"] == []


def test_plan_package_places_legend_instead_of_skipping_it():
    """A legend moves to the new sheet rather than getting lost.

    It used to land in ``skipped``, and the package came out incomplete: the
    FS sheet was left without the legend the source sheet had.
    """
    sheets = [
        make_sheet(
            "01",
            "GA - Level 01",
            group="GA",
            views=[view("GA - Level 01"), view("PZT Legend", "Legend")],
        )
    ]
    plan = packages.plan_package(sheets, GA_TO_FS)

    views = plan["sheets"][0]["views"]
    assert len(views) == 2
    assert plan["skipped"] == []

    legend = [v for v in views if v["view_type"] == "Legend"][0]
    assert legend["action"] == packages.ACTION_PLACE
    # It is the same element, so the name stays as it was.
    assert legend["new_name"] == "PZT Legend"


def test_plan_package_skips_excluded_with_reason():
    sheets = [
        make_sheet(
            "01",
            "GA - Level 01",
            group="GA",
            views=[view("GA - Level 01"), view("Detail 1", "DraftingView")],
        )
    ]
    plan = packages.plan_package(sheets, GA_TO_FS)

    assert len(plan["sheets"][0]["views"]) == 1
    assert len(plan["skipped"]) == 1
    assert "DraftingView" in plan["skipped"][0]["reason"]
    assert "not transferred" in plan["skipped"][0]["reason"]


def test_plan_package_detects_conflict_with_existing_sheet():
    # Sheet FS01 already exists — a new one with that number cannot be made.
    sheets = [
        make_sheet("GA01", "GA - Level 01", group="GA"),
        make_sheet("FS01", "FS - Level 01", group="FS"),
    ]
    plan = packages.plan_package(sheets, GA_TO_FS)

    assert plan["sheets"] == []
    assert len(plan["conflicts"]) == 1
    assert plan["conflicts"][0]["new_number"] == "FS01"


def test_plan_package_detects_conflict_inside_plan():
    # Two source sheets must not claim one new number.
    sheets = [
        make_sheet("GA01", "GA - Level 01", group="GA"),
        make_sheet("GA01", "GA - Level 01 duplicate", group="GA"),
    ]
    plan = packages.plan_package(sheets, GA_TO_FS)

    assert len(plan["sheets"]) == 1
    assert len(plan["conflicts"]) == 1


def test_plan_package_uses_separate_view_designations():
    """Production model: the view name writes the package unlike the parameter.

    The parameter value is ``03-GA Plans`` while the view is called
    ``GA-Level 01``. Without a separate pair of codes the view name would not
    change at all, and Revit would reject an already taken name right in
    the middle of the transaction.
    """
    options = dict(
        GA_TO_FS,
        source="03-GA Plans",
        target="09-FS",
        number_source="03",
        number_target="09",
        view_source="GA",
        view_target="FS",
        package_param="Sheet Package Number",
    )
    sheets = [
        {
            "number": "030098",
            "name": "Building A - Proposed - Level -01",
            "params": {"Sheet Package Number": "03-GA Plans"},
            "views": [view("GA-Level 01")],
        }
    ]
    plan = packages.plan_package(sheets, options)

    assert plan["sheets"][0]["views"][0]["new_name"] == "FS-Level 01"
    assert plan["renamed_views"] == []


def test_plan_package_avoids_existing_view_names():
    """A view name is taken in the model — the plan gives a suffix, not a crash."""
    sheets = [
        make_sheet("01", "GA - Level 01", group="GA", views=[view("GA - Level 01")])
    ]
    options = dict(GA_TO_FS, existing_view_names={"FS - Level 01"})
    plan = packages.plan_package(sheets, options)

    assert plan["sheets"][0]["views"][0]["new_name"] == "FS - Level 01_1"
    assert plan["renamed_views"] == [
        {"sheet": "01", "planned": "FS - Level 01", "actual": "FS - Level 01_1"}
    ]


def test_plan_package_avoids_collision_inside_plan():
    """Two sheets with same-named views must not ask for one name."""
    sheets = [
        make_sheet("01", "GA - Level 01", group="GA", views=[view("GA - Plan")]),
        make_sheet("02", "GA - Level 02", group="GA", views=[view("GA - Plan")]),
    ]
    plan = packages.plan_package(sheets, GA_TO_FS)

    names = [sheet["views"][0]["new_name"] for sheet in plan["sheets"]]
    assert names == ["FS - Plan", "FS - Plan_1"]


def test_plan_package_marks_unchanged_view_names_as_renamed():
    """A wrong code leaves the name unchanged, but the operation does not fail.

    This is exactly the case that used to bring the transaction down: the
    view name stays as it was, and the source view already holds it.
    """
    sheets = [make_sheet("01", "GA - Level 01", group="GA", views=[view("Plan 01")])]
    options = dict(GA_TO_FS, existing_view_names={"Plan 01"})
    plan = packages.plan_package(sheets, options)

    assert plan["sheets"][0]["views"][0]["new_name"] == "Plan 01_1"
    assert len(plan["renamed_views"]) == 1


def test_plan_package_does_not_rename_placed_views():
    """A legend is placed as the same element — nothing to rename."""
    sheets = [
        make_sheet(
            "01", "GA - Level 01", group="GA", views=[view("PZT Legend", "Legend")]
        )
    ]
    options = dict(GA_TO_FS, existing_view_names={"PZT Legend"})
    plan = packages.plan_package(sheets, options)

    assert plan["sheets"][0]["views"][0]["new_name"] == "PZT Legend"
    assert plan["renamed_views"] == []


def test_plan_package_numbers_series_sequentially():
    """Series numbering: 090000, 090001, 090002 — whatever the source numbers."""
    sheets = [
        make_sheet("00", "GA - Level 00", group="GA"),
        make_sheet("01", "GA - Level 01", group="GA"),
        make_sheet("02", "GA - Level 04", group="GA"),
    ]
    options = dict(GA_TO_FS, numbering=packages.NUMBERING_SERIES, series="09")
    plan = packages.plan_package(sheets, options)

    assert [s["new_number"] for s in plan["sheets"]] == ["090000", "090001", "090002"]


def test_plan_package_series_ignores_source_numbers():
    """The source sheet number has no effect on series numbering at all."""
    sheets = [
        make_sheet("XYZ-999", "GA - A", group="GA"),
        make_sheet("ZZZ-111", "GA - B", group="GA"),
    ]
    options = dict(GA_TO_FS, numbering=packages.NUMBERING_SERIES, series="22")
    plan = packages.plan_package(sheets, options)

    assert [s["new_number"] for s in plan["sheets"]] == ["220000", "220001"]


def test_plan_package_series_orders_by_source_number():
    """The order a Revit collector walks in is undefined — the plan sorts itself.

    The order decides which sheet becomes 0000, so it has to be predictable
    rather than depend on how the model returned the sheets.
    """
    sheets = [
        make_sheet("02", "GA - Level 04", group="GA"),
        make_sheet("00", "GA - Level 00", group="GA"),
        make_sheet("01", "GA - Level 01", group="GA"),
    ]
    options = dict(GA_TO_FS, numbering=packages.NUMBERING_SERIES, series="09")
    plan = packages.plan_package(sheets, options)

    assert [s["source_number"] for s in plan["sheets"]] == ["00", "01", "02"]
    assert [s["new_number"] for s in plan["sheets"]] == ["090000", "090001", "090002"]


def test_plan_package_series_normalizes_single_digit():
    sheets = [make_sheet("00", "GA - Level 00", group="GA")]
    options = dict(GA_TO_FS, numbering=packages.NUMBERING_SERIES, series="9")
    plan = packages.plan_package(sheets, options)

    assert plan["sheets"][0]["new_number"] == "090000"


def test_plan_package_series_supports_custom_start():
    sheets = [make_sheet("00", "GA - Level 00", group="GA")]
    options = dict(
        GA_TO_FS, numbering=packages.NUMBERING_SERIES, series="09", series_start=5
    )
    plan = packages.plan_package(sheets, options)

    assert plan["sheets"][0]["new_number"] == "090005"


def test_plan_package_series_reports_conflict_with_existing_sheet():
    """A series is partly created already — the clash shows before confirmation."""
    sheets = [
        make_sheet("00", "GA - Level 00", group="GA"),
        make_sheet("090000", "FS - Level 00", group="FS"),
    ]
    options = dict(GA_TO_FS, numbering=packages.NUMBERING_SERIES, series="09")
    plan = packages.plan_package(sheets, options)

    assert plan["sheets"] == []
    assert plan["conflicts"][0]["new_number"] == "090000"


def test_plan_package_series_rejects_bad_series():
    options = dict(GA_TO_FS, numbering=packages.NUMBERING_SERIES, series="GA")
    with pytest.raises(RevitDataError):
        packages.plan_package([], options)


def test_plan_package_defaults_to_source_numbering():
    """Without a mode the behaviour stays as before — the code is replaced."""
    sheets = [make_sheet("01", "GA - Level 01", group="GA")]
    plan = packages.plan_package(sheets, GA_TO_FS)

    assert plan["sheets"][0]["new_number"] == "FS-01"


def test_plan_package_names_by_template_on_production_data():
    """Production package 03-GA Plans: view names carry no designation.

    There is nothing to replace, so names get the applied template's name as
    a suffix. The data comes from a real export.
    """
    options = {
        "package_param": "Package Number",
        "source": "03-GA Plans",
        "target": "09-FS",
        "naming": packages.NAMING_BY_TEMPLATE,
        "name_suffix": "FS",
        "shared_view_types": ["Legend", "Schedule"],
        "numbering": packages.NUMBERING_SERIES,
        "series": "09",
    }
    sheets = [
        {
            "number": "030200",
            "name": "Building A - Proposed - Level GF",
            "params": {"Package Number": "03-GA Plans"},
            "views": [view("GF Plan"), view("03 GA General", "Legend")],
        }
    ]
    plan = packages.plan_package(sheets, options)

    planned = plan["sheets"][0]
    assert planned["new_name"] == "Building A - Proposed - Level GF - FS"

    duplicated = [
        v for v in planned["views"] if v["action"] == packages.ACTION_DUPLICATE
    ]
    assert duplicated[0]["new_name"] == "GF Plan - FS"
    # A legend moves as the same element, so its name is left alone.
    placed = [v for v in planned["views"] if v["action"] == packages.ACTION_PLACE]
    assert placed[0]["new_name"] == "03 GA General"
    assert plan["renamed_views"] == []


def test_plan_package_template_naming_survives_second_run():
    """A second run does not grow the suffix, and catches the taken name."""
    options = {
        "package_param": "Package Number",
        "source": "03-GA Plans",
        "target": "09-FS",
        "naming": packages.NAMING_BY_TEMPLATE,
        "name_suffix": "FS",
        "existing_view_names": {"GF Plan - FS"},
    }
    sheets = [
        {
            "number": "030200",
            "name": "Building A - Proposed - Level GF",
            "params": {"Package Number": "03-GA Plans"},
            "views": [view("GF Plan - FS")],
        }
    ]
    plan = packages.plan_package(sheets, options)

    assert plan["sheets"][0]["views"][0]["new_name"] == "GF Plan - FS_1"
    assert len(plan["renamed_views"]) == 1


def test_plan_package_template_naming_requires_suffix():
    options = dict(GA_TO_FS, naming=packages.NAMING_BY_TEMPLATE)
    with pytest.raises(RevitDataError):
        packages.plan_package([], options)


def test_plan_package_defaults_to_replacement_naming():
    """Without a mode the behaviour stays as before — the code is replaced."""
    sheets = [
        make_sheet("01", "GA - Level 01", group="GA", views=[view("GA - Level 01")])
    ]
    plan = packages.plan_package(sheets, GA_TO_FS)

    assert plan["sheets"][0]["new_name"] == "FS - Level 01"
    assert plan["sheets"][0]["views"][0]["new_name"] == "FS - Level 01"


def test_plan_package_prefix_numbering_on_production_data():
    """Production task: 030098 → 090098, 030201 → 090201."""
    options = {
        "package_param": "Package Number",
        "source": "03-GA Plans",
        "target": "09-FS",
        "naming": packages.NAMING_BY_TEMPLATE,
        "name_suffix": "FS",
        "numbering": packages.NUMBERING_PREFIX,
        "series": "09",
    }
    sheets = [
        {
            "number": number,
            "name": "Building A - Proposed - Level X",
            "params": {"Package Number": "03-GA Plans"},
            "views": [],
        }
        for number in ("030098", "030201", "03S098")
    ]
    plan = packages.plan_package(sheets, options)

    assert [s["new_number"] for s in plan["sheets"]] == [
        "090098",
        "090201",
        "09S098",
    ]


def test_plan_package_prefix_numbering_skips_short_number():
    """A sheet numbered shorter than the series code does not stop the operation."""
    options = {
        "package_param": "Package Number",
        "source": "03-GA Plans",
        "target": "09-FS",
        "numbering": packages.NUMBERING_PREFIX,
        "series": "09",
    }
    sheets = [
        {
            "number": "_",
            "name": "TITLE PAGE",
            "params": {"Package Number": "03-GA Plans"},
            "views": [],
        },
        {
            "number": "030098",
            "name": "Building A - Proposed - Level B1",
            "params": {"Package Number": "03-GA Plans"},
            "views": [],
        },
    ]
    plan = packages.plan_package(sheets, options)

    assert [s["new_number"] for s in plan["sheets"]] == ["090098"]
    assert len(plan["conflicts"]) == 1
    assert plan["conflicts"][0]["number"] == "_"


def test_plan_package_keeps_sheet_without_views():
    sheets = [make_sheet("01", "GA - Level 01", group="GA")]
    plan = packages.plan_package(sheets, GA_TO_FS)

    assert plan["sheets"][0]["views"] == []


def test_plan_package_rejects_same_source_and_target():
    options = dict(GA_TO_FS, target="GA")
    with pytest.raises(RevitDataError):
        packages.plan_package([], options)


def test_plan_package_rejects_missing_package_names():
    with pytest.raises(RevitDataError):
        packages.plan_package([], {"package_param": "Sheet Group"})


def test_plan_package_rejects_bad_input():
    with pytest.raises(RevitDataError):
        packages.plan_package("not a list", GA_TO_FS)


def test_plan_package_passes_revit_elements_through():
    """Revit objects pass through the plan untouched — revit_utils reads them.

    The naming rules work with strings only, but sheets cannot be created
    without the elements themselves, so the plan carries them along.
    """
    sheet_element = object()
    view_element = object()
    sheets = [
        {
            "number": "01",
            "name": "GA - Level 01",
            "titleblock": "A1 metric",
            "params": {"Sheet Group": "GA"},
            "views": [
                {
                    "name": "GA - Level 01",
                    "view_type": "FloorPlan",
                    "element": view_element,
                }
            ],
            "element": sheet_element,
        }
    ]
    plan = packages.plan_package(sheets, GA_TO_FS)

    assert plan["sheets"][0]["element"] is sheet_element
    assert plan["sheets"][0]["views"][0]["element"] is view_element


def test_plan_package_passes_viewport_center_through():
    """The viewport position reaches creation untouched."""
    center = object()
    sheets = [
        {
            "number": "01",
            "name": "GA - Level 01",
            "titleblock": "A1 metric",
            "params": {"Sheet Group": "GA"},
            "views": [
                {
                    "name": "GA - Level 01",
                    "view_type": "FloorPlan",
                    "viewport_center": center,
                }
            ],
        }
    ]
    plan = packages.plan_package(sheets, GA_TO_FS)

    assert plan["sheets"][0]["views"][0]["viewport_center"] is center


def test_plan_package_on_production_model_scheme():
    """Production model: the parameter and the number write the package differently.

    The parameter value is ``03-GA Plans`` while the sheet number starts with
    ``03``. Without separate codes for the number the result would be
    ``09-FS030098`` instead of ``090098``.
    """
    options = {
        "package_param": "Sheet Package Number",
        "source": "03-GA Plans",
        "target": "09-FS",
        "number_source": "03",
        "number_target": "09",
        "sheet_name_replacements": [("Proposed", "Fire Strategy")],
        "excluded_view_types": ["Legend"],
    }
    sheets = [
        {
            "number": "030098",
            "name": "Building A - Proposed - Level -01",
            "titleblock": "A1 metric",
            "params": {"Sheet Package Number": "03-GA Plans"},
            "views": [view("GA-Level 01")],
        }
    ]
    plan = packages.plan_package(sheets, options)

    planned = plan["sheets"][0]
    assert planned["new_number"] == "090098"
    assert planned["new_name"] == "Building A - Fire Strategy - Level -01"


def test_plan_package_on_real_test_model_data():
    """Check on data from a real export of the test model."""
    sheets = [
        make_sheet("00", "GA - Level 00", group="GA", views=[view("GA - Level 00")]),
        make_sheet("01", "GA - Level 01", group="GA", views=[view("GA - Level 01")]),
        make_sheet("02", "GA - Level 04", group="GA", views=[view("GA - Level 04")]),
        make_sheet("1", "A", views=[view("Drone View")]),
        make_sheet("8", "Smart Home", views=[view("Smart Home Legend", "Legend")]),
    ]
    plan = packages.plan_package(sheets, GA_TO_FS)

    # Sheets without Sheet Group=GA do not get into the package.
    assert len(plan["sheets"]) == 3
    assert [s["new_name"] for s in plan["sheets"]] == [
        "FS - Level 00",
        "FS - Level 01",
        "FS - Level 04",
    ]
    # Numbers 00/01/02 hold no package code — they get a prefix.
    assert [s["new_number"] for s in plan["sheets"]] == ["FS-00", "FS-01", "FS-02"]
    assert plan["conflicts"] == []


# --- build_plan_rows / summarize_plan ---


def test_build_plan_rows_creates_row_per_view():
    plan = {
        "sheets": [
            {
                "source_number": "01",
                "source_name": "GA - Level 01",
                "new_number": "FS01",
                "new_name": "FS - Level 01",
                "views": [
                    {
                        "source_name": "GA - Level 01",
                        "new_name": "FS - Level 01",
                        "action": packages.ACTION_DUPLICATE,
                    }
                ],
            }
        ]
    }
    rows = packages.build_plan_rows(plan)

    assert rows == [
        [
            "01 — GA - Level 01",
            "FS01 — FS - Level 01",
            "GA - Level 01",
            "FS - Level 01",
            "copy",
        ]
    ]


def test_build_plan_rows_marks_placed_views():
    plan = {
        "sheets": [
            {
                "source_number": "01",
                "source_name": "GA - Level 01",
                "new_number": "FS01",
                "new_name": "FS - Level 01",
                "views": [
                    {
                        "source_name": "PZT Legend",
                        "new_name": "PZT Legend",
                        "action": packages.ACTION_PLACE,
                    }
                ],
            }
        ]
    }
    assert packages.build_plan_rows(plan)[0][4] == "place as is"


def test_build_plan_rows_keeps_sheet_without_views():
    plan = {
        "sheets": [
            {
                "source_number": "01",
                "source_name": "GA - Level 01",
                "new_number": "FS01",
                "new_name": "FS - Level 01",
                "views": [],
            }
        ]
    }
    assert packages.build_plan_rows(plan)[0][2] == "—"


def test_summarize_plan_counts_everything():
    plan = {
        "sheets": [{"views": [{}, {}]}, {"views": [{}]}],
        "skipped": [{}],
        "conflicts": [{}, {}],
    }
    summary = packages.summarize_plan(plan)

    assert "Sheets to create: 2" in summary
    assert "Views to duplicate: 3" in summary
    assert "Views skipped: 1" in summary
    assert "Number conflicts: 2" in summary


def test_summarize_plan_separates_placed_views():
    plan = {
        "sheets": [
            {
                "views": [
                    {"action": packages.ACTION_DUPLICATE},
                    {"action": packages.ACTION_PLACE},
                ]
            }
        ]
    }
    summary = packages.summarize_plan(plan)

    assert "Views to duplicate: 1" in summary
    assert "Views to place without duplication: 1" in summary


def test_summarize_plan_reports_renamed_views():
    plan = {"sheets": [], "renamed_views": [{}, {}]}
    assert "View names changed because they were taken: 2" in (
        packages.summarize_plan(plan)
    )


def test_summarize_plan_omits_empty_sections():
    summary = packages.summarize_plan({"sheets": [], "skipped": [], "conflicts": []})

    assert "skipped" not in summary
    assert "conflicts" not in summary
    assert "View names" not in summary


# --- count_views_by_action ---


def test_count_views_by_action_defaults_missing_action_to_duplicate():
    plan = {"sheets": [{"views": [{}, {"action": packages.ACTION_PLACE}]}]}
    counts = packages.count_views_by_action(plan)

    assert counts[packages.ACTION_DUPLICATE] == 1
    assert counts[packages.ACTION_PLACE] == 1
