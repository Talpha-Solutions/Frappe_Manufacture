# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""A unit's project starts on its unit type's manifest (the tender's estimate) so it has its tasks and dates
from the start. The factory only works from the unit's final manifest, made from its own Cabinet Vision
drawing after the survey: until then its factory tasks can't start, and its labels, scans, Material
Requests and Production Plans are held."""

import frappe
from frappe import _

# the tasks that make, label or move the unit's materials (both stage templates' names); Materials
# (ordering) isn't held: ordering ahead from the estimate is normal
FACTORY_TASK_TYPES = {"Manufacturing", "Programming", "Cut", "Edge", "Drill", "Painted Doors", "Assembly", "Despatch", "Dispatch", "Delivery"}


def final_manifest_pending(project: str | dict | None) -> bool:
	"""Whether a unit project from a Pre Production Plan is still on its type's manifest, waiting for the
	unit's own final drawing. Projects that didn't come from a plan aren't held."""
	if not project:
		return False
	ppm = project.get("fk_pre_production_manifest") if isinstance(project, dict) else \
		frappe.db.get_value("Project", project, "fk_pre_production_manifest")
	if not ppm:
		return False
	return not frappe.db.get_value("Pre Production Manifest", ppm, "unit")


def check_final_manifest(project: str | None, action: str):
	"""Stop `action` (e.g. "print its labels") on a unit project still waiting for its final drawing."""
	if final_manifest_pending(project):
		title = frappe.db.get_value("Project", project, "project_name") or project
		frappe.throw(
			_("Can't {0} yet: {1} is still on its unit type's estimate. The unit's final manifest comes from its own "
			  "Cabinet Vision drawing, after the survey; make that first.").format(action, frappe.bold(title)),
			title=_("Waiting for the final drawing"),
		)


def check_task_can_start(task: str):
	"""A factory task (Programming, Cut, Edge, Drill, Manufacturing, Assembly, Despatch, Delivery) waits for its unit's final drawing."""
	task_type, project = frappe.db.get_value("Task", task, ["type", "project"]) or (None, None)
	if task_type in FACTORY_TASK_TYPES:
		check_final_manifest(project, _("start {0}").format(_(task_type)))


@frappe.whitelist()
def get_final_manifest_state(project: str) -> dict:
	"""For the Project form: whether it's waiting for the final drawing, and its unit."""
	frappe.has_permission("Project", "read", project, throw=True)
	values = frappe.db.get_value("Project", project, ["fk_pre_production_manifest", "fk_unit"], as_dict=True) or {}
	return {"pending": final_manifest_pending(values), "unit": values.get("fk_unit")}
