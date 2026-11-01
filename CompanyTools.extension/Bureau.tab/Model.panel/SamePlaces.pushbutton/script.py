# -*- coding: utf-8 -*-
"""Saves the elements standing in the same places on another floor as a set.

Revit greys out add-in buttons inside Edit Group mode, so a script cannot
select anything there. Manage > Selection > Load still works in that mode,
which gives a way in: this button runs outside the group and leaves a
selection set, and Load brings it up inside the group.

The source is the current selection or, with nothing selected, a saved
selection set. Saved sets are the usual source, since a selection made
inside Edit Group is lost on leaving it.
"""

from __future__ import absolute_import, division, unicode_literals

import traceback

from pyrevit import forms, revit, script

from company_lib import group_places, revit_utils
from company_lib.exceptions import CompanyLibError

logger = script.get_logger()

TITLE = "Same Places"


def _choose_source(doc, uidoc):
    """Returns ``(name, elements)`` of the source, ``(None, [])`` if cancelled."""
    selected = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
    selected = [element for element in selected if element is not None]
    if selected:
        return "Same places", selected

    sets = revit_utils.read_selection_sets(doc)
    if not sets:
        forms.alert(
            "Nothing to start from. Select the elements, or save them with "
            "Manage > Selection > Save.",
            title=TITLE,
        )
        return None, []

    by_label = {}
    labels = []
    for item in sets:
        label = "{}  —  {} elements".format(item["name"], len(item["elements"]))
        labels.append(label)
        by_label[label] = item
    label = forms.SelectFromList.show(
        labels,
        title="{}: selection set to start from".format(TITLE),
        button_name="Next",
    )
    if not label:
        return None, []
    return by_label[label]["name"], by_label[label]["elements"]


def main():
    doc = revit.doc
    uidoc = revit.uidoc

    source_name, elements = _choose_source(doc, uidoc)
    if not elements:
        return

    places, unread = revit_utils.read_places(doc, elements)
    if not places:
        forms.alert("The position of these elements cannot be read.", title=TITLE)
        return

    candidates = revit_utils.collect_place_candidates(doc, places)
    levels = group_places.match_by_level(places, candidates)
    if not levels:
        forms.alert(
            "No element of the same type stands at these places on any other " "level.",
            title=TITLE,
        )
        return

    by_label = dict((group_places.describe_level(level), level) for level in levels)
    labels = forms.SelectFromList.show(
        [group_places.describe_level(level) for level in levels],
        title="{}: the floors to find them on".format(TITLE),
        multiselect=True,
        button_name="Save selection sets",
    )
    if not labels:
        return
    chosen = [by_label[label] for label in labels]

    element_ids = dict((item["id"], item["element_id"]) for item in candidates)
    sets = []
    lines = []
    for level in chosen:
        name = group_places.target_set_name(source_name, level["level_name"])
        sets.append((name, [element_ids[value] for value in level["matched"]]))
        line = "{}: {} of {}".format(name, len(level["matched"]), level["total"])
        if level["missing"]:
            line += ", nothing of the same type at {} places".format(
                len(level["missing"])
            )
        if level["ambiguous"]:
            line += ", several equal elements at {} places".format(
                len(level["ambiguous"])
            )
        lines.append(line)
    replaced = revit_utils.save_selection_sets(doc, sets, TITLE)

    message = "Saved {} selection sets:\n{}".format(len(sets), "\n".join(lines))
    if replaced:
        message += "\n\nUpdated existing sets: {}.".format(len(replaced))
    if unread:
        message += "\n{} source elements have no readable position.".format(unread)
    message += (
        "\n\nEnter Edit Group on a floor and use Manage > Selection > Load to "
        "select them."
    )
    forms.alert(message, title=TITLE)


if __name__ == "__main__":
    try:
        main()
    except CompanyLibError as err:
        forms.alert(str(err), title=TITLE)
    except Exception:
        logger.error("Operation aborted:\n%s", traceback.format_exc())
        forms.alert(traceback.format_exc(), title=TITLE)
