# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""The unit projects' Project Templates, shipped with the app: the Standard Template, and the Painted Doors
Template (the same tasks, with the doors painted alongside Cut, Edge and Assembly). Each Spec Sheet picks one.

Not fixtures: a template points at template Tasks by name, and Task names are a series (TASK-2026-00001...)
that a site's real project tasks already use. So on install and migrate each missing template is made here,
reusing the site's template task of each type (with the same start and duration) or making one. A template
that already exists is left as it is: it may have been changed on the site (a task type added later, like
Drill, is put on existing templates once, by a patch)."""

import frappe

# (subject and task type, start day, duration in working days, description)
STANDARD_TASKS = [
	("Survey", 0, 1, None),
	("Drawing", 1, 1, None),
	("Programming", 2, 2, None),
	("Cut", 4, 1, None),
	("Edge", 5, 1, None),
	# the Skipper drills the edged panels the same day, ready for assembly
	("Drill", 5, 1, None),
	("Assembly", 6, 1, None),
	("Despatch", 7, 1, None),
	("Delivery", 8, 1, None),
	("Fitting", 9, 1, None),
	("Sign-off", 10, 1, None),
]
# done once for a house or apartment, on its main fitted unit's project (its kitchen, or its first robe when it
# has no kitchen): one survey, one drawing and one programme cover all its fitted units. The others only get
# the factory and site tasks, and its Programming releases them all to production.
HOUSE_TASK_TYPES = ("Survey", "Drawing", "Programming")
PAINTED_DOORS_TASK = (
	"Painted Doors", 4, 3,
	"Doors painted (at Coolboy) while the carcasses are cut, edged and assembled; due back for Despatch.",
)
PAINTED_DOORS_TASKS = [t for task in STANDARD_TASKS for t in ([task, PAINTED_DOORS_TASK] if task[0] == "Cut" else [task])]

PROJECT_TEMPLATES = {
	"Standard Template": STANDARD_TASKS,
	"Painted Doors Template": PAINTED_DOORS_TASKS,
}


def ensure_project_templates():
	for name, tasks in PROJECT_TEMPLATES.items():
		if frappe.db.exists("Project Template", name):
			continue
		template = frappe.new_doc("Project Template")
		template.name = name
		for subject, start, duration, description in tasks:
			template.append("tasks", {"task": _template_task(subject, start, duration, description), "subject": subject})
		template.insert(ignore_permissions=True)
		# who each task goes to: the default roles of its type (changed on the template with Set Task Roles)
		from fitzgerald_kitchens.setup.task_assignment import fill_template_roles
		from fitzgerald_kitchens.fitzgerald_kitchens.utils.task_completion import fill_template_completion

		fill_template_roles(name)
		# and how each is completed (the Drawing needs the unit's drawing)
		fill_template_completion(name)


def _template_task(task_type: str, start: int, duration: int, description: str | None) -> str:
	"""The site's template task of this type (one with the same start and duration if there are several),
	else a new one."""
	found = frappe.get_all("Task", filters={"is_template": 1, "type": task_type}, fields=["name", "start", "duration"], order_by="creation")
	same = [t.name for t in found if t.start == start and t.duration == duration]
	if same:
		return same[0]
	if not frappe.db.exists("Task Type", task_type):
		frappe.get_doc({"doctype": "Task Type", "name": task_type}).insert(ignore_permissions=True)
	return frappe.get_doc({
		"doctype": "Task", "subject": task_type, "type": task_type, "is_template": 1,
		"start": start, "duration": duration, "description": description,
	}).insert(ignore_permissions=True).name
