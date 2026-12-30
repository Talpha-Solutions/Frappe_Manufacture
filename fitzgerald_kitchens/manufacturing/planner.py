# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Production Planner (the production_planner island): a workstation type's open Job Cards planned onto its
machines for a period (a day, a week or a range). The side panel lists the type's Job Cards (unit, fitted unit,
pre-production plan, stage and delivery dates); each machine is a column of the jobs planned on it in the period,
with its load against its capacity. Planning a Job Card on a machine sets its workstation and its dates (the Job
Card's expected start and end, and its stage task's, with the task's people's ToDos), keeping its length in
working days.

A Job Card's days are its stage task's (the unit's schedule: a new delivery date moves them), else its own
expected dates; its machine is the Job Card's. A machine with more jobs on a day than its production capacity
is over capacity, and a job planned to start before its unit's previous stage ends is out of order."""

from datetime import datetime

import frappe
from frappe import _
from frappe.utils import add_days, getdate, today

from fitzgerald_kitchens.manufacturing.kitchen_production import OPERATIONS
from fitzgerald_kitchens.manufacturing.shift import shift_bounds

PLANNER_ROLES = {"Manufacturing Manager", "Manufacturing User", "System Manager"}
STAGE_ORDER = {op: i for i, (op, _wt) in enumerate(OPERATIONS)}


def _check_access():
	if not PLANNER_ROLES.intersection(frappe.get_roles()):
		frappe.throw(_("The Production Planner is for the manufacturing team."), frappe.PermissionError)


def _holidays() -> set:
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import _holidays

	company = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
	return _holidays(company)


def _working(day, holidays) -> bool:
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import _is_working_day

	return _is_working_day(getdate(day), holidays)


def _add_working(day, days: int, holidays):
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import _add_working_days

	return _add_working_days(getdate(day), days, holidays)


def _working_days_between(start, end, holidays) -> int:
	"""Working days from start to end, both counted (at least 1)."""
	start, end = getdate(start), getdate(end)
	n, day = 0, start
	while day <= end:
		n += _working(day, holidays)
		day = add_days(day, 1)
	return max(n, 1)


@frappe.whitelist()
def get_board(workstation_type: str | None = None, start: str | None = None, end: str | None = None) -> dict:
	"""The planning board for a workstation type and a period: the types (with how many of their Job Cards
	have no machine yet), its machines with the jobs planned on them in the period and their load, and all its
	open Job Cards for the side panel (unit, fitted unit, pre-production plan, stage and delivery dates)."""
	_check_access()
	holidays = _holidays()
	start = getdate(start or today())
	end = max(getdate(end or start), start)
	days = []
	day = start
	while day <= end and len(days) < 62:
		if _working(day, holidays):
			days.append(str(day))
		day = add_days(day, 1)

	cards = _open_job_cards()
	types = [wt for _op, wt in OPERATIONS]
	types += [t for t in frappe.get_all("Workstation Type", pluck="name", order_by="name") if t not in types]
	stations = frappe.get_all("Workstation", filters={"disabled": 0}, fields=["name", "workstation_type", "production_capacity"],
	                          order_by="creation asc")
	type_rows = [{"workstation_type": t, "operation": next((op for op, wt in OPERATIONS if wt == t), None),
	              "to_plan": sum(1 for c in cards if c["workstation_type"] == t and not c["workstation"]),
	              "jobs": sum(1 for c in cards if c["workstation_type"] == t)}
	             for t in types if any(s.workstation_type == t for s in stations)]
	workstation_type = workstation_type or (type_rows[0]["workstation_type"] if type_rows else None)
	mine = [c for c in cards if c["workstation_type"] == workstation_type]
	in_period = lambda c: c["start"] and c["start"] <= str(end) and (c["end"] or c["start"]) >= str(start)
	machines = []
	for s in stations:
		if s.workstation_type != workstation_type:
			continue
		jobs = sorted((c for c in mine if c["workstation"] == s.name and in_period(c)), key=lambda c: (c["start"], c["name"]))
		# job-days on it in the period against what it can take (its capacity, each working day)
		job_days = sum(sum(1 for d in days if c["start"] <= d <= (c["end"] or c["start"])) for c in jobs)
		capacity = (s.production_capacity or 1) * len(days)
		busiest = max((sum(1 for c in jobs if c["start"] <= d <= (c["end"] or c["start"])) for d in days), default=0)
		# its other planned jobs, outside the period (so a planned job never seems to vanish), nearest first
		elsewhere = sorted((c for c in mine if c["workstation"] == s.name and c["start"] and not in_period(c)),
		                   key=lambda c: (abs((getdate(c["start"]) - start).days), c["name"]))
		machines.append({"name": s.name, "capacity": s.production_capacity or 1, "jobs": jobs, "elsewhere": elsewhere,
		                 "job_days": job_days, "available_days": capacity, "over": busiest > (s.production_capacity or 1)})
	_add_next_stage(mine, cards, stations, holidays)
	return {"types": type_rows, "workstation_type": workstation_type, "start": str(start), "end": str(end), "days": days,
	        "machines": machines, "jobs": sorted(mine, key=lambda c: (c["start"] or "9999", c["name"]))}


def _add_next_stage(jobs: list[dict], cards: list[dict], stations, holidays):
	"""Each job's next stage on its Work Order (Cut -> Edge -> Drill -> Assembly), to plan from the same card:
	its Job Card, where it's planned now, the machines it can go on, and a suggested day (its own, unless that's
	before this job ends, else the next working day after this job ends)."""
	by_order: dict[str, list] = {}
	for c in cards:
		if c["work_order"]:
			by_order.setdefault(c["work_order"], []).append(c)
	for job in jobs:
		later = sorted((c for c in by_order.get(job["work_order"], []) if STAGE_ORDER.get(c["operation"], 99) > STAGE_ORDER.get(job["operation"], 99)),
		               key=lambda c: STAGE_ORDER.get(c["operation"], 99))
		if not later:
			continue
		nxt = later[0]
		ends = job["end"] or job["start"]
		# its own day when that's not before this job ends (Drill the same day as Edge), else the next working day
		suggested = nxt["start"] if nxt["start"] and (not ends or nxt["start"] >= ends) else (str(_add_working(ends, 1, holidays)) if ends else None)
		job["next"] = {"name": nxt["name"], "operation": nxt["operation"], "workstation_type": nxt["workstation_type"],
		               "workstation": nxt["workstation"], "start": nxt["start"], "suggested": suggested,
		               "machines": [s.name for s in stations if s.workstation_type == nxt["workstation_type"]]}


def _open_job_cards() -> list[dict]:
	"""Every open Job Card: its machine, its days (its stage task's, else its own), its unit, fitted unit,
	pre-production plan and delivery date; flagged when it starts before its unit's previous stage ends."""
	holidays = _holidays()
	cards = frappe.get_all("Job Card", filters={"docstatus": 0, "status": ["not in", ["Completed", "Cancelled"]]},
	                       fields=["name", "operation", "workstation_type", "workstation", "expected_start_date", "expected_end_date",
	                               "project", "work_order", "status"])
	tasks = {t.fk_job_card: t for t in frappe.get_all("Task", filters={"fk_job_card": ["in", [c.name for c in cards] or [""]]},
	                                                  fields=["name", "fk_job_card", "exp_start_date", "exp_end_date"])}
	projects = {p.name: p for p in frappe.get_all("Project", filters={"name": ["in", list({c.project for c in cards if c.project}) or [""]]},
	                                              fields=["name", "project_name", "project_type", "fk_house_number", "fk_unit"])}
	units = {u.name: u for u in frappe.get_all("Unit", filters={"name": ["in", [p.fk_unit for p in projects.values() if p.fk_unit] or [""]]},
	                                           fields=["name", "number", "pre_production_plan", "delivery_date"])}
	plans = dict(frappe.get_all("Pre Production Plan", filters={"name": ["in", list({u.pre_production_plan for u in units.values()}) or [""]]},
	                            fields=["name", "tender_name"], as_list=True))
	out = []
	for c in cards:
		task = tasks.get(c.name)
		first = (task and task.exp_start_date) or c.expected_start_date
		last = (task and task.exp_end_date) or c.expected_end_date or first
		p = projects.get(c.project) or frappe._dict()
		u = units.get(p.fk_unit) or frappe._dict()
		out.append({
			"name": c.name, "operation": c.operation, "workstation_type": c.workstation_type, "workstation": c.workstation,
			"start": str(getdate(first)) if first else None, "end": str(getdate(last)) if last else None,
			"project": c.project, "project_name": p.project_name, "fitted_unit": p.project_type, "unit": u.number or p.fk_house_number,
			"unit_name": u.name, "plan": u.pre_production_plan, "plan_name": plans.get(u.pre_production_plan),
			"delivery_date": str(u.delivery_date) if u.delivery_date else None, "work_order": c.work_order, "status": c.status,
			"task": task.name if task else None,
			"days": _working_days_between(first, last, holidays) if first else 1,
		})
	_flag_out_of_order(out)
	return out


def _flag_out_of_order(jobs: list[dict]):
	"""A job planned to start before the previous stage of its Work Order ends."""
	by_order: dict[str, list] = {}
	for j in jobs:
		if j["work_order"] and j["start"]:
			by_order.setdefault(j["work_order"], []).append(j)
	for stages in by_order.values():
		stages.sort(key=lambda j: STAGE_ORDER.get(j["operation"], 99))
		for prev, job in zip(stages, stages[1:]):
			if getdate(job["start"]) < getdate(prev["end"] or prev["start"]) and STAGE_ORDER.get(job["operation"], 99) > STAGE_ORDER.get(prev["operation"], 99):
				job["out_of_order"] = _("starts before {0} ends ({1})").format(_(prev["operation"]), prev["end"])


@frappe.whitelist(methods=["POST"])
def move_job(job_card: str, start: str, workstation: str | None = None, days: int | None = None) -> dict:
	"""Plan a Job Card on a workstation (or none: Unassigned) from a working day, for `days` working days (else
	keeping its length)."""
	_check_access()
	jc = frappe.get_doc("Job Card", job_card)
	if jc.docstatus != 0:
		frappe.throw(_("Job Card {0} is already done, so it can't be moved.").format(job_card))
	if workstation:
		wt = frappe.db.get_value("Workstation", workstation, "workstation_type")
		if wt != jc.workstation_type:
			frappe.throw(_("{0} ({1}) goes on a workstation of type {2}; {3} is a {4}.").format(job_card, jc.operation, jc.workstation_type, workstation, wt))
	holidays = _holidays()
	task = frappe.db.get_value("Task", {"fk_job_card": job_card}, ["name", "exp_start_date", "exp_end_date"], as_dict=True)
	old_start = (task and task.exp_start_date) or jc.expected_start_date
	old_end = (task and task.exp_end_date) or jc.expected_end_date or old_start
	length = int(days) if days and int(days) > 0 else (_working_days_between(old_start, old_end, holidays) if old_start else 1)
	length = min(length, 30)
	day = getdate(start)
	if day < getdate(today()):
		frappe.throw(_("{0} is in the past: plan {1} from today on.").format(frappe.format(day, "Date"), job_card), title=_("Day has passed"))
	while not _working(day, holidays):
		day = add_days(day, 1)
	end = _add_working(day, length - 1, holidays)
	frappe.db.set_value("Job Card", job_card, {
		"workstation": workstation or None,
		# the factory's shift (Shift Type), else the whole day
		"expected_start_date": (shift_bounds(day) or (datetime.combine(day, datetime.min.time()),))[0],
		"expected_end_date": (shift_bounds(end) or (None, datetime.combine(end, datetime.max.time().replace(microsecond=0))))[1],
	})
	if task:
		frappe.db.set_value("Task", task.name, {"exp_start_date": day, "exp_end_date": end})
		from fitzgerald_kitchens.setup.task_assignment import update_todo_dates

		update_todo_dates(task.name, end)
	return {"job_card": job_card, "workstation": workstation or None, "start": str(day), "end": str(end)}
