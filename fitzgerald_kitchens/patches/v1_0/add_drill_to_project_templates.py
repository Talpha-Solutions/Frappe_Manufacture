# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Drill (the Skipper) became a factory stage after the project templates were made: put a Drill task, right
after Edge, on each existing app template that hasn't one. New projects then get it; existing ones don't."""

import frappe

from fitzgerald_kitchens.setup.project_templates import PROJECT_TEMPLATES, _template_task


def execute():
	for name, tasks in PROJECT_TEMPLATES.items():
		if not frappe.db.exists("Project Template", name):
			continue
		template = frappe.get_doc("Project Template", name)
		types = {row.task: frappe.db.get_value("Task", row.task, "type") for row in template.tasks}
		if "Drill" in types.values():
			continue
		_subject, start, duration, description = next(t for t in tasks if t[0] == "Drill")
		rows = [{"task": r.task, "subject": r.subject} for r in template.tasks]
		at = next((i + 1 for i, r in enumerate(template.tasks) if types.get(r.task) == "Edge"), len(rows))
		rows.insert(at, {"task": _template_task("Drill", start, duration, description), "subject": "Drill"})
		template.set("tasks", rows)
		template.save(ignore_permissions=True)
