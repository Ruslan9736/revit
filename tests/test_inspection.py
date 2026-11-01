# -*- coding: utf-8 -*-
"""Unit tests for finding the package parameter (no Revit API)."""

from company_lib import inspection

# --- normalize_param_name / find_package_parameter ---


def test_normalize_strips_spaces_case_and_separators():
    assert inspection.normalize_param_name(" Sheet_Package-Number ") == (
        "sheetpackagenumber"
    )


def test_find_package_parameter_prefers_user_choice():
    names = ["Sheet Package Number", "Zone"]
    assert inspection.find_package_parameter(names, preferred="Zone") == "Zone"


def test_find_package_parameter_ignores_user_choice_when_absent():
    # The user may have made a typo — auto-detection takes over then.
    names = ["Sheet Package Number"]
    assert (
        inspection.find_package_parameter(names, preferred="No such name")
        == "Sheet Package Number"
    )


def test_find_package_parameter_matches_known_candidate():
    names = ["Zone", "Package Number", "Level"]
    assert inspection.find_package_parameter(names) == "Package Number"


def test_find_package_parameter_survives_spacing_difference():
    # The real name in the model may differ in spacing or case.
    names = ["sheet  package  number"]
    assert inspection.find_package_parameter(names) == "sheet  package  number"


def test_find_package_parameter_falls_back_to_substring():
    names = ["Zone", "Drawing Package Code"]
    assert inspection.find_package_parameter(names) == "Drawing Package Code"


def test_find_package_parameter_returns_none_when_nothing_matches():
    assert inspection.find_package_parameter(["Zone", "Level"]) is None


def test_find_package_parameter_handles_empty_input():
    assert inspection.find_package_parameter([]) is None


# --- collect_param_names ---


# --- group_sheets_by_package ---


# --- summarize_packages ---


# --- build_sheet_rows ---


# --- build_param_rows ---


# --- build_csv_rows ---


# --- format_csv / escape_csv_value ---
