# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Kitchen Cost vs Budget: what each kitchen / wardrobe (a fitted unit with a Work Order) has cost so far, stage by
stage, against its budget, live as it goes through the factory.

- Budget: its BOM's cost x the Work Order's qty (the material, and operations if the BOM has them).
- Material: what was moved out of stores onto the factory floor for it at each stage (Cut, Edge, Drill and each
  cabinet's hardware at Assembly), at its stock value. Once it's made this is the made value.
- Labour: the hours on its tasks' submitted timesheets, per stage, and their costing amount (the activity's
  costing rate: 0 until rates are set).
- Machine: each Job Card's time x its hour rate (the workstation's: 0 until rates are set).
- Actual = material + labour + machine; Variance = actual - budget (negative: under budget)."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt, getdate

STAGES = ["Cut", "Edge", "Drill", "Assembly"]


def execute(filters=None):
	filters = frappe._dict(filters or {})
	data = get_data(filters)
	return get_columns(), data, None, get_chart(data), get_summary(data)


def get_data(filters) -> list[dict]:
	wo_filters = {"docstatus": 1, "project": ["is", "set"]}
	if filters.get("company"):
		wo_filters["company"] = filters.company
	if filters.get("project"):
		wo_filters["project"] = filters.project
	work_orders = frappe.get_all("Work Order", filters=wo_filters,
	                             fields=["name", "project", "bom_no", "qty", "produced_qty", "status", "production_item"])
	if not work_orders:
		return []
	projects = {p.name: p for p in frappe.get_all("Project", filters={"name": ["in", list({w.project for w in work_orders})]},
	                                              fields=["name", "project_name", "project_type", "fk_unit"])}
	units = {u.name: u for u in frappe.get_all("Unit", filters={"name": ["in", [p.fk_unit for p in projects.values() if p.fk_unit] or [""]]},
	                                           fields=["name", "number", "pre_production_plan", "delivery_date"])}
	made_on = _made_on([w.name for w in work_orders])

	rows = []
	for wo in work_orders:
		p = projects.get(wo.project) or frappe._dict()
		u = units.get(p.fk_unit) or frappe._dict()
		if filters.get("pre_production_plan") and u.pre_production_plan != filters.pre_production_plan:
			continue
		state = "Made" if wo.status == "Completed" else "In Production"
		if filters.get("status") and filters.status != "All" and filters.status != state:
			continue
		made = made_on.get(wo.name)
		if filters.get("from_date") and (not made or getdate(made) < getdate(filters.from_date)):
			continue
		if filters.get("to_date") and (not made or getdate(made) > getdate(filters.to_date)):
			continue
		rows.append(_row(wo, p, u, state, made))
	return sorted(rows, key=lambda r: (r["delivery_date"] or getdate("2999-12-31"), r["project"]))


def _row(wo, p, u, state, made) -> dict:
	tasks = {t.name: t.type for t in frappe.get_all("Task", filters={"project": wo.project}, fields=["name", "type"])}
	material = defaultdict(float)
	for se in frappe.get_all("Stock Entry", filters={"project": wo.project, "docstatus": 1, "purpose": "Material Transfer"},
	                         fields=["name", "fk_task", "total_outgoing_value"]):
		stage = tasks.get(se.fk_task)
		material[stage if stage in STAGES else "Other"] += flt(se.total_outgoing_value)
	hours, labour_cost = defaultdict(float), 0.0
	for l in frappe.db.sql("""select td.task, td.hours, td.costing_amount from `tabTimesheet Detail` td
		join `tabTimesheet` ts on ts.name = td.parent where ts.docstatus = 1 and td.project = %s""", wo.project, as_dict=True):
		stage = tasks.get(l.task)
		hours[stage if stage in STAGES else "Other"] += flt(l.hours)
		labour_cost += flt(l.costing_amount)
	machine = sum(flt(j.total_time_in_mins) / 60 * flt(j.hour_rate)
	              for j in frappe.get_all("Job Card", filters={"work_order": wo.name, "docstatus": ["<", 2]}, fields=["total_time_in_mins", "hour_rate"]))
	budget = flt(frappe.db.get_value("BOM", wo.bom_no, "total_cost")) * flt(wo.qty) if wo.bom_no else 0.0
	material_total = sum(material.values())
	actual = material_total + labour_cost + machine
	row = {
		"project": wo.project, "project_name": p.project_name, "fitted_unit": p.project_type, "unit": u.number,
		"pre_production_plan": u.pre_production_plan, "delivery_date": u.delivery_date, "work_order": wo.name, "state": state,
		"made_on": made, "budget": budget, "material": material_total, "labour_hours": sum(hours.values()),
		"labour_cost": labour_cost, "machine_cost": machine, "actual": actual, "variance": actual - budget,
		"variance_pct": (actual - budget) / budget * 100 if budget else None,
	}
	for stage in STAGES:
		row[f"material_{stage.lower()}"] = material.get(stage, 0.0)
		row[f"hours_{stage.lower()}"] = hours.get(stage, 0.0)
	row["material_other"], row["hours_other"] = material.get("Other", 0.0), hours.get("Other", 0.0)
	return row


def _made_on(work_orders: list[str]) -> dict:
	"""{Work Order: the date its kitchen / wardrobe was made (its Manufacture entry)}."""
	return {r.work_order: r.posting_date for r in frappe.get_all(
		"Stock Entry", filters={"work_order": ["in", work_orders], "purpose": "Manufacture", "docstatus": 1},
		fields=["work_order", "posting_date"], order_by="posting_date desc")}


def get_columns() -> list[dict]:
	cur = {"fieldtype": "Currency", "width": 110}
	hrs = {"fieldtype": "Float", "width": 90, "precision": 2}
	cols = [
		{"fieldname": "project", "label": _("Project"), "fieldtype": "Link", "options": "Project", "width": 140},
		{"fieldname": "unit", "label": _("Unit"), "fieldtype": "Data", "width": 70},
		{"fieldname": "fitted_unit", "label": _("Fitted Unit"), "fieldtype": "Data", "width": 90},
		{"fieldname": "pre_production_plan", "label": _("Plan"), "fieldtype": "Link", "options": "Pre Production Plan", "width": 120},
		{"fieldname": "state", "label": _("Status"), "fieldtype": "Data", "width": 105},
		{"fieldname": "made_on", "label": _("Made On"), "fieldtype": "Date", "width": 95},
		{"fieldname": "budget", "label": _("Budget"), **cur},
		{"fieldname": "actual", "label": _("Actual"), **cur},
		{"fieldname": "variance", "label": _("Variance"), **cur},
		{"fieldname": "variance_pct", "label": _("Variance %"), "fieldtype": "Percent", "width": 95},
		{"fieldname": "material", "label": _("Material"), **cur},
	]
	cols += [{"fieldname": f"material_{s.lower()}", "label": _("{0} Material").format(_(s)), **cur} for s in STAGES]
	cols += [
		{"fieldname": "labour_hours", "label": _("Labour Hrs"), **hrs},
		{"fieldname": "labour_cost", "label": _("Labour Cost"), **cur},
	]
	cols += [{"fieldname": f"hours_{s.lower()}", "label": _("{0} Hrs").format(_(s)), **hrs} for s in STAGES]
	cols += [
		{"fieldname": "hours_other", "label": _("Other Hrs"), **hrs},
		{"fieldname": "machine_cost", "label": _("Machine Cost"), **cur},
		{"fieldname": "work_order", "label": _("Work Order"), "fieldtype": "Link", "options": "Work Order", "width": 140},
		{"fieldname": "delivery_date", "label": _("Delivery Date"), "fieldtype": "Date", "width": 100},
	]
	return cols


def get_chart(data: list[dict]) -> dict | None:
	if not data:
		return None
	data = data[:20]
	return {
		"data": {"labels": [f"{r['unit'] or r['project']} {r['fitted_unit'] or ''}".strip() for r in data],
		         "datasets": [{"name": _("Budget"), "values": [flt(r["budget"], 2) for r in data]},
		                      {"name": _("Actual"), "values": [flt(r["actual"], 2) for r in data]}]},
		"type": "bar", "fieldtype": "Currency", "colors": ["#a0aec0", "#2490ef"],
	}


def get_summary(data: list[dict]) -> list[dict]:
	budget, actual = sum(r["budget"] for r in data), sum(r["actual"] for r in data)
	made = [r for r in data if r["state"] == "Made"]
	return [
		{"label": _("Kitchens / wardrobes"), "value": len(data), "datatype": "Int", "indicator": "Blue"},
		{"label": _("Made"), "value": len(made), "datatype": "Int", "indicator": "Green"},
		{"label": _("Budget"), "value": budget, "datatype": "Currency", "indicator": "Grey"},
		{"label": _("Actual"), "value": actual, "datatype": "Currency", "indicator": "Blue"},
		{"label": _("Variance"), "value": actual - budget, "datatype": "Currency", "indicator": "Red" if actual > budget else "Green"},
	]
