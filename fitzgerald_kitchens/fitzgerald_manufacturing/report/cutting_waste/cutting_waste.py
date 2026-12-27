# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Cutting Waste: per Cut machine job and board, the sheets used against the sheets its kitchens' BOMs needed
(from each job's Machine Job Sheet Usage), and the offcuts kept. Waste = used less planned."""

import frappe
from frappe import _
from frappe.utils import cint, flt


def execute(filters=None):
	filters = frappe._dict(filters or {})
	data = get_data(filters)
	if data:
		data.append(_total_row(data))
	return get_columns(), data, None, None, get_summary(data, filters)


def get_columns():
	return [
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "machine_job", "label": _("Machine Job"), "fieldtype": "Link", "options": "Machine Job", "width": 160},
		{"fieldname": "workstation", "label": _("Machine"), "fieldtype": "Link", "options": "Workstation", "width": 150},
		{"fieldname": "item_code", "label": _("Board"), "fieldtype": "Link", "options": "Item", "width": 120},
		{"fieldname": "item_name", "label": _("Board Name"), "fieldtype": "Data", "width": 180},
		{"fieldname": "qty_planned", "label": _("Planned Sheets"), "fieldtype": "Float", "precision": 2, "width": 120},
		{"fieldname": "qty_used", "label": _("Used Sheets"), "fieldtype": "Float", "precision": 2, "width": 110},
		{"fieldname": "waste_qty", "label": _("Waste Sheets"), "fieldtype": "Float", "precision": 2, "width": 110},
		{"fieldname": "waste_pct", "label": _("Waste %"), "fieldtype": "Percent", "width": 90},
		{"fieldname": "offcuts_kept", "label": _("Offcuts Kept"), "fieldtype": "Int", "width": 100},
	]


def get_data(filters):
	conditions, values = ["1=1"], {}
	for field, op, column in (("from_date", ">=", "u.posting_date"), ("to_date", "<=", "u.posting_date"),
	                          ("workstation", "=", "u.workstation"), ("item_code", "=", "i.item_code")):
		if filters.get(field):
			conditions.append(f"{column} {op} %({field})s")
			values[field] = filters.get(field)
	return frappe.db.sql(
		f"""select u.posting_date, u.machine_job, u.workstation, i.item_code, i.item_name, i.qty_planned, i.qty_used,
			i.waste_qty, i.waste_pct, i.offcuts_kept
		from `tabMachine Job Sheet Usage` u
		join `tabMachine Job Sheet Usage Item` i on i.parent = u.name and i.parenttype = 'Machine Job Sheet Usage'
		where {" and ".join(conditions)}
		order by u.posting_date desc, u.machine_job, i.idx""", values, as_dict=True)


def _totals(rows):
	planned = sum(flt(r.qty_planned) for r in rows)
	used = sum(flt(r.qty_used) for r in rows)
	return planned, used, used - planned, (used - planned) / planned * 100 if planned else 0


def _total_row(data):
	planned, used, waste, pct = _totals(data)
	return {"posting_date": None, "machine_job": None, "workstation": None, "item_code": None, "item_name": _("Total"),
	        "qty_planned": planned, "qty_used": used, "waste_qty": waste, "waste_pct": pct,
	        "offcuts_kept": sum(cint(r.offcuts_kept) for r in data), "bold": 1, "is_total_row": 1}


def get_summary(data, filters):
	rows = [r for r in data if not r.get("is_total_row")]
	planned, used, waste, pct = _totals(rows)
	store = {"status": "Available"}
	if filters.get("item_code"):
		store["item_code"] = filters.item_code
	if filters.get("workstation"):
		store["workstation"] = filters.workstation
	available = frappe.get_all("Offcut", filters=store, fields=["area", "qty"])
	return [
		{"label": _("Planned Sheets"), "value": flt(planned, 2), "datatype": "Float"},
		{"label": _("Used Sheets"), "value": flt(used, 2), "datatype": "Float"},
		{"label": _("Waste Sheets"), "value": flt(waste, 2), "datatype": "Float",
		 "indicator": "Red" if waste > 0 else "Green"},
		{"label": _("Overall Waste %"), "value": flt(pct, 1), "datatype": "Percent",
		 "indicator": "Red" if pct > 0 else "Green"},
		{"label": _("Offcuts Kept"), "value": sum(cint(r.offcuts_kept) for r in rows), "datatype": "Int"},
		{"label": _("Offcuts Available (m²)"), "value": flt(sum(flt(o.area) * cint(o.qty) for o in available), 2),
		 "datatype": "Float", "indicator": "Blue"},
	]
