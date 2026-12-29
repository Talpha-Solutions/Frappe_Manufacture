# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Manufacturing dashboard page, for the factory manager: the factory KPIs Fitzgerald ranked Very Important
(output, labour and assembly productivity, manufacturing lead time; waste and right first time once they're
recorded; see api/kpis.py), hours booked and machine downtime in the week, where the units on the floor are
(Programming, Cut, Edge, Assembly), the labour each stage takes, the factory queue, and the workstations.

It records what actually happened (Planning says what should). Tasks are read through frappe.get_list.
A figure that isn't measured yet (no workstations, no finished kitchen) comes back as None, never 0."""

from collections import Counter

import frappe
from frappe.utils import add_days, flt, get_datetime, getdate, today

from fitzgerald_kitchens.api import kpis
from fitzgerald_kitchens.api.common import get_list
from fitzgerald_kitchens.api.planning_dashboard import (
	CLOSED,
	TASK_FIELDS,
	_assignees,
	_hours_per_unit_by_stage,
	_people,
	_stage_by_project,
	week_hours,
)

FACTORY = ["Programming", "Cut", "Edge", "Assembly"]
# factory work: the stages, and what runs alongside them (Painted Doors), which is never a unit's stage
FACTORY_WORK = FACTORY + ["Painted Doors"]


@frappe.whitelist()
def get(week_offset: int = 0) -> dict:
	day = getdate(today())
	start = add_days(day, -day.weekday() + 7 * int(week_offset or 0))
	end = add_days(start, 6)

	tasks = get_list("Task", filters={"is_template": 0, "project": ["is", "set"]}, fields=TASK_FIELDS, order_by="exp_start_date asc")
	projects = {p.name: p for p in get_list("Project", filters={"status": "Open"}, fields=["name", "project_name"])}
	stage = _stage_by_project(tasks, projects)
	# on the floor: the current stage is a factory one
	floor = {p: s for p, s in stage.items() if s in FACTORY}
	queue = [t for t in tasks if t.type in FACTORY_WORK and t.status not in CLOSED]
	names = _people({a for t in queue for a in _assignees(t)})
	late = lambda t: (day - getdate(t.exp_end_date)).days if t.exp_end_date and getdate(t.exp_end_date) < day else 0
	hours = week_hours(start, end, FACTORY_WORK)
	stations = _workstations(start, end)
	all_projects = {p.name: p for p in get_list("Project", fields=["name", "project_type"])}

	return {
		"week": {"from": start, "to": end, "offset": int(week_offset or 0)},
		"kpis": {
			"output": kpis.output(tasks, kpis.project_kinds(all_projects), start, end),
			"labour": kpis.labour_productivity(tasks, day),
			"assembly": kpis.assembly_productivity(tasks, day),
			"lead_time": kpis.lead_time(tasks, "Programming", "Assembly", day),
			"days": kpis.KPI_DAYS,
		},
		"cards": {
			"factory_hours": hours["booked"],
			"factory_hours_live": hours["live"],
			# None when no workstation is set up: downtime isn't being measured, so it isn't 0
			"downtime": round(sum(w["downtime"] for w in stations), 2) if stations else None,
		},
		"stages": [{"stage": s, "units": Counter(floor.values()).get(s, 0)} for s in FACTORY],
		"stage_hours": [s for s in _hours_per_unit_by_stage(day) if s["stage"] in FACTORY_WORK],
		"queue": [{"name": t.name, "type": t.type, "status": t.status, "project": t.project,
		           "project_name": (projects.get(t.project) or {}).get("project_name") or t.project,
		           "start": t.exp_start_date, "end": t.exp_end_date, "days_late": late(t),
		           "assignees": [names.get(a, a) for a in _assignees(t)]} for t in queue[:10]],
		"workstations": stations,
		# the floor as a board: a column per stage with its open tasks, and each machine's planned week
		"board": _board(tasks, day),
		"machines": _machine_week(start, end),
	}


BOARD_STAGES = ["Programming", "Cut", "Edge", "Drill", "Assembly"]


def _board(tasks, day) -> list[dict]:
	"""A column per factory stage: its open tasks (the unit, its plan, its machine, when, how late), soonest first."""
	open_tasks = [t for t in tasks if t.type in BOARD_STAGES and t.status not in CLOSED]
	projects = {p.name: p for p in frappe.get_all("Project", filters={"name": ["in", list({t.project for t in open_tasks}) or [""]]},
	                                              fields=["name", "project_name", "project_type", "fk_unit"])}
	units = {u.name: u for u in frappe.get_all("Unit", filters={"name": ["in", [p.fk_unit for p in projects.values() if p.fk_unit] or [""]]},
	                                           fields=["name", "number", "pre_production_plan"])}
	plans = dict(frappe.get_all("Pre Production Plan", filters={"name": ["in", list({u.pre_production_plan for u in units.values()}) or [""]]},
	                            fields=["name", "tender_name"], as_list=True))
	cards = dict(frappe.get_all("Task", filters={"name": ["in", [t.name for t in open_tasks] or [""]]}, fields=["name", "fk_job_card"], as_list=True))
	machines = dict(frappe.get_all("Job Card", filters={"name": ["in", [c for c in cards.values() if c] or [""]]}, fields=["name", "workstation"], as_list=True))
	names = _people({a for t in open_tasks for a in _assignees(t)})
	columns = []
	for stage in BOARD_STAGES:
		rows = []
		for t in sorted((t for t in open_tasks if t.type == stage), key=lambda t: (str(t.exp_start_date or "9999"), t.name)):
			p = projects.get(t.project) or frappe._dict()
			u = units.get(p.fk_unit) or frappe._dict()
			end = getdate(t.exp_end_date) if t.exp_end_date else None
			rows.append({"task": t.name, "status": t.status, "project": t.project, "project_name": p.project_name or t.project,
			             "unit": u.number, "unit_name": u.name, "fitted_unit": p.project_type, "plan_name": plans.get(u.pre_production_plan),
			             "start": t.exp_start_date, "end": t.exp_end_date, "days_late": (day - end).days if end and end < day else 0,
			             "machine": machines.get(cards.get(t.name)), "assignees": [names.get(a, a) for a in _assignees(t)]})
		columns.append({"stage": stage, "tasks": rows, "late": sum(1 for r in rows if r["days_late"]), "working": sum(1 for r in rows if r["status"] == "Working")})
	return columns


def _machine_week(start, end) -> list[dict]:
	"""Each machine's week from the Production Planner: the Job Cards planned on it overlapping the week,
	against what it can take (its capacity on each working day)."""
	from fitzgerald_kitchens.manufacturing.planner import _open_job_cards

	jobs = [j for j in _open_job_cards() if j["workstation"] and j["start"] and j["start"] <= str(end) and (j["end"] or j["start"]) >= str(start)]
	out = []
	for w in frappe.get_all("Workstation", filters={"disabled": 0}, fields=["name", "workstation_type", "production_capacity", "status"],
	                        order_by="creation asc"):
		mine = [j for j in jobs if j["workstation"] == w.name]
		capacity = (w.production_capacity or 1) * 5
		out.append({"name": w.name, "type": w.workstation_type, "status": w.status or "Idle", "jobs": len(mine), "capacity": capacity,
		            "units": sorted({f"{j['unit'] or ''} {j['fitted_unit'] or ''}".strip() for j in mine})})
	return out


def _downtime(start, end) -> dict:
	rows = get_list("Downtime Entry", filters={"docstatus": ["<", 2], "from_time": ["between", [start, f"{end} 23:59:59"]]},
	                fields=["workstation", "from_time", "to_time", "downtime", "stop_reason"])
	hours = lambda r: flt(r.downtime) / 60 if r.downtime else (
		(get_datetime(r.to_time) - get_datetime(r.from_time)).total_seconds() / 3600 if r.to_time else 0)
	by = Counter()
	for r in rows:
		by[r.workstation] += hours(r)
	return {"by_workstation": by, "last": {r.workstation: r for r in rows}}


def _workstations(start, end) -> list[dict]:
	down = _downtime(start, end)
	return [{"name": w.name, "type": w.workstation_type, "status": w.status or "Idle",
	         "downtime": round(down["by_workstation"].get(w.name, 0), 2),
	         "last_reason": (down["last"].get(w.name) or {}).get("stop_reason")}
	        for w in get_list("Workstation", filters={"disabled": 0}, fields=["name", "workstation_type", "status"], order_by="name asc")]
