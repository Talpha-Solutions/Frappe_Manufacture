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
FACTORY_LABOUR = ["Cut", "Edge", "Drill", "Assembly", "Painted Doors"]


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
	_from_house(done, from_stage)
	days = [(d[to_stage] - d[from_stage]).days for d in done.values()
	        if to_stage in d and from_stage in d and since <= d[to_stage] <= day and d[to_stage] >= d[from_stage]]
	return {"days": round(sum(days) / len(days), 1) if days else None, "units": len(days)}


def _from_house(done: dict, stage: str):
	"""A fitted unit without its own `stage` (Survey, Drawing, Programming are done once per house, on its main
	fitted unit) takes its house's: the earliest done by another fitted unit of the same Unit."""
	missing = [p for p, d in done.items() if stage not in d]
	if not missing:
		return
	house = dict(frappe.get_all("Project", filters={"name": ["in", list(done)]}, fields=["name", "fk_unit"], as_list=True))
	first: dict[str, object] = {}
	for p, d in done.items():
		if stage in d and house.get(p):
			first[house[p]] = min(first.get(house[p], d[stage]), d[stage])
	for p in missing:
		if house.get(p) in first:
			done[p][stage] = first[house[p]]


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


# ------------------------------------------------------------------ planning


AVAILABILITY_WEEKS = 4  # material availability: units needed on site within this many weeks


def rough_cut_weeks(tasks, projects: dict, day, before: int = 4, after: int = 8) -> list[dict]:
	"""The rough-cut plan against what happened, week by week: units planned to go on site (the plans'
	rough-cut schedules) and units delivered (a Delivery task done), from `before` weeks ago to `after` ahead."""
	plans = [p.name for p in get_list("Pre Production Plan", fields=["name"])]
	planned = [getdate(r.scheduled_date) for r in frappe.get_all(
		"Pre Production Plan Schedule", filters={"parenttype": "Pre Production Plan", "parent": ["in", plans or [""]]},
		fields=["scheduled_date"]) if r.scheduled_date]
	delivered = defaultdict(set)
	for t in tasks:
		unit = (projects.get(t.project) or {}).get("fk_unit")
		if t.type == "Delivery" and t.status == "Completed" and t.completed_on and unit:
			delivered[unit].add(getdate(t.completed_on))
	# a unit counts as delivered in the week its last fitted unit was delivered
	done = [max(dates) for dates in delivered.values()]
	monday = getdate(add_days(day, -day.weekday()))
	rows = []
	for n in range(-before, after + 1):
		start = getdate(add_days(monday, 7 * n))
		end = getdate(add_days(start, 6))
		rows.append({"week": formatdate(start, "dd MMM"), "from": start, "to": end,
		             "planned": sum(1 for d in planned if start <= d <= end),
		             "delivered": sum(1 for d in done if start <= d <= end) if start <= day else None})
	return rows


def production_ready(tasks, start, end) -> int:
	"""Production readiness: houses whose final drawing was programmed (Programming done, once per house) in the week."""
	return sum(1 for t in tasks if t.type == "Programming" and _done_in(t, start, end))


def material_availability(day) -> dict:
	"""Material availability: of the units needed on site in the next AVAILABILITY_WEEKS (their delivery date,
	else their rough-cut planned one), how many have every material covered by stock and open orders /
	requests (covered earliest need first, as the Material Order Plan does). A material still unmapped, a
	placeholder still to choose, or a factory item without a BOM leaves its unit short."""
	from fitzgerald_kitchens.fitzgerald_kitchens.report.material_order_plan.material_order_plan import (
		PLACEHOLDER_GROUP,
		_item_details,
		_stock,
		get_demand,
	)

	horizon = getdate(add_days(day, 7 * AVAILABILITY_WEEKS))
	demand = get_demand(frappe._dict(with_unmapped=1))
	unit_of = lambda d: ":".join(d["unit"].split(":")[:2])
	due = {unit_of(d) for d in demand if d["need_date"] and day <= getdate(d["need_date"]) <= horizon}
	if not due:
		return {"pct": None, "ready": 0, "units": 0, "weeks": AVAILABILITY_WEEKS}
	items = _item_details({d["item_code"] for d in demand if d["item_code"]})
	stock = _stock(set(items), None, None)
	short = set()
	by_item = defaultdict(list)
	for d in demand:
		item = items.get(d["item_code"]) if d["item_code"] else None
		if not d["item_code"] or d.get("no_bom") or (item and item.item_group == PLACEHOLDER_GROUP):
			short.add(unit_of(d))
		elif item and item.is_stock_item:
			by_item[d["item_code"]].append(d)
	for code, lines in by_item.items():
		s = stock.get(code, {})
		supply = max(flt(s.get("available")), 0) + max(flt(s.get("ordered")), 0) + max(flt(s.get("requested")), 0)
		for d in sorted(lines, key=lambda d: d["need_date"] or getdate("2999-12-31")):
			supply -= d["qty"]
			if supply < -1e-9:
				short.add(unit_of(d))
	ready = len(due - short)
	return {"pct": round(100 * ready / len(due)), "ready": ready, "units": len(due), "weeks": AVAILABILITY_WEEKS}


def capacity_utilisation(start, end, booked_hours: float) -> dict:
	"""Capacity utilisation: factory hours booked in the week against the hours the workstations are open
	(their working hours, each working day of the week). None until the workstations have working hours."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import (
		_holidays,
		_is_working_day,
	)
	from fitzgerald_kitchens.api.common import company

	stations = [w.name for w in get_list("Workstation", filters={"disabled": 0}, fields=["name"])]
	if not stations:
		return {"pct": None, "available": 0, "booked": booked_hours}
	per_day = sum(flt(h.hours) for h in frappe.get_all("Workstation Working Hour", filters={
		"parent": ["in", stations], "parenttype": "Workstation", "enabled": 1}, fields=["hours"]))
	holidays = _holidays(company()[0])
	working_days = sum(1 for n in range((end - start).days + 1) if _is_working_day(getdate(add_days(start, n)), holidays))
	available = per_day * working_days
	return {"pct": round(100 * booked_hours / available) if available else None, "available": round(available, 1), "booked": booked_hours}


# ------------------------------------------------------------------ delivery & fitting


COMPLETION_WEEKS = 4  # installation completion: properties due to be finished in the last this-many complete weeks


def installation_completion(tasks, projects: dict, day) -> dict:
	"""Installation completion: houses and apartments due to be fully finished (their last Sign-off) in the
	last COMPLETION_WEEKS complete weeks, and how many of them are: every fitted unit signed off."""
	end = getdate(add_days(day, -day.weekday() - 1))  # last Sunday
	start = getdate(add_days(end, -7 * COMPLETION_WEEKS + 1))
	signoffs = defaultdict(list)
	for t in tasks:
		unit = (projects.get(t.project) or {}).get("fk_unit")
		if t.type == "Sign-off" and unit and t.status != "Cancelled":
			signoffs[unit].append(t)
	due = [ts for ts in signoffs.values() if all(t.exp_end_date for t in ts) and start <= max(getdate(t.exp_end_date) for t in ts) <= end]
	done = sum(1 for ts in due if all(t.status == "Completed" for t in ts))
	return {"pct": round(100 * done / len(due)) if due else None, "done": done, "due": len(due), "weeks": COMPLETION_WEEKS}


def installation_productivity(tasks, kinds: dict, day) -> dict:
	"""Installation productivity: kitchens fitted per fitter per day, over the kitchens whose Fitting was done
	in the last KPI_DAYS with fitting time booked (employed fitters; subcontractors don't book time, and
	crews aren't recorded, so it's per fitter rather than per crew)."""
	since = getdate(add_days(day, -KPI_DAYS))
	fitting = {t.name: t.project for t in tasks if t.type == "Fitting" and kinds.get(t.project) == "Kitchen" and _done_in(t, since, day)}
	person_days = defaultdict(set)
	for l in _logs(fitting):
		if l.from_time:
			person_days[fitting[l.task]].add((l.employee, getdate(l.from_time)))
	kitchens = [p for p in person_days if person_days[p]]
	days = sum(len(person_days[p]) for p in kitchens)
	return {"value": round(len(kitchens) / days, 2) if days else None, "kitchens": len(kitchens), "fitter_days": days}
