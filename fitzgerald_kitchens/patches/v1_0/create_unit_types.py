"""The plan's apartment types were typed text on its Units rows, spec sheets, Cabinet Vision jobs and fitted
units. Make a Unit Type per plan per type (the same type in any case or spacing is one), spelt as its Units
rows first had it, and point those fields at it."""

import frappe

# where a type was typed: (doctype, rows as (plan, name, type)), the Units table first for its spelling
SOURCES = [
	("Tender Unit Type", """select parent, name, unit_type from `tabTender Unit Type` where parenttype = 'Pre Production Plan' order by parent, idx"""),
	("Spec Sheet Unit Type", """select s.pre_production_plan, t.name, t.unit_type from `tabSpec Sheet Unit Type` t
		join `tabSpec Sheet` s on s.name = t.parent and t.parenttype = 'Spec Sheet' order by s.creation, t.idx"""),
	("Cabinet Vision Job", """select pre_production_plan, name, unit_type from `tabCabinet Vision Job` order by creation"""),
	("Fitted Unit Type", """select pre_production_plan, name, unit_type from `tabFitted Unit Type` order by creation"""),
]


def execute():
	if not frappe.db.table_exists("Unit Type"):
		return
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import refresh_unit_types

	types = {(plan, (name_of or "").upper()): name
	         for name, plan, name_of in frappe.db.sql("select name, pre_production_plan, unit_type_name from `tabUnit Type`")}
	ids = {name: plan for (plan, _key), name in types.items()}
	plans = set()
	for doctype, query in SOURCES:
		for plan, row, value in frappe.db.sql(query):
			value = " ".join((value or "").split())
			if not value or ids.get(value) == plan and plan:
				continue  # empty, or already linked
			if not (plan and frappe.db.exists("Pre Production Plan", plan)):
				frappe.db.set_value(doctype, row, "unit_type", None, update_modified=False)
				continue
			key = (plan, value.upper())
			if key not in types:
				doc = frappe.get_doc({"doctype": "Unit Type", "pre_production_plan": plan, "unit_type_name": value,
				                      "kind": "House" if "house" in value.lower() else "Apartment"})
				doc.flags.ignore_permissions = True
				doc.insert()
				types[key] = doc.name
				ids[doc.name] = plan
			frappe.db.set_value(doctype, row, "unit_type", types[key], update_modified=False)
			plans.add(plan)

	# fitted units' titles from their type's name (unchanged text, but now read from the Unit Type)
	for name, unit_type, fitted_unit_name in frappe.db.sql("select name, unit_type, fitted_unit_name from `tabFitted Unit Type` where ifnull(unit_type, '') != ''"):
		type_name = frappe.db.get_value("Unit Type", unit_type, "unit_type_name")
		if type_name:
			frappe.db.set_value("Fitted Unit Type", name, "title", f"{type_name} · {fitted_unit_name}", update_modified=False)
	for plan in plans:
		refresh_unit_types(plan)
