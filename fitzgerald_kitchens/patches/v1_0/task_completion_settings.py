# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""How a task is completed, on the Project Templates' task rows and their tasks (see utils/task_completion.py):
the app's templates get the defaults (Complete button; the Drawing needs the unit's Cabinet Vision drawing),
and the open tasks made from a template take their row's settings (all of them: adding the Completion field
gave every task its default, so a blank one can't tell which haven't had theirs)."""

import frappe
from frappe.utils.fixtures import sync_fixtures

from fitzgerald_kitchens.setup.project_templates import PROJECT_TEMPLATES
from fitzgerald_kitchens.fitzgerald_kitchens.utils.task_completion import COMPLETE_BUTTON, FIELDS, fill_template_completion


def execute():
	# the completion fields are fixtures, synced after the patches: needed now
	sync_fixtures("fitzgerald_kitchens")
	for name in PROJECT_TEMPLATES:
		if frappe.db.exists("Project Template", name):
			fill_template_completion(name)
	rows = frappe.db.sql(
		"""select t.name, p.project_template, t.template_task from `tabTask` t join `tabProject` p on p.name = t.project
		where t.is_template = 0 and t.status not in ('Completed', 'Cancelled') and ifnull(t.template_task, '') != ''
		and ifnull(p.project_template, '') != ''""",
		as_dict=True)
	for t in rows:
		values = frappe.db.get_value("Project Template Task", {"parent": t.project_template, "parenttype": "Project Template",
		                                                      "task": t.template_task}, list(FIELDS), as_dict=True) or {}
		values["fk_completion"] = values.get("fk_completion") or COMPLETE_BUTTON
		frappe.db.set_value("Task", t.name, values, update_modified=False)
