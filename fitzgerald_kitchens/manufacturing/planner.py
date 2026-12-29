# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Production Planner: the open Job Cards on the factory's machines, by working day. Each workstation type
(Saw, Edge Bander, Drill, Assembly Bench...) is a band, each of its workstations a swim lane, with an
Unassigned lane for Job Cards with no machine yet. Dragging a Job Card to a lane and a day plans it there:
its workstation, and its dates (the Job Card's expected start and end, and its stage task's, with the task's
people's ToDos) keep its length in working days.

A Job Card's days are its stage task's (the unit's schedule: a new delivery date moves them), else its own
expected dates; its machine is the Job Card's. A day with more jobs on a machine than its production capacity
is over capacity, and a job planned to start before its unit's previous stage ends is out of order."""

from datetime import datetime

import frappe
from frappe import _
from frappe.utils import add_days, getdate, today

from fitzgerald_kitchens.manufacturing.kitchen_production import OPERATIONS
from fitzgerald_kitchens.manufacturing.shift import SHIFT_END, SHIFT_START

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
def get_planner(start: str | None = None, weeks: int = 2) -> dict:
	_check_access()
	holidays = _holidays()
	start = getdate(start or today())
	start = add_days(start, -start.weekday())  # its week's Monday
	weeks = min(max(int(weeks or 2), 1), 8)
	days = []
	for i in range(weeks * 7):
		day = add_days(start, i)
		if day.weekday() < 5:
			days.append({"date": str(day), "holiday": not _working(day, holidays)})

	types = [wt for _op, wt in OPERATIONS]
	types += [t for t in frappe.get_all("Workstation Type", pluck="name", order_by="name") if t not in types]
	stations = frappe.get_all("Workstation", filters={"disabled": 0}, fields=["name", "workstation_type", "production_capacity"],
	                          order_by="creation asc")
	bands = []
	for wt in types:
		lanes = [{"workstation": s.name, "capacity": s.production_capacity or 1} for s in stations if s.workstation_type == wt]
		if lanes:
			bands.append({"workstation_type": wt, "lanes": lanes})

	cards = frappe.get_all("Job Card", filters={"docstatus": 0, "status": ["not in", ["Completed", "Cancelled"]]},
	                       fields=["name", "operation", "workstation_type", "workstation", "expected_start_date", "expected_end_date",
	                               "project", "work_order", "status"])
	tasks = {t.fk_job_card: t for t in frappe.get_all("Task", filters={"fk_job_card": ["in", [c.name for c in cards] or [""]]},
	                                                  fields=["name", "fk_job_card", "exp_start_date", "exp_end_date", "status"])}
	projects = {p.name: p for p in frappe.get_all("Project", filters={"name": ["in", list({c.project for c in cards if c.project}) or [""]]},
	                                              fields=["name", "project_name", "project_type", "fk_house_number"])}
	jobs = []
	for c in cards:
		task = tasks.get(c.name)
		job_start = getdate((task and task.exp_start_date) or c.expected_start_date) if ((task and task.exp_start_date) or c.expected_start_date) else None
		job_end = getdate((task and task.exp_end_date) or c.expected_end_date or job_start) if job_start else None
		p = projects.get(c.project) or frappe._dict()
		jobs.append({
			"name": c.name, "operation": c.operation, "workstation_type": c.workstation_type, "workstation": c.workstation,
			"start": str(job_start) if job_start else None, "end": str(job_end) if job_end else None,
			"project": c.project, "work_order": c.work_order, "status": c.status, "task": task.name if task else None,
			"unit": p.fk_house_number, "project_type": p.project_type, "label": p.project_name or c.project,
		})
	_flag_out_of_order(jobs)
	return {"start": str(start), "days": days, "bands": bands, "jobs": jobs}


def _flag_out_of_order(jobs: list[dict]):
	"""A job planned to start before the previous stage of its Work Order ends."""
	by_order: dict[str, list] = {}
	for j in jobs:
		if j["work_order"] and j["start"]:
			by_order.setdefault(j["work_order"], []).append(j)
	for stages in by_order.values():
		stages.sort(key=lambda j: STAGE_ORDER.get(j["operation"], 99))
		for prev, job in zip(stages, stages[1:]):
			if getdate(job["start"]) < getdate(prev["end"]) and STAGE_ORDER.get(job["operation"], 99) > STAGE_ORDER.get(prev["operation"], 99):
				job["out_of_order"] = _("starts before {0} ends ({1})").format(prev["operation"], prev["end"])


@frappe.whitelist(methods=["POST"])
def move_job(job_card: str, start: str, workstation: str | None = None) -> dict:
	"""Plan a Job Card on a workstation (or none: Unassigned) from a working day, keeping its length."""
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
	length = _working_days_between(old_start, old_end, holidays) if old_start else 1
	day = getdate(start)
	while not _working(day, holidays):
		day = add_days(day, 1)
	end = _add_working(day, length - 1, holidays)
	frappe.db.set_value("Job Card", job_card, {
		"workstation": workstation or None,
		"expected_start_date": datetime.combine(day, SHIFT_START),
		"expected_end_date": datetime.combine(end, SHIFT_END),
	})
	if task:
		frappe.db.set_value("Task", task.name, {"exp_start_date": day, "exp_end_date": end})
		from fitzgerald_kitchens.setup.task_assignment import update_todo_dates

		update_todo_dates(task.name, end)
	return {"job_card": job_card, "workstation": workstation or None, "start": str(day), "end": str(end)}
