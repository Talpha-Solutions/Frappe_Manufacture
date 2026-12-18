# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Overview page, the management view: the whole business on one screen. Developments in progress and
where their units are (survey and design, factory, delivery, fitting), what's late, deliveries coming
up, what purchasing must do, and the labour each stage takes per kitchen.

Built from the other dashboards' readers (api/*_dashboard.py), so the numbers agree with them."""

from collections import Counter

import frappe
from frappe.utils import add_days, getdate, today

from fitzgerald_kitchens.api import procurement_dashboard
from fitzgerald_kitchens.api.common import company, get_list
from fitzgerald_kitchens.api.planning_dashboard import (
	CLOSED,
	STAGES,
	TASK_FIELDS,
	_hours_per_unit_by_stage,
	_stage_by_project,
)

# a unit's stages, grouped the way management talks about them
PHASES = {
	"Survey & design": ["Survey", "Drawing", "Programming"],
	"Factory": ["Cut", "Edge", "Assembly"],
	"Delivery": ["Despatch", "Delivery"],
	"Fitting": ["Fitting", "Sign-off"],
}
UPCOMING_DAYS = 14


@frappe.whitelist()
def get() -> dict:
	day = getdate(today())
	horizon = add_days(day, UPCOMING_DAYS)
	_, currency = company()

	tasks = get_list("Task", filters={"is_template": 0, "project": ["is", "set"]}, fields=TASK_FIELDS, order_by="exp_start_date asc")
	projects = {p.name: p for p in get_list("Project", filters={"status": "Open"},
	                                        fields=["name", "project_name", "fk_pre_production_plan", "fk_unit"])}
	# a unit's projects reach their plan through the unit (only the site project carries the plan itself)
	unit_plan = {u.name: u.pre_production_plan for u in get_list("Unit", fields=["name", "pre_production_plan"])}
	for p in projects.values():
		p.fk_pre_production_plan = p.fk_pre_production_plan or unit_plan.get(p.fk_unit)
	stage = _stage_by_project(tasks, projects)
	open_tasks = [t for t in tasks if t.status not in CLOSED]
	late = [t for t in open_tasks if t.exp_end_date and getdate(t.exp_end_date) < day]
	behind = {t.project for t in late if t.project in stage}
	deliveries = [t for t in open_tasks if t.type == "Delivery" and t.exp_end_date and getdate(t.exp_end_date) <= horizon]
	procurement = procurement_dashboard.get() if frappe.has_permission("Purchase Order", "read") else None

	return {
		"currency": currency,
		"cards": {
			"developments": len(_active_plans()),
			"units": len(stage),
			"deliveries": len(deliveries),
			"behind": len(behind),
			"overdue": len(late),
			"to_order": (procurement or {}).get("order_now", {}).get("count", 0),
		},
		"progress": _progress(stage, projects),
		"phases": list(PHASES),
		"stage_hours": [s for s in _hours_per_unit_by_stage(day) if s["units"]],
		"deliveries": [{"task": t.name, "project": t.project, "project_name": (projects.get(t.project) or {}).get("project_name") or t.project,
		                "date": t.exp_end_date, "days": (getdate(t.exp_end_date) - day).days} for t in deliveries[:8]],
		"alerts": _alerts(procurement, late, projects, day),
		"upcoming_days": UPCOMING_DAYS,
	}


def _active_plans() -> list:
	units = get_list("Unit", fields=["pre_production_plan", "status"])
	done = {}
	for u in units:
		done[u.pre_production_plan] = done.get(u.pre_production_plan, True) and u.status == "Delivered"
	return [p.name for p in get_list("Pre Production Plan", fields=["name"]) if not done.get(p.name, False)]


def _progress(stage, projects) -> list[dict]:
	"""For each development, how many of its units are in each phase."""
	phase_of = {s: phase for phase, stages in PHASES.items() for s in stages}
	plans = {p.name: p.tender_name or p.name for p in get_list("Pre Production Plan", fields=["name", "tender_name"])}
	rows = {}
	for project, s in stage.items():
		plan = (projects.get(project) or {}).get("fk_pre_production_plan")
		if not plan:
			continue
		row = rows.setdefault(plan, {"plan": plan, "title": plans.get(plan, plan), **{k: 0 for k in PHASES}, "units": 0})
		row[phase_of.get(s, "Survey & design")] += 1
		row["units"] += 1
	return sorted(rows.values(), key=lambda r: -r["units"])[:8]


def _alerts(procurement, late, projects, day) -> list[dict]:
	"""What needs management's attention: late stages, late supplier deliveries, materials to order."""
	alerts = []
	for t in sorted(late, key=lambda t: getdate(t.exp_end_date))[:4]:
		alerts.append({"kind": "late_stage", "doctype": "Task", "name": t.name, "days": (day - getdate(t.exp_end_date)).days,
		               "title": f"{t.type} · {(projects.get(t.project) or {}).get('project_name') or t.project}"})
	if procurement:
		for o in procurement["late_orders"][:3]:
			alerts.append({"kind": "late_order", "doctype": "Purchase Order", "name": o.name, "days": o.days_late,
			               "title": o.supplier_name or o.supplier})
		if procurement["order_now"]["count"]:
			alerts.append({"kind": "to_order", "doctype": None, "name": None, "days": None,
			               "title": procurement["order_now"]["count"]})
	return alerts
