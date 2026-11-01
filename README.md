# pyRevit tools for Revit

A pyRevit extension with four tools for repetitive architectural documentation
work in Revit, tested on large multi-building models. Each one shows its plan
before it touches the model, and a whole run undoes with one Ctrl+Z.

## Tools

| Tool | What it does |
| --- | --- |
| [Create Package](CompanyTools.extension/Bureau.tab/Sheets.panel/CreatePackage.pushbutton/README.md) | Builds a new sheet package from an existing one: sheets, metadata, renamed views, view template, numbering |
| [Joinery Views](CompanyTools.extension/Bureau.tab/Sheets.panel/JoineryViews.pushbutton/README.md) | Creates sections, elevations from the free sides, a callout and a 3D view for each selected joinery item |
| [Tag Rooms](CompanyTools.extension/Bureau.tab/Annotation.panel/TagRooms.pushbutton/README.md) | Tags every untagged room in the active plan, including rooms in groups and visible Revit links |
| [Same Places](CompanyTools.extension/Bureau.tab/Model.panel/SamePlaces.pushbutton/README.md) | Finds the same elements on other floors, by position and type, and saves them as selection sets for use inside Edit Group |

## How it is built

Code that needs Revit is kept apart from code that does not:

- `lib/company_lib/revit_utils.py` talks to the Revit API and can only run inside
  Revit.
- `packages.py`, `element_views.py`, `room_tags.py`, `group_places.py` and
  `inspection.py` hold the rules. They take and return plain Python data, so they
  are unit-tested in ordinary CPython and in CI, without a Revit licence.
- Each button's `script.py` handles the dialogs and the order of the steps.

```text
CompanyTools.extension/
├── Bureau.tab/
│   ├── Annotation.panel/TagRooms.pushbutton/
│   ├── Model.panel/SamePlaces.pushbutton/
│   └── Sheets.panel/
│       ├── CreatePackage.pushbutton/
│       └── JoineryViews.pushbutton/
├── lib/company_lib/
└── extension.json
tests/      Unit tests for the rule modules
tools/      Checks and release packaging
```

The code stays within the common subset of Python 2.7 and 3, because pyRevit can
run it on either IronPython engine. `tools/check_py27.py` enforces this.

## Install

Requires [pyRevit](https://github.com/pyrevitlabs/pyRevit). Tag Rooms and Same
Places need Revit 2024 or later; Create Package and Joinery Views declare 2021.

1. Clone or download this repository.
2. In pyRevit, open **Settings → Custom Extension Directories** and add the
   repository folder. Add the folder *containing* `CompanyTools.extension`, not
   the extension folder itself.
3. Press **Save Settings and Reload**. The **Bureau** tab appears on the ribbon.

## Development

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt

python tools/check.py        # black, isort, flake8, pytest, manifests, Python 2.7
python tools/check.py --fix  # format first, then check
```

CI runs the same checks on every push.
