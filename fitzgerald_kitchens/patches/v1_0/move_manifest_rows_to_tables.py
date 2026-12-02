import json

import frappe
from frappe.utils import cint, flt

MANIFEST = "Pre Production Manifest"
ROW = "Pre Production Manifest Row"
OTHER_COST = "Pre Production Manifest Other Cost"
TEMPLATE_ROW = "Pre Production Manifest Template Row"
# until now a manifest row showed these from its template's row (matched on section + label), whatever
# was stored in the JSON; they're copied from there so each manifest looks as it did
TEMPLATE_ROW_FIELDS = ("tag", "subtitle", "item_group", "qty_label")
TAGS = ("MATERIAL", "LABOUR", "INDIRECT", "FIXED")


def execute():
	"""Move each Pre Production Manifest's rows and other costs from its JSON fields
	(config_rows_json, other_costs_json) into the Rows and Other Costs tables, as they were stored:
	nothing is re-costed, so no rate, amount or total changes. Manifests that already have rows are
	left alone, so it's safe to run again. The JSON columns are left in the table (Frappe doesn't drop
	columns), unused."""
	if not frappe.db.has_column(MANIFEST, "config_rows_json"):
		return
	frappe.reload_doc("fitzgerald_kitchens", "doctype", "pre_production_manifest_row")
	frappe.reload_doc("fitzgerald_kitchens", "doctype", "pre_production_manifest_other_cost")
	has_other_costs = frappe.db.has_column(MANIFEST, "other_costs_json")
	row_fields = {df.fieldname for df in frappe.get_meta(ROW).fields}
	cost_fields = {df.fieldname for df in frappe.get_meta(OTHER_COST).fields}

	manifests = frappe.db.sql(
		f"select name, template, config_rows_json{', other_costs_json' if has_other_costs else ''} from `tab{MANIFEST}`", as_dict=True
	)
	template_rows = {}
	for t in frappe.get_all(TEMPLATE_ROW, filters={"parenttype": "Pre Production Manifest Template"},
	                        fields=["parent", "section", "label", *TEMPLATE_ROW_FIELDS]):
		template_rows[(t.parent, t.section, t.label)] = t
	moved = 0
	for m in manifests:
		if frappe.db.exists(ROW, {"parent": m.name, "parenttype": MANIFEST}):
			continue
		rows = _load(m.config_rows_json)
		charges = _load(m.get("other_costs_json"))
		item_names = dict(frappe.get_all("Item", filters={"name": ["in", [r.get("item_code") for r in rows if r.get("item_code")] or [""]]},
		                                 fields=["name", "item_name"], as_list=True))
		for idx, r in enumerate(rows, start=1):
			values = {k: v for k, v in r.items() if k in row_fields}
			t = template_rows.get((m.template, r.get("section"), r.get("label")))
			if t:
				values.update({field: t.get(field) for field in TEMPLATE_ROW_FIELDS})
			values.update(
				tag=values.get("tag") if values.get("tag") in TAGS else "MATERIAL",
				qty_label=values.get("qty_label") or "QTY",
				label=r.get("label") or "",
				qty=flt(r.get("qty")),
				rate_override=cint(r.get("rate_override")),
				item_name=item_names.get(r.get("item_code")),
			)
			_insert(ROW, m.name, "rows", idx, values)
		for idx, c in enumerate(charges, start=1):
			_insert(OTHER_COST, m.name, "other_costs", idx, {k: v for k, v in c.items() if k in cost_fields})
		moved += 1
	print(f"Pre Production Manifests: rows moved to tables on {moved} of {len(manifests)}")


def _load(value) -> list[dict]:
	try:
		rows = json.loads(value or "[]")
	except ValueError:
		return []
	return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _insert(doctype: str, parent: str, parentfield: str, idx: int, values: dict):
	child = frappe.new_doc(doctype)
	child.update(values)
	child.update({"parent": parent, "parenttype": MANIFEST, "parentfield": parentfield, "idx": idx})
	child.db_insert()
