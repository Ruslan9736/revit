# -*- coding: utf-8 -*-
"""Finds the sheet parameter that holds the package number — no Revit API here.

The parameter is named differently from project to project, so the name is
worked out from the names the sheets actually have. The rule is covered by
unit tests in ordinary CPython (see ``tests/test_inspection.py``).
"""

from __future__ import absolute_import, division, unicode_literals

#: Names of the "package number" parameter seen in the office projects.
#: The order matters: the first match wins.
#:
#: This is DATA, not interface text: the strings are compared against the
#: parameter names in the model, and in a Russian Revit those names are
#: Russian. Translating them would break the search.
PACKAGE_PARAMETER_CANDIDATES = [
    "Sheet Package Number",
    "Package Number",
    "Sheet Package",
    "Номер пакета",
    "Пакет",
]

#: Substrings used to look for the package parameter when nothing matches
#: ``PACKAGE_PARAMETER_CANDIDATES`` exactly.
PACKAGE_PARAMETER_HINTS = ["package", "пакет"]


def normalize_param_name(name):
    """Reduces a parameter name to a form fit for loose comparison.

    ``LookupParameter`` searches by the exact string, so the original names
    are never changed — the normalisation is only there to *guess* which of
    the sheet parameters holds the package number.

    Args:
        name (str): The original parameter name.

    Returns:
        str: The name in lower case without spaces, hyphens or underscores.
    """
    lowered = (name or "").strip().lower()
    for char in (" ", "_", "-"):
        lowered = lowered.replace(char, "")
    return lowered


def find_package_parameter(param_names, preferred=None):
    """Works out which sheet parameter holds the package number.

    The exact parameter name differs between projects, and it is easy to get
    wrong: ``LookupParameter`` does not normalise the string and silently
    returns ``None``. So the name is looked for in three passes — what the
    user asked for, the list of known variants, then a substring search.

    Args:
        param_names (list[str]): Parameter names actually found on the sheet.
        preferred (str): The name given by the user. It wins, but only if
            the sheet really has such a parameter.

    Returns:
        str: The parameter name as written in the model, or ``None`` when
        nothing similar was found.
    """
    names = list(param_names or [])
    normalized = {}
    for name in names:
        # The first match wins: a sheet can carry parameters that differ
        # only in case or in spacing.
        normalized.setdefault(normalize_param_name(name), name)

    if preferred:
        exact = normalized.get(normalize_param_name(preferred))
        if exact:
            return exact

    for candidate in PACKAGE_PARAMETER_CANDIDATES:
        exact = normalized.get(normalize_param_name(candidate))
        if exact:
            return exact

    for hint in PACKAGE_PARAMETER_HINTS:
        for name in names:
            if hint in normalize_param_name(name):
                return name

    return None
