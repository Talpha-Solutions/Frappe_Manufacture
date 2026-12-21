# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""The KPIs Fitzgerald ranked Very Important (Theo's KPI sheet, 18 Dec), worked out from what's recorded:
the unit projects' stage tasks (completed on), their timesheets, their Delivery Manifests (one line per
cabinet) and the units' agreed delivery dates. Shared by the Overview and Manufacturing dashboards so the
two always agree.

A KPI with nothing to measure yet comes back as None (the page shows it as not measured), never as a 0
that looks measured. The ones that need something the system doesn't record yet (board waste, defects,
budgets) aren't worked out here: the pages say so."""

from collections import defaultdict

import frappe
from frappe.utils import add_days, flt, formatdate, getdate

from fitzgerald_kitchens.api.common import get_list
from fitzgerald_kitchens.api.planning_dashboard import _readable_timesheets

KPI_DAYS = 90  # productivity, on-time delivery and lead times look back this far
ADHERENCE_WEEKS = 4  # schedule adherence: the last this-many complete weeks
# the factory's hands-on stages, whose hours are the labour that makes a kitchen's cabinets
FACTORY_LABOUR = ["Cut", "Edge", "Assembly", "Painted Doors"]


def project_kinds(projects: dict) -> dict:
	"""{project: Kitchen / Wardrobe / Other}, from its project type (a Robe is a wardrobe)."""
	return {name: "Kitchen" if p.get("project_type") == "Kitchen" else "Wardrobe" if p.get("project_type") == "Robe" else "Other"
	        for name, p in projects.items()}


def _done_in(t, start, end) -> bool:
	return t.status == "Completed" and bool(t.completed_on) and start <= getdate(t.completed_on) <= end


def output(tasks, kinds: dict, start, end) -> dict:
	"""Weekly production output: fitted units assembled between start and end, kitchens and wardrobes apart."""
	out = {"Kitchen": 0, "Wardrobe": 0, "Other": 0}
	for t in tasks:
		if t.type == "Assembly" and _done_in(t, start, end):
			out[kinds.get(t.project, "Other")] += 1
	return {"kitchens": out["Kitchen"], "wardrobes": out["Wardrobe"], "other": out["Other"], "total": sum(out.values())}


def weekly_output(tasks, day, weeks: int = 8) -> list[dict]:
	"""Planned vs actual output, week by week up to this one: assemblies due in the week, assemblies done."""
	monday = add_days(day, -day.weekday())
	rows = []
	for n in range(weeks - 1, -1, -1):
		start = getdate(add_days(monday, -7 * n))
		end = getdate(add_days(start, 6))
		planned = sum(1 for t in tasks if t.type == "Assembly" and t.status != "Cancelled" and t.exp_end_date
		              and start <= getdate(t.exp_end_date) <= end)
		actual = sum(1 for t in tasks if t.type == "Assembly" and _done_in(t, start, end))
		rows.append({"week": formatdate(start, "dd MMM"), "planned": planned, "actual": actual})
	return rows


def schedule_adherence(tasks, day) -> dict:
	"""Production schedule adherence: actual output vs planned output over the last ADHERENCE_WEEKS complete
	weeks (assemblies done in them vs assemblies due in them), as a %."""
	end = getdate(add_days(day, -day.weekday() - 1))  # last Sunday
	start = getdate(add_days(end, -7 * ADHERENCE_WEEKS + 1))
	planned = sum(1 for t in tasks if t.type == "Assembly" and t.status != "Cancelled" and t.exp_end_date
	              and start <= getdate(t.exp_end_date) <= end)
	actual = sum(1 for t in tasks if t.type == "Assembly" and _done_in(t, start, end))
	return {"pct": round(100 * actual / planned) if planned else None, "planned": planned, "actual": actual, "weeks": ADHERENCE_WEEKS}


def on_time_delivery(tasks, projects: dict, day) -> dict:
	"""On-time delivery: deliveries done in the last KPI_DAYS on or before the agreed date (the unit's
	Delivery Date, else the Delivery task's own date), as a %."""
	since = getdate(add_days(day, -KPI_DAYS))
	done = [t for t in tasks if t.type == "Delivery" and _done_in(t, since, day)]
	units = {p.get("fk_unit") for p in projects.values() if p.get("fk_unit")}
	agreed_by_unit = {u.name: u.delivery_date for u in get_list("Unit", filters={"name": ["in", list(units) or [""]]},
	                                                           fields=["name", "delivery_date"])} if units else {}
	on_time = 0
	for t in done:
		agreed = agreed_by_unit.get((projects.get(t.project) or {}).get("fk_unit")) or t.exp_end_date
		if agreed and getdate(t.completed_on) <= getdate(agreed):
			on_time += 1
	return {"pct": round(100 * on_time / len(done)) if done else None, "on_time": on_time, "total": len(done)}


def lead_time(tasks, from_stage: str, to_stage: str, day) -> dict:
	"""The average days from one stage done to another, for units that finished `to_stage` in the last KPI_DAYS."""
	since = getdate(add_days(day, -KPI_DAYS))
	done = defaultdict(dict)
	for t in tasks:
		if t.type in (from_stage, to_stage) and t.status == "Completed" and t.completed_on:
			done[t.project][t.type] = getdate(t.completed_on)
	days = [(d[to_stage] - d[from_stage]).days for d in done.values()
	        if to_stage in d and from_stage in d and since <= d[to_stage] <= day and d[to_stage] >= d[from_stage]]
	return {"days": round(sum(days) / len(days), 1) if days else None, "units": len(days)}


def cabinets_by_project(projects) -> dict:
	"""{project: cabinets}, from each project's Delivery Manifest (one line per cabinet made)."""
	manifests = {m.name: m.project for m in get_list("Delivery Manifest", filters={"project": ["in", list(projects) or [""]]},
	                                                   fields=["name", "project"])}
	counts = defaultdict(int)
	if manifests:
		for l in frappe.get_all("Delivery Manifest Line", filters={"parent": ["in", list(manifests)], "parenttype": "Delivery Manifest",
		                                                            "category": "Cabinet"}, fields=["parent"]):
			counts[manifests[l.parent]] += 1
	return dict(counts)


def _assembled_recently(tasks, day) -> dict:
	"""{project: its Assembly task} for units assembled in the last KPI_DAYS."""
	since = getdate(add_days(day, -KPI_DAYS))
	return {t.project: t for t in tasks if t.type == "Assembly" and _done_in(t, since, day)}


def _logs(task_names) -> list:
	"""Submitted timesheet lines on the tasks (task, hours, from_time, employee)."""
	sheets = _readable_timesheets(submitted=True)
	if not sheets or not task_names:
		return []
	employees = dict(frappe.get_all("Timesheet", filters={"name": ["in", sheets]}, fields=["name", "employee"], as_list=True))
	lines = frappe.get_all("Timesheet Detail", filters={"parent": ["in", sheets], "parenttype": "Timesheet", "task": ["in", list(task_names)]},
	                       fields=["parent", "task", "hours", "from_time"])
	for l in lines:
		l.employee = employees.get(l.parent) or l.parent
	return lines


def labour_productivity(tasks, day) -> dict:
	"""Labour productivity: cabinets manufactured per factory labour hour, over the units assembled in the
	last KPI_DAYS that have both a cabinet count (Delivery Manifest) and factory hours booked."""
	assembled = _assembled_recently(tasks, day)
	cabinets = cabinets_by_project(assembled)
	factory = {t.name: t.project for t in tasks if t.project in cabinets and t.type in FACTORY_LABOUR}
	hours = defaultdict(float)
	for l in _logs(factory):
		hours[factory[l.task]] += flt(l.hours)
	measured = [p for p in cabinets if hours.get(p)]
	total_cabinets, total_hours = sum(cabinets[p] for p in measured), sum(hours[p] for p in measured)
	return {"value": round(total_cabinets / total_hours, 2) if total_hours else None, "cabinets": total_cabinets,
	        "hours": round(total_hours, 1), "units": len(measured)}


def assembly_productivity(tasks, day) -> dict:
	"""Assembly productivity: cabinets assembled per person per day, over the units assembled in the last
	KPI_DAYS that have a cabinet count: their cabinets / the person-days booked on their Assembly."""
	assembled = _assembled_recently(tasks, day)
	cabinets = cabinets_by_project(assembled)
	assembly = {assembled[p].name: p for p in cabinets}
	person_days = defaultdict(set)
	for l in _logs(assembly):
		if l.from_time:
			person_days[assembly[l.task]].add((l.employee, getdate(l.from_time)))
	measured = [p for p in cabinets if person_days.get(p)]
	days = sum(len(person_days[p]) for p in measured)
	total = sum(cabinets[p] for p in measured)
	return {"value": round(total / days, 1) if days else None, "cabinets": total, "person_days": days, "units": len(measured)}


def order_book() -> dict:
	"""Order book: houses and apartments not yet delivered, and the developments they're in."""
	units = get_list("Unit", filters={"status": ["!=", "Delivered"]}, fields=["pre_production_plan"])
	return {"units": len(units), "developments": len({u.pre_production_plan for u in units})}
