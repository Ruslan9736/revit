# -*- coding: utf-8 -*-
"""Checks that the extension code stays compatible with Python 2.7.

Why this is needed. The extension runs on the pyRevit engine, and the engine
differs between machines: IPY342 (IronPython 3) on one Revit installation,
IronPython 2.7 by default on another. The same file has to work on
both, so the code stays within the common subset of Python 2.7 and
Python 3.

Installing Python 2.7 just for this is not worth it: it is out of support,
and pytest for it would be ancient. Here the code is parsed with the stock
``ast`` on Python 3, and constructs that do not exist in 2.7 are rejected.

What the check does NOT catch: runtime differences — the behaviour of
``dict.keys()``, the ``csv`` module, the built-in ``open``. Those have to
be kept in mind; the known places are marked with comments in the code.

Usage:
    python tools/check_py27.py
"""
import ast
import io
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EXTENSION = REPO_ROOT / "CompanyTools.extension"

#: Required import. Without ``unicode_literals`` string literals become
#: bytes in 2.7: Cyrillic in parameter names would stop matching what
#: Revit returns, and typography in the interface would turn into garbage.
#: ``division`` guards against integer division, which in 2.7 silently
#: drops the fractional part.
REQUIRED_FUTURES = {"absolute_import", "division", "unicode_literals"}

#: Syntax nodes that do not exist in Python 2.7.
FORBIDDEN_NODES = [
    ("JoinedStr", "f-string"),
    ("FormattedValue", "f-string"),
    ("NamedExpr", "operator :="),
    ("AsyncFunctionDef", "async def"),
    ("Await", "await"),
    ("AnnAssign", "variable annotation"),
    ("MatMult", "operator @"),
    ("Starred", "* unpacking outside a call"),
]


def _check_futures(tree):
    """Returns the list of missing ``__future__`` imports."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            found.update(alias.name for alias in node.names)
    return sorted(REQUIRED_FUTURES - found)


def _check_syntax(tree):
    """Returns the list of Python 3 constructs found."""
    forbidden = dict(FORBIDDEN_NODES)
    issues = []
    for node in ast.walk(tree):
        name = type(node).__name__
        if name in forbidden:
            # Starred inside a call is valid in 2.7 too — f(*args).
            if name == "Starred" and isinstance(getattr(node, "ctx", None), ast.Load):
                continue
            issues.append((node.lineno, forbidden[name]))

        if isinstance(node, ast.FunctionDef):
            if node.returns is not None:
                issues.append((node.lineno, "return type annotation"))
            args = node.args
            if getattr(args, "kwonlyargs", None):
                issues.append((node.lineno, "keyword-only argument"))
            if any(arg.annotation is not None for arg in args.args):
                issues.append((node.lineno, "argument annotation"))
    return issues


def main():
    errors = []
    checked = 0

    for path in sorted(EXTENSION.rglob("*.py")):
        with io.open(str(path), encoding="utf-8") as handle:
            source = handle.read()
        tree = ast.parse(source, filename=str(path))
        checked += 1
        relative = path.relative_to(REPO_ROOT)

        for missing in _check_futures(tree):
            errors.append(
                "{}: missing __future__ import '{}'".format(relative, missing)
            )
        for lineno, what in sorted(set(_check_syntax(tree))):
            errors.append("{}:{}: {}".format(relative, lineno, what))

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        print(
            "\nThese constructs would break the extension on IronPython 2.7.",
            file=sys.stderr,
        )
        sys.exit(1)

    print("Compatible with Python 2.7: {} files checked.".format(checked))


if __name__ == "__main__":
    main()
