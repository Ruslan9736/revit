# -*- coding: utf-8 -*-
"""Runs the same checks as CI, locally, with one command.

Usage:
    python tools/check.py          # check
    python tools/check.py --fix    # format first, then check

Why a script rather than a pre-commit hook: a hook gets in the way of
``git commit`` — it rewrites files and aborts the commit, which is
confusing. It also covers only black/isort/flake8, while the tests and
manifest validation still have to be run by hand. All the checks are
gathered here, and none of them touches git.

Checks run from fast to slow: there is no point waiting for the tests if
the code does not pass formatting.
"""
import argparse
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

#: Checks in running order: (name, arguments after the interpreter).
#: They are called through ``sys.executable -m`` rather than by command
#: name: that uses the Python running this script, and it does not matter
#: whether black and flake8 are on PATH.
CHECKS = [
    ("black", ["-m", "black", "--check", "."]),
    ("isort", ["-m", "isort", "--check-only", "."]),
    ("flake8", ["-m", "flake8", "."]),
    ("pytest", ["-m", "pytest", "-q"]),
    ("manifests", ["tools/validate_manifests.py"]),
    ("python 2.7", ["tools/check_py27.py"]),
]

#: Formatters for --fix mode. They change files, so they run only when
#: explicitly asked for.
FORMATTERS = [
    ("black", ["-m", "black", "."]),
    ("isort", ["-m", "isort", "."]),
]

#: Hints on what to do when a check fails.
HINTS = {
    "black": "run: python tools/check.py --fix",
    "isort": "run: python tools/check.py --fix",
    "flake8": "fix by hand — flake8 only reports, it does not format",
    "pytest": "see the output above: assert shows expected and actual",
    "manifests": "check bundle.yaml — usually a missing title, tooltip or en_us",
    "python 2.7": "the extension must also work on the IronPython 2.7 engine",
}


def run(args):
    """Runs a command in the repository root.

    Args:
        args (list[str]): Arguments after ``sys.executable``.

    Returns:
        tuple[int, str]: Exit code and combined output.
    """
    result = subprocess.run(
        [sys.executable] + args,
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    )
    return result.returncode, result.stdout or ""


def report_failure(name, output):
    """Prints the output of a failed check and the hint for it."""
    print("")
    print("--- {} ---".format(name))
    print(output.rstrip() or "(empty output)")
    hint = HINTS.get(name)
    if hint:
        print("")
        print("  What to do: {}".format(hint))
    print("")


def apply_formatters():
    """Runs black and isort in file-editing mode."""
    print("Formatting...")
    for name, args in FORMATTERS:
        code, output = run(args)
        if code != 0:
            print("  {}: could not be run".format(name))
            print(output.rstrip())
            return False
        # Both tools write their summary on the last line of the output.
        last = [line for line in output.splitlines() if line.strip()]
        print("  {}: {}".format(name, last[-1] if last else "done"))
    print("")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fix",
        action="store_true",
        help="Format the code with black and isort first, then check",
    )
    args = parser.parse_args()

    if args.fix and not apply_formatters():
        return 1

    failed = []
    for name, command in CHECKS:
        code, output = run(command)
        if code == 0:
            print("  OK    {}".format(name))
            continue

        # ModuleNotFoundError means the tool is not installed — that is not
        # "the code is bad" but "the environment is not ready".
        if "No module named" in output:
            print("  MISSING {} — not installed".format(name))
            failed.append((name, "install: pip install -r requirements-dev.txt"))
            continue

        print("  FAIL  {}".format(name))
        failed.append((name, output))

    print("")
    if not failed:
        print("All green — safe to commit.")
        return 0

    for name, output in failed:
        report_failure(name, output)

    print("Checks failed: {} of {}.".format(len(failed), len(CHECKS)))
    print("CI on GitHub will fail on the same thing — fix it before pushing.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
