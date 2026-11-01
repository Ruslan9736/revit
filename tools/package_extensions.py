# -*- coding: utf-8 -*-
"""Builds release zip archives for every .extension in the repository.

Usage:
    python tools/package_extensions.py --out dist/
"""
import argparse
import json
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".git", "__pycache__", ".pytest_cache"}


def iter_extensions(repo_root):
    """Finds all *.extension folders in the repository root."""
    for path in sorted(repo_root.glob("*.extension")):
        if path.is_dir():
            yield path


def read_version(extension_dir):
    """Reads the version from extension.json ('0.0.0' by default)."""
    manifest = extension_dir / "extension.json"
    if not manifest.exists():
        return "0.0.0"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    return data.get("version", "0.0.0")


def package_extension(extension_dir, out_dir):
    """Builds a zip archive for one extension."""
    out_dir.mkdir(parents=True, exist_ok=True)
    version = read_version(extension_dir)
    archive_name = "{}-v{}.zip".format(extension_dir.stem, version)
    archive_path = out_dir / archive_name

    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in extension_dir.rglob("*"):
            if any(part in EXCLUDE_DIRS for part in path.parts):
                continue
            if path.is_file():
                zf.write(path, path.relative_to(extension_dir.parent))

    return archive_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="dist", help="Folder for the archives")
    args = parser.parse_args()

    out_dir = REPO_ROOT / args.out
    for extension_dir in iter_extensions(REPO_ROOT):
        archive_path = package_extension(extension_dir, out_dir)
        print("Built: {}".format(archive_path))


if __name__ == "__main__":
    main()
