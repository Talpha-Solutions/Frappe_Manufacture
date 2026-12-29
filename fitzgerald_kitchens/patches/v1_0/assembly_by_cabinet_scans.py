# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Assembly is done by scanning each cabinet in Cabinet Assembly, and completes itself when the unit's last
cabinet is done ("Cabinet scans"), not from a My Tasks timer: set on the app's templates and the open Assembly
tasks made from them."""

import frappe
from frappe.utils.fixtures import sync_fixtures

from fitzgerald_kitchens.fitzgerald_kitchens.utils.task_completion import CABINET_SCANS, fill_template_completion
from fitzgerald_kitchens.setup.project_templates import PROJECT_TEMPLATES


def execute():
	# the Completion field's new option is a fixture, synced after the patches: needed now
	sync_fixtures("fitzgerald_kitchens")
	for name in PROJECT_TEMPLATES:
		if frappe.db.exists("Project Template", name):
			fill_template_completion(name, only_defaults=True)
	for task in frappe.get_all("Task", filters={"type": "Assembly", "is_template": 0, "status": ["not in", ["Completed", "Cancelled"]],
	                                            "template_task": ["is", "set"]}, pluck="name"):
		frappe.db.set_value("Task", task, "fk_completion", CABINET_SCANS, update_modified=False)
