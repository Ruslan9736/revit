# Tag Rooms

## What it does
Tags every room visible in the active plan that has no tag in this view
yet:

- rooms of the model itself;
- rooms of the Revit links visible in the view;
- rooms sitting in groups — in the model, or in a group inside a link.

The tag type is chosen once for all of them. Every tag is then moved to
its room reference — what **Move to Room Reference** does by hand.

## How to use it
1. Open a plan: floor, ceiling, area or structural.
2. Click the button. The Output window shows the links and what was found
   in each, how many rooms are visible, how many are tagged already, and
   the list of rooms to tag.
3. Choose the tag type — the project's default room tag is on top, marked
   `(default)`. The button of that dialog says how many tags will be
   added; pressing it adds them.

All the tags are added in one transaction: **one Ctrl+Z** removes them
all.

## Which rooms count as tagged
Only tags in **this** view count: a room tagged on another plan is still
untagged here.

A tag hidden in the view — by Hide in View, a hidden category or a filter
— still counts. Otherwise every run would stack another tag on a room
whose tag is merely hidden.

The same linked room seen through two instances of the link is two rooms
on the plan and gets two tags, one per instance.

## Which rooms are seen
Exactly the ones Revit shows in the view: a room of another phase, outside
the crop region or of a hidden category is not tagged. For a link, the
link's visibility settings in this view decide — a link that is hidden or
not loaded gives no rooms, and the Links table says so.

A room that is placed but not enclosed is tagged all the same and marked
"not enclosed" in the list: it is still a room on the plan, and the tag is
how one finds it. An unplaced room has no point in the view and is
skipped.

## Known limitations
- Plans only. Room tags in sections need a rule of their own for where the
  tag point lies.
- Revit 2024 or later: reading the rooms of a link visible in the host
  view needs an API that arrived in 2024.
- Rooms of a link nested inside another link cannot be tagged from the
  host model — the Revit API tags rooms of direct links only.
