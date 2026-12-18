# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Delivery & Fitting dashboard page, for the dispatch team and fitting supervisors: units ready to go,
deliveries coming up (the next two weeks, by day), units waiting for the fitter and for sign-off, what's
in transit, and fitting completed this month.

Tasks and projects are read through frappe.get_list, so each user sees only what they may read."""

from collections import Counter

import frappe
from frappe.utils import add_days, flt, get_first_day, getdate, today

from fitzgerald_kitchens.api.common import company, get_list, warehouse_roles
from fitzgerald_kitchens.api.planning_dashboard import CLOSED, TASK_FIELDS, _assignees, _people, _stage_by_project

UPCOMING_DAYS = 14


@frappe.whitelist()
def get() -> dict:
	day = getdate(today())
	horizon = add_days(day, UPCOMING_DAYS)
	name, currency = company()

	tasks = get_list("Task", filters={"is_template": 0, "project": ["is", "set"]}, fields=TASK_FIELDS, order_by="exp_start_date asc")
	projects = {p.name: p for p in get_list("Project", filters={"status": "Open"}, fields=["name", "project_name", "expected_end_date"])}
	stage = _stage_by_project(tasks, projects)
	stage_task = {}
	for t in tasks:
		if t.project in stage and t.type == stage[t.project] and t.status not in CLOSED and t.project not in stage_task:
			stage_task[t.project] = t
	names = _people({a for t in stage_task.values() for a in _assignees(t)} | {a for t in tasks if t.type == "Delivery" for a in _assignees(t)})
	counts = Counter(stage.values())

	def unit(project):
		t = stage_task.get(project)
		return {"project": project, "project_name": (projects.get(project) or {}).get("project_name") or project,
		        "task": t.name if t else None, "due": t.exp_end_date if t else None,
		        "assignees": [names.get(a, a) for a in _assignees(t)] if t else []}

	upcoming = [t for t in tasks if t.type == "Delivery" and t.status not in CLOSED and t.exp_end_date and getdate(t.exp_end_date) <= horizon]
	transit_whs = warehouse_roles(name).get("Transit", set())
	transit = _in_transit(transit_whs)
	on_road = _on_the_road(tasks, transit_whs)
	month = get_first_day(day)

	return {
		"currency": currency,
		"today": day,
		"cards": {
			"ready": counts.get("Despatch", 0),
			"deliveries": len(upcoming),
			"in_transit": len(on_road),
			"transit_value": transit,
			"awaiting_fitting": counts.get("Fitting", 0),
			"awaiting_signoff": counts.get("Sign-off", 0),
			"signed_off": sum(1 for t in tasks if t.type == "Sign-off" and t.status == "Completed" and t.completed_on and getdate(t.completed_on) >= month),
		},
		"upcoming": [{"task": t.name, "project": t.project, "project_name": (projects.get(t.project) or {}).get("project_name") or t.project,
		              "date": t.exp_end_date, "days": (getdate(t.exp_end_date) - day).days,
		              "assignees": [names.get(a, a) for a in _assignees(t)]} for t in upcoming[:12]],
		"ready": [unit(p) for p, s in stage.items() if s == "Despatch"][:8],
		"on_road": [{**unit(p), "transfer": se} for p, se in on_road.items()][:8],
		"fitting": [unit(p) for p, s in stage.items() if s == "Fitting"][:8],
		"signoff": [unit(p) for p, s in stage.items() if s == "Sign-off"][:8],
		"upcoming_days": UPCOMING_DAYS,
	}


def _in_transit(transit_whs) -> float:
	"""What's in the in-transit warehouse(s)."""
	if not transit_whs:
		return 0
	return round(sum(flt(b.stock_value) for b in get_list("Bin", filters={"warehouse": ["in", list(transit_whs)]}, fields=["stock_value"])), 2)


def _on_the_road(tasks, transit_whs) -> dict:
	"""Units on the road: a submitted transfer into a transit warehouse for the unit's project, and its
	Delivery stage not yet completed. {project: the transfer}."""
	if not transit_whs:
		return {}
	delivered = {t.project for t in tasks if t.type == "Delivery" and t.status == "Completed"}
	entries = {e.name: e.project for e in get_list("Stock Entry", filters={"docstatus": 1, "project": ["is", "set"]},
	                                               fields=["name", "project"]) if e.project not in delivered}
	if not entries:
		return {}
	moved = frappe.get_all("Stock Entry Detail", filters={"parent": ["in", list(entries)], "t_warehouse": ["in", list(transit_whs)]},
	                       fields=["parent"], distinct=True)
	return {entries[m.parent]: m.parent for m in moved}
