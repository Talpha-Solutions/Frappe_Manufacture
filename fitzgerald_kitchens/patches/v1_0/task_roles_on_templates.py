# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Roles on the Project Templates' task rows (several per task), copied onto the tasks made from them, instead
of a fixed role per task type (see setup/task_assignment.py): the app's templates get the default roles, the
open tasks made from a template get their row's, the ToDos the first version gave say the role they came
from, and the open tasks are assigned to their roles' people."""

import frappe
from frappe.utils.fixtures import sync_fixtures

from fitzgerald_kitchens.setup.project_templates import PROJECT_TEMPLATES
from fitzgerald_kitchens.setup.task_assignment import (
	assign_open_tasks,
	ensure_task_assignment,
	fill_template_roles,
	split_roles,
	task_roles,
)


def execute():
	# the Roles fields are fixtures, synced after the patches: needed now
	frappe.reload_doc("fitzgerald_kitchens", "doctype", "task_role")
	sync_fixtures("fitzgerald_kitchens")
	ensure_task_assignment()
	for name in PROJECT_TEMPLATES:
		if frappe.db.exists("Project Template", name):
			fill_template_roles(name)

	rows = frappe.db.sql(
		"""select t.name, p.project_template, t.template_task from `tabTask` t join `tabProject` p on p.name = t.project
		where t.is_template = 0 and t.status = 'Open' and ifnull(t.template_task, '') != '' and ifnull(p.project_template, '') != ''""",
		as_dict=True)
	for t in rows:
		if task_roles(t.name):
			continue
		text = frappe.db.get_value("Project Template Task", {"parent": t.project_template, "parenttype": "Project Template",
		                                                    "task": t.template_task}, "fk_roles")
		for i, role in enumerate(split_roles(text), start=1):
			frappe.get_doc({"doctype": "Task Role", "parent": t.name, "parenttype": "Task", "parentfield": "fk_roles",
			                "role": role, "idx": i}).db_insert()

	# the first version's ToDos: the role they came from (the task's first role their person has)
	for todo in frappe.get_all("ToDo", filters={"reference_type": "Task", "status": "Open", "assigned_by": "Administrator",
	                                            "role": ["is", "not set"]}, fields=["name", "reference_name", "allocated_to"]):
		mine = set(frappe.get_roles(todo.allocated_to))
		role = next((r for r in task_roles(todo.reference_name) if r in mine), None)
		if role:
			frappe.db.set_value("ToDo", todo.name, "role", role, update_modified=False)

	assign_open_tasks()
