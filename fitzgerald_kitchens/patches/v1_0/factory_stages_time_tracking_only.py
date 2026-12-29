# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Cut, Edge, Drill and Assembly are finished from their timer only (Time tracking only: no Complete button,
Stop & Finish in My Tasks), so their time always reaches the Job Card: set on the app's templates and on the
open tasks made from them."""

import frappe

from fitzgerald_kitchens.fitzgerald_kitchens.utils.task_completion import TIME_TRACKING, fill_template_completion
from fitzgerald_kitchens.setup.project_templates import PROJECT_TEMPLATES

STAGES = ("Cut", "Edge", "Drill", "Assembly")


def execute():
	for name in PROJECT_TEMPLATES:
		if frappe.db.exists("Project Template", name):
			fill_template_completion(name, only_defaults=True)
	for task in frappe.get_all("Task", filters={"type": ["in", STAGES], "is_template": 0, "status": ["not in", ["Completed", "Cancelled"]],
	                                            "template_task": ["is", "set"]}, pluck="name"):
		frappe.db.set_value("Task", task, "fk_completion", TIME_TRACKING, update_modified=False)
