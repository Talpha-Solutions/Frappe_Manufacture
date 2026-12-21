# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Overview page, the management view: the whole business on one screen. The KPIs Fitzgerald ranked Very
Important (output, schedule adherence, on-time delivery, cost against budget, lead times, order book; see
api/kpis.py), output week by week against plan, developments in progress and where their units are,
what's late, and deliveries coming up.

Built from the other dashboards' readers (api/*_dashboard.py), so the numbers agree with them."""

import frappe
from frappe.utils import add_days, getdate, today

from fitzgerald_kitchens.api import kpis, procurement_dashboard
from fitzgerald_kitchens.api.common import company, get_list
from fitzgerald_kitchens.api.planning_dashboard import (
	CLOSED,
	TASK_FIELDS,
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
	deliveries = [t for t in open_tasks if t.type == "Delivery" and t.exp_end_date and getdate(t.exp_end_date) <= horizon]
	procurement = procurement_dashboard.get() if frappe.has_permission("Purchase Order", "read") else None
	# every unit project, closed ones too: what's been delivered and finished counts towards the KPIs
	all_projects = {p.name: p for p in get_list("Project", fields=["name", "project_type", "fk_unit"])}
	monday = add_days(day, -day.weekday())

	return {
		"currency": currency,
		"kpis": {
			"output": kpis.output(tasks, kpis.project_kinds(all_projects), monday, add_days(monday, 6)),
			"adherence": kpis.schedule_adherence(tasks, day),
			"on_time": kpis.on_time_delivery(tasks, all_projects, day),
			"pre_production": kpis.lead_time(tasks, "Survey", "Programming", day),
			"manufacturing": kpis.lead_time(tasks, "Programming", "Assembly", day),
			"installation": kpis.lead_time(tasks, "Despatch", "Sign-off", day),
			"order_book": kpis.order_book(),
			"days": kpis.KPI_DAYS,
		},
		"weekly_output": kpis.weekly_output(tasks, day),
		"progress": _progress(stage, projects),
		"phases": list(PHASES),
		"deliveries": [{"task": t.name, "project": t.project, "project_name": (projects.get(t.project) or {}).get("project_name") or t.project,
		                "date": t.exp_end_date, "days": (getdate(t.exp_end_date) - day).days} for t in deliveries[:8]],
		"alerts": _alerts(procurement, late, projects, day),
		"upcoming_days": UPCOMING_DAYS,
	}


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
