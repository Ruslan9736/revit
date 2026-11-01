# -*- coding: utf-8 -*-
"""Tags every untagged room visible in the active plan view.

Rooms of the model and rooms of the Revit links visible in the view are
tagged alike, and so are rooms sitting in groups — in the model or inside
a linked model. The user picks the tag type once; every tag is then moved
to its room reference, as "Move to Room Reference" would do by hand.

"Untagged" is judged per view: a room tagged on another plan is still
untagged here. A tag hidden in this view still counts as a tag, so a run
never stacks a second tag on a room whose tag was merely hidden.
"""

from __future__ import absolute_import, division, unicode_literals

import traceback

from pyrevit import forms, revit, script

from company_lib import revit_utils, room_tags
from company_lib.exceptions import CompanyLibError

logger = script.get_logger()
output = script.get_output()

TITLE = "Tag Rooms"


def _choose_tag_type(doc, count):
    """Asks for the room tag type, the project's default one on top.

    The button of the dialog says how many tags will be added, so choosing
    the type is also the confirmation: a second "are you sure" after it
    would only repeat the number.

    Returns:
        ElementId of the type, or ``None`` if the dialog was closed.
    """
    types, default_id, element_ids = revit_utils.collect_room_tag_types(doc)
    ordered = room_tags.order_tag_types(types, default_id)
    by_label = dict(ordered)
    label = forms.SelectFromList.show(
        [label for label, _ in ordered],
        title="{}: room tag type".format(TITLE),
        button_name="Add {} tag{}".format(count, "" if count == 1 else "s"),
    )
    if not label:
        return None
    return element_ids[by_label[label]]


def main():
    doc = revit.doc
    view = doc.ActiveView

    if not revit_utils.can_tag_rooms_in(view):
        forms.alert(
            "Open a plan view first: the tool tags rooms in floor, ceiling, "
            "area and structural plans.",
            title=TITLE,
        )
        return

    rooms, link_notes = revit_utils.collect_view_rooms(doc, view)
    tagged_keys = revit_utils.collect_tagged_room_keys(doc, view)
    plan = room_tags.plan_room_tags(rooms, tagged_keys)

    if link_notes:
        output.print_md("## Links")
        output.print_table(table_data=link_notes, columns=["Link", "Rooms"])

    output.print_md("## Rooms in the view")
    output.print_table(
        table_data=[
            ["Visible", len(rooms)],
            ["Already tagged", plan["tagged"]],
            ["Not placed — cannot be tagged", len(plan["unplaced"])],
            ["To tag", len(plan["to_tag"])],
        ],
        columns=["", "Rooms"],
    )

    if not plan["to_tag"]:
        forms.alert(
            "Nothing to tag: every room visible in this view already has a "
            "tag here.",
            title=TITLE,
        )
        return

    output.print_md("## To tag")
    output.print_table(
        table_data=[
            [
                room["source"],
                room["number"],
                room["name"],
                "yes" if room["grouped"] else "",
                "" if room["enclosed"] else "not enclosed",
            ]
            for room in plan["to_tag"]
        ],
        columns=["Source", "Number", "Name", "In a group", "Note"],
    )

    tag_type_id = _choose_tag_type(doc, len(plan["to_tag"]))
    if tag_type_id is None:
        return

    outcome = revit_utils.create_room_tags(
        doc, view, plan["to_tag"], tag_type_id, TITLE
    )

    if outcome["failed"]:
        output.print_md("## Not tagged")
        output.print_table(
            table_data=[list(row) for row in outcome["failed"]],
            columns=["Room", "Reason"],
        )

    if outcome["committed"]:
        message = "{} tag{} added and moved to the room reference.".format(
            outcome["created"], "" if outcome["created"] == 1 else "s"
        )
        if outcome["failed"]:
            message += "\n{} room{} Revit refused — see the Output window.".format(
                len(outcome["failed"]), "" if len(outcome["failed"]) == 1 else "s"
            )
    else:
        message = "Nothing was added — Revit rolled the change back:\n{}".format(
            "\n".join("- " + error for error in outcome["errors"])
        )
    output.print_md("## Done")
    output.print_md(message.replace("\n", "\n\n"))
    forms.alert(message, title=TITLE)


if __name__ == "__main__":
    # An exception before the first output leaves the Output window empty
    # — the least informative symptom there is. Catch everything and
    # print it ourselves.
    output.print_md("# " + TITLE)
    try:
        main()
    except CompanyLibError as err:
        output.print_md("## Operation not performed")
        output.print_md(str(err))
        forms.alert(str(err), title=TITLE)
        logger.error("Operation not performed: %s", err)
    except Exception:
        output.print_md("## Execution error")
        output.print_md("```\n" + traceback.format_exc() + "\n```")
        logger.error("Operation aborted:\n%s", traceback.format_exc())
