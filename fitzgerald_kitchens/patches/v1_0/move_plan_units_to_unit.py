"""A plan's units were rows on its Units table (Tender Unit Type), one per unit of a manifest. Make a Unit per
apartment (its rows sharing an Apt No), in the table's order, with a Unit Manifest row per old row (its
manifest, unit No and project), then remove the old rows."""

import frappe
from frappe.utils import cint


def execute():
	if not (frappe.db.table_exists("Unit") and frappe.db.table_exists("Tender Unit Type")):
		return
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import refresh_unit_types, resolve_unit_type

	rows = frappe.db.sql(
		"""select parent, name, unit_type, block, core, floor, number, unit_name, delivery_date, manifest, unit_no, project
		from `tabTender Unit Type` where parenttype = 'Pre Production Plan' order by parent, idx""",
		as_dict=True,
	)
	plans: dict[str, dict] = {}
	for r in rows:
		if not frappe.db.exists("Pre Production Plan", r.parent):
			continue
		apartments = plans.setdefault(r.parent, {})
		apartments.setdefault((r.number or "").strip().upper(), []).append(r)

	for plan, apartments in plans.items():
		taken = {(n or "").upper() for n in frappe.get_all("Unit", filters={"pre_production_plan": plan}, pluck="number")}
		for order, (key, unit_rows) in enumerate(apartments.items(), start=1):
			if not key or key in taken:
				continue
			first = unit_rows[0]
			unit_type = first.unit_type if frappe.db.get_value("Unit Type", first.unit_type, "pre_production_plan") == plan \
				else resolve_unit_type(plan, first.unit_type or "Unknown", create=True)
			unit = frappe.get_doc({
				"doctype": "Unit", "pre_production_plan": plan, "unit_type": unit_type, "number": first.number,
				"block": first.block, "core": first.core, "floor": first.floor, "unit_name": first.unit_name,
				"delivery_date": first.delivery_date, "sort_order": order,
				"manifests": [{"manifest": r.manifest, "unit_no": cint(r.unit_no), "project": r.project} for r in unit_rows if r.manifest],
			})
			unit.flags.from_unit_editor = True
			unit.flags.ignore_permissions = True
			unit.flags.ignore_links = True  # a project or manifest deleted since still converts
			unit.insert()
		frappe.db.delete("Tender Unit Type", {"parent": plan, "parenttype": "Pre Production Plan"})
		refresh_unit_types(plan)
