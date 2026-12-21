# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Planning dashboard page, for the production manager: the planning KPIs Fitzgerald ranked Very Important
(schedule adherence, material availability, production readiness, capacity utilisation, pre-production lead
time; see api/kpis.py), the rough-cut plan against actual deliveries week by week, where every kitchen is
(its stage), which units are behind, the week's tasks and who has what.

Tasks and projects are read through frappe.get_list (api/common.py), so each user sees only what they may
read. Hours come from timesheets, for a user who can read Timesheet."""

from collections import Counter, defaultdict

import frappe
from frappe.utils import add_days, flt, getdate, today

from fitzgerald_kitchens.api.common import get_list

# a fitted unit's life, in order (the Standard Template's task types)
STAGES = ["Survey", "Drawing", "Programming", "Cut", "Edge", "Assembly", "Despatch", "Delivery", "Fitting", "Sign-off"]
# work that runs alongside the stages (doors painted at Coolboy while the rest is cut, edged and assembled):
# never a unit's current stage, but its hours count
PARALLEL = ["Painted Doors"]
CLOSED = ["Completed", "Cancelled", "Template"]
TASK_FIELDS = ["name", "subject", "type", "project", "status", "exp_start_date", "exp_end_date", "completed_on", "_assign"]
STAGE_HOURS_DAYS = 90  # hours per stage look back this far


@frappe.whitelist()
def get(week_offset: int = 0) -> dict:
	"""The week starting on Monday `week_offset` weeks from this one."""
	day = getdate(today())
	start = add_days(day, -day.weekday() + 7 * int(week_offset or 0))
	end = add_days(start, 6)

	tasks = get_list("Task", filters={"is_template": 0, "project": ["is", "set"]}, fields=TASK_FIELDS,
	                 order_by="exp_start_date asc")
	open_tasks = [t for t in tasks if t.status not in CLOSED]
	projects = {p.name: p for p in get_list("Project", filters={"status": "Open"},
	                                        fields=["name", "project_name", "expected_end_date"])}
	names = _people({a for t in open_tasks for a in _assignees(t)})
	stage = _stage_by_project(tasks, projects)

	def late_by(t):
		end_date = getdate(t.exp_end_date) if t.exp_end_date else None
		return (day - end_date).days if end_date and end_date < day else 0

	def row(t):
		return {
			"name": t.name, "subject": t.subject, "type": t.type, "status": t.status,
			"project": t.project, "project_name": _project_name(projects, t.project),
			"start": t.exp_start_date, "end": t.exp_end_date, "days_late": late_by(t),
			"assignees": [names.get(a, a) for a in _assignees(t)],
		}

	in_week = lambda d: bool(d) and start <= getdate(d) <= end
	this_week = [t for t in open_tasks if in_week(t.exp_end_date) or in_week(t.exp_start_date) or t.status == "Working"]
	overdue = [t for t in open_tasks if late_by(t) or t.status == "Overdue"]

	# a unit is behind when any of its open stages is past its expected end
	behind = {}
	for t in overdue:
		if t.project in stage:
			b = behind.setdefault(t.project, {"project": t.project, "project_name": _project_name(projects, t.project),
			                                   "stage": stage[t.project], "days": 0, "late_stages": []})
			b["days"] = max(b["days"], late_by(t))
			b["late_stages"].append(t.type)
	hours = week_hours(start, end)
	# kpis reads this module's helpers, so it's imported here rather than at the top
	from fitzgerald_kitchens.api import kpis

	all_projects = {p.name: p for p in get_list("Project", fields=["name", "fk_unit"])}
	rough_cut = kpis.rough_cut_weeks(tasks, all_projects, day)
	rough_cut_week = next((w for w in rough_cut if w["from"] == start), None)

	return {
		"week": {"from": start, "to": end, "offset": int(week_offset or 0)},
		"kpis": {
			"adherence": kpis.schedule_adherence(tasks, day),
			"rough_cut": {"planned": rough_cut_week["planned"], "delivered": rough_cut_week["delivered"]} if rough_cut_week else None,
			"availability": kpis.material_availability(day),
			"ready": kpis.production_ready(tasks, start, end),
			"pre_production": kpis.lead_time(tasks, "Survey", "Programming", day),
			"capacity": kpis.capacity_utilisation(start, end, week_hours(start, end, kpis.FACTORY_LABOUR)["booked"]),
			"days": kpis.KPI_DAYS,
		},
		"rough_cut": [{k: v for k, v in w.items() if k in ("week", "planned", "delivered")} for w in rough_cut],
		"cards": {
			"behind": len(behind),
			"hours": hours["booked"],
			"hours_live": hours["live"],
		},
		"stages": [{"stage": s, "units": Counter(stage.values()).get(s, 0)} for s in STAGES],
		"this_week": [row(t) for t in this_week[:12]],
		"behind": sorted(behind.values(), key=lambda b: -b["days"])[:8],
		"workload": [{"user": u, "name": names.get(u, u), "tasks": n}
		             for u, n in Counter(a for t in open_tasks for a in _assignees(t)).most_common(8)],
	}


def _project_name(projects, name):
	return (projects.get(name) or {}).get("project_name") or name


def _assignees(task) -> list[str]:
	try:
		return frappe.parse_json(task._assign or "[]") or []
	except Exception:
		return []


def _people(users) -> dict:
	if not users:
		return {}
	return {u.name: u.full_name or u.name for u in frappe.get_all("User", filters={"name": ["in", list(users)]}, fields=["name", "full_name"])}


def _stage_by_project(tasks, projects) -> dict:
	"""Each open project's current stage: its earliest task that isn't closed."""
	stage = {}
	for t in tasks:  # sorted by expected start
		if t.project in projects and t.project not in stage and t.status not in CLOSED and t.type in STAGES:
			stage[t.project] = t.type
	return stage


def _readable_timesheets(submitted: bool = True) -> list[str]:
	"""The timesheets the user can read: submitted ones (booked, what costing uses), or drafts (live: a
	timer running or time not yet submitted)."""
	if not frappe.has_permission("Timesheet", "read"):
		return []
	return [s.name for s in get_list("Timesheet", filters={"docstatus": 1 if submitted else 0}, fields=["name"])]


def week_hours(start, end, stages=None) -> dict:
	"""Hours in the week: booked (submitted timesheets) and live (drafts), optionally only on tasks of `stages`."""
	out = {}
	for key, submitted in (("booked", True), ("live", False)):
		sheets = _readable_timesheets(submitted)
		logs = frappe.get_all("Timesheet Detail", filters={"parent": ["in", sheets], "parenttype": "Timesheet",
		                                                    "from_time": ["between", [start, f"{end} 23:59:59"]]},
		                      fields=["task", "hours"]) if sheets else []
		if stages is not None:
			types = dict(frappe.get_all("Task", filters={"name": ["in", list({l.task for l in logs if l.task}) or [""]]},
			                            fields=["name", "type"], as_list=True))
			logs = [l for l in logs if types.get(l.task) in stages]
		out[key] = round(sum(flt(l.hours) for l in logs), 2)
	return out


def _hours_per_unit_by_stage(day) -> list[dict]:
	"""The average hours a unit takes at each stage: submitted timesheet hours on its stage's task over the
	last STAGE_HOURS_DAYS days, per unit that booked any time at that stage."""
	sheets = _readable_timesheets()
	if not sheets:
		return []
	logs = frappe.get_all("Timesheet Detail", filters={"parent": ["in", sheets], "parenttype": "Timesheet", "task": ["is", "set"],
	                                                    "from_time": [">=", add_days(day, -STAGE_HOURS_DAYS)]},
	                      fields=["task", "hours"])
	types = dict(frappe.get_all("Task", filters={"name": ["in", list({l.task for l in logs}) or [""]]},
	                            fields=["name", "type"], as_list=True))
	projects = dict(frappe.get_all("Task", filters={"name": ["in", list(types)] or [""]}, fields=["name", "project"], as_list=True))
	total, units = defaultdict(float), defaultdict(set)
	stages = STAGES + PARALLEL
	for l in logs:
		stage = types.get(l.task)
		if stage in stages:
			total[stage] += flt(l.hours)
			units[stage].add(projects.get(l.task))
	return [{"stage": s, "hours": round(total[s] / len(units[s]), 2) if units[s] else 0, "units": len(units[s])}
	        for s in stages if s in STAGES or units[s]]
