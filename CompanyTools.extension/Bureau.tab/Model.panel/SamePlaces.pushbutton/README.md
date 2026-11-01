# Same Places

## What it does
Finds the elements standing at the same places on another floor and saves
them as a selection set. It copies nothing: the set is a list of elements
that already exist. Geometry and groups stay as they are.

An element counts as standing at the same place when it has the same
category, the same type and the same X and Y, within 5 mm. Group types are
not compared, so floor 11 and floor 14 can hold different group types.

## How to use it
1. In Edit Group on the first floor, select the elements and use
   **Manage > Selection > Save**. Leave the group.
2. Outside the group, clear the selection and press the button. Choose the
   saved set, then one or several floors. The list shows how many were found
   per floor. Each floor gets its own set, all in one Ctrl+Z.
3. In Edit Group on that floor, use **Manage > Selection > Load** and choose
   `<set> - <level>`.

With elements selected at step 2, the button starts from them instead of
asking for a set.

## Why it works this way
Revit greys out add-in buttons inside Edit Group, so a script cannot select
anything there. Save and Load do work in that mode, and the set carries the
result in.

## Known limitations
- Stacked groups only: a rotated, mirrored or shifted group is not matched.
- Running again for the same floor updates the set of that name.
- Saving a set inside a group may leave copies named `<set> (1)`, `(2)` for
  the other instances of that group type. Remove them with
  **Manage > Selection > Edit**.
- Not yet tried on mullions.
