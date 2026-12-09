# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Unit: one house or apartment on a Pre Production Plan (the schedule of accommodation): its number, where
it is, its Unit Type (so its spec sheet), when it's due, and a row per fitted unit it gets (Kitchen, Robe 1,
Robe 2, Utility...) with that row's manifest and, once Create Projects has run, its project. It keeps its
own Cabinet Vision drawings (the one after its site survey). The Tender Units page edits a plan's Units."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from fitzgerald_kitchens.setup.project_unit_fields import KITCHEN_PROJECT_TYPE


class Unit(Document):
	def validate(self):
		for field in ("number", "block", "core", "floor", "unit_name"):
			self.set(field, " ".join((self.get(field) or "").split()))
		type_plan, type_name = frappe.db.get_value("Unit Type", self.unit_type, ["pre_production_plan", "unit_type_name"]) or (None, None)
		if type_plan != self.pre_production_plan:
			frappe.throw(_("Unit Type {0} isn't one of Pre Production Plan {1}'s.").format(frappe.bold(type_name or self.unit_type), self.pre_production_plan))
		taken = frappe.db.sql(
			"""select name from `tabUnit` where pre_production_plan = %s and upper(number) = %s and name != %s limit 1""",
			(self.pre_production_plan, self.number.upper(), self.name or ""),
		)
		if taken:
			frappe.throw(_("Pre Production Plan {0} already has a unit {1} ({2}).").format(self.pre_production_plan, frappe.bold(self.number), taken[0][0]))
		self.title = f"{self.number} · {type_name}"
		self._validate_manifests()

	def _validate_manifests(self):
		"""Each row's manifest is the plan's; its project type comes from it; a unit's rows of a project type
		are numbered 1, 2... in row order (Robe 1, Robe 2); a unit with manifests has a Kitchen (the others
		are created under it)."""
		counters: dict[str, int] = {}
		for row in self.manifests:
			plan, project_type = frappe.db.get_value("Pre Production Manifest", row.manifest, ["pre_production_plan", "project_type"]) or (None, None)
			if plan != self.pre_production_plan:
				frappe.throw(_("Row {0}: manifest {1} isn't one of this plan's.").format(row.idx, frappe.bold(row.manifest)))
			row.project_type = project_type or KITCHEN_PROJECT_TYPE
			if row.final_manifest and frappe.db.get_value("Pre Production Manifest", row.final_manifest, "unit") != self.name:
				frappe.throw(_("Row {0}: final manifest {1} isn't this unit's own.").format(row.idx, frappe.bold(row.final_manifest)))
			counters[row.project_type] = counters.get(row.project_type, 0) + 1
			row.unit_no = counters[row.project_type]
		if self.manifests and KITCHEN_PROJECT_TYPE not in counters:
			frappe.throw(_("Unit {0} needs a Kitchen manifest; its other manifests are created under the kitchen.").format(frappe.bold(self.number)))

	def on_update(self):
		# the type's Units count; the Tender Units page saves many at once and refreshes once itself
		if not self.flags.from_unit_editor:
			from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import refresh_unit_types

			refresh_unit_types(self.pre_production_plan)

	def after_delete(self):
		if not self.flags.from_unit_editor:
			from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import refresh_unit_types

			refresh_unit_types(self.pre_production_plan)


def plan_units(plan: str | None) -> list:
	"""A plan's Units in their order, each with its manifest rows (as `rows`)."""
	if not plan:
		return []
	units = frappe.get_all("Unit", filters={"pre_production_plan": plan},
	                       fields=["name", "number", "unit_type", "block", "core", "floor", "unit_name", "delivery_date", "status", "sort_order"],
	                       order_by="sort_order asc, creation asc")
	rows: dict[str, list] = {}
	for r in frappe.get_all("Unit Manifest", filters={"parenttype": "Unit", "parent": ["in", [u.name for u in units] or [""]]},
	                        fields=["name", "parent", "idx", "manifest", "final_manifest", "project_type", "unit_no", "project"], order_by="parent, idx"):
		rows.setdefault(r.parent, []).append(r)
	for u in units:
		u.rows = rows.get(u.name, [])
	return units


def unit_count(plan: str | None) -> int:
	return frappe.db.count("Unit", {"pre_production_plan": plan}) if plan else 0


@frappe.whitelist()
def get_unit_jobs(unit: str) -> dict:
	"""The Cabinet Vision section of a Unit: its own drawings, and its type's (which it uses until it has one)."""
	doc = frappe.get_doc("Unit", unit)
	doc.check_permission("read")
	if not frappe.has_permission("Cabinet Vision Job", "read"):
		return {"jobs": [], "type_jobs": [], "can_read": False}
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_job import _job_rows

	return {
		"jobs": _job_rows({"unit": unit}),
		"type_jobs": _job_rows({"unit_type": doc.unit_type, "unit": ["is", "not set"]}),
		"can_read": True,
		"can_create": bool(frappe.has_permission("Cabinet Vision Job", "create")),
	}


@frappe.whitelist()
def get_type_units(unit_type: str) -> dict:
	"""The Units section of a Unit Type: its units in the plan's order, each with its fitted units and own drawings."""
	type_doc = frappe.get_doc("Unit Type", unit_type)
	type_doc.check_permission("read")
	if not frappe.has_permission("Unit", "read"):
		return {"units": [], "can_read": False}
	units = [u for u in plan_units(type_doc.pre_production_plan) if u.unit_type == unit_type]
	drawings = {}
	for job, unit in frappe.get_all("Cabinet Vision Job", filters={"unit": ["in", [u.name for u in units] or [""]]}, fields=["name", "unit"], as_list=True):
		drawings.setdefault(unit, []).append(job)
	return {
		"units": [{"name": u.name, "number": u.number, "block": u.block, "core": u.core, "floor": u.floor, "unit_name": u.unit_name,
		           "delivery_date": u.delivery_date, "status": u.status, "manifests": len(u.rows),
		           "projects": sum(1 for r in u.rows if r.project), "drawings": drawings.get(u.name, [])} for u in units],
		"can_read": True,
	}
