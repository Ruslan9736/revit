# Joinery Views

## What it does
Creates a drawing set for every selected element:

| View | What it is |
|---|---|
| `<Name> - Section1` | Longitudinal section — along the longer side, right through the centre |
| `<Name> - Section2` | Cross section — across it, also through the centre |
| `<Name> - Elevation1…4` | An elevation from each free side — one to four |
| `<Name> - Callout1` | Callout in plan covering the whole element |
| `<Name> - 3Dview1` | 3D view of the element, isometric |

That is five to eight views per element: a cupboard built into a niche
gets one elevation, a corner unit two, an island four.

`<Name>` is the element's type name; when the type has no name of its
own, the family name is used. The shared prefix keeps the set together in
the project browser: the views sort alphabetically and land next to each
other. The number is the first free one in the project, so a second run
on the same element gives `Section3`, `Section4`.

The family name is not part of the prefix: in a joinery model the family
is usually a generic container (`Generic Model`, `Casework`), and in every
view name it would be a word that says nothing and makes the title under
the drawing on the sheet longer.

## When to use it
When joinery — fitted furniture, counters, cupboards — needs a full set
of drawings, and drawing them by hand takes time and makes it easy to get
the orientation wrong.

## How to use it
1. Select one or more elements (or run the button with nothing selected
   and click the elements).
2. In the window, pick view templates for the sections, elevations,
   callout and 3D view — see "View templates".
3. The output window shows the plan: elements with their sizes and free
   sides, the list of views, the templates chosen, and anything that
   cannot be created. Confirm.
4. After creation the output window shows the report, and a copy is saved
   to a file — see "Report".

All the views of a batch are created in one transaction: if the result is
not what you wanted, **one Ctrl+Z** removes all of it.

## Batches
View templates are chosen **once for the whole batch**. The work runs
behind a progress bar that can be stopped; the sets already created are
kept. A view Revit refuses does not abort the batch — the reason goes into
the report. Elements that cannot be drawn (not loadable family instances,
no geometry, no name) are listed before the confirmation and do not hold
up the rest.

## Which sides get an elevation
Which side of an element is its "front" is not recorded in the model. What
stands next to it can be measured, so the tool draws an elevation from
every side that is **not covered as a whole**.

A probe 50 mm deep stands in front of each face. The face is cut into a
3 × 3 grid, across its width and up its height, and a side counts as
blocked only when **all nine** cells are hit:

- a wall behind the cupboard, a neighbouring unit of the same height — no
  elevation;
- a bench in front of a wardrobe, a base unit beside a tall one, a column
  at one corner — an elevation is drawn;
- a bedside table under a shelf does not affect the shelf: the probe spans
  the shelf's height only.

The marker circle and the elevation line stand 200 mm from the face
(`ELEMENT_VIEW_ELEVATION_CLEARANCE_MM`) — they cannot be separated, moving
the marker takes the line with it. In the report each elevation carries
its bearing ("looks 90°"), which makes it easy to match against the plan.

## Sections
The longitudinal section cuts along the element's longer horizontal side,
the cross section across it; both pass right through the centre. The crop
region and the annotation crop are switched on, so levels and other
sections do not stretch the drawing across the whole building.

## Callout
**Which plan.** In order: a plan of the element's level, then the view
open on screen, then the kind of plan (floor, area, structural, ceiling),
then a primary view over a dependent one. The plan chosen is shown in the
"Plan for markers and callout" column.

**In a floor plan** it is an ordinary callout of the detail view type.

**In an area plan** an ordinary callout is not possible through the API:
Revit answers "Non-reference callouts are not allowed in parent views of
this type", although one can be drawn by hand. So the tool creates a **new
area plan** of the same area scheme and level, crops it to the element,
and places a **reference callout** to it in the original plan. It looks
like an ordinary callout, with two differences:

- deleting the callout symbol does not delete the view — remove it from
  the browser separately;
- the new plan does not inherit the original's settings, only the
  template chosen for the callout.

## 3D view
Isometric, not perspective: a perspective view cannot go onto a sheet
without locking its orientation. The view is limited by a section box
aligned to the element, with its outline hidden.

The camera looks from where the element can be seen:

- one free side — from that side;
- two adjacent ones — from their corner;
- all four, or two opposite ones — from the corner set by the family axes.
  Here the "front" comes from a reference plane named `Front` in the
  family, or, without one, from `FacingOrientation`, which is right about
  half the time.

Families with no `Front` plane are listed in the report. Name a reference
plane `Front` on the face of the object (not through its middle) in the
family editor, and the 3D view of that family's free-standing elements
becomes exact.

## View templates
Straight after the elements are picked, a window opens with four lists:
the template for the sections, for the elevations, for the callout and for
the 3D view.

Templates are grouped the way Revit groups them: the section and elevation
lists show section, elevation and detail view templates together; the
callout list shows detail view and plan templates; the 3D list shows 3D
templates. The first entry is always `- no template -`. A template is
pre-selected only when its name is pinned in `config.py`.

The template goes on **first**, and only then does the tool set the crop
and the scale — otherwise the template would silently override them. If a
template does not fit the view, or keeps its crop switched off, the view is
still created and the reason goes into "Created, but check them".

## Report
After creation the output window shows these tables:

| Table | What it holds |
|---|---|
| Created | Views created |
| Created, but check them | Views created but not quite as intended — for example, a template keeping the crop off |
| Not created | What was not created, with Revit's refusal |
| Removed by Revit | Views Revit deleted when the changes were saved |
| Creation log | One row per planned view and what became of it |

A copy of the report is saved to `JoineryViews\last_run.txt` in Revit's
temporary folder — the path is printed at the end of the output window.
**Send this file when asking for support**: copying from the pyRevit output
window loses the table contents and leaves only the headings.

## Settings
`company_lib/config.py`, the "Views for a single element" block:

| Constant | Default | What it sets |
|---|---|---|
| `ELEMENT_VIEW_MARGIN_MM` | `200` | Margin around the element in the crop, mm |
| `ELEMENT_VIEW_MARGIN_RATIO` | `0.1` | Margin as a share of the size; the larger of the two is used |
| `ELEMENT_VIEW_SCALE` | `50` | View scale |
| `ELEMENT_VIEW_NAME_TEMPLATE` | `"{object} - {kind}{index}"` | View name template |
| `ELEMENT_VIEW_ELEVATION_CLEARANCE_MM` | `200` | From the face to the elevation line and marker, mm |
| `ELEMENT_VIEW_PROBE_GAP_MM` | `5` | Gap between the face and the probe, mm |
| `ELEMENT_VIEW_PROBE_DEPTH_MM` | `50` | Probe depth, mm |
| `ELEMENT_VIEW_PROBE_STRIPS` | `3` | Grid cells across the face |
| `ELEMENT_VIEW_PROBE_BANDS` | `3` | Grid cells up the face |
| `ELEMENT_VIEW_*_TEMPLATE` | `""` | Name of the template pre-selected in the window |
| `ELEMENT_VIEW_*_TYPE` | `""` | View type name, when the project has several |
| `ELEMENT_VIEW_HIDDEN_CATEGORIES` | `[]` | Categories switched off in sections and elevations |

`ELEMENT_VIEW_HIDDEN_CATEGORIES` is empty on purpose: sections and
elevations in the office carry view templates with filters, and switching
categories off from code would fight the template. The list is for a
project without such templates — for example `OST_Levels`, `OST_Grids`,
`OST_Sections`, `OST_Elev`.

## Known limitations
- Works with instances of **loadable families** only: a wall, a floor or a
  pipe has no family axes.
- The elevations and the callout need a plan view. Without one, only the
  sections and the 3D view are created — the tool says so before touching
  the model.
- A callout in an area plan is a reference, not a child view (see
  "Callout").
- Each elevation gets its own marker: an elevation shows nothing between
  the viewer and the marker, so one shared marker in the middle of the
  element would cut the near half off every view.
- Two families with identically named types give the same name prefix —
  their sets are told apart by the numbering alone.
- The "front" for the 3D view of a free-standing element is a guess when
  the family has no `Front` plane.
- The views are not placed on sheets — that is done by hand.
