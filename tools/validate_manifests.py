# -*- coding: utf-8 -*-
"""Checks the required fields of extension.json and bundle.yaml before a merge.

Usage:
    python tools/validate_manifests.py
"""
import json
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent

REQUIRED_EXTENSION_FIELDS = ["name", "version"]
REQUIRED_BUNDLE_FIELDS = ["title", "tooltip"]

#: bundle.yaml fields that pyRevit allows to be given as a dictionary of
#: language codes (``_resolve_locale`` in ``pyrevit/extensions/genericcomps.py``).
LOCALIZABLE_BUNDLE_FIELDS = ["title", "tooltip", "help_url"]

#: Language code that every localised field must have.
#:
#: ``get_locale_string`` tries the codes of the current locale, then those of
#: the default locale (``en_us``), and if none is found it reaches the end of
#: the loop and returns ``None``. Not an empty string and not the original
#: text. A button title that becomes ``None`` breaks the ribbon silently, and
#: only for someone whose language did not match — not for the author.
FALLBACK_LOCALE = "en_us"


def validate_extension_json(path):
    errors = []
    data = json.loads(path.read_text(encoding="utf-8"))
    for field in REQUIRED_EXTENSION_FIELDS:
        if not data.get(field):
            errors.append("{}: missing required field '{}'".format(path, field))
    return errors


def validate_bundle_yaml(path):
    errors = []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for field in REQUIRED_BUNDLE_FIELDS:
        if not data.get(field):
            errors.append("{}: missing required field '{}'".format(path, field))

    for field in LOCALIZABLE_BUNDLE_FIELDS:
        value = data.get(field)
        if not isinstance(value, dict):
            # A plain string — the field is not localised, nothing to check.
            continue
        if not value.get(FALLBACK_LOCALE):
            errors.append(
                "{}: localised field '{}' has no '{}' key — "
                "pyRevit would return None instead of text".format(
                    path, field, FALLBACK_LOCALE
                )
            )
        for locale_code, text in value.items():
            if not (text or "").strip():
                errors.append(
                    "{}: field '{}' is empty for language '{}'".format(
                        path, field, locale_code
                    )
                )
    return errors


def main():
    errors = []

    for path in REPO_ROOT.glob("*.extension/extension.json"):
        errors.extend(validate_extension_json(path))

    for path in REPO_ROOT.glob("*.extension/**/*.pushbutton/bundle.yaml"):
        errors.extend(validate_bundle_yaml(path))

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        sys.exit(1)

    print("All manifests are valid.")


if __name__ == "__main__":
    main()
