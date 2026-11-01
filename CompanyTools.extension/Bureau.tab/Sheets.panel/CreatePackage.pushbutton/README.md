# Create Package

## What it does
Creates a sheet package from an existing one: it finds the sheets of the
source package, creates a **new** sheet for each with the same titleblock and
metadata, duplicates the placed views with new names and applies the target
view template to them.

Sheets are created from scratch (`ViewSheet.Create`) rather than duplicated:
duplicating a sheet drags along placed views and legends that would then have
to be detached.

## When to use it
When a related set has to be issued from a finished set of plans — for
example, a fire strategy (FS) from the general arrangement plans (GA).

## Input and output
- Input: the active Revit document. The source package is chosen in a dialog
  from the ones in the model.
- Output: new sheets with placed views. Before the model changes, a table shows
  which view goes onto which sheet, and confirmation is requested.

## Workflow
1. The tool reads the sheets and finds the package parameter. If the parameter
   from `SHEET_PACKAGE_PARAMETER` is not in the model, it offers a choice among
   the **actual** sheet parameters, so a typo does not look like "no sheets
   found".
2. The dialog shows the packages in the model with their sheet counts.
3. A **view template** is chosen from those in the project. It decides almost
   everything else, see below.
4. The **numbering method** is chosen; the series number is already filled in
   from the template name.
5. The plan is built. The preview table shows the future names and whether each
   view will be **copied** or **placed as is**.
6. The confirmation shows the number range and the template. After it, all the
   work runs in one transaction.

## The view template decides three things

Where template names start with a series number, everything that used to be
typed by hand follows from one choice:

| From template `09-Fire Strategy` | What it gives |
| --- | --- |
| `09-Fire Strategy` | The new package code — the parameter value on the new sheets |
| `09-Fire Strategy` | The suffix of sheet and view names |
| `09` | The series number for numbering |

The series number is only a default and can be changed. Working templates that
do not follow the convention (`WIP_Plan_1@500`) get the number typed by hand. If
no template is chosen, the package code is asked for separately.

## Numbering new sheets
Two methods to choose from.

**Replace the first two digits.** Only the first two positions change, and the
rest of the number is kept:

| Source | Series `09` | Series `12` |
| --- | --- | --- |
| `030098` | `090098` | `120098` |
| `030201` | `090201` | `120201` |
| `03S098` | `09S098` | `12S098` |

The replacement is **positional**, not a search for a code, so a letter inside
the number stays in place, and the last digits still show which source sheet the
new one corresponds to. A sheet numbered with fewer than two characters (such as
a service sheet `_`) goes to "Will not be done" with a reason, and the rest are
created.

**Series numbering, `XXYYYY`.** `XX` is the series number and `YYYY` the running
number within the series, starting from `0000`: `090000`, `090001`, `090002`.
Source numbers are not used at all. Sheets are ordered by source sheet number,
because the order a Revit collector returns them in is undefined. Known series
codes come from `PACKAGE_SERIES_CODES` as defaults, and typing `9` gives `09`.

## Sheet and view names
By default (`NAMING_MODE = "template"`) the name of the chosen view template is
appended to the source name:

| Source | Result |
| --- | --- |
| View `GF Plan` | `GF Plan - FS` |
| Sheet `Building A - Proposed - Level GF` | `Building A - Proposed - Level GF - FS` |

The suffix comes from the template applied in the same operation, so the name
cannot drift from the appearance. A second run does not produce
`GF Plan - FS - FS`. Schedules keep their names: the same element goes onto the
new sheet.

The alternative is `NAMING_MODE = "replacement"`: the package code in the name
is replaced (`GA - Level 01` → `FS - Level 01`). It only works when the name
really contains that code.

## Sheet orientation
Orientation is set by an **instance parameter** of the titleblock.
`ViewSheet.Create` takes only the type and places an instance with default
values, so the titleblock's instance parameters are copied from the source
sheet.

## Legends are not carried over
Different series use **different** legends, so the source legend does not go
onto the new sheets. This is a decision, not a technical limit: a wrong legend
is worse than none, because the sheet looks finished while its key refers to
another discipline. Skipped legends are listed **before** confirmation, with the
sheet and the reason.

## How views are handled
| View type | What happens |
| --- | --- |
| Plans, sections, elevations, 3D | Duplicated, renamed, given the target template |
| Schedules (`SHARED_VIEW_TYPES`) | Placed on the new sheet as **the same element** |
| `EXCLUDED_VIEW_TYPES` | Not carried over; the reason is shown before confirmation |

The view template itself is made in Revit by hand; the tool only offers a ready
one. Choosing **no template** keeps the appearance inherited from the source.

## Settings
Packages are chosen in dialogs, so `config.py` holds only what cannot be derived
from the model:

| Constant | Purpose |
| --- | --- |
| `SHEET_PACKAGE_PARAMETER` | The parameter grouping sheets into packages (a search hint) |
| `SOURCE_PACKAGE` / `TARGET_PACKAGE` | Defaults in the dialog |
| `NUMBER_SOURCE_PACKAGE` / `NUMBER_TARGET_PACKAGE` | The package code in the sheet number, if it differs from the parameter value |
| `VIEW_SOURCE_PACKAGE` / `VIEW_TARGET_PACKAGE` | The same for view names |
| `SHEET_NUMBER_SEPARATOR` | Separator for numbers without a package code |
| `SHEET_NAME_REPLACEMENTS` | Replacements in the sheet name |
| `PACKAGE_SERIES_CODES` | Series codes (`GA` → `02`) for `XXYYYY` numbering |
| `SHARED_VIEW_TYPES` | View types placed on the new sheet as the same element |
| `EXCLUDED_VIEW_TYPES` | View types that are not carried over |
| `TARGET_VIEW_TEMPLATE` | The view template marked as the default in the dialog |

The name and number overrides describe one **specific** pair of packages, so they
apply only when the pair chosen in the dialog matches `SOURCE_PACKAGE` /
`TARGET_PACKAGE`. Applied to another pair, they would corrupt names silently.

## Known limitations
- **View names are unique in Revit.** If a target name is taken, the view gets a
  suffix (`FS - Level 01_1`) rather than being lost. All such cases are listed
  before confirmation.
- **Replacements follow word boundaries**: `GA` → `FS` leaves `GARAGE` alone. In
  return, a code stuck to neighbouring text will not be found.
- **Viewports go where the source ones stood.** If a position cannot be read, the
  view goes to the centre of the sheet so it is not lost.
- **Sheet number clashes** are found in advance and shown before confirmation;
  those sheets are skipped. Series numbering always starts from `0000`, so a
  repeat run shows clashes instead of creating duplicates, and does not continue
  a partly created series.
- If a number is taken during creation (by a placeholder or a sheet added after
  the plan was built), the sheet gets a suffix, and every such case is reported.
- A view or sheet that cannot be created does not stop the operation: the reason
  goes to the error section.
