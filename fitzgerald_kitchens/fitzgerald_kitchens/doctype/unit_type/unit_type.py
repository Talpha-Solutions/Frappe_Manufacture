# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Unit Type: one of a Pre Production Plan's apartment or house types (Type 10, KT-3G, 2B4P...). The
plan's Units rows, spec sheets, Cabinet Vision jobs and fitted units link to it, so a type is spelt one
way and a rename carries through. Its Units count and Spec Sheet are kept up to date for it."""

import frappe
from frappe import _
from frappe.model.document import Document


class UnitType(Document):
	def validate(self):
		self.unit_type_name = " ".join((self.unit_type_name or "").split())
		self.title = self.unit_type_name
		taken = frappe.db.sql(
			"""select name from `tabUnit Type` where pre_production_plan = %s and upper(unit_type_name) = %s and name != %s limit 1""",
			(self.pre_production_plan, self.unit_type_name.upper(), self.name or ""),
		)
		if taken:
			frappe.throw(_("Pre Production Plan {0} already has Unit Type {1} ({2}).").format(
				self.pre_production_plan, frappe.bold(self.unit_type_name), taken[0][0]))

	def on_update(self):
		# the fitted units' titles carry the type's name
		if self.has_value_changed("unit_type_name"):
			for name, fitted_unit_name in frappe.get_all("Fitted Unit Type", filters={"unit_type": self.name},
			                                             fields=["name", "fitted_unit_name"], as_list=True):
				frappe.db.set_value("Fitted Unit Type", name, "title", f"{self.unit_type_name} · {fitted_unit_name}", update_modified=False)
			# and its units' projects carry its configuration (Apt Type)
			if not self.is_new():
				from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import sync_unit_projects

				sync_unit_projects(self.pre_production_plan)


def plan_unit_types(plan: str | None) -> dict:
	"""{Unit Type: {"unit_type", "unit_type_name", "kind", "units", "spec_sheet"}} for a plan, by name;
	units are counted live from its Units."""
	if not plan:
		return {}
	units = dict(frappe.db.sql(
		"""select unit_type, count(*) from `tabUnit` where pre_production_plan = %s and ifnull(unit_type, '') != '' group by unit_type""",
		plan,
	))
	return {
		t.name: {"unit_type": t.name, "unit_type_name": t.unit_type_name, "kind": t.kind, "units": int(units.get(t.name) or 0),
		         "spec_sheet": t.spec_sheet}
		for t in frappe.get_all("Unit Type", filters={"pre_production_plan": plan},
		                        fields=["name", "unit_type_name", "kind", "spec_sheet"], order_by="unit_type_name asc")
	}


def type_names(plan: str | None) -> dict:
	"""{Unit Type: its name} for a plan."""
	if not plan:
		return {}
	return dict(frappe.get_all("Unit Type", filters={"pre_production_plan": plan}, fields=["name", "unit_type_name"], as_list=True))


def type_name(unit_type: str | None) -> str:
	return (frappe.db.get_value("Unit Type", unit_type, "unit_type_name") if unit_type else None) or ""


def resolve_unit_type(plan: str, value: str | None, create: bool = False, kind: str | None = None) -> str | None:
	"""The plan's Unit Type a value names: its record's name, or its type name in any case. With create,
	a name the plan hasn't got becomes a new Unit Type."""
	value = " ".join((value or "").split())
	if not (plan and value):
		return None
	if frappe.db.get_value("Unit Type", value, "pre_production_plan") == plan:
		return value
	found = frappe.db.sql("""select name from `tabUnit Type` where pre_production_plan = %s and upper(unit_type_name) = %s limit 1""",
	                      (plan, value.upper()))
	if found:
		return found[0][0]
	if not create:
		return None
	doc = frappe.get_doc({"doctype": "Unit Type", "pre_production_plan": plan, "unit_type_name": value, "kind": kind or "Apartment"})
	doc.insert()
	return doc.name


def refresh_unit_types(plan: str | None):
	"""Store each of the plan's Unit Types' Units count and the spec sheet that covers it."""
	if not plan or not frappe.db.table_exists("Unit Type"):
		return
	sheets = dict(frappe.db.sql(
		"""select t.unit_type, s.name from `tabSpec Sheet Unit Type` t join `tabSpec Sheet` s on s.name = t.parent and t.parenttype = 'Spec Sheet'
		where s.pre_production_plan = %s""",
		plan,
	))
	stored = {name: (units, spec_sheet) for name, units, spec_sheet in frappe.get_all(
		"Unit Type", filters={"pre_production_plan": plan}, fields=["name", "units", "spec_sheet"], as_list=True)}
	moved = False
	for name, t in plan_unit_types(plan).items():
		values = (t["units"], sheets.get(name))
		moved = moved or (stored.get(name) or (None, None))[1] != values[1]
		if stored.get(name) != values:
			frappe.db.set_value("Unit Type", name, {"units": values[0], "spec_sheet": values[1]}, update_modified=False)
		# a Unit's Spec Sheet is fetched from its type; keep the stored copy in step when the type's changes
		frappe.db.sql("""update `tabUnit` set spec_sheet = %s where unit_type = %s and not (spec_sheet <=> %s)""",
		              (values[1], name, values[1]))
	# the plan's Cabinet Vision jobs and fitted units take the spec sheet that covers their type now (a
	# type added to a sheet after its drawing was uploaded, or moved to another sheet)
	for doctype in ("Cabinet Vision Job", "Fitted Unit Type"):
		for name, unit_type, spec_sheet in frappe.get_all(doctype, filters={"pre_production_plan": plan, "unit_type": ["is", "set"]},
		                                                  fields=["name", "unit_type", "spec_sheet"], as_list=True):
			if spec_sheet != sheets.get(unit_type):
				frappe.db.set_value(doctype, name, "spec_sheet", sheets.get(unit_type), update_modified=False)
	# a type moved to another spec sheet: its units' projects follow it (their spec sheet, and its project template)
	if moved:
		from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import sync_unit_projects

		sync_unit_projects(plan)


@frappe.whitelist()
def get_plan_unit_types(plan: str) -> dict:
	"""Rows for the Unit Types table on the Pre Production Plan form."""
	frappe.get_doc("Pre Production Plan", plan).check_permission("read")
	if not frappe.has_permission("Unit Type", "read"):
		return {"unit_types": [], "can_read": False}
	types = plan_unit_types(plan)
	names = list(types) or [""]
	jobs, fitted = {}, {}
	for unit_type, name in frappe.get_all("Cabinet Vision Job", filters={"unit_type": ["in", names], "unit": ["is", "not set"]}, fields=["unit_type", "name"],
	                                      order_by="creation asc", as_list=True):
		jobs.setdefault(unit_type, []).append(name)
	for unit_type, n in frappe.db.sql("""select unit_type, count(*) from `tabFitted Unit Type` where unit_type in %s group by unit_type""", (names,)):
		fitted[unit_type] = n
	descriptions = dict(frappe.get_all("Unit Type", filters={"name": ["in", names]}, fields=["name", "description"], as_list=True))
	rows = [{**t, "description": descriptions.get(name) or "", "cabinet_vision_jobs": jobs.get(name, []), "fitted_units": fitted.get(name, 0)}
	        for name, t in types.items()]
	return {"unit_types": rows, "can_read": True, "can_create": bool(frappe.has_permission("Unit Type", "create"))}
